"""人才关系图谱 · 关系计算层

设计前提（来自对业内做法的调研和本项目的数据现状）：

1. **不引入图数据库。** 关系是从 person_experiences 自连接算出来的，
   当前量级（几人到几千人）PostgreSQL 足够。多一套图库 = 多一份备份、
   多一个运维面、多一种查询语言，收益抵不上成本。

2. **不做全库两两组合。** O(n²) 在千人规模就是百万对，而且全库图本来
   也没法看。所有计算都必须带范围（scope），只算子集内的关系。

3. **不声称「他们认识」。** 同公司同时间只代表有共事可能：一个在上海
   做销售、一个在北京做研发，三年没打过照面很正常。所以输出的是
   「共事强度」，分档交给顾问判断，而不是断言社交关系。

4. **每条关系都要能追溯。** 顾问不敢用没有出处的连线。所有关系都带
   evidence：同哪家公司、时间区间、重叠多久、各自什么职位。

关系类型：

    共事 teammate   两人在同一家公司任职
                    · same_dept 同期且同部门 → 强
                    · overlap   同期 ≥3 个月    → 中
                    · cross     时间不重叠      → 弱（前同事）

    同行 peer       两人分别任职于不同公司，但公司之间有关系
                    · rival         两家公司互为竞争对手 → 强
                    · same_segment  同三级细分赛道     → 强
                    · same_industry 同二级行业、赛道不同/缺失 → 弱

                    为什么判定要细分到三级：一级行业里装着药企、器械、
                    流通、服务，连成同行等于没连；二级仍然太粗——同一个
                    「医疗器械」下既有口腔种植体也有生物样本库耗材，这两
                    个市场的人互相不认。所以关系按三级赛道算，二级只在
                    赛道缺失时兜底降级为弱关系，一级行业只用于展示分组。

    流动 flow       同一人相邻两段履历的公司变更，聚合后成为
                    「哪家公司给我们供人」的统计依据
"""

import re
from collections import defaultdict

import psycopg2.extras

# ---------- 时间处理 ----------

def parse_ym(s, fallback_now=True, now_ym=None):
    """把 'YYYY.MM' 转成月序号整数，便于做区间运算。

    为什么不用 date：履历只到月，用 date 要凭空补日，补 1 号还是末日
    会让「重叠 0 个月」变成「重叠 1 个月」，边界判断全是坑。

    返回 (ym_int, is_open)。is_open=True 表示至今（end_ym 为空）。
    解析不出来返回 (None, False)，调用方据此降级处理，不要抛异常——
    一段烂数据不该让整张图算不出来。
    """
    if s is None:
        return None, False
    s = str(s).strip()
    if not s:
        return None, False
    m = re.match(r"^(\d{4})[.\-/年]?\s*(\d{1,2})?", s)
    if not m:
        return None, False
    y = int(m.group(1))
    mo = int(m.group(2) or 1)
    if not (1 <= mo <= 12):
        mo = 1
    return y * 12 + (mo - 1), False


def overlap_months(a_start, a_end, a_open, b_start, b_end, b_open, now_ym):
    """两段任职的重叠月数（闭区间，含首尾月）。

    有一端缺 start 时无法判断，返回 None —— 调用方按「可能同期」处理，
    不要当成 0（0 意味着确定没重叠，这是两回事）。
    """
    if a_start is None or b_start is None:
        return None
    a_e = a_end if a_end is not None else (now_ym if a_open else a_start)
    b_e = b_end if b_end is not None else (now_ym if b_open else b_start)
    lo = max(a_start, b_start)
    hi = min(a_e, b_e)
    if hi < lo:
        return 0
    return hi - lo + 1


# ---------- 强度分档 ----------

# 门槛值单独抽出来，顾问觉得太松或太紧时只改这里
OVERLAP_STRONG_MONTHS = 3     # 同期 ≥3 个月才算「可能认识」
SAME_DEPT_STRONG = True       # 同期且同部门直接算强


def _teammate_strength(ov, same_dept):
    """共事强度分档。ov=None 表示时间信息不全。"""
    if ov is None:
        # 时间算不出来不代表没关系：同公司本身就是有效线索，
        # 只是不能声称同期。给「弱-」这一档并标注原因。
        return "weak", "unknown_period"
    if ov <= 0:
        return "weak", "cross_time"
    if same_dept and SAME_DEPT_STRONG:
        return "strong", "same_dept"
    if ov >= OVERLAP_STRONG_MONTHS:
        return "medium", "overlap"
    return "weak", "short_overlap"


# ---------- 主计算 ----------

def _norm_dept(s):
    """部门名归一：去掉常见装饰，空串统一成 None。

    「销售部」「销售中心」「销售」在履历里指同一个部门，
    不归一的话同部门会被判成不同部门，白白降一档强度。
    """
    if not s:
        return None
    s = str(s).strip().lower()
    s = re.sub(r"(部|中心|事业部|团队|组|division|dept\.?)$", "", s)
    return s or None


def load_experiences(conn, person_ids=None, company_ids=None):
    """读履历，带公司名与行业，供关系计算用。

    过滤掉已删除/已合并的人才，否则会算出「幽灵关系」。
    """
    where = ["p.deleted_at IS NULL", "p.merged_into IS NULL",
             "e.company_id IS NOT NULL"]
    params = []
    if person_ids:
        where.append("e.person_id = ANY(%s)")
        params.append(list(person_ids))
    if company_ids:
        where.append("e.company_id = ANY(%s)")
        params.append(list(company_ids))

    sql = f"""
        SELECT e.id AS exp_id, e.person_id, p.name AS person_name,
               e.company_id, c.name AS company_name, c.short_name,
               e.title, e.dept, e.start_ym, e.end_ym, e.is_current,
               c.industry_id, c.segment_id,
               COALESCE(c.industry_id, i1.id) AS ind_id,
               COALESCE(i2.name, i1.name, c.industry) AS industry_name,
               COALESCE(i2.parent_id, i1.id) AS ind_parent_id,
               s.name AS segment_name
        FROM person_experiences e
        JOIN persons p ON p.id = e.person_id
        JOIN companies c ON c.id = e.company_id
        LEFT JOIN industries i2 ON i2.id = c.industry_id
        LEFT JOIN industries i1 ON i1.id = i2.parent_id
        LEFT JOIN market_segments s ON s.id = c.segment_id
        WHERE {' AND '.join(where)}
        ORDER BY e.person_id, e.start_ym
    """
    # 必须用 RealDictCursor：compute_relations 是按列名取值的（e["start_ym"]、
    # e["segment_id"]…）。用默认 cursor 拿到的是 tuple，下游 dict(row) 会抛
    # TypeError。这个错误以前被页面层的 try/except 吞掉，表现成「关系图永远是
    # 空的」，比报错更难发现——所以在这里一次说清。
    with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute(sql, params)
        return cur.fetchall()


def _now_ym():
    """今天的月序号。用系统时钟，不写死。"""
    from datetime import date
    t = date.today()
    return t.year * 12 + (t.month - 1)


def _collect_rival_pairs(conn, company_ids):
    """取竞争对手关系，转成无向对集合，便于 O(1) 查询。"""
    if not company_ids:
        return {}
    cur = conn.cursor()
    cur.execute("""
        SELECT company_id, competitor_id, note
        FROM company_competitors
        WHERE company_id = ANY(%s) OR competitor_id = ANY(%s)
    """, (list(company_ids), list(company_ids)))
    pairs = {}
    for a, b, note in cur.fetchall():
        pairs[(min(a, b), max(a, b))] = note or ""
    cur.close()
    return pairs


def compute_relations(conn, person_ids=None, company_ids=None,
                      min_strength="weak"):
    """算出一个子集内的全部关系。

    参数都是「范围」：给公司就是这几家公司里的人，给人就是这几个人。
    两个都不给则对全库算——调用方要自己想清楚，全库算在千人以上会慢。

    返回 {
      "people":   {pid: {...}},
      "companies": {cid: {...}},
      "teammates": [ {...} ],        # 人-人，同公司
      "peers":     [ {...} ],        # 人-人，跨竞争对手/同行业
      "flows":     [ {...} ],        # 公司-公司，人才流动
    }
    """
    now_ym = _now_ym()
    raw = load_experiences(conn, person_ids, company_ids)

    # 逐行解析时间并做成带 _start/_end 的新行。
    # 注意必须收集到新列表里：如果只写 e = dict(e)，原始集合里的行还是
    # 没解析过的，后面按 (公司,人) 归并时取 _start 直接 KeyError。
    exps = []
    for row in raw:
        e = dict(row)
        st, _ = parse_ym(e["start_ym"])
        en, _ = parse_ym(e["end_ym"])
        # 至今的判定以 is_current 为准。
        # 履历里常见「2024.02–2026.05 且 在职」这种矛盾数据（简历写着至今，
        # 解析时按投递时间填了个结束月）。这时若按 end_ym 算，文档说的
        # 结束月之后入职的人就永远算不出共事——漏关系比多关系更危险，
        # 因为顾问会以为「库里没有这个人在这家公司」。
        en_open = bool(e["is_current"]) or (
            en is None and not (e["end_ym"] or "").strip())
        if en_open:
            en = None
        e["_start"] = st
        e["_end"] = en
        e["_open"] = en_open
        e["_dept"] = _norm_dept(e["dept"])
        exps.append(e)

    people = {}
    companies = {}
    for e in exps:
        people.setdefault(e["person_id"], {
            "id": e["person_id"], "name": e["person_name"],
            "current_company_id": None,
            "companies": [],
        })
        people[e["person_id"]]["companies"].append(e["company_id"])
        if e["is_current"]:
            people[e["person_id"]]["current_company_id"] = e["company_id"]
        companies.setdefault(e["company_id"], {
            "id": e["company_id"],
            "name": e["company_name"],
            "short_name": e["short_name"],
            "industry_name": e["industry_name"],
            # 关系判定用三级：
            #   segment_leaf 细分赛道（最准，有就用它）
            #   industry_leaf 二级行业（赛道缺失时的降级依据）
            #   industry_key  一级行业（只做展示分组，绝不判关系）
            "segment_id": e["segment_id"],
            "segment_name": e["segment_name"],
            "industry_leaf": e["ind_id"],
            "industry_key": e["ind_parent_id"] or e["ind_id"],
            "persons": set(),
        })
        companies[e["company_id"]]["persons"].add(e["person_id"])

    # 按 (公司, 人) 归并同一人在同一家公司的多段履历
    # （升职会拆成多段，逐段算会把同一个人和自己配上）
    by_co_person = defaultdict(list)
    for e in exps:
        by_co_person[(e["company_id"], e["person_id"])].append(e)

    # 公司 → 人的履历块
    by_company = defaultdict(dict)
    for (cid, pid), blocks in by_co_person.items():
        by_company[cid][pid] = _merge_blocks(blocks, now_ym)

    # ---------- 共事关系 ----------
    teammates = []
    for cid, pmap in by_company.items():
        pids = sorted(pmap)
        for i in range(len(pids)):
            for j in range(i + 1, len(pids)):
                a, b = pmap[pids[i]], pmap[pids[j]]
                ov = overlap_months(a["start"], a["end"], a["open"],
                                    b["start"], b["end"], b["open"], now_ym)
                same_dept = bool(a["dept"] and b["dept"] and a["dept"] == b["dept"])
                strength, reason = _teammate_strength(ov, same_dept)
                teammates.append({
                    "type": "teammate",
                    "a": pids[i], "b": pids[j],
                    "company_id": cid,
                    "company": companies[cid]["name"],
                    "strength": strength,
                    "reason": reason,
                    "overlap_months": ov,
                    "same_dept": same_dept,
                    "evidence": {
                        "a_title": a["titles"], "b_title": b["titles"],
                        "a_period": a["period"], "b_period": b["period"],
                        "a_dept": a["depts"], "b_dept": b["depts"],
                    },
                })

    # ---------- 同行关系 ----------
    rivals = _collect_rival_pairs(conn, list(companies))
    peers = []
    # 人 → {公司: 履历块}，同行关系要跨公司两两比，先转成这个形态
    person_co = defaultdict(dict)
    for cid, pmap in by_company.items():
        for pid, blk in pmap.items():
            person_co[pid][cid] = blk
    pid_list = sorted(person_co)

    for i in range(len(pid_list)):
        for j in range(i + 1, len(pid_list)):
            pa, pb = pid_list[i], pid_list[j]
            # 同一家公司已经在共事里算过，这里跳过
            shared = set(person_co[pa]) & set(person_co[pb])
            best = None
            for ca, ba in person_co[pa].items():
                for cb, bb in person_co[pb].items():
                    if ca == cb:
                        continue
                    got = _company_relation(companies, rivals, ca, cb)
                    if got is None:
                        continue
                    rel, strength = got
                    # 同一对人可能有多组公司组合，取最强的那组：
                    # 竞对 > 同赛道 > 同行业。弱的组合不覆盖强的。
                    rank = {"rival": 3, "same_segment": 2,
                            "same_industry": 1}[rel]
                    if best is None or rank > best[0]:
                        best = (rank, rel, strength, ca, cb)
            if not best:
                continue
            _, rel, strength, ca, cb = best
            peers.append({
                "type": "peer",
                "relation": rel,
                "strength": strength,
                "a": pa, "b": pb,
                "a_company_id": ca, "b_company_id": cb,
                "a_company": companies[ca]["name"],
                "b_company": companies[cb]["name"],
                "a_segment": companies[ca].get("segment_name"),
                "b_segment": companies[cb].get("segment_name"),
                "shared_company": bool(shared),
            })

    # ---------- 人才流动 ----------
    flows = _compute_flows(exps)

    out_people = {}
    for pid, p in people.items():
        out_people[pid] = {
            "id": pid, "name": p["name"],
            "current_company_id": p["current_company_id"],
            "n_companies": len(set(p["companies"])),
        }
    out_companies = {}
    for cid, c in companies.items():
        out_companies[cid] = {
            "id": cid, "name": c["name"], "short_name": c["short_name"],
            "industry_name": c["industry_name"],
            "segment_id": c.get("segment_id"),
            "segment_name": c.get("segment_name"),
            "n_persons": len(c["persons"]),
        }

    return {
        "people": out_people,
        "companies": out_companies,
        "teammates": _filter_strength(teammates, min_strength),
        "peers": _filter_strength(peers, min_strength),
        "flows": flows,
        "stats": {
            "persons": len(out_people),
            "companies": len(out_companies),
            "teammates": len(teammates),
            "peers": len(peers),
            "flows": len(flows),
            "computable": len(out_people) >= 2,
        },
    }


def _merge_blocks(blocks, now_ym):
    """把同一人在同一家公司的多段履历合成一个任职区间。

    升职会拆成多段（销售代表 2010-2012、销售经理 2012-2014），
    如果逐段参与计算，同一个人在不同段之间会被判成「共事」，
    而且和别人的重叠月数会算小。合并成一个连续区间才对。
    """
    starts = [b["_start"] for b in blocks if b["_start"] is not None]
    ends = [b["_end"] for b in blocks if b["_end"] is not None]
    opens = any(b["_open"] for b in blocks)
    start = min(starts) if starts else None
    end = max(ends) if ends else None
    if opens and end is None:
        end = None

    def fmt(ym, is_open):
        if ym is None:
            return "?"
        y, m = divmod(ym, 12)
        s = f"{y}.{m + 1:02d}"
        return s + ("–至今" if is_open else "")

    periods = []
    for b in sorted(blocks, key=lambda x: (x["_start"] or 0)):
        periods.append(fmt(b["_start"], False) + "–" +
                       ("至今" if b["_open"] else fmt(b["_end"], False)))
    # 部门：优先取已归一的 _dept，没有就现场归一。
    # 这样 _merge_blocks 既能吃 compute_relations 里解析过的行，
    # 也能被单独调用（测试、脚本），不必先手工补 _dept。
    depts = [b.get("_dept") or _norm_dept(b.get("dept")) for b in blocks]
    depts = [x for x in depts if x]
    return {
        "start": start, "end": end, "open": opens,
        "dept": depts[0] if depts else None,
        "depts": depts,
        "titles": [b["title"] for b in blocks if b.get("title")],
        "period": " / ".join(periods),
    }


def _company_relation(companies, rivals, ca, cb):
    """两家公司之间是什么关系。返回 (关系, 强度) 或 None。

    **只用最细一级判，这是这套图有没有价值的分水岭。**

    一级行业（医疗/医药/器械）下有药企、器械、流通、服务，把这些人连成
    同行，图会糊成一团、每条边都没有信息量。二级行业（医疗器械）仍然
    太粗：口腔种植体和生物样本库耗材都在里面，可这两个市场的人互相
    不认，连起来只会误导。

    所以判定顺序：
      1. 互为竞争对手                → rival / strong（人工确认过，最可信）
      2. 同一细分赛道                → same_segment / strong（真抢单）
      3. 同二级行业但赛道不同/缺失    → same_industry / weak（可通信息，非抢单）
      4. 以上都不是                  → 不建关系

    宁可少一条边，也不要一条错的边：错的关系会让顾问打电话时说错话。
    """
    if (min(ca, cb), max(ca, cb)) in rivals:
        return "rival", "strong"

    a, b = companies[ca], companies[cb]

    sa, sb = a.get("segment_id"), b.get("segment_id")
    if sa and sb and sa == sb:
        return "same_segment", "strong"

    ia, ib = a.get("industry_leaf"), b.get("industry_leaf")
    if ia and ib and ia == ib:
        # 同一二级行业，但至少一方没挂赛道，或赛道不同。
        # 这类关系只说明「都在大行业里」，不足以支撑抢单判断。
        return "same_industry", "weak"

    return None


_STRENGTH_ORDER = {"strong": 3, "medium": 2, "weak": 1}


def _filter_strength(rows, min_strength):
    floor = _STRENGTH_ORDER.get(min_strength, 1)
    return [r for r in rows
            if _STRENGTH_ORDER.get(r["strength"], 0) >= floor]


def _compute_flows(exps):
    """人才流动：同一个人履历里相邻两段的公司变更。

    聚合后就是「哪家公司给我们供人」——业内叫 feeder company。
    这个信号比「是不是竞对」对招聘更有用：竞对只说明外面有对手，
    feeder 说明人真的在往哪个方向流。
    """
    by_person = defaultdict(list)
    for e in exps:
        by_person[e["person_id"]].append(dict(e))

    counter = defaultdict(lambda: {"count": 0, "persons": []})
    for pid, rows in by_person.items():
        rows.sort(key=lambda x: (x["_start"] if x["_start"] is not None else 0))
        for i in range(len(rows) - 1):
            a, b = rows[i], rows[i + 1]
            if a["company_id"] == b["company_id"]:
                continue
            key = (a["company_id"], b["company_id"])
            counter[key]["count"] += 1
            counter[key]["persons"].append({
                "person_id": pid, "person_name": a["person_name"],
                "from_ym": a["end_ym"], "to_ym": b["start_ym"],
            })

    flows = []
    for (frm, to), v in counter.items():
        flows.append({
            "from_company_id": frm, "to_company_id": to,
            "count": v["count"], "persons": v["persons"],
        })
    flows.sort(key=lambda x: -x["count"])
    return flows
