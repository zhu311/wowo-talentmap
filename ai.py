"""人才地图 v2 · AI 简历解析

v1 → v2 的四处改造（2026-12-15）：
  改 1  PARSE_PROMPT 从 13 个标量字段扩到 20+，补 school/major/salary 数值/client_accounts/
        channel_coverage/employer_profile
  改 2  career_history 结构化写 person_experiences（start_ym/end_ym/title/reports_to 独立字段），
        不再把时间塞进 note 文本
  改 3  任职公司自动建 companies 实体（含 parent/stock_code/scale/revenue），企业族谱可自动生成
  改 4  断言/派生值去重：同主体同类型同值只留一条

🔴 铁律不变：模型只能建议不能定案。所有抽取值一律 model_extracted + 低置信度，
   顾问确认后才升级。宁可 null 不要编。
"""
import hashlib
import json
import re
import urllib.error
import urllib.request

import core
from core import q
import bizv2 as biz
from bizv2 import audit

PARSE_VERSION = "v2.1-20261215"

# ============================================================
# 改 1：提示词扩展到 20+ 字段
# ============================================================
PARSE_PROMPT = """你是猎头行业的人才情报抽取器。从简历文本中抽取结构化信息，只输出 JSON，不要任何解释。

## 输出 schema

{
  "name": "姓名",
  "gender": "男/女，无则 null",
  "birth_ym": "出生年月 YYYY.MM，无则 null",
  "marital": "婚姻状况，无则 null",

  "city": "现居城市（只要城市名，如 杭州），无则 null",
  "education_level": "最高学历（博士/硕士/本科/大专/中专），无则 null",
  "school": "最高学历院校全名，无则 null",
  "major": "最高学历专业，无则 null",
  "education_note": "学历补充说明，如 专升本/统招/自考，无则 null",

  "years_exp": 工作年限数字（整数，按简历推算）,
  "current_company": "当前/最近一家公司全名，无则 null",
  "current_title": "当前/最近职位，无则 null",
  "current_dept": "当前部门，无则 null",
  "current_level": "职级，无则 null",
  "reports_to_name": "直接汇报对象姓名或职务，无则 null",
  "team_size": 直接下属人数数字，无则 null,

  "salary_current": {"amount": 数字或null, "unit": "月薪/年薪", "type": "税前/税后"},
  "salary_expected": {"amount": 数字或null, "unit": "月薪/年薪", "note": "如 与上一份持平、具体面议"},
  "leave_reason": "离职原因原文，无则 null",

  "job_status": "求职状态（想看机会/观望/不看机会），无则 null",
  "intent": "求职意向原文摘要，无则 null",

  "skills": ["技能1","技能2"],

  "career_history": [
    {
      "company": "公司全名",
      "title": "职位",
      "start_ym": "YYYY.MM",
      "end_ym": "YYYY.MM 或 至今",
      "is_current": true/false,
      "reports_to": "该段经历的汇报对象，无则 null",
      "team_size": 该段下属人数数字，无则 null,
      "description": "主要职责摘要（1-3 句）",
      "leave_reason": "该段离职原因，无则 null"
    }
  ],

  "employer_profile": [
    {
      "company": "公司全名（与 career_history 的 company 一致）",
      "parent": "母公司全名，无则 null",
      "stock_code": "上市代码如 300244，无则 null",
      "revenue": "营收如 3205万元(2024)，无则 null",
      "headcount": "员工规模如 88人 / 1000+人，无则 null",
      "registered_capital": "注册资本，无则 null",
      "main_business": "主营一句话，无则 null",
      "company_type": "如 国家高新技术企业 / 上市公司子公司，无则 null"
    }
  ],

  "client_accounts": [
    {"name": "客户/医院/机构名", "type": "医院/高校/药企/经销商/政企", "note": "该客户相关项目或角色，无则 null"}
  ],

  "channel_coverage": [
    {"province": "省名或大区名", "status": "已开发/负责过/覆盖", "agents_count": 数字或null}
  ]
}

## 规则（必须遵守）

1. **无法确定的字段填 null，不要猜测、不要编造。** 宁可缺，不可假。
2. company 用简历原文的公司名，不要自行简化或补全。
3. career_history **按时间倒序**，每条都要有 start_ym / end_ym。
4. career_history 中「当前/最近一份工作」的 is_current 设 true，其余 false。
5. employer_profile 只为 career_history 里出现过的公司建档，一家一条，不要重复。
6. client_accounts 是**服务过的客户/终端**（如三甲医院、高校、药企），不是雇主。列出简历提到的全部。
7. channel_coverage 是**负责过的省份/区域**，从职责描述里提取。agents_count 只在原文有数字时填。
8. 简历里的数字（营收、人数、金额）用原文单位，不要换算。
9. skills 只收真正的能力项（如渠道搭建、团队管理），不要把公司名或职位混进去。
"""


def call_llm(prompt, system=None, model=None, json_mode=True,
             max_tokens=8192, timeout=240, retries=3):
    # 每次调用都重新取配置：设置页改完 key 立刻生效，不用重启进程。
    # 代价是一次带 TTL 缓存的查库（5 秒内复用），相对模型调用本身的耗时可以忽略。
    cfg = core.load_config()
    base = cfg.get("TM_LLM_BASE_URL", "").rstrip("/")
    key = cfg.get("TM_LLM_API_KEY", "")
    if not base or not key:
        raise RuntimeError("未配置 TM_LLM_BASE_URL / TM_LLM_API_KEY")
    if model == "complex":
        model = cfg.get("TM_LLM_MODEL_COMPLEX", "glm-5.2")
    model = model or cfg.get("TM_LLM_MODEL", "deepseek-v4.1-flash")

    msgs = ([{"role": "system", "content": system}] if system else []) + \
           [{"role": "user", "content": prompt}]
    body = {"model": model, "messages": msgs, "max_tokens": max_tokens,
            "temperature": 0.1}
    if json_mode:
        body["response_format"] = {"type": "json_object"}
    data = json.dumps(body, ensure_ascii=False).encode()

    last = None
    for _ in range(retries):
        try:
            req = urllib.request.Request(
                base + "/chat/completions", data=data,
                headers={"Authorization": "Bearer " + key,
                         "Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                res = json.load(r)
            return (res["choices"][0]["message"]["content"],
                    res.get("usage", {}), res.get("model", model))
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", "replace")[:400]
            last = f"HTTP {e.code}: {detail}"
            if e.code in (400, 401, 403):
                break
        except Exception as e:
            last = str(e)
    raise RuntimeError(f"大模型调用失败：{last}")


# ============================================================
# 工具函数
# ============================================================

def _ym(s):
    """把 '2024.02' / '2024-02' / '2024/2' 规整成 'YYYY.MM'；无法识别返回 None"""
    if not s:
        return None
    s = str(s).strip()
    if s in ("至今", "现在", "now", "present", "—", "-", ""):
        return None
    m = re.match(r"(\d{4})\s*[.\-/年]\s*(\d{1,2})", s)
    if m:
        return f"{m.group(1)}.{int(m.group(2)):02d}"
    m = re.match(r"^(\d{4})$", s)
    if m:
        return f"{m.group(1)}.01"
    return None


def _num(v):
    """宽松取数字；失败返回 None。'17K' → 17, '3205万元' → 3205"""
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return v
    m = re.search(r"\d+(?:\.\d+)?", str(v).replace(",", ""))
    return float(m.group()) if m else None


def _str(v, maxlen=255):
    """取字符串，去空白，超长截断；空值返回 None"""
    if v is None:
        return None
    s = str(v).strip()
    if not s or s.lower() in ("null", "none", "n/a", "-"):
        return None
    return s[:maxlen]


def _norm_company(name):
    """公司名归一：用于匹配已有 companies 记录"""
    if not name:
        return None
    s = str(name).strip()
    s = re.sub(r"[（(][^）)]*[）)]", "", s)          # 去括号内容
    s = re.sub(r"\s+", "", s)
    return s


# ============================================================
# 改 3：任职公司自动建档
# ============================================================

def ensure_company(conn, actor, name, profile=None, ip=None, ua=None,
                    as_client=False):
    """按公司名取或建 companies 记录；有 profile 时补齐上市代码/规模/营收等。

    as_client 决定这条记录的「身份」：
      - False（默认）：只是公司档案，来自简历解析的候选人任职单位。
        绝不能进客户列表，否则客户列表会被候选人老东家污染。
      - True：猎头主动录入的客户，会出现在客户列表与项目下拉里。

    命中已有记录时，若 as_client=True 且对方还不是客户，就地提升为客户。
    这覆盖「候选人老东家后来成了我的客户」的情形——档案只有一份，不重复建。

    返回 (company_id, created)
    """
    name = _str(name, 255)
    if not name:
        return None, False

    row = q(conn, "SELECT id, stock_code, scale, revenue, parent_id, industry, "
                  "is_client FROM companies WHERE name=%s", (name,), one=True)
    if row:
        cid = row["id"]
        created = False
        if as_client and not row["is_client"]:
            q(conn, "UPDATE companies SET is_client=true, updated_at=now() "
                    "WHERE id=%s", (cid,))
    else:
        # 归一后模糊匹配，避免「上海万格生物科技有限公司」与「上海万格生物科技」重复建档
        norm = _norm_company(name)
        row = q(conn, """SELECT id, stock_code, scale, revenue, parent_id, industry,
                                is_client
                         FROM companies
                         WHERE regexp_replace(name, '[（(][^）)]*[）)]', '', 'g')=%s
                         LIMIT 1""", (norm,), one=True)
        if row:
            cid, created = row["id"], False
            if as_client and not row["is_client"]:
                q(conn, "UPDATE companies SET is_client=true, updated_at=now() "
                        "WHERE id=%s", (cid,))
        else:
            row = q(conn, """INSERT INTO companies (name, note, is_client)
                             VALUES (%s,%s,%s) RETURNING id""",
                    (name,
                     None if as_client else "AI 解析自动建档",
                     bool(as_client)), one=True)
            cid, created = row["id"], True

    if not profile:
        return cid, created

    # 补齐画像字段（只补空值，不覆盖人工已填的）
    parent_id = None
    parent_name = _str(profile.get("parent"), 255)
    if parent_name:
        parent_id, _ = ensure_company(conn, actor, parent_name, None, ip, ua)

    sets, params = [], []
    for col, key in (("stock_code", "stock_code"), ("revenue", "revenue"),
                     ("scale", "headcount")):
        val = _str(profile.get(key), 64 if col != "scale" else 32)
        if val:
            sets.append(f"{col}=COALESCE({col}, %s)")
            params.append(val)
    if parent_id:
        sets.append("parent_id=COALESCE(parent_id, %s)")
        params.append(parent_id)
    biz_text = _str(profile.get("main_business"), 200)
    if biz_text:
        sets.append("note=COALESCE(note, %s)")
        params.append(biz_text[:200])

    if sets:
        params.append(cid)
        q(conn, f"UPDATE companies SET {', '.join(sets)}, updated_at=now() "
                f"WHERE id=%s", params)

    return cid, created


# ============================================================
# 改 4：去重辅助
# ============================================================

def _dedup_pairs(seq, key=lambda x: x):
    """保序去重"""
    seen, out = set(), []
    for item in seq or []:
        k = key(item)
        if k is None or k in seen:
            continue
        seen.add(k)
        out.append(item)
    return out


def _get_current_company_id(conn, pid):
    """取某人当前公司 id（用于去重判断）"""
    row = q(conn, "SELECT current_company_id FROM persons WHERE id=%s", (pid,), one=True)
    return row["current_company_id"] if row else None


# ============================================================
# 主流程
# ============================================================

def parse_resume(conn, actor, resume_text, project_id=None, person_name=None,
                 model=None, origin=None, attachment_id=None, ip=None, ua=None):
    """解析简历 → 建人 + 建档 + 写经历 + 挂溯源

    返回 dict：person_id / extracted / companies_created / experiences /
               provenance / usage / model
    """
    if not actor["perms"]["edit"]:
        raise PermissionError("无编辑权限")

    content, usage, model_used = call_llm(
        "解析以下简历：\n\n" + resume_text,
        system=PARSE_PROMPT, model=model, json_mode=True)
    content = content.strip()
    if content.startswith("```"):
        content = re.sub(r"^```(?:json)?\s*|\s*```$", "", content)

    try:
        data = json.loads(content)
    except json.JSONDecodeError as e:
        raise RuntimeError(f"模型返回非合法 JSON：{e}；原文：{content[:200]}")

    name = (_str(data.get("name"), 64) or person_name or "").strip()
    if not name:
        raise RuntimeError("模型未能识别姓名，请人工录入")

    now = core.now_utc()

    # ---- 建来源：模型抽取单独一类，可靠度最低 ----
    note = (f"解析器 {PARSE_VERSION}；token {json.dumps(usage, ensure_ascii=False)}"
            f"；文本 {len(resume_text)} 字符")
    if origin:
        note += f"；来源文件：{origin}"
    src_id = biz.create_source(
        conn, actor, "model_extracted",
        title=f"AI 解析简历：{name}",
        provider=f"模型解析 · {model_used}",
        reliability=2, note=note, ip=ip, ua=ua)

    # ---- 改 3：先建公司（当前 + 全部履历）----
    profiles = {}
    for p in _dedup_pairs(data.get("employer_profile") or [],
                          key=lambda x: _norm_company(x.get("company"))):
        cn = _norm_company(p.get("company"))
        if cn:
            profiles[cn] = p

    companies_created, company_map = [], {}
    cur_co_name = _str(data.get("current_company"))
    all_companies = []
    if cur_co_name:
        all_companies.append(cur_co_name)
    for h in (data.get("career_history") or []):
        cn = _str(h.get("company"))
        if cn:
            all_companies.append(cn)

    for cn in _dedup_pairs(all_companies, key=_norm_company):
        prof = profiles.get(_norm_company(cn))
        cid, created = ensure_company(conn, actor, cn, prof, ip, ua)
        if cid:
            company_map[_norm_company(cn)] = cid
            if created:
                companies_created.append({"id": cid, "name": cn})

    cur_co_id = company_map.get(_norm_company(cur_co_name)) if cur_co_name else None

    # ---- 建人（扁平主表，20+ 字段直接落列）----
    sal_cur = data.get("salary_current") or {}
    sal_exp = data.get("salary_expected") or {}
    if not isinstance(sal_cur, dict):
        sal_cur = {"amount": sal_cur}
    if not isinstance(sal_exp, dict):
        sal_exp = {"amount": sal_exp}

    birth = _str(data.get("birth_ym"), 16)
    birth_date = None
    if birth:
        m = re.match(r"(\d{4})[.\-/]?(\d{1,2})?", birth)
        if m:
            mo = int(m.group(2)) if m.group(2) else 1
            if 1 <= mo <= 12:
                birth_date = f"{m.group(1)}-{mo:02d}-01"

    pid = biz.find_duplicate_person(conn, name, company_id=cur_co_id)
    is_update = pid is not None
    if is_update:
        # 已存在 → 更新主表字段，不新建
        biz.update_person_fields(conn, actor, pid, {
            "gender": _str(data.get("gender"), 8),
            "birth_date": birth_date,
            "city": _str(data.get("city"), 64),
            "education_level": _str(data.get("education_level"), 16),
            "school": _str(data.get("school"), 128),
            "major": _str(data.get("major"), 128),
            "years_exp": _num(data.get("years_exp")),
            "current_company_id": cur_co_id,
            "current_title": _str(data.get("current_title"), 128),
            "current_level": _str(data.get("current_level"), 32),
            "current_dept": _str(data.get("current_dept"), 128),
            "reports_to_name": _str(data.get("reports_to_name"), 64),
            "team_size": int(_num(data.get("team_size"))) if _num(data.get("team_size")) else None,
            "salary_current": _num(sal_cur.get("amount")),
            "salary_current_type": {"税前": "pre", "税后": "post"}.get(
                _str(sal_cur.get("type"), 4) or "", None),
            "salary_expected": _num(sal_exp.get("amount")),
            "salary_expected_note": _str(sal_exp.get("note"), 200),
            "job_status": _str(data.get("job_status"), 32),
            "intent": _str(data.get("intent"), 1000),
        }, ip=ip, ua=ua)
    else:
        pid = biz.create_person_v2(conn, actor, {
            "name": name,
            "gender": _str(data.get("gender"), 8),
            "birth_date": birth_date,
            "city": _str(data.get("city"), 64),
            "education_level": _str(data.get("education_level"), 16),
            "school": _str(data.get("school"), 128),
            "major": _str(data.get("major"), 128),
            "years_exp": _num(data.get("years_exp")),
            "current_company_id": cur_co_id,
            "current_title": _str(data.get("current_title"), 128),
            "current_level": _str(data.get("current_level"), 32),
            "current_dept": _str(data.get("current_dept"), 128),
            "reports_to_name": _str(data.get("reports_to_name"), 64),
            "team_size": int(_num(data.get("team_size"))) if _num(data.get("team_size")) else None,
            "salary_current": _num(sal_cur.get("amount")),
            "salary_current_type": {"税前": "pre", "税后": "post"}.get(
                _str(sal_cur.get("type"), 4) or "", None),
            "salary_expected": _num(sal_exp.get("amount")),
            "salary_expected_note": _str(sal_exp.get("note"), 200),
            "job_status": _str(data.get("job_status"), 32),
            "intent": _str(data.get("intent"), 1000),
            "owner_id": actor["id"],
            "source_channel": origin,
        }, project_id=project_id, ip=ip, ua=ua)

    # ---- 改 2：工作经历结构化入库 ----
    exp_rows = []
    hist = sorted(
        [h for h in (data.get("career_history") or []) if _str(h.get("company"))],
        key=lambda h: (_ym(h.get("start_ym")) or "0000.00"), reverse=True)
    for i, h in enumerate(hist):
        cn = _str(h.get("company"))
        end = _ym(h.get("end_ym"))
        is_cur = bool(h.get("is_current")) or (end is None and i == 0)
        exp_rows.append({
            "company_id": company_map.get(_norm_company(cn)),
            "company_name": cn,
            "title": _str(h.get("title"), 128),
            "dept": _str(h.get("dept"), 128),
            "start_ym": _ym(h.get("start_ym")),
            "end_ym": end,
            "is_current": is_cur,
            "reports_to": _str(h.get("reports_to"), 64),
            "team_size": int(_num(h.get("team_size"))) if _num(h.get("team_size")) else None,
            "description": _str(h.get("description"), 2000),
            "sort_order": i,
        })
    exp_ids = biz.replace_experiences(conn, actor, pid, exp_rows, ip=ip, ua=ua)

    # ---- 挂字段级溯源（只给关键字段，用于界面上的 ⓘ）----
    prov = []
    key_fields = [
        ("current_title",   _str(data.get("current_title"), 128), 0.60),
        ("current_company", cur_co_name,                           0.70),
        ("reports_to_name", _str(data.get("reports_to_name"), 64), 0.40),
        ("team_size",       _num(data.get("team_size")),           0.40),
        ("salary_current",  _num(sal_cur.get("amount")),           0.55),
    ]
    for field, val, conf in key_fields:
        if val is None:
            continue
        prov.append(biz.add_provenance(
            conn, actor, "person", pid, field, src_id,
            confidence=conf, verify_status="model_extracted",
            note=f"AI 抽取（{PARSE_VERSION}），待顾问确认", ip=ip, ua=ua))

    # ---- 客户资源 / 渠道覆盖：存 companies 的 note 之外的独立记录 ----
    accounts = _dedup_pairs(
        [a for a in (data.get("client_accounts") or []) if _str(a.get("name"))],
        key=lambda a: _str(a.get("name")))
    channels = _dedup_pairs(
        [c for c in (data.get("channel_coverage") or []) if _str(c.get("province"))],
        key=lambda c: _str(c.get("province")))

    skills = _dedup_pairs(data.get("skills") or [], key=lambda s: str(s).strip())

    # ---- 附件回链（原文不能丢）----
    if attachment_id:
        q(conn, """UPDATE attachments SET parsed_at=now(), parse_version=%s
                   WHERE id=%s""", (PARSE_VERSION, attachment_id))

    audit(conn, actor["id"], actor["username"], "ai_parse_resume",
          "person", pid, ip, ua,
          {"model": model_used, "usage": usage, "parse_version": PARSE_VERSION,
           "companies_created": len(companies_created),
           "experiences": len(exp_rows), "provenance": len(prov),
           "client_accounts": len(accounts), "channels": len(channels),
           "skills": len(skills), "project_id": project_id, "origin": origin,
           "char_count": len(resume_text),
           "attachment_id": attachment_id})

    return {
        "person_id": pid,
        "is_update": is_update,
        "name": name,
        "extracted": data,
        "companies_created": companies_created,
        "experience_ids": exp_ids,
        "provenance_ids": prov,
        "counts": {
            "companies": len(company_map),
            "experiences": len(exp_rows),
            "provenance": len(prov),
            "client_accounts": len(accounts),
            "channels": len(channels),
            "skills": len(skills),
        },
        "client_accounts": accounts,
        "channel_coverage": channels,
        "usage": usage,
        "model": model_used,
        "source_id": src_id,
        "parse_version": PARSE_VERSION,
    }


# ============================================================
# 客户画像补全（大模型推断）
# ============================================================

ENRICH_SYSTEM = """你是企业信息助理。根据公司名称，输出你知道的该公司公开信息。
## 硬性要求

1. **只能填你有把握的信息。** 不确定就填 null，绝对不要编造。
2. 营收、人数这类会变的数字，如果不是你确信的近期数据，填 null。
3. 股票代码只在确定是上市公司时填，格式如 600XXX / 002415 / 688XXX。
4. 如果这家公司你完全没听说过，所有字段填 null，confidence 给 "unknown"。
5. industry 必须从给定的行业清单里选一个最贴近的，选不到填 null。

## 输出格式（严格 JSON）

{
  "full_name": "公司工商全称，无则 null",
  "short_name": "常用简称，无则 null",
  "stock_code": "股票代码，无则 null",
  "industry": "从清单中选一个，无则 null",
  "scale": "员工规模，如 1000-5000人，无则 null",
  "revenue": "营收，如 80-100亿，无则 null",
  "website": "官网，无则 null",
  "founded_year": "成立年份，无则 null",
  "headquarters": "总部城市，无则 null",
  "main_business": "主营业务一句话，无则 null",
  "parent": "母公司全称，无则 null",
  "subsidiaries": ["子公司全称1", "子公司全称2"],
  "org_guess": [
    {"name": "推测的部门名", "parent": "上级部门名或null", "reason": "为什么这样推测"}
  ],
  "confidence": "high / medium / low / unknown",
  "confidence_note": "一句话说明把握程度，如：该公司为知名上市公司，信息可靠 / 仅听说过名字，细节不确定",
  "sources_hint": "这些信息基于什么，如：训练数据中的公开报道"
}
"""


def _loads_lenient(text):
    """尽量从模型输出里抠出 JSON。

    模型的输出有三种常见形态：
    1. 纯 JSON
    2. ```json ... ``` 代码块
    3. JSON 前后带解释文字

    之前用贪婪正则 `\\{.*\\}` 兜底，遇到字符串值里含 `}` 会截错，
    所以这里改成括号配对扫描，跳过字符串内部的括号。
    """
    if not text:
        raise RuntimeError("大模型返回为空")

    # 先剥 markdown 代码块
    m = re.search(r"```(?:json)?\s*(.+?)\s*```", text, re.S)
    if m:
        text = m.group(1)

    s = text.strip()
    try:
        return json.loads(s)
    except json.JSONDecodeError:
        pass

    # 括号配对扫描：找到第一个 { 和与之匹配的 }
    start = s.find("{")
    if start < 0:
        raise RuntimeError("大模型返回的内容里没有 JSON 对象")

    depth = 0
    in_str = False
    esc = False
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
                    # 常见毛病：尾随逗号。修掉再试一次
                    fixed = re.sub(r",\s*([}\]])", r"\1", frag)
                    return json.loads(fixed)

    raise RuntimeError("大模型返回的 JSON 不完整")


def enrich_company(name, industry_options=None):
    """让大模型根据公司名推断公开信息。

    注意：这不是联网查询，是模型基于训练知识的回忆。
    所以返回结构里强制带 confidence / confidence_note，
    调用方必须把置信度一并展示，不能把推断当事实写进库。

    industry_options 传入系统里的行业名清单，让模型从中选，
    避免它自由发挥造出「互联网/电子商务」这种系统里没有的值。
    """
    opts = ""
    if industry_options:
        opts = "\n\n## 可选行业清单（industry 只能从这里选）\n" + \
               "、".join(industry_options)

    prompt = f"公司名称：{name}{opts}\n\n请按系统要求输出 JSON。"

    text, usage, model = call_llm(prompt, system=ENRICH_SYSTEM,
                                  json_mode=True, max_tokens=2048)
    data = _loads_lenient(text)

    # 行业必须落在清单里，否则丢弃——宁可不填，不要脏数据
    ind = (data.get("industry") or "").strip()
    if industry_options and ind and ind not in industry_options:
        data["industry"] = None
        data["industry_rejected"] = ind

    data["_usage"] = usage
    data["_model"] = model
    return data


# ============================================================
# 公司深度档案：标准模板 + AI 格式化填充
# ============================================================

PROFILE_VERSION = "v1.0-20261216"

# 档案模板是唯一事实来源：页面渲染、AI 提示词、落库字段全部从这一份结构生成。
# 改模板 = 同时改三处，不会出现「页面上有字段、模型不填」或反过来。
#
# 每段是一组字段；field 的 key 必须与 company_profiles 表的列名一致。
#   label  页面上显示的中文名
#   hint   填写要求，同时喂给模型当字段说明
#   long   True = 多行文本框（适合一段话），False = 单行
PROFILE_TEMPLATE = [
    {
        "key": "basic",
        "title": "一、基础信息",
        "desc": "工商登记口径",
        "fields": [
            {"key": "former_name", "label": "曾用名", "long": False,
             "hint": "工商变更前的旧名称，没有则留空"},
            {"key": "founded_date", "label": "成立时间", "long": False,
             "hint": "如 2000年8月16日"},
            {"key": "legal_person", "label": "法定代表人", "long": False,
             "hint": "自然人姓名"},
            {"key": "registered_capital", "label": "注册资本", "long": False,
             "hint": "含实缴情况，如 1052.63万元（已实缴）"},
            {"key": "reg_address", "label": "注册地址", "long": False,
             "hint": "工商登记地址"},
            {"key": "company_status", "label": "企业状态", "long": False,
             "hint": "如 存续/开业"},
        ],
    },
    {
        "key": "positioning",
        "title": "二、行业定位",
        "desc": "这家公司到底做什么、怎么赚钱",
        "fields": [
            {"key": "industry_detail", "label": "所属行业", "long": False,
             "hint": "写细分口径，如 科技推广和应用服务业/生物样本行业"},
            {"key": "positioning", "label": "核心定位", "long": True,
             "hint": "一句话说清它在产业链里的位置"},
            {"key": "business_model", "label": "业务模式", "long": True,
             "hint": "靠什么赚钱：卖产品、做服务、还是整体方案"},
        ],
    },
    {
        "key": "strength",
        "title": "三、公司规模与实力",
        "desc": "数字与资质，猎头判断公司量级的依据",
        "fields": [
            {"key": "headcount_note", "label": "人员规模", "long": True,
             "hint": "工商年报与招聘平台口径常打架，两个都写并注明来源"},
            {"key": "revenue_note", "label": "营收规模", "long": False,
             "hint": "必须带年份，如 2024年约3205万元"},
            {"key": "qualifications", "label": "资质荣誉", "long": True,
             "hint": "高新、专精特新、奖项等"},
            {"key": "ip_assets", "label": "知识产权", "long": False,
             "hint": "商标/专利/软著数量"},
        ],
    },
    {
        "key": "business",
        "title": "四、主营业务与产品",
        "desc": "具体卖什么，候选人面试前该知道的",
        "fields": [
            {"key": "products_hardware", "label": "硬件与耗材", "long": True,
             "hint": "实体产品线"},
            {"key": "products_software", "label": "软件系统", "long": True,
             "hint": "自研或代理的软件"},
            {"key": "services", "label": "专业服务", "long": True,
             "hint": "实施、咨询、运维等"},
        ],
    },
    {
        "key": "equity",
        "title": "五、股权与集团背景",
        "desc": "背后是谁，决定了它的资源与天花板",
        "fields": [
            {"key": "group_background", "label": "集团背景", "long": True,
             "hint": "是否隶属某集团、能用集团的什么资源"},
            {"key": "shareholders", "label": "主要股东", "long": True,
             "hint": "股东名称及持股比例"},
        ],
    },
    {
        "key": "standing",
        "title": "六、行业地位与客户基础",
        "desc": "在行业里排第几、谁在买它的东西",
        "fields": [
            {"key": "market_position", "label": "行业地位", "long": True,
             "hint": "是否首家/头部、参与过什么标准制定"},
            {"key": "client_base", "label": "客户基础", "long": True,
             "hint": "客户数量与类型，带数字"},
        ],
    },
]

# 展平后的字段清单：落库、校验、前端渲染都用它
PROFILE_FIELDS = [f["key"] for sec in PROFILE_TEMPLATE for f in sec["fields"]]

# 竞争分析不在六段正文里，单独一块
PROFILE_LIST_FIELDS = [
    {"key": "strengths", "label": "核心优势",
     "hint": "一条一行，每条不超过 25 字，陈述句，不要铺垫"},
    {"key": "weaknesses", "label": "核心劣势",
     "hint": "一条一行，每条不超过 25 字。必填，只写优点对猎头没用"},
]


def _profile_json_schema():
    """把模板翻译成给模型的 JSON 结构说明。

    模型看到的字段名、顺序、填写要求全部来自模板，
    所以模板改了，提示词自动跟着改，不会两处不一致。
    """
    lines = ["{"]
    for sec in PROFILE_TEMPLATE:
        lines.append(f'  // {sec["title"]}')
        for f in sec["fields"]:
            lines.append(f'  "{f["key"]}": "{f["label"]}。{f["hint"]}。无则 null",')
        lines.append("")
    lines.append('  // 竞争对手：必须给公司全称，不要写「国内同行」这类模糊说法')
    lines.append('  "competitors": [')
    lines.append('    {"name": "竞争对手公司全称", '
                 '"note": "在哪块业务上直接抢单，一句话"}')
    lines.append('  ],')
    for f in PROFILE_LIST_FIELDS:
        lines.append(f'  // {f["label"]}：{f["hint"]}')
        lines.append(f'  "{f["key"]}": ["一条一行"],')
    lines.append("")
    lines.append('  "confidence": "high / medium / low / unknown",')
    lines.append('  "confidence_note": "一句话说明把握程度"')
    lines.append("}")
    return "\n".join(lines)


PROFILE_SYSTEM = """你是猎头行业的企业研究顾问。给定一家公司，按下面固定的档案模板逐项填写内容。

## 硬性要求

1. **只能填你有把握的信息。** 不确定就填 null，绝对不要编造。
2. 数字（人数、营收、注册资本、专利数）只在确有公开依据时填，否则 null。
3. **字段结构是固定的，不要新增、改名或合并字段。** 模板里没有的信息不要塞进别的字段。
4. **竞争对手必须给公司全称**，不要写「国内同行」「某进口品牌」这类模糊说法。
   想不出具体公司名就少给几个，不要凑数。
5. **优势与劣势要简单直接**：每条一行、不超过 25 字、陈述句，不要铺垫和修饰。
   写「冻存管国产化率高」，不写「在国产替代浪潮中具备一定的先发优势」。
6. 劣势必填。只会写优点的档案对猎头没用——找不到短板就没法判断候选人
   来了会不会踩坑。确实想不出才给空数组。
7. 如果你完全没听说过这家公司，所有字段填 null，competitors 给空数组，
   confidence 给 "unknown"。

## 输出格式（严格 JSON，字段名必须与模板一致）

__SCHEMA__
"""


def _build_profile_system():
    return PROFILE_SYSTEM.replace("__SCHEMA__", _profile_json_schema())


def research_company(name, existing=None, industry_options=None):
    """按标准模板让大模型填充公司档案内容。

    模板由 PROFILE_TEMPLATE 定义，模型只负责往字段里填内容，
    不决定结构——这样页面、AI、数据库三处永远对得上。

    existing 传入当前已填内容：人工写好的字段在提示词里标为「已确认」，
    模型只补空缺，不会把人工内容改掉。

    注意：模型是回忆不是联网查询，所以返回里强制带 confidence，
    调用方必须把置信度一并展示，不能把推断当事实写进库。
    """
    opts = ""
    if industry_options:
        opts = ("\n\n## 可选行业清单（industry_detail 可参考，"
                "但允许写更细的口径）\n" + "、".join(industry_options))

    known = ""
    if existing:
        label_of = {f["key"]: f["label"]
                    for sec in PROFILE_TEMPLATE for f in sec["fields"]}
        lines = []
        for k in PROFILE_FIELDS:
            v = existing.get(k) if isinstance(existing, dict) else None
            v = (v or "").strip() if isinstance(v, str) else ""
            if v:
                lines.append("- %s（%s）：%s" % (label_of.get(k, k), k, v))
        if lines:
            known = ("\n\n## 已确认的现有信息（这些字段保持原样，不要改写，"
                     "只补空缺）\n" + "\n".join(lines))

    prompt = f"公司名称：{name}{opts}{known}\n\n请按模板逐项填写，输出 JSON。"

    # 档案正文比短字段长得多，2048 token 会被截断
    text, usage, model = call_llm(prompt, system=_build_profile_system(),
                                  json_mode=True, max_tokens=8192)
    data = _loads_lenient(text)

    # 归一：模板字段全部存在、都是字符串、去首尾空白
    for k in PROFILE_FIELDS:
        v = data.get(k)
        if v is None:
            data[k] = None
            continue
        if not isinstance(v, str):
            v = str(v)
        v = v.strip()
        data[k] = v or None

    def _clean_list(key, maxlen=60, maxitems=12):
        raw = data.get(key)
        out = []
        if isinstance(raw, list):
            for it in raw:
                if isinstance(it, str):
                    s = it.strip()
                elif isinstance(it, dict):
                    s = (it.get("text") or it.get("name") or "").strip()
                else:
                    continue
                # 一条一行：模型偶尔会把多条塞进一个字符串
                for part in s.splitlines():
                    part = part.strip().lstrip("-·•*").strip()
                    if part and part not in out:
                        out.append(part[:maxlen])
        data[key] = out[:maxitems]

    _clean_list("strengths")
    _clean_list("weaknesses")

    comps, seen = [], set()
    raw = data.get("competitors")
    if isinstance(raw, list):
        for it in raw:
            if isinstance(it, str):
                nm, note = it.strip(), ""
            elif isinstance(it, dict):
                nm = (it.get("name") or "").strip()
                note = (it.get("note") or "").strip()
            else:
                continue
            if nm and nm not in seen:
                seen.add(nm)
                comps.append({"name": nm[:255], "note": note[:200]})
    data["competitors"] = comps[:20]

    data["_usage"] = usage
    data["_model"] = model
    data["_version"] = PROFILE_VERSION
    return data
