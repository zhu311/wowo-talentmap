"""寻访路径 · 从这个项目出发，该去挖哪几家公司、找哪几个人

## 为什么要有这一层

之前的 Mapping 做的是「行业情报」：谁和谁是竞对、谁和谁共过事。看完觉得
有道理，但合上页面，顾问还是不知道明天该打给谁。

猎头的真实动作是这样一个链条：

    客户 → 客户的竞争对手 → 对手公司里我库里有谁 → 打电话

所以这一层不算「关系图」，算「路线」：以项目为起点，沿着竞对关系走出去，
每一步都落到具体的人、具体的电话上。

## 两个关键判断

**1. 前员工比现任更有价值。**
竞对公司的现任，你得说服他动；前员工已经证明了他会离开那家公司，
而且他懂那家公司的业务、客户、内部结构——挖过来能直接用。业内的说法是
「回流池」，这里把它当成一等公民：`people_past` 单独一列，不和现任混在一起。

**2. 竞对关系必须双向看。**
`company_competitors` 是 (company_id, competitor_id) 的有向记录，但业务上
「A 把 B 当对手」和「B 把 A 当对手」说的是同一件事。查的时候两个方向都要，
否则会漏掉一半对手——只在建档时填了一个方向的公司很常见。

## 与 relations.py 的分工

relations.py 算的是「人和人、公司和公司」的静态关系，与具体项目无关。
这一层算的是「针对某个项目，哪些公司值得去、哪些人值得打」，带项目上下文。
两者共用 market_segments 的三级口径，但前者是背景资料，后者是可执行清单。
"""
from collections import defaultdict

from core import q


# 关系强度。竞对是人工确认过的，比「同赛道」更可信：
# 同赛道只说明在抢同一个市场，竞对说明客户自己也认为在抢单。
REL_RANK = {"rival": 2, "same_segment": 1}

REL_CN = {
    "rival": "互为竞争对手",
    "same_segment": "同一细分赛道",
}


def _person_fields():
    """匹配打分需要的字段。列出来是为了让两个查询保持一致——
    少一个字段 _score_pair 会静默返回低分，那种 bug 很难发现。"""
    return ("p.id, p.name, p.city, p.current_title, p.current_dept, "
            "p.salary_current, p.salary_expected, p.years_exp, p.job_status, "
            "p.gender, p.birth_date, p.education_level, p.owner_id")


def client_of(conn, project_id):
    """项目的客户。没有客户就没有竞对可查，整条路径不成立。

    这里必须是 LEFT JOIN。用内连接的话，一个「项目存在但还没关联客户」
    的查询会返回 None，而 None 在调用方表示「项目不存在」——于是页面报 404。
    顾问看到的是「项目不存在」，实际项目好端端在那儿，只是客户没填。
    这两种情况要分开，给出的下一步动作完全不同。
    """
    return q(conn, """
        SELECT pr.id AS project_id, pr.code, pr.name AS project_name,
               pr.industry, pr.function_name, pr.location,
               pr.salary_min, pr.salary_max, pr.status AS project_status,
               c.id AS client_id, c.name AS client_name, c.short_name,
               c.industry_id, c.segment_id,
               i.name AS industry_name, s.name AS segment_name
        FROM projects pr
        LEFT JOIN companies c ON c.id = pr.client_company_id
        LEFT JOIN industries i ON i.id = c.industry_id
        LEFT JOIN market_segments s ON s.id = c.segment_id
        WHERE pr.id = %s
    """, (project_id,), one=True)


def rival_companies(conn, client):
    """客户的竞争对手 + 同赛道公司，合并成一张待挖清单。

    两个来源：
      1. company_competitors 里手工确认过的竞对（双向查）
      2. 同一细分赛道但没被标成竞对的（同赛道也是抢单对象，只是没确认）

    第 2 类是重要的兜底：客户建档时不一定把对手填全。用赛道补齐，
    顾问看到的是「该挖的公司」而不是「客户录入时想起来的公司」。
    """
    cid = client["client_id"]
    out = {}

    # 双向查竞对。A→B 和 B→A 说的是同一件事，只查一个方向会漏。
    rows = q(conn, """
        SELECT c.id, c.name, c.short_name, c.industry_id, c.segment_id,
               s.name AS segment_name, i.name AS industry_name,
               cc.note,
               CASE WHEN cc.company_id = %s THEN 'out' ELSE 'in' END AS direction
        FROM company_competitors cc
        JOIN companies c ON c.id = CASE WHEN cc.company_id = %s
                                        THEN cc.competitor_id ELSE cc.company_id END
        LEFT JOIN market_segments s ON s.id = c.segment_id
        LEFT JOIN industries i ON i.id = c.industry_id
        WHERE cc.company_id = %s OR cc.competitor_id = %s
    """, (cid, cid, cid, cid))

    for r in rows:
        if r["id"] == cid:
            continue
        out[r["id"]] = {
            "id": r["id"], "name": r["name"], "short_name": r["short_name"],
            "segment_name": r["segment_name"],
            "industry_name": r["industry_name"],
            "relation": "rival",
            "note": (r["note"] or "").strip(),
        }

    # 同赛道补齐。已经有竞对标记的不覆盖——竞对更可信。
    seg = client.get("segment_id")
    if seg:
        rows = q(conn, """
            SELECT c.id, c.name, c.short_name, s.name AS segment_name,
                   i.name AS industry_name
            FROM companies c
            LEFT JOIN market_segments s ON s.id = c.segment_id
            LEFT JOIN industries i ON i.id = c.industry_id
            WHERE c.segment_id = %s AND c.id <> %s
        """, (seg, cid))
        for r in rows:
            if r["id"] in out:
                continue
            out[r["id"]] = {
                "id": r["id"], "name": r["name"],
                "short_name": r["short_name"],
                "segment_name": r["segment_name"],
                "industry_name": r["industry_name"],
                "relation": "same_segment",
                "note": "",
            }

    return list(out.values())


def people_at(conn, company_ids, exclude_person_ids=None, scope=None):
    """这些公司里我们库里有谁，分成现任和前员工。

    为什么区分：
      现任  得说服他动，难度大，但他手上就是对手的现状
      前员工 已经离开过那家公司，流动意愿被证明过，而且懂内部结构

    一个人可能在 A 公司当前任、在 B 公司当前员工（履历里都有），
    这时按现任算——他现在人在那儿，是最新的状态。

    scope 是 (sql, params) 形式的数据可见范围条件，来自
    bizv2._data_scope_clause。必须加在这里而不是在页面层事后过滤：
    过滤放在查询后，「每家公司取前 8 个」就会先按全库算一遍再砍掉一半人，
    顾问看到的既有越权残留（列表里出现过这个人），条数也不对。
    """
    if not company_ids:
        return {"now": [], "past": []}

    fields = _person_fields()
    sc_sql, sc_params = scope if scope else (None, [])
    sc_now = f" AND {sc_sql}" if sc_sql else ""
    sc_past = f" AND {sc_sql}" if sc_sql else ""

    # 现任：current_company_id 指向目标公司
    now_rows = q(conn, f"""
        SELECT {fields}, c.name AS at_company, c.id AS at_company_id,
               s.name AS at_segment, p.current_title AS at_title,
               e.start_ym AS since_ym
        FROM persons p
        JOIN companies c ON c.id = p.current_company_id
        LEFT JOIN market_segments s ON s.id = c.segment_id
        LEFT JOIN LATERAL (
            SELECT start_ym FROM person_experiences e2
            WHERE e2.person_id = p.id AND e2.company_id = c.id
            ORDER BY e2.start_ym DESC NULLS LAST LIMIT 1
        ) e ON true
        WHERE p.deleted_at IS NULL AND p.merged_into IS NULL
          AND p.current_company_id = ANY(%s){sc_now}
    """, [list(company_ids)] + list(sc_params))

    # 前员工：履历里有这家公司，但现在不在那儿
    past_rows = q(conn, f"""
        SELECT DISTINCT ON (p.id, e.company_id)
               {fields}, c.name AS at_company, c.id AS at_company_id,
               s.name AS at_segment, e.title AS at_title,
               e.start_ym, e.end_ym, e.is_current, e.dept AS at_dept
        FROM person_experiences e
        JOIN persons p ON p.id = e.person_id
        JOIN companies c ON c.id = e.company_id
        LEFT JOIN market_segments s ON s.id = c.segment_id
        WHERE p.deleted_at IS NULL AND p.merged_into IS NULL
          AND e.company_id = ANY(%s){sc_past}
          AND (p.current_company_id IS NULL
               OR p.current_company_id <> e.company_id)
        ORDER BY p.id, e.company_id, e.start_ym DESC NULLS LAST
    """, [list(company_ids)] + list(sc_params))

    excl = set(exclude_person_ids or ())

    def pack(r, kind):
        return {
            "person_id": r["id"], "name": r["name"],
            "city": r["city"], "title": r.get("at_title") or r.get("current_title"),
            "years_exp": r["years_exp"], "job_status": r["job_status"],
            "salary_expected": r["salary_expected"],
            "salary_current": r["salary_current"],
            "company_id": r["at_company_id"], "company": r["at_company"],
            "segment": r.get("at_segment"),
            "kind": kind,
            "since_ym": r.get("since_ym"),
            "end_ym": r.get("end_ym"),
            "owner_id": r.get("owner_id"),
            # 原始行留给打分函数用，页面不展示
            "_row": r,
        }

    now = [pack(r, "now") for r in now_rows if r["id"] not in excl]
    past = [pack(r, "past") for r in past_rows if r["id"] not in excl]
    return {"now": now, "past": past}


def _poach_score(match_score, kind, relation):
    """可挖性分。不是「这个人多优秀」，是「这个电话该不该先打」。

    匹配分说明他符合项目要求，这是前提。在此之上加两层权重：
      · 前员工 +8  流动意愿已被证明，且懂那家公司内部
      · 竞对   +5  客户自己也认为在抢单，同行背景更对口

    分数上限压到 100 以内，只用来排序，不对外宣称是「匹配度」。
    """
    s = float(match_score or 0)
    if kind == "past":
        s += 8
    if relation == "rival":
        s += 5
    elif relation == "same_segment":
        s += 2
    return int(round(min(s, 100)))


def sourcing_path(conn, project_id, actor=None, min_score=25,
                  limit_per_company=8):
    """一条完整的挖人路线：项目 → 客户 → 对手 → 人。

    min_score 是匹配分门槛。低于它的不入列：一个和项目要求毫不相干的人，
    就算他在对手公司也不该出现在寻访清单里——那只会让顾问打无效电话。

    limit_per_company 控每家公司列几个人。列太多顾问反而不看，
    按可挖性取前几个就够开工。

    actor 传进来时按该用户的数据范围收窄人员。不传＝不限制，只给
    内部调用（测试、导出）用，页面层必须传。
    """
    import bizv2 as B

    project = client_of(conn, project_id)
    if not project:
        return None

    # 提前返回的几种情况都要给齐 stats 的键。模板里会读 stats.found
    # 和 stats.n_rivals 来决定空态文案，少一个键 Jinja 就拿到 undefined，
    # 判断会静默走错分支——页面看着有字，说的却不是当前这种情况。
    def _empty(reason, client=None):
        return {
            "project": project,
            "client": client,
            "routes": [],
            "reason": reason,
            "stats": {"companies": 0, "people": 0, "now": 0, "past": 0,
                      "n_rivals": 0, "found": 0},
        }

    client_base = ({"id": project.get("client_id"),
                    "name": project.get("client_name"),
                    "short_name": project.get("short_name"),
                    "segment_name": project.get("segment_name"),
                    "industry_name": project.get("industry_name")}
                   if project.get("client_id") else None)

    # 先判客户，再判项目状态。顺序有讲究：
    # 「没客户」是这个项目当前的硬缺失，不管状态如何都得先补；
    # 而「已关闭」是业务结论。先报状态会让用户以为项目关闭是主因，
    # 实际上他就算把状态改回 open，路径依然走不通——因为客户还是空的。
    if not project.get("client_id"):
        return _empty("这个项目没有关联客户，无法推导竞争对手。"
                      "先去项目里把客户补上，这一页会自动长出来。",
                      client=None)

    # 项目已经招满/关闭，再去挖人就是白干。这里明确拒绝并说明原因，
    # 不返回一张空清单——空清单会被理解成「库里没人」，那会误导人
    # 去补数据，而真正的问题是项目不该再推。
    if (project.get("project_status") or "open") != "open":
        label = {"paused": "已暂停", "filled": "已招满",
                 "closed": "已关闭"}.get(project["project_status"],
                                          project["project_status"])
        return _empty(f"这个项目{label}，不再需要寻访。", client_base)

    rivals = rival_companies(conn, project)
    if not rivals:
        return _empty("客户所在的细分赛道下没有其他公司，"
                      "也没有建过竞争对手档案。去公司档案里补竞对，"
                      "或者给客户挂上细分赛道。", client_base)

    # 已经在项目里的人不再推荐——重复推荐是猎头最烦的事
    already = {r["person_id"] for r in q(conn,
        "SELECT person_id FROM project_candidates WHERE project_id=%s",
        (project_id,))}

    found = people_at(conn, [r["id"] for r in rivals], already,
                      scope=B._data_scope_clause(actor) if actor else None)

    by_company = defaultdict(lambda: {"now": [], "past": []})
    for kind in ("now", "past"):
        for it in found[kind]:
            by_company[it["company_id"]][kind].append(it)

    routes = []
    # 两个计数器分开记，因为「后面该做什么」完全不同：
    #   found_any   对手公司里总共翻到几个人
    #   passed_any  其中有多少人过了门槛
    # 全是 0 说明库里就没这些人（去补数据）；
    # 有人但都不合格说明项目要求或赛道挂错了（去改条件）。
    # 混成一句「没找到合适的人」等于让顾问自己猜，这一页就白做了。
    found_any = 0
    passed_any = 0

    for rv in rivals:
        bucket = by_company.get(rv["id"])
        if not bucket:
            continue
        found_any += len(bucket["now"]) + len(bucket["past"])
        for kind in ("now", "past"):
            for it in bucket[kind]:
                row = it["_row"]
                # 打分要的字段从原始行补齐：_score_pair 读 current_title 等
                person = dict(row)
                person["company_industry"] = rv.get("industry_name")
                # 把「他在目标公司那段履历的职位」也交给打分函数。
                # 前员工现在可能已经是渠道总监，当年在对手公司是销售经理——
                # 后者才是他能对上这个项目的证据。不带这个，前员工会被
                # 自己的现职打成低分，加的那 8 分权重也救不回来。
                person["extra_titles"] = [it.get("title") or ""]
                scored, hits = B.score_pair(conn, person, project)
                it["match_score"] = scored
                it["score"] = _poach_score(scored, kind, rv["relation"])
                it["hits"] = hits
        bucket["now"].sort(key=lambda x: -x["score"])
        bucket["past"].sort(key=lambda x: -x["score"])
        # 门槛在排序之后过滤，这样 limit 取到的是「过门槛的前几个」
        now_ok = [x for x in bucket["now"] if x["match_score"] >= min_score]
        past_ok = [x for x in bucket["past"] if x["match_score"] >= min_score]
        passed_any += len(now_ok) + len(past_ok)
        if not now_ok and not past_ok:
            continue
        routes.append({
            "company": rv,
            "relation": rv["relation"],
            "now": now_ok[:limit_per_company],
            "past": past_ok[:limit_per_company],
            "n_now": len(bucket["now"]),
            "n_past": len(bucket["past"]),
            "n_total": len(bucket["now"]) + len(bucket["past"]),
        })

    # 排序：先按关系强度（竞对优先），再按可挖人数。
    # 顾问从上往下打，最该打的排在最上面。
    routes.sort(key=lambda x: (-REL_RANK.get(x["relation"], 0), -x["n_total"]))

    if routes:
        reason = ""
    elif not found_any:
        reason = (f"客户的 {len(rivals)} 家对手公司里，我们库里一个人都没有。"
                  "这不是算错了，是这几家公司还没有录入过人才，"
                  "所以暂时没有可挖的对象。")
    else:
        reason = (f"在 {len(rivals)} 家对手公司里翻到了 {found_any} 个人，"
                  f"但没有一个人的背景能对上这个项目的要求"
                  f"（门槛是匹配分 {min_score}）。"
                  "要么项目要求的职能/地区/薪资写得过窄，"
                  "要么这几个人确实不对口。")

    n_now = sum(r["n_now"] for r in routes)
    n_past = sum(r["n_past"] for r in routes)
    return {
        "project": project,
        "client": {
            "id": project["client_id"],
            "name": project["client_name"],
            "short_name": project.get("short_name"),
            "segment_name": project.get("segment_name"),
            "industry_name": project.get("industry_name"),
        },
        "routes": routes,
        "reason": reason,
        "stats": {
            "companies": len(routes),
            "n_rivals": len(rivals),
            "found": found_any,
            "now": n_now, "past": n_past, "people": n_now + n_past,
        },
    }
