"""人才地图 v2 · 智能匹配引擎

设计原则（2026-12-15 第二版 —— 改为动态匹配）
================================================

**第一版错在哪**

第一版是「跑一次 → 整包落库 → 30 分钟内读快照」。这个设计把匹配当成
一次性计算，但匹配实际是一个**持续变化的关系**：

  · 项目今天新开，应该立刻能被人才页匹配到
  · 项目招满/关闭，就不该再出现在人才的推荐里
  · 人才已经入职下家，就不该继续被推到项目上
  · 新录入的人才，应该立刻能被项目看到

快照缓存会让上面每一条都失效——页面显示的还是 30 分钟前的世界。

**第二版怎么改**

把「算分」和「写理由」拆成两件独立的事：

  算分（实时）：每次请求都重新跑规则。人才库只有几十到几百人，
      全量归一化打分的成本是毫秒级，根本不需要缓存。
      状态过滤（项目 open、人才可动）在这一层完成，
      所以项目一关、人一上岸，下次打开页面立刻就不推了。

  写理由（按配对缓存）：大模型输出的「匹配理由/风险/建议动作」是纯文本，
      不参与排序判定。按 (方向, 主体, 对象) 三元组单独缓存，
      数据变了或过期了才重算。这样即使规则结果变了，已经写好的理由
      还能复用——不会因为多冒出一个候选人就把整批理由作废。

一句话：**排序永远实时，理由按需缓存。**

**为什么 LLM 只做解释不做判定**

模型会幻觉。它可能说「此人有 10 年医疗器械销售经验」，而简历里根本没写。
所以最终分数由规则决定，模型只补充三样东西：
  · 匹配理由（reason：必须引用档案里已有的事实）
  · 风险提示（risks：条件存疑或缺信息）
  · 建议动作（action：优先沟通 / 先确认薪资 / 不适合推进）
是否推进仍由顾问决定。这是全系统的铁律。

**为什么不做独立的匹配页面**

匹配天然属于「项目」和「人才」两个实体，不该另开门户。
顾问看项目时顺手看谁能推，看人时顺手看能推哪个项目——
这才符合工作动线。独立页面只是把同一份数据换个入口，反而多一次跳转。
所以本模块只提供能力，界面完全嵌在两个详情页里。
"""
import json
import re
import sys

import core
from core import q

# 一次精排最多送多少人给大模型。太多会让 prompt 过长、成本上升，
# 而粗排之后排在后面的人本来也不太可能推，边际收益低。
LLM_TOP_N = 12

# 理由缓存有效期（分钟）。理由引用的是简历事实，简历不改就不过期；
# 但项目要求和人才状态可能变，所以给一个不算太长的 TTL。
NOTE_TTL_MINUTES = 24 * 60


# ============================================================
# 数据库：理由缓存 + 运行日志
# ============================================================

SCHEMA_SQL = """
-- 按「配对」缓存大模型写的理由。
-- 为什么是配对一行，而不是一次运行一整包：
-- 规则结果每次实时重算，候选集合会变（新人入职、项目新开）。
-- 如果按整包缓存，只要多出一个人，整批理由都得重算；
-- 按配对缓存后，已有配对的理由可以一直复用，只为新增配对付费。
CREATE TABLE IF NOT EXISTS match_notes (
    id          serial PRIMARY KEY,
    side        varchar(16) NOT NULL,   -- project2person | person2project
    subject_id  integer NOT NULL,       -- 项目 id 或人才 id
    target_id   integer NOT NULL,       -- 对方的 id
    reason      text,
    risks       text,
    action      text,
    confidence  varchar(16),
    model       varchar(64),
    created_by  integer REFERENCES users(id),
    created_at  timestamptz NOT NULL DEFAULT now(),
    expires_at  timestamptz NOT NULL,
    UNIQUE (side, subject_id, target_id)
);

CREATE INDEX IF NOT EXISTS idx_mn_lookup
    ON match_notes (side, subject_id, expires_at);

-- 运行日志：只用于审计与成本统计，不参与结果读取。
-- 这张表写失败不影响匹配出结果。
CREATE TABLE IF NOT EXISTS match_runs (
    id          serial PRIMARY KEY,
    side        varchar(16) NOT NULL,
    subject_id  integer NOT NULL,
    engine      varchar(16) NOT NULL,   -- rule | hybrid
    n_candidate integer NOT NULL DEFAULT 0,
    n_result    integer NOT NULL DEFAULT 0,
    n_llm       integer NOT NULL DEFAULT 0,   -- 本次实际调模型写了几条理由
    model       varchar(64),
    usage_json  jsonb,
    note        text,
    created_by  integer REFERENCES users(id),
    created_at  timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_mr_subject
    ON match_runs (side, subject_id, created_at DESC);
"""


def ensure_schema(conn):
    """幂等建表。供首次运行与部署脚本调用。"""
    with conn.cursor() as cur:
        cur.execute(SCHEMA_SQL)
    conn.commit()


# ============================================================
# 提示词
# ============================================================

SYSTEM_PROMPT = """你是猎头公司的匹配顾问，负责判断候选人是否适合某个岗位。

## 你的任务
给定一个岗位（项目）和若干候选人的结构化档案，你需要：
1. 判断每个人与岗位的契合度
2. 为每个人写出**具体的**匹配理由
3. 指出风险点（条件不符、信息缺失、明显隐患）

## 铁律
1. **只能使用给定资料里的事实。** 资料没写的内容，不许猜测、不许补全。
   如果岗位要求"5 年以上医疗器械销售经验"但候选人档案没有相关经历，就明说"未见相关经历"。
2. **不要复述简历。** 理由要说明"为什么这个人适合这个岗位"，而不是"他做过什么"。
3. **信息不足时降低 confidence，并明确指出缺什么。** 缺得太多就给 low。
4. 候选人之间要拉开差距。不要每个人都给相似的评价——如果某人明显最合适，
   就把他的 rank 排前面；如果某人明显不合适，rank 排后并把 risks 写清楚。

## 输出格式（严格 JSON，不要 markdown 代码块）
{
  "items": [
    {
      "person_id": 数字,
      "rank": 1,
      "reason": "为什么适合这个岗位，1-2 句，必须引用档案里的具体事实",
      "risks": "风险点与缺失信息，1-2 句；没有明显风险就写 无明显风险",
      "action": "建议的下一步动作，如 优先电话沟通 / 先确认薪资预期 / 不适合推进",
      "confidence": "high | medium | low"
    }
  ],
  "overall": "整体判断，1 句"
}

按 rank 升序排列，最合适的在前。所有人都要出现，不要遗漏。"""


TOPIC_PROJECT = """## 岗位信息
项目编号：{code}
岗位名称：{name}
客户：{client}
所属行业：{industry}
职能方向：{function_name}
工作地点：{location}
薪资范围：{salary}
招聘人数：{headcount}
优先级：{priority}
岗位职责：{description}
任职要求：{requirement}

## 候选人档案（共 {n} 人）
{candidates}
"""

TOPIC_PERSON = """## 候选人档案
姓名：{name}
所在城市：{city}
当前职位：{current_title}
当前公司：{current_company}
工作年限：{years_exp}
学历：{education_level}{school_part}
专业：{major}
现薪：{salary_current}
期望薪：{salary_expected}
求职状态：{job_status}
求职意向：{intent}
技能：{skills}
工作经历摘要：{career}

## 待匹配的岗位（共 {n} 个）
{projects}
"""


def _fmt(v, unit=""):
    if v is None or v == "":
        return "未提供"
    return f"{v}{unit}"


def _fmt_salary(lo, hi):
    if lo is None and hi is None:
        return "未提供"

    def f(x):
        try:
            return f"{int(float(x)):,}"
        except (TypeError, ValueError):
            return str(x)

    if lo is not None and hi is not None:
        return f"{f(lo)} - {f(hi)} 元/月"
    if lo is not None:
        return f"{f(lo)} 元/月起"
    return f"最高 {f(hi)} 元/月"


def _person_block(idx, p):
    """把单个候选人压成紧凑文本。字段缺失写「未提供」，不让模型自行补。"""
    exp = []
    for e in (p.get("experiences") or [])[:4]:
        span = " ".join(filter(None, [e.get("start_ym"), e.get("end_ym")]))
        seg = "{}｜{}".format(e.get("company_name") or "—", e.get("title") or "—")
        if e.get("dept"):
            seg += "/" + e["dept"]
        if e.get("team_size"):
            seg += "（带 {} 人）".format(e["team_size"])
        if span:
            seg += "（{}）".format(span)
        if e.get("description"):
            seg += "：" + str(e["description"])[:80]
        exp.append(seg)
    career = "；".join(exp) if exp else "无经历记录"

    lines = [
        f"[{idx}] person_id={p['id']}",
        "  姓名：{}｜城市：{}｜年限：{}｜学历：{}".format(
            p.get("name") or "—", _fmt(p.get("city")),
            _fmt(p.get("years_exp"), " 年"), _fmt(p.get("education_level"))),
        "  当前：{} @ {}".format(_fmt(p.get("current_title")),
                                _fmt(p.get("current_company_name"))),
        "  现薪/期望：{} / {}｜状态：{}".format(
            _fmt(p.get("salary_current")), _fmt(p.get("salary_expected")),
            _fmt(p.get("job_status"))),
    ]
    if p.get("intent"):
        lines.append("  意向：{}".format(str(p["intent"])[:120]))
    if p.get("skills"):
        sk = p["skills"]
        if isinstance(sk, (list, tuple)):
            sk = "、".join(map(str, sk))
        lines.append("  技能：{}".format(str(sk)[:150]))
    lines.append("  经历：{}".format(career))
    return "\n".join(lines)


def _project_block(idx, pr):
    return (
        "[{}] project_id={}\n"
        "  {}（{}）｜客户：{}\n"
        "  行业：{}｜职能：{}｜地点：{}\n"
        "  薪资：{}｜人数：{}｜优先级：{}\n"
        "  职责：{}\n"
        "  要求：{}".format(
            idx, pr["id"], pr.get("name") or "—", pr.get("code") or "—",
            _fmt(pr.get("client_name")), _fmt(pr.get("industry")),
            _fmt(pr.get("function_name")), _fmt(pr.get("location")),
            _fmt_salary(pr.get("salary_min"), pr.get("salary_max")),
            _fmt(pr.get("headcount")), _fmt(pr.get("priority")),
            str(pr.get("description") or "未提供")[:120],
            str(pr.get("requirement") or "未提供")[:120])
    )


def _loads_lenient(text):
    """从模型输出里抠 JSON。括号配对扫描，跳过字符串内的括号。

    和 ai._loads_lenient 同样的思路：贪婪正则遇到字符串值里的 `}` 会截错位。
    """
    if not text:
        raise RuntimeError("大模型返回为空")
    m = re.search(r"```(?:json)?\s*(.+?)\s*```", text, re.S)
    if m:
        text = m.group(1)
    s = text.strip()
    try:
        return json.loads(s)
    except json.JSONDecodeError:
        pass
    start = s.find("{")
    if start < 0:
        raise RuntimeError("大模型返回里没有 JSON")
    depth, in_str, esc = 0, False, False
    for i in range(start, len(s)):
        ch = s[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                frag = s[start:i + 1]
                try:
                    return json.loads(frag)
                except json.JSONDecodeError:
                    return json.loads(re.sub(r",\s*([}\]])", r"\1", frag))
    raise RuntimeError("大模型返回的 JSON 不完整")


# ============================================================
# 第一段：实时规则排序（状态过滤在这一层生效）
# ============================================================

def it_target(it):
    """规则结果里项目侧键是 person_id，人才侧是 project_id。"""
    return it.get("person_id") or it.get("project_id")


def rule_rank(conn, side, subject_id, limit=None):
    """返回 (结果列表, 被排除的人, 主体状态)。

    这一层每次请求都重跑，不做缓存——这是动态匹配的关键。
    项目一关闭、人才一入职，下一次调用就自动反映出来。
    """
    import bizv2 as B

    if side == "project2person":
        items, rejected = B.match_project_to_persons(
            conn, subject_id, limit=limit or 30, with_rejected=True)
        proj = q(conn, """SELECT pr.*, c.name AS client_name FROM projects pr
                          LEFT JOIN companies c ON c.id=pr.client_company_id
                          WHERE pr.id=%s""", (subject_id,), one=True)
        if not proj:
            return [], [], {"ok": False, "code": "missing", "label": "项目不存在"}
        ok, code, label = B.project_availability(proj)
        return items, rejected, {"ok": ok, "code": code, "label": label}

    items = B.match_person_to_projects(conn, subject_id, limit=limit or 20)
    person = q(conn, """SELECT p.*, c.name AS current_company_name
                        FROM persons p LEFT JOIN companies c ON c.id=p.current_company_id
                        WHERE p.id=%s AND p.deleted_at IS NULL""",
               (subject_id,), one=True)
    if not person:
        return [], [], {"ok": False, "code": "missing", "label": "人才不存在"}
    ok, code, label = B.person_availability(person)
    return items, [], {"ok": ok, "code": code, "label": label}


# ============================================================
# 第二段：理由缓存读写
# ============================================================

def get_notes(conn, side, subject_id, target_ids):
    """取未过期的理由，返回 {target_id: {...}}。

    只取本次候选集合里的对象——不要一次捞全表：
    一个项目可能累计推过上百人，其中大部分已经不在当前候选里了。
    """
    if not target_ids:
        return {}
    rows = q(conn, """
        SELECT target_id, reason, risks, action, confidence, model, created_at
        FROM match_notes
        WHERE side=%s AND subject_id=%s AND target_id = ANY(%s)
          AND expires_at > now()
    """, (side, subject_id, list(target_ids)))
    return {r["target_id"]: r for r in rows}


def save_notes(conn, side, subject_id, rows, actor=None):
    """写入/覆盖理由。按 (side, subject_id, target_id) 冲突更新。

    用 ON CONFLICT 而不是先删后插：并发下先删后插会出现短暂的
    「查不到理由」窗口，用户会看到一瞬间没有理由的页面。
    """
    for tid, it in rows:
        q(conn, """
            INSERT INTO match_notes
              (side, subject_id, target_id, reason, risks, action,
               confidence, model, created_by, expires_at)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,
                    now() + (%s || ' minutes')::interval)
            ON CONFLICT (side, subject_id, target_id) DO UPDATE SET
              reason=EXCLUDED.reason, risks=EXCLUDED.risks,
              action=EXCLUDED.action, confidence=EXCLUDED.confidence,
              model=EXCLUDED.model, created_at=now(),
              expires_at=EXCLUDED.expires_at
        """, (side, subject_id, tid, it.get("reason"), it.get("risks"),
              it.get("action"), it.get("confidence"), it.get("model"),
              actor["id"] if actor else None, NOTE_TTL_MINUTES))


def clear_notes(conn, side, subject_id):
    """清掉某个主体的全部理由缓存。数据大改后强制重写用。"""
    q(conn, "DELETE FROM match_notes WHERE side=%s AND subject_id=%s",
      (side, subject_id))


# ============================================================
# 第三段：让模型为指定对象写理由
# ============================================================

def _pick_items(data, model):
    """把模型返回转成 {target_id: 理由}。

    防幻觉：模型有时会返回不存在的 id。这里先做第一道过滤，
    调用方还会再用候选集合过滤一次。
    """
    out = {}
    for it in (data.get("items") or []):
        try:
            tid = int(it.get("person_id") or it.get("project_id") or 0)
        except (TypeError, ValueError):
            continue
        if not tid:
            continue
        conf = (it.get("confidence") or "").strip().lower()
        if conf not in ("high", "medium", "low"):
            conf = None
        out[tid] = {
            "reason": (it.get("reason") or "").strip()[:600] or None,
            "risks": (it.get("risks") or "").strip()[:400] or None,
            "action": (it.get("action") or "").strip()[:200] or None,
            "confidence": conf,
            "model": model,
        }
    return out


def _llm_write_project(conn, project, cands):
    """项目 → 人才：为这批候选人写理由。返回 ({target_id: {...}}, usage, model)"""
    import ai

    blocks = []
    for i, c in enumerate(cands, 1):
        p = q(conn, """
            SELECT p.*, co.name AS current_company_name
            FROM persons p LEFT JOIN companies co ON co.id = p.current_company_id
            WHERE p.id=%s
        """, (c["person_id"],), one=True)
        if not p:
            continue
        p["experiences"] = q(conn, """
            SELECT company_name, title, dept, team_size,
                   start_ym, end_ym, description, is_current
            FROM person_experiences WHERE person_id=%s
            ORDER BY is_current DESC NULLS LAST, start_ym DESC NULLS LAST
            LIMIT 5
        """, (p["id"],))
        p["skills"] = [r["skill"] for r in q(
            conn, "SELECT skill FROM person_skills WHERE person_id=%s",
            (p["id"],))]
        blocks.append(_person_block(i, p))

    if not blocks:
        return {}, None, None

    prompt = TOPIC_PROJECT.format(
        code=_fmt(project.get("code")), name=_fmt(project.get("name")),
        client=_fmt(project.get("client_name")),
        industry=_fmt(project.get("industry")),
        function_name=_fmt(project.get("function_name")),
        location=_fmt(project.get("location")),
        salary=_fmt_salary(project.get("salary_min"), project.get("salary_max")),
        headcount=_fmt(project.get("headcount")),
        priority=_fmt(project.get("priority")),
        description=str(project.get("description") or "未提供")[:300],
        requirement=str(project.get("requirement") or "未提供")[:300],
        n=len(blocks), candidates="\n\n".join(blocks))

    text, usage, model = ai.call_llm(prompt, system=SYSTEM_PROMPT,
                                     json_mode=True, max_tokens=3000)
    return _pick_items(_loads_lenient(text), model), usage, model


def _llm_write_person(conn, person, projects):
    """人才 → 项目：为这批项目写理由。"""
    import ai

    blocks = []
    for i, m in enumerate(projects, 1):
        pr = q(conn, """
            SELECT pr.*, c.name AS client_name FROM projects pr
            LEFT JOIN companies c ON c.id = pr.client_company_id
            WHERE pr.id=%s
        """, (m["project_id"],), one=True)
        if pr:
            blocks.append(_project_block(i, pr))

    if not blocks:
        return {}, None, None

    exp = q(conn, """
        SELECT company_name, title, dept, team_size,
               start_ym, end_ym, description, is_current
        FROM person_experiences WHERE person_id=%s
        ORDER BY is_current DESC NULLS LAST, start_ym DESC NULLS LAST LIMIT 5
    """, (person["id"],))
    career = "；".join(
        "{}｜{}（{}）".format(
            e["company_name"] or "—", e["title"] or "—",
            " ".join(filter(None, [e["start_ym"], e["end_ym"]])))
        for e in exp) or "无经历记录"

    school_part = f"｜院校：{person['school']}" if person.get("school") else ""
    prompt = TOPIC_PERSON.format(
        name=_fmt(person.get("name")), city=_fmt(person.get("city")),
        current_title=_fmt(person.get("current_title")),
        current_company=_fmt(person.get("current_company_name")),
        years_exp=_fmt(person.get("years_exp")),
        education_level=_fmt(person.get("education_level")),
        school_part=school_part, major=_fmt(person.get("major")),
        salary_current=_fmt(person.get("salary_current")),
        salary_expected=_fmt(person.get("salary_expected")),
        job_status=_fmt(person.get("job_status")),
        intent=str(person.get("intent") or "未提供")[:150],
        skills="、".join(person.get("skills") or []) or "未提供",
        career=career, n=len(blocks), projects="\n\n".join(blocks))

    text, usage, model = ai.call_llm(prompt, system=SYSTEM_PROMPT,
                                     json_mode=True, max_tokens=3000)
    return _pick_items(_loads_lenient(text), model), usage, model


# ============================================================
# 对外入口
# ============================================================

def run_match(conn, side, subject_id, actor=None, use_llm=False, force=False,
              limit=None):
    """跑一次匹配：排序实时算，理由按需补。

    use_llm=False（默认）时只读已有理由缓存，不调模型。
    详情页打开就调这个——快、免费。点过一次「智能匹配」之后，
    理由就一直在缓存里，之后每次打开都自动带上。

    返回 {"ok", "engine", "items", "rejected", "subject", "n_llm", "note"}
    """
    if side not in ("project2person", "person2project"):
        return {"ok": False, "error": "side 必须是 project2person 或 person2project"}

    items, rejected, subj = rule_rank(conn, side, subject_id, limit=limit)

    # 主体本身不可用（项目已关闭 / 人才已入职）：直接返回空 + 原因。
    # 不继续算，更不去调模型——这时候推人是错的。
    if not subj["ok"]:
        return {"ok": True, "engine": "rule", "items": [], "rejected": [],
                "subject": subj, "n_llm": 0,
                "note": subj["label"] + "，不再推荐"}

    if not items:
        return {"ok": True, "engine": "rule", "items": [], "rejected": rejected,
                "subject": subj, "n_llm": 0, "note": "规则打分无命中"}

    _attach_labels(conn, side, items)

    top = items[:LLM_TOP_N]
    tids = [it_target(it) for it in top]

    notes = {} if force else get_notes(conn, side, subject_id, tids)
    n_llm = 0
    note = None

    if use_llm:
        # 只为「还没有理由」的对象调模型——这是省钱的关键。
        # 大多数刷新场景里理由都在缓存，一次模型都不调。
        missing = [it for it in top if it_target(it) not in notes]
        if missing:
            try:
                if side == "project2person":
                    proj = q(conn, """SELECT pr.*, c.name AS client_name
                                      FROM projects pr
                                      LEFT JOIN companies c
                                        ON c.id=pr.client_company_id
                                      WHERE pr.id=%s""", (subject_id,), one=True)
                    fresh, usage, model = _llm_write_project(conn, proj, missing)
                else:
                    person = q(conn, """SELECT p.*, c.name AS current_company_name
                                        FROM persons p
                                        LEFT JOIN companies c
                                          ON c.id=p.current_company_id
                                        WHERE p.id=%s""", (subject_id,), one=True)
                    person["skills"] = [r["skill"] for r in q(
                        conn, "SELECT skill FROM person_skills WHERE person_id=%s",
                        (subject_id,))]
                    fresh, usage, model = _llm_write_person(conn, person, missing)

                # 模型可能漏人，也可能编出不存在的 id。
                # 只保留确实在 missing 里的，其余丢弃。
                valid = set(it_target(it) for it in missing)
                fresh = {k: v for k, v in (fresh or {}).items() if k in valid}

                if fresh:
                    save_notes(conn, side, subject_id,
                               list(fresh.items()), actor)
                    notes.update(fresh)
                    n_llm = len(fresh)
                _log_run(conn, actor, side, subject_id, "hybrid",
                         len(items), len(items), n_llm, model, usage)
            except Exception as e:
                # 模型挂了不影响规则结果：回滚事务，继续用已有理由。
                # 必须回滚——PG 在语句出错后会把事务标记为 aborted，
                # 不回滚的话后面连 commit 都会报 InFailedSqlTransaction，
                # 「模型挂了」就会被误报成「匹配挂了」。
                try:
                    conn.rollback()
                except Exception:
                    pass
                note = f"大模型暂时不可用，当前仅显示规则结果：{e}"
                sys.stderr.write(f"[match] llm note failed: {e}\n")

    # 把能拿到的理由贴回去（来自缓存或本轮新写的）
    hit_any = False
    for it in items:
        n = notes.get(it_target(it))
        if n:
            it["reason"] = n.get("reason")
            it["risks"] = n.get("risks")
            it["action"] = n.get("action")
            it["confidence"] = n.get("confidence")
            it["note_at"] = n.get("created_at")
            hit_any = True

    try:
        conn.commit()
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass

    return {"ok": True, "engine": "hybrid" if hit_any else "rule",
            "items": items, "rejected": rejected, "subject": subj,
            "n_llm": n_llm, "note": note, "llm_top_n": LLM_TOP_N}


def _attach_labels(conn, side, items):
    """补上 target 的名字/摘要，供模板显示。规则层只给了 id。"""
    ids = [it_target(it) for it in items]
    if side == "project2person":
        rows = q(conn, """
            SELECT p.id, p.name, p.city, p.current_title,
                   c.name AS company_name
            FROM persons p LEFT JOIN companies c ON c.id = p.current_company_id
            WHERE p.id = ANY(%s)
        """, (ids,))
    else:
        rows = q(conn, """
            SELECT pr.id, pr.code, pr.name, pr.location,
                   pr.function_name, pr.priority,
                   c.name AS client_name
            FROM projects pr LEFT JOIN companies c ON c.id = pr.client_company_id
            WHERE pr.id = ANY(%s)
        """, (ids,))
    byid = {r["id"]: r for r in rows}
    for it in items:
        t = byid.get(it_target(it)) or {}
        it["name"] = t.get("name")
        if side == "project2person":
            it["subtitle"] = " · ".join(filter(None, [
                t.get("current_title"), t.get("company_name"), t.get("city")]))
        else:
            it["subtitle"] = " · ".join(filter(None, [
                t.get("code"), t.get("client_name"), t.get("location")]))


def _log_run(conn, actor, side, subject_id, engine, n_cand, n_result,
             n_llm, model, usage):
    """写运行日志。失败不影响结果——日志是辅助，不是主链路。"""
    try:
        q(conn, """
            INSERT INTO match_runs
              (side, subject_id, engine, n_candidate, n_result, n_llm,
               model, usage_json, created_by)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)
        """, (side, subject_id, engine, n_cand, n_result, n_llm, model,
              json.dumps(usage, ensure_ascii=False) if usage else None,
              actor["id"] if actor else None))
    except Exception as e:
        sys.stderr.write(f"[match] log failed: {e}\n")
