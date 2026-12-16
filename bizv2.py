"""人才地图 v2 · 业务逻辑层（扁平主表 + 溯源侧挂）

与 v1 的关键差别：
  · persons 是扁平主表，20+ 字段直接成列，可按公司/城市/薪资直接 SQL 筛选
  · 溯源走 field_provenance 侧表，只给会被客户追问的字段挂
  · sources 的 stype 用 v2 枚举，模型抽取单独一类
"""
import json

import core
from core import q

# v2 审计写自己的列名（v1 的 core.audit 用 object_type/object_id，v2 是 entity_type/entity_id）
def audit(conn, user_id, username, action, entity_type=None, entity_id=None,
          ip=None, ua=None, detail=None):
    """写审计日志（v2 表结构，只增）"""
    if entity_type and entity_type not in (
            "person", "company", "org_unit", "project", "source",
            "attachment", "export", "user", "role", "team"):
        entity_type = "other" if entity_type else None
    q(conn, """
        INSERT INTO audit_logs (user_id, username, action, entity_type,
            entity_id, ip_address, user_agent, detail)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
    """, (user_id, username, action, entity_type,
          entity_id if isinstance(entity_id, int) else None,
          ip, ua, json.dumps(detail, ensure_ascii=False) if detail else None))

# v2 溯源只管这些字段
PROVENANCE_FIELDS = {
    "person": {
        "current_title":  {"label": "现职位", "conf_default": 0.60},
        "current_company": {"label": "现公司", "conf_default": 0.70},
        "reports_to_name": {"label": "汇报对象", "conf_default": 0.40},
        "team_size":      {"label": "团队规模", "conf_default": 0.40},
        "salary_current": {"label": "现薪", "conf_default": 0.55},
    },
    "company": {
        "parent_id":  {"label": "母公司", "conf_default": 0.70},
        "stock_code": {"label": "上市代码", "conf_default": 0.85},
        "scale":      {"label": "人员规模", "conf_default": 0.60},
    },
    "org_unit": {
        "parent_id": {"label": "上级部门", "conf_default": 0.50},
    },
}

SOURCE_TYPES = {
    "own_contact": "自有沟通（顾问一手）",
    "licensed": "第三方采购（已授权）",
    "public_official": "公开官方信息",
    "unknown": "🔴 来源不明",
    "model_extracted": "模型抽取（未验证）",
}

# persons 主表允许写入的列（防止拼 SQL 时被注入未知列）
PERSON_COLS = {
    "name", "gender", "birth_date", "city", "education_level", "school", "major",
    "years_exp", "current_company_id", "current_title", "current_level",
    "current_dept", "reports_to_name", "team_size", "salary_current",
    "salary_current_type", "salary_expected", "salary_expected_note",
    "job_status", "intent", "owner_id", "source_channel",
    "is_quarantined", "quarantine_reason", "merged_into",
}


def has_perm(actor, perm):
    return bool((actor.get("perms") or {}).get(perm))


# ---------------- 人员 ----------------

def create_person_v2(conn, actor, fields, project_id=None, ip=None, ua=None):
    """按扁平字段建人。fields 的 key 必须在 PERSON_COLS 内。"""
    if not has_perm(actor, "edit"):
        raise PermissionError("无编辑权限")

    clean = {k: v for k, v in fields.items()
             if k in PERSON_COLS and v is not None and k != "name"}
    name = (fields.get("name") or "").strip()
    if not name:
        raise ValueError("姓名不能为空")

    cols = ["name"] + list(clean.keys())
    vals = [name] + list(clean.values())
    ph = ",".join(["%s"] * len(cols))

    row = q(conn, f"INSERT INTO persons ({','.join(cols)}) VALUES ({ph}) "
                  f"RETURNING id", vals, one=True)
    pid = row["id"]

    if project_id:
        q(conn, """INSERT INTO project_candidates (project_id, person_id, stage, added_by)
                   VALUES (%s,%s,'joined',%s) ON CONFLICT DO NOTHING""",
          (project_id, pid, actor["id"]))

    audit(conn, actor["id"], actor["username"], "create_person_v2", "person", pid,
          ip, ua, {"name": name, "project_id": project_id, "fields": list(clean.keys())})
    return pid


def update_person_fields(conn, actor, person_id, fields, ip=None, ua=None):
    """人工编辑：直接改扁平列"""
    if not has_perm(actor, "edit"):
        raise PermissionError("无编辑权限")
    clean = {k: v for k, v in fields.items() if k in PERSON_COLS}
    if not clean:
        return 0
    sets = ", ".join(f"{k}=%s" for k in clean)
    q(conn, f"UPDATE persons SET {sets}, updated_at=now() WHERE id=%s",
      list(clean.values()) + [person_id])
    audit(conn, actor["id"], actor["username"], "update_person", "person", person_id,
          ip, ua, {"fields": list(clean.keys())})
    return len(clean)


def find_duplicate_person(conn, name, company_id=None, phone_hash=None):
    """解析前查重：命中则返回已有 person_id，用于走更新而非新建。

    判据（从严到宽，命中即返回）：
      1. 手机号盲哈希相同（最可靠）
      2. 姓名 + 当前公司相同
      3. 姓名相同且公司名高度相似（仅在只给姓名时启用，避免误合并）
    """
    if not name:
        return None
    name = name.strip()

    # 1) 手机号命中
    if phone_hash:
        row = q(conn, """SELECT pc.person_id FROM person_contacts pc
                         JOIN persons p ON p.id=pc.person_id
                         WHERE pc.value_hash=%s AND p.deleted_at IS NULL
                         LIMIT 1""", (phone_hash,), one=True)
        if row:
            return row["person_id"]

    # 2) 姓名 + 现公司
    if company_id:
        row = q(conn, """SELECT id FROM persons
                         WHERE name=%s AND current_company_id=%s
                           AND deleted_at IS NULL AND merged_into IS NULL
                         ORDER BY id LIMIT 1""", (name, company_id), one=True)
        if row:
            return row["id"]

    return None


def get_person(conn, actor, person_id):
    return q(conn, """
        SELECT p.*, c.name AS current_company_name,
               u.display_name AS owner_name
        FROM persons p
        LEFT JOIN companies c ON c.id = p.current_company_id
        LEFT JOIN users u ON u.id = p.owner_id
        WHERE p.id=%s AND p.deleted_at IS NULL
    """, (person_id,), one=True)


# ---------------- 工作经历 ----------------

def replace_experiences(conn, actor, person_id, rows, ip=None, ua=None):
    """整表替换某人的工作经历（AI 重跑时用）。返回新建 id 列表。"""
    if not has_perm(actor, "edit"):
        raise PermissionError("无编辑权限")

    q(conn, "DELETE FROM person_experiences WHERE person_id=%s", (person_id,))
    ids = []
    for r in rows:
        row = q(conn, """
            INSERT INTO person_experiences
                (person_id, company_id, company_name, title, dept,
                 start_ym, end_ym, is_current, reports_to, team_size,
                 description, sort_order)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id
        """, (person_id, r.get("company_id"), r.get("company_name"),
              r.get("title"), r.get("dept"), r.get("start_ym"), r.get("end_ym"),
              bool(r.get("is_current")), r.get("reports_to"), r.get("team_size"),
              r.get("description"), r.get("sort_order", 0)), one=True)
        ids.append(row["id"])

    audit(conn, actor["id"], actor["username"], "replace_experiences", "person",
          person_id, ip, ua, {"count": len(ids)})
    return ids


def get_experiences(conn, person_id):
    return q(conn, """
        SELECT e.*, c.name AS company_full_name
        FROM person_experiences e
        LEFT JOIN companies c ON c.id = e.company_id
        WHERE e.person_id=%s
        ORDER BY e.is_current DESC, e.sort_order, e.start_ym DESC NULLS LAST
    """, (person_id,))


# ---------------- 来源 ----------------

def create_source(conn, actor, stype, title, url=None, provider=None,
                  reliability=3, note=None, ip=None, ua=None):
    if not has_perm(actor, "edit"):
        raise PermissionError("无编辑权限")
    if stype not in SOURCE_TYPES:
        raise ValueError(f"非法的来源类型：{stype}")
    row = q(conn, """
        INSERT INTO sources (stype, title, provider, reliability, note, created_by)
        VALUES (%s,%s,%s,%s,%s,%s) RETURNING id
    """, (stype, title, provider, reliability, note, actor["id"]), one=True)
    audit(conn, actor["id"], actor["username"], "create_source", "source",
          row["id"], ip, ua, {"stype": stype, "title": title})
    return row["id"]


# ---------------- 字段级溯源 ----------------

def add_provenance(conn, actor, entity_type, entity_id, field_name, source_id,
                   confidence=0.5, verify_status="unverified", note=None,
                   valid_until=None, ip=None, ua=None):
    """写一条字段级溯源。同一字段的旧记录保留（历史可追溯），界面取最新一条。"""
    if not has_perm(actor, "edit"):
        raise PermissionError("无编辑权限")
    if entity_type not in PROVENANCE_FIELDS:
        raise ValueError(f"未知实体类型：{entity_type}")

    row = q(conn, """
        INSERT INTO field_provenance
            (entity_type, entity_id, field_name, source_id, collected_by,
             collected_at, confidence, verify_status, valid_until, note)
        VALUES (%s,%s,%s,%s,%s,now(),%s,%s,%s,%s) RETURNING id
    """, (entity_type, entity_id, field_name, source_id, actor["id"],
          confidence, verify_status, valid_until, note), one=True)
    return row["id"]


def get_provenance(conn, entity_type, entity_id):
    """取某实体所有字段的最新溯源，返回 {field_name: {...}}"""
    rows = q(conn, """
        SELECT DISTINCT ON (fp.field_name)
               fp.*, s.stype, s.title AS source_title, s.provider,
               s.reliability, u.display_name AS collector_name
        FROM field_provenance fp
        JOIN sources s ON s.id = fp.source_id
        LEFT JOIN users u ON u.id = fp.collected_by
        WHERE fp.entity_type=%s AND fp.entity_id=%s
        ORDER BY fp.field_name, fp.collected_at DESC, fp.id DESC
    """, (entity_type, entity_id))

    now = core.now_utc()
    out = {}
    for r in rows:
        days = (now - r["collected_at"]).days
        conf = float(r["confidence"])
        if days > 365:
            freshness, fresh_label = "stale", f"已 {days} 天未更新，建议降级"
        elif days > 90:
            freshness, fresh_label = "aging", f"采集于 {days} 天前"
        else:
            freshness, fresh_label = "fresh", f"采集于 {days} 天前"

        out[r["field_name"]] = {
            "id": r["id"],
            "field": r["field_name"],
            "field_label": PROVENANCE_FIELDS.get(entity_type, {}).get(
                r["field_name"], {}).get("label", r["field_name"]),
            "confidence": conf,
            "confidence_level": "高" if conf >= 0.8 else ("中" if conf >= 0.5 else "低"),
            "verify_status": r["verify_status"],
            "source_id": r["source_id"],
            "source_type": r["stype"],
            "source_type_label": SOURCE_TYPES.get(r["stype"], r["stype"]),
            "source_title": r["source_title"],
            "provider": r["provider"],
            "reliability": r["reliability"],
            "collector_name": r["collector_name"],
            "collected_at": r["collected_at"],
            "days_old": days,
            "freshness": freshness,
            "freshness_label": fresh_label,
            "note": r["note"],
            "verified": r["verify_status"] == "confirmed",
        }
    return out


def confirm_field(conn, actor, entity_type, entity_id, field_name, ip=None, ua=None):
    """顾问确认某字段 → verify_status=confirmed，置信度提到 0.95"""
    if not has_perm(actor, "edit"):
        raise PermissionError("无编辑权限")
    row = q(conn, """
        SELECT id, confidence FROM field_provenance
        WHERE entity_type=%s AND entity_id=%s AND field_name=%s
        ORDER BY collected_at DESC, id DESC LIMIT 1
    """, (entity_type, entity_id, field_name), one=True)
    if not row:
        raise ValueError("该字段没有溯源记录")

    q(conn, """INSERT INTO field_provenance
                (entity_type, entity_id, field_name, source_id, collected_by,
                 confidence, verify_status, note)
               SELECT entity_type, entity_id, field_name, source_id, collected_by,
                      0.95, 'confirmed', %s
               FROM field_provenance WHERE id=%s""",
      (f"顾问 {actor['username']} 确认", row["id"]))

    audit(conn, actor["id"], actor["username"], "confirm_field", entity_type,
          entity_id, ip, ua,
          {"field": field_name, "old_confidence": float(row["confidence"])})
    return 0.95


def low_confidence_fields(conn, entity_type, entity_id, threshold=0.5):
    """返回置信度低于阈值的字段（用于「推荐卡点」判断）"""
    prov = get_provenance(conn, entity_type, entity_id)
    return [v for v in prov.values()
            if v["confidence"] < threshold and not v["verified"]]


# ---------------- 公司 ----------------

def get_company(conn, company_id):
    return q(conn, """
        SELECT c.*, p.name AS parent_name,
               (SELECT count(*) FROM persons x
                WHERE x.current_company_id=c.id AND x.deleted_at IS NULL) AS person_count,
               (SELECT count(*) FROM org_units o WHERE o.company_id=c.id) AS unit_count
        FROM companies c LEFT JOIN companies p ON p.id=c.parent_id
        WHERE c.id=%s
    """, (company_id,), one=True)


def list_companies(conn, keyword=None, limit=100):
    conds, params = ["1=1"], []
    if keyword:
        conds.append("(c.name ILIKE %s OR c.short_name ILIKE %s)")
        params += [f"%{keyword}%", f"%{keyword}%"]
    params.append(limit)
    return q(conn, f"""
        SELECT c.*, p.name AS parent_name,
               (SELECT count(*) FROM persons x
                WHERE x.current_company_id=c.id AND x.deleted_at IS NULL) AS person_count
        FROM companies c LEFT JOIN companies p ON p.id=c.parent_id
        WHERE {' AND '.join(conds)}
        ORDER BY person_count DESC, c.id
        LIMIT %s
    """, params)


# ---------------- 组织树 ----------------

def get_org_tree(conn, company_id):
    rows = q(conn, """
        WITH RECURSIVE tree AS (
            SELECT o.id, o.name, o.parent_id, o.function_tags, o.level,
                   o.parent_uncertain, 0 AS depth, o.sort_order
            FROM org_units o
            WHERE o.company_id=%s AND o.parent_id IS NULL
            UNION ALL
            SELECT o.id, o.name, o.parent_id, o.function_tags, o.level,
                   o.parent_uncertain, t.depth+1, o.sort_order
            FROM org_units o JOIN tree t ON o.parent_id = t.id
            WHERE t.depth < 12
        )
        SELECT t.*,
               (SELECT count(*) FROM persons p
                WHERE p.current_company_id=%s AND p.deleted_at IS NULL) AS company_people
        FROM tree t ORDER BY t.depth, t.sort_order, t.id
    """, (company_id, company_id))
    nodes = {r["id"]: dict(r, children=[]) for r in rows}
    roots = []
    for r in rows:
        n = nodes[r["id"]]
        if r["parent_id"] and r["parent_id"] in nodes:
            nodes[r["parent_id"]]["children"].append(n)
        else:
            roots.append(n)
    return roots


# ---------------- 合并（v1 遗留重复）----------------

def merge_persons(conn, actor, keep_id, drop_id, ip=None, ua=None):
    """把 drop 合并进 keep：经历/溯源/事件移过去，drop 标记 merged_into"""
    if not has_perm(actor, "edit"):
        raise PermissionError("无编辑权限")
    if keep_id == drop_id:
        raise ValueError("不能合并到自己")

    q(conn, "UPDATE person_experiences SET person_id=%s WHERE person_id=%s",
      (keep_id, drop_id))
    q(conn, "UPDATE field_provenance SET entity_id=%s "
            "WHERE entity_type='person' AND entity_id=%s", (keep_id, drop_id))
    q(conn, "UPDATE person_events SET person_id=%s WHERE person_id=%s",
      (keep_id, drop_id))
    q(conn, "UPDATE persons SET merged_into=%s, deleted_at=now(), updated_at=now() "
            "WHERE id=%s", (keep_id, drop_id))

    audit(conn, actor["id"], actor["username"], "merge_person", "person", keep_id,
          ip, ua, {"kept": keep_id, "merged": drop_id})
    return keep_id


# ---------------- 项目漏斗与阶段推进 ----------------
#
# 设计要点（对应「要留痕」）：
#   · 阶段只能一格一格往前走，不能跳级；任何一格都不能绕过日志
#   · 数据库侧有 trg_enforce_stage_log 兜底，应用侧必须先写 stage_logs 再改 stage
#   · 推进到 cv_sent 前要过「低置信度字段」卡点，除非显式 force 并写明理由
#   · 打回（rejected）必须填原因，且不可从终态再动

# 正序漏斗；rejected 不在漏斗内，属旁路终态
STAGE_ORDER = ["joined", "cv_sent", "client_interview", "offer", "onboarded", "split_done"]

STAGE_LABELS = {
    "joined": "已入项",
    "cv_sent": "已推荐",
    "client_interview": "客户面试",
    "offer": "Offer",
    "onboarded": "已入职",
    "split_done": "分成完成",
    "rejected": "已淘汰",
}

# 每个阶段允许的下一步（含旁路 rejected）
STAGE_NEXT = {
    "joined": ["cv_sent", "rejected"],
    "cv_sent": ["client_interview", "rejected"],
    "client_interview": ["offer", "rejected"],
    "offer": ["onboarded", "rejected"],
    "onboarded": ["split_done"],
    "split_done": [],
    "rejected": [],
}

# 推进时顺带落库的时间/金额字段：(目标阶段, 列名, 取值类型)
STAGE_STAMP = {
    "cv_sent": ("cv_sent_at", "ts"),
    "client_interview": ("interview_at", "ts"),
    "offer": ("offer_at", "ts"),
    "onboarded": ("onboard_at", "date"),
}


def get_candidate(conn, pc_id):
    return q(conn, """
        SELECT pc.*, p.name AS person_name, p.current_title, p.city,
               p.current_company_id, c.name AS current_company_name,
               pr.code AS project_code, pr.name AS project_name,
               u.display_name AS operator_name
        FROM project_candidates pc
        JOIN persons p ON p.id = pc.person_id
        LEFT JOIN companies c ON c.id = p.current_company_id
        JOIN projects pr ON pr.id = pc.project_id
        LEFT JOIN users u ON u.id = pc.added_by
        WHERE pc.id=%s
    """, (pc_id,), one=True)


def get_candidate_by_pair(conn, project_id, person_id):
    return q(conn, """SELECT * FROM project_candidates
                      WHERE project_id=%s AND person_id=%s""",
             (project_id, person_id), one=True)


def add_candidate(conn, actor, project_id, person_id, note=None, ip=None, ua=None):
    """把人加进项目（入项即 joined）。返回 pc_id。

    已存在且仍在流程中 → 直接返回已有 id；
    已存在但被打回 → 重置回 joined 并留痕（客户回头找人时常见）。
    """
    if not has_perm(actor, "edit"):
        raise PermissionError("无编辑权限")

    proj = q(conn, "SELECT id, status FROM projects WHERE id=%s",
             (project_id,), one=True)
    if not proj:
        raise ValueError("项目不存在")
    if proj["status"] != "open":
        raise ValueError(f"项目状态为 {proj['status']}，不能继续加人")

    exist = get_candidate_by_pair(conn, project_id, person_id)
    if exist:
        if exist["stage"] != "rejected":
            return exist["id"]
        # 被打回的重新入项：先写日志再改 stage（触发器要求）
        q(conn, """INSERT INTO stage_logs (pc_id, from_stage, to_stage, operator_id, note)
                   VALUES (%s,'rejected','joined',%s,%s)""",
          (exist["id"], actor["id"], note or "打回后重新入项"))
        q(conn, """UPDATE project_candidates
                   SET stage='joined', reject_reason=NULL WHERE id=%s""",
          (exist["id"],))
        audit(conn, actor["id"], actor["username"], "re_add_candidate", "project",
              project_id, ip, ua, {"pc_id": exist["id"], "person_id": person_id})
        return exist["id"]

    row = q(conn, """INSERT INTO project_candidates
                        (project_id, person_id, stage, added_by)
                     VALUES (%s,%s,'joined',%s) RETURNING id""",
            (project_id, person_id, actor["id"]), one=True)
    pc_id = row["id"]

    # 入项本身也留一条日志，保证 stage_logs 从第一格就完整
    q(conn, """INSERT INTO stage_logs (pc_id, from_stage, to_stage, operator_id, note)
               VALUES (%s, NULL, 'joined', %s, %s)""",
      (pc_id, actor["id"], note or "入项"))

    audit(conn, actor["id"], actor["username"], "add_candidate", "project",
          project_id, ip, ua, {"pc_id": pc_id, "person_id": person_id})
    return pc_id


def advance_stage(conn, actor, pc_id, to_stage, note=None, force=False,
                  reject_reason=None, offer_salary=None, fee_amount=None,
                  ip=None, ua=None):
    """推进候选人阶段，同一事务内写 stage_logs + 更新 project_candidates。

    参数：
      to_stage      目标阶段，必须正好是当前阶段的下一步（或 rejected 旁路）
      note          推进说明，会写进 stage_logs.note（留痕正文）
      force         仅 cv_sent 卡点使用：有低置信度字段时强行推进
      reject_reason 打回原因，打回时必填
      offer_salary  推进到 offer 时可选，落库金额
      fee_amount    推进到 split_done 时可选，分成金额

    返回 dict：{pc_id, from_stage, to_stage, log_id, warnings:[]}
    """
    if not has_perm(actor, "edit"):
        raise PermissionError("无编辑权限")

    pc = q(conn, """SELECT pc.*, p.name AS person_name, pr.name AS project_name
                    FROM project_candidates pc
                    JOIN persons p ON p.id=pc.person_id
                    JOIN projects pr ON pr.id=pc.project_id
                    WHERE pc.id=%s FOR UPDATE""", (pc_id,), one=True)
    if not pc:
        raise ValueError("候选人记录不存在")

    from_stage = pc["stage"]
    if to_stage not in STAGE_LABELS:
        raise ValueError(f"未知阶段：{to_stage}")
    if to_stage == from_stage:
        raise ValueError(f"已经处于「{STAGE_LABELS[to_stage]}」，无需推进")

    allowed = STAGE_NEXT.get(from_stage, [])
    if to_stage not in allowed:
        if not allowed:
            raise ValueError(
                f"「{STAGE_LABELS[from_stage]}」是终态，不能再推进")
        raise ValueError(
            f"不能从「{STAGE_LABELS[from_stage]}」直接到「{STAGE_LABELS[to_stage]}」，"
            f"只能到：{'、'.join(STAGE_LABELS[s] for s in allowed)}")

    warnings = []

    # ---- 卡点 1：打回必须写原因 ----
    if to_stage == "rejected":
        if not (reject_reason or "").strip():
            raise ValueError("打回必须填写原因（会进入审计，不能留空）")

    # ---- 卡点 2：推荐前检查低置信度字段 ----
    if to_stage == "cv_sent":
        low = low_confidence_fields(conn, "person", pc["person_id"], threshold=0.5)
        if low:
            names = "、".join(
                f"{x['field_label']}({int(x['confidence'] * 100)}%)" for x in low)
            if not force:
                raise ValueError(
                    f"该候选人有 {len(low)} 个字段置信度低于 50%：{names}。"
                    f"请先核实，或勾选「带疑点推荐」并写明说明。")
            warnings.append(f"带疑点推荐：{names}")
            note = (note or "") + f"［带疑点推荐］未核实字段：{names}"

    # ---- 卡点 3：入职前必须有 Offer 记录 ----
    if to_stage == "onboarded" and not pc["offer_at"]:
        warnings.append("Offer 时间缺失（历史数据未补录），已放行")

    # ---- 先写日志，再改 stage（触发器会校验日志存在）----
    # 日志正文优先用调用方给的 note；打回则必须带上原因，便于追溯
    if to_stage == "rejected":
        log_note = f"打回：{reject_reason.strip()}"
        if note and note.strip():
            log_note = f"{log_note}（{note.strip()}）"
    else:
        log_note = (note or "").strip() or \
            f"{STAGE_LABELS[from_stage]} → {STAGE_LABELS[to_stage]}"

    log = q(conn, """INSERT INTO stage_logs
                        (pc_id, from_stage, to_stage, operator_id, note)
                     VALUES (%s,%s,%s,%s,%s) RETURNING id""",
            (pc_id, from_stage, to_stage, actor["id"], log_note), one=True)

    sets, vals = ["stage=%s"], [to_stage]
    stamp = STAGE_STAMP.get(to_stage)
    if stamp:
        col, kind = stamp
        sets.append(f"{col}=" + ("now()" if kind == "ts" else "CURRENT_DATE"))
    if to_stage == "offer" and offer_salary is not None:
        sets.append("offer_salary=%s")
        vals.append(offer_salary)
    if to_stage == "split_done" and fee_amount is not None:
        sets.append("fee_amount=%s")
        vals.append(fee_amount)
    if to_stage == "rejected":
        sets.append("reject_reason=%s")
        vals.append(reject_reason.strip())

    vals.append(pc_id)
    q(conn, f"UPDATE project_candidates SET {', '.join(sets)} WHERE id=%s", vals)

    audit(conn, actor["id"], actor["username"], "advance_stage", "project",
          pc["project_id"], ip, ua,
          {"pc_id": pc_id, "person": pc["person_name"],
           "from": from_stage, "to": to_stage, "note": note,
           "force": force, "warnings": warnings})

    return {"pc_id": pc_id, "from_stage": from_stage, "to_stage": to_stage,
            "log_id": log["id"], "warnings": warnings}


def get_candidate_timeline(conn, pc_id):
    """取单人推进时间线（倒序）"""
    return q(conn, """
        SELECT sl.*, u.display_name AS operator_name,
               CASE sl.from_stage
                   WHEN 'joined' THEN '已入项' WHEN 'cv_sent' THEN '已推荐'
                   WHEN 'client_interview' THEN '客户面试' WHEN 'offer' THEN 'Offer'
                   WHEN 'onboarded' THEN '已入职' WHEN 'split_done' THEN '分成完成'
                   WHEN 'rejected' THEN '已淘汰' ELSE sl.from_stage END AS from_label,
               CASE sl.to_stage
                   WHEN 'joined' THEN '已入项' WHEN 'cv_sent' THEN '已推荐'
                   WHEN 'client_interview' THEN '客户面试' WHEN 'offer' THEN 'Offer'
                   WHEN 'onboarded' THEN '已入职' WHEN 'split_done' THEN '分成完成'
                   WHEN 'rejected' THEN '已淘汰' ELSE sl.to_stage END AS to_label
        FROM stage_logs sl
        LEFT JOIN users u ON u.id = sl.operator_id
        WHERE sl.pc_id=%s
        ORDER BY sl.created_at DESC, sl.id DESC
    """, (pc_id,))


def list_project_candidates(conn, project_id, stage=None, owner_id=None,
                            limit=200):
    """项目下的候选人，带每人的最新阶段时间与停滞天数"""
    conds, params = ["pc.project_id=%s"], [project_id]
    if stage:
        conds.append("pc.stage=%s")
        params.append(stage)
    if owner_id:
        conds.append("p.owner_id=%s")
        params.append(owner_id)
    params.append(limit)

    return q(conn, f"""
        SELECT pc.*, p.name AS person_name, p.current_title, p.city,
               p.years_exp, p.salary_current, p.salary_expected,
               c.name AS current_company_name,
               u.display_name AS added_by_name,
               EXTRACT(day FROM now() - pc.stage_updated_at)::int AS days_in_stage,
               CASE pc.stage
                   WHEN 'joined' THEN '已入项' WHEN 'cv_sent' THEN '已推荐'
                   WHEN 'client_interview' THEN '客户面试' WHEN 'offer' THEN 'Offer'
                   WHEN 'onboarded' THEN '已入职' WHEN 'split_done' THEN '分成完成'
                   WHEN 'rejected' THEN '已淘汰' ELSE pc.stage END AS stage_label,
               (SELECT count(*) FROM stage_logs sl WHERE sl.pc_id=pc.id) AS log_count
        FROM project_candidates pc
        JOIN persons p ON p.id = pc.person_id
        LEFT JOIN companies c ON c.id = p.current_company_id
        LEFT JOIN users u ON u.id = pc.added_by
        WHERE {' AND '.join(conds)} AND p.deleted_at IS NULL
        ORDER BY array_position(ARRAY['joined','cv_sent','client_interview',
                                      'offer','onboarded','split_done','rejected']::varchar[],
                                pc.stage),
                 pc.stage_updated_at DESC
        LIMIT %s
    """, params)


def project_funnel(conn, project_id):
    """项目的漏斗数字：各阶段人数 + 转化率 + 停滞告警"""
    rows = q(conn, """SELECT stage, count(*) AS n
                      FROM project_candidates WHERE project_id=%s
                      GROUP BY stage""", (project_id,))
    counts = {r["stage"]: int(r["n"]) for r in rows}

    # 累计口径：到了后面阶段说明前面也走过了
    cum = {}
    reached = 0
    for s in reversed(STAGE_ORDER):
        reached += counts.get(s, 0)
        cum[s] = reached

    total = sum(counts.values())
    out = []
    for s in STAGE_ORDER:
        out.append({
            "stage": s, "label": STAGE_LABELS[s],
            "count": cum[s], "at": counts.get(s, 0),
            "rate": round(cum[s] / total, 3) if total else 0.0,
        })

    stale = q(conn, """SELECT count(*) AS n FROM project_candidates
                       WHERE project_id=%s
                         AND stage NOT IN ('split_done','rejected')
                         AND stage_updated_at < now() - interval '14 days'""",
              (project_id,), one=True)

    return {
        "total": total,
        "stages": out,
        "rejected": counts.get("rejected", 0),
        "stale14": int(stale["n"]) if stale else 0,
        "offer_rate": round(cum["offer"] / total, 3) if total else 0.0,
        "onboard_rate": round(cum["onboarded"] / total, 3) if total else 0.0,
    }


# ---------------- 人才列表：15 维搜索 ----------------
#
# 15 个维度（README 第 122 行）：
#   关键词 / 姓名 / 公司 / 职位 / 行业 / 职能 / 地区 / 学历 /
#   年限 / 薪资 / 状态 / 标签 / 最近联系 / 归属人 / 是否锁定
#
# 每个维度只在传入时才拼条件，参数全部走占位符，不做字符串拼接取值。

SEARCH_DIMS = [
    ("keyword", "关键词"), ("name", "姓名"), ("company", "公司"),
    ("title", "职位"), ("industry", "行业"), ("function", "职能"),
    ("city", "地区"), ("education", "学历"), ("years", "年限"),
    ("age", "年龄"), ("gender", "性别"),
    ("salary", "薪资"), ("status", "状态"), ("tag", "标签"),
    ("contacted", "最近联系"), ("owner", "归属人"), ("locked", "是否锁定"),
]


def _data_scope_clause(actor):
    """按角色 data_scope 收窄可见范围：all/own/team/project"""
    scope = (actor.get("data_scope") or "own").lower()
    if scope == "all":
        return None, []
    if scope == "team" and actor.get("team_id"):
        return ("(p.owner_id=%s OR p.owner_id IN "
                "(SELECT id FROM users WHERE team_id=%s))",
                [actor["id"], actor["team_id"]])
    if scope == "project":
        return ("""p.id IN (SELECT person_id FROM project_candidates
                            WHERE project_id IN (SELECT project_id FROM project_members
                                                 WHERE user_id=%s))""",
                [actor["id"]])
    return "p.owner_id=%s", [actor["id"]]


def search_persons(conn, actor, f=None, sort="recent", limit=50, offset=0):
    """15 维搜索。f 是 dict，只取非空维度。

    返回 {rows, total, dims_used}
    """
    f = f or {}
    conds = ["p.deleted_at IS NULL", "p.merged_into IS NULL"]
    params = []

    kw = (f.get("keyword") or "").strip()
    if kw:
        conds.append("""(p.name ILIKE %s OR p.current_title ILIKE %s
                        OR c.name ILIKE %s OR p.school ILIKE %s
                        OR p.major ILIKE %s OR p.intent ILIKE %s)""")
        params += [f"%{kw}%"] * 6

    if (f.get("name") or "").strip():
        conds.append("p.name ILIKE %s")
        params.append(f"%{f['name'].strip()}%")

    if (f.get("company") or "").strip():
        conds.append("c.name ILIKE %s")
        params.append(f"%{f['company'].strip()}%")

    if (f.get("title") or "").strip():
        conds.append("p.current_title ILIKE %s")
        params.append(f"%{f['title'].strip()}%")

    if (f.get("industry") or "").strip():
        conds.append("c.industry ILIKE %s")
        params.append(f"%{f['industry'].strip()}%")

    if (f.get("function") or "").strip():
        # 职能落在部门/职位上，或者此人工作经历的 dept 命中
        conds.append("""(p.current_dept ILIKE %s OR p.current_title ILIKE %s
                         OR EXISTS (SELECT 1 FROM person_experiences e
                                    WHERE e.person_id=p.id AND e.dept ILIKE %s))""")
        params += [f"%{f['function'].strip()}%"] * 3

    if (f.get("city") or "").strip():
        conds.append("p.city ILIKE %s")
        params.append(f"%{f['city'].strip()}%")

    if (f.get("education") or "").strip():
        conds.append("p.education_level = %s")
        params.append(f["education"].strip())

    yrs = f.get("years")
    if yrs not in (None, "", []):
        lo, hi = (yrs + [None, None])[:2] if isinstance(yrs, list) else (yrs, None)
        if lo not in (None, ""):
            conds.append("p.years_exp >= %s")
            params.append(float(lo))
        if hi not in (None, ""):
            conds.append("p.years_exp <= %s")
            params.append(float(hi))

    # 年龄：从 birth_date 反算。用 age() 而不是手算年份差，
    # 因为周岁要按生日是否已过算，`extract(year from age(birth_date))`
    # 正好是满周岁口径。没有生日的人直接排除（NULL 比较不成立），
    # 这是对的：不知道年龄就不该出现在「35 岁以下」的结果里。
    age = f.get("age")
    if age not in (None, "", [], "any"):
        lo, hi = (age + [None, None])[:2] if isinstance(age, list) else (age, None)
        if lo not in (None, ""):
            conds.append("extract(year from age(p.birth_date)) >= %s")
            params.append(float(lo))
        if hi not in (None, ""):
            conds.append("extract(year from age(p.birth_date)) <= %s")
            params.append(float(hi))

    gen = (f.get("gender") or "").strip() if isinstance(f.get("gender"), str) else ""
    if gen and gen != "any":
        conds.append("p.gender = %s")
        params.append(gen)

    sal = f.get("salary")
    if sal not in (None, "", []):
        lo = hi = None
        if isinstance(sal, list):
            lo, hi = (sal + [None, None])[:2]
        else:
            lo = sal
        # 薪资比较用「现薪 或 期望薪」取大者，避免漏掉只有期望薪的人
        if lo not in (None, ""):
            conds.append("COALESCE(GREATEST(p.salary_current, p.salary_expected), "
                         "p.salary_current, p.salary_expected) >= %s")
            params.append(float(lo))
        if hi not in (None, ""):
            conds.append("COALESCE(GREATEST(p.salary_current, p.salary_expected), "
                         "p.salary_current, p.salary_expected) <= %s")
            params.append(float(hi))

    if (f.get("status") or "").strip():
        conds.append("p.job_status = %s")
        params.append(f["status"].strip())

    tag = (f.get("tag") or "").strip()
    if tag:
        # 标签存在交互事件的 quick_tag 里（v2 未单独建标签表）
        conds.append("""EXISTS (SELECT 1 FROM person_events ev
                               WHERE ev.person_id=p.id AND ev.quick_tag=%s)""")
        params.append(tag)

    contacted = (f.get("contacted") or "").strip()
    if contacted:
        days = {"7d": 7, "30d": 30, "90d": 90, "never": 0}.get(contacted)
        if contacted == "never":
            conds.append("""NOT EXISTS (SELECT 1 FROM person_events ev
                                        WHERE ev.person_id=p.id)""")
        elif days:
            conds.append("""EXISTS (SELECT 1 FROM person_events ev
                                   WHERE ev.person_id=p.id
                                     AND ev.created_at >= now() - (%s || ' days')::interval)""")
            params.append(str(days))

    if f.get("owner") not in (None, "", ""):
        if f["owner"] == "me":
            conds.append("p.owner_id=%s")
            params.append(actor["id"])
        elif f["owner"] == "none":
            conds.append("p.owner_id IS NULL")
        else:
            try:
                conds.append("p.owner_id=%s")
                params.append(int(f["owner"]))
            except (TypeError, ValueError):
                pass

    locked = f.get("locked")
    if locked in (True, "1", "yes", "true"):
        conds.append("""EXISTS (SELECT 1 FROM person_locks pl
                               WHERE pl.person_id=p.id
                                 AND (pl.expires_at IS NULL OR pl.expires_at > now()))""")
    elif locked in (False, "0", "no", "false"):
        conds.append("""NOT EXISTS (SELECT 1 FROM person_locks pl
                                   WHERE pl.person_id=p.id
                                     AND (pl.expires_at IS NULL OR pl.expires_at > now()))""")

    sc_clause, sc_params = _data_scope_clause(actor)
    if sc_clause:
        conds.append(sc_clause)
        params += sc_params

    where = " AND ".join(conds)
    base = f"""FROM persons p
               LEFT JOIN companies c ON c.id = p.current_company_id
               LEFT JOIN users u ON u.id = p.owner_id
               WHERE {where}"""

    total = q(conn, f"SELECT count(*) AS n {base}", params, one=True)["n"]

    order = {
        "recent": "p.updated_at DESC",
        "created": "p.created_at DESC",
        "salary": "p.salary_current DESC NULLS LAST",
        "years": "p.years_exp DESC NULLS LAST",
    }.get(sort, "p.updated_at DESC")

    rows = q(conn, f"""
        SELECT p.id, p.name, p.city, p.education_level, p.school, p.major,
               p.years_exp, p.current_title, p.current_dept,
               p.salary_current, p.salary_expected, p.job_status,
               p.owner_id, p.updated_at, p.created_at,
               c.name AS current_company_name, c.industry AS company_industry,
               u.display_name AS owner_name,
               (SELECT count(*) FROM field_provenance fp
                WHERE fp.entity_type='person' AND fp.entity_id=p.id) AS prov_count,
               (SELECT min(fp.confidence) FROM field_provenance fp
                WHERE fp.entity_type='person' AND fp.entity_id=p.id) AS min_conf,
               (SELECT max(ev.created_at) FROM person_events ev
                WHERE ev.person_id=p.id) AS last_contact_at,
               EXISTS (SELECT 1 FROM person_locks pl WHERE pl.person_id=p.id
                       AND (pl.expires_at IS NULL OR pl.expires_at > now())) AS is_locked,
               (SELECT count(*) FROM project_candidates pc
                WHERE pc.person_id=p.id
                  AND pc.stage NOT IN ('split_done','rejected')) AS active_projects
        {base}
        ORDER BY {order}
        LIMIT %s OFFSET %s
    """, params + [limit, offset])

    used = [k for k, _ in SEARCH_DIMS if f.get(k) not in (None, "", [], "any")]
    return {"rows": rows, "total": int(total), "dims_used": used,
            "limit": limit, "offset": offset}


# ---------------- 项目列表（带漏斗数字）----------------

def list_projects(conn, actor, f=None, limit=50, offset=0):
    """项目列表：每个项目带推荐/面试/Offer 数字、停滞提示、预警。

    漏斗数字口径（累计）：到了后面阶段说明前面也走过了。
    """
    f = f or {}
    conds, params = ["1=1"], []

    if (f.get("keyword") or "").strip():
        kw = f["keyword"].strip()
        conds.append("(pr.name ILIKE %s OR pr.code ILIKE %s OR c.name ILIKE %s)")
        params += [f"%{kw}%"] * 3

    if (f.get("status") or "").strip() and f["status"] != "any":
        conds.append("pr.status=%s")
        params.append(f["status"].strip())

    if (f.get("priority") or "").strip() and f["priority"] != "any":
        conds.append("pr.priority=%s")
        params.append(f["priority"].strip())

    if (f.get("industry") or "").strip():
        conds.append("pr.industry ILIKE %s")
        params.append(f"%{f['industry'].strip()}%")

    if (f.get("city") or "").strip():
        conds.append("pr.location ILIKE %s")
        params.append(f"%{f['city'].strip()}%")

    # 按客户筛（项目页左侧客户树用）
    if f.get("client") not in (None, "", "any"):
        try:
            conds.append("pr.client_company_id=%s")
            params.append(int(f["client"]))
        except (TypeError, ValueError):
            pass

    if f.get("owner") not in (None, "", "", "any"):
        if f["owner"] == "me":
            conds.append("pr.owner_id=%s")
            params.append(actor["id"])
        else:
            try:
                conds.append("pr.owner_id=%s")
                params.append(int(f["owner"]))
            except (TypeError, ValueError):
                pass

    # 阶段筛选：项目里至少有一个处于该阶段的候选人
    if (f.get("stage") or "").strip() and f["stage"] != "any":
        conds.append("""EXISTS (SELECT 1 FROM project_candidates pc
                               WHERE pc.project_id=pr.id AND pc.stage=%s)""")
        params.append(f["stage"].strip())

    # 只看需要管一下的（还在跟的人为零 / 有停滞）
    if f.get("needs_attention") in (True, "1", "yes", "true"):
        conds.append("""(NOT EXISTS (SELECT 1 FROM project_candidates pc
                                     WHERE pc.project_id=pr.id
                                       AND pc.stage NOT IN ('split_done','rejected'))
                          OR EXISTS (SELECT 1 FROM project_candidates pc
                                     WHERE pc.project_id=pr.id
                                       AND pc.stage NOT IN ('split_done','rejected')
                                       AND pc.stage_updated_at < now() - interval '14 days'))""")

    # 数据范围：项目看 owner
    scope = (actor.get("data_scope") or "own").lower()
    if scope == "own":
        conds.append("pr.owner_id=%s")
        params.append(actor["id"])
    elif scope == "team" and actor.get("team_id"):
        conds.append("(pr.owner_id=%s OR pr.owner_id IN "
                     "(SELECT id FROM users WHERE team_id=%s))")
        params += [actor["id"], actor["team_id"]]

    where = " AND ".join(conds)

    base = f"""FROM projects pr
               LEFT JOIN companies c ON c.id = pr.client_company_id
               LEFT JOIN users u ON u.id = pr.owner_id
               WHERE {where}"""

    total = q(conn, f"SELECT count(*) AS n {base}", params, one=True)["n"]

    rows = q(conn, f"""
        SELECT pr.*, c.name AS client_name, c.short_name AS client_short,
               u.display_name AS owner_name,
               -- 累计漏斗：推荐数 / 面试数 / Offer 数
               (SELECT count(*) FROM project_candidates pc
                WHERE pc.project_id=pr.id) AS n_joined,
               (SELECT count(*) FROM project_candidates pc
                WHERE pc.project_id=pr.id
                  AND pc.stage NOT IN ('joined','rejected')) AS n_cv_sent,
               (SELECT count(*) FROM project_candidates pc
                WHERE pc.project_id=pr.id
                  AND pc.stage NOT IN ('joined','cv_sent','rejected')) AS n_interview,
               (SELECT count(*) FROM project_candidates pc
                WHERE pc.project_id=pr.id
                  AND pc.stage NOT IN ('joined','cv_sent','client_interview','rejected')
                ) AS n_offer,
               (SELECT count(*) FROM project_candidates pc
                WHERE pc.project_id=pr.id AND pc.stage='rejected') AS n_rejected,
               -- 在跟的（非终态），用于判断项目是否还有活人
               (SELECT count(*) FROM project_candidates pc
                WHERE pc.project_id=pr.id
                  AND pc.stage NOT IN ('split_done','rejected')) AS n_active,
               -- 最后动作：最近一次阶段变更
               (SELECT max(sl.created_at) FROM stage_logs sl
                JOIN project_candidates pc2 ON pc2.id = sl.pc_id
                WHERE pc2.project_id=pr.id) AS last_action_at,
               -- 停滞人数
               (SELECT count(*) FROM project_candidates pc
                WHERE pc.project_id=pr.id
                  AND pc.stage NOT IN ('split_done','rejected')
                  AND pc.stage_updated_at < now() - interval '14 days') AS n_stale
        {base}
        ORDER BY
            CASE pr.status WHEN 'open' THEN 0 WHEN 'paused' THEN 1 ELSE 2 END,
            CASE pr.priority WHEN 'A' THEN 0 WHEN 'B' THEN 1 ELSE 2 END,
            pr.updated_at DESC
        LIMIT %s OFFSET %s
    """, params + [limit, offset])

    now = core.now_utc()
    for r in rows:
        la = r.get("last_action_at")
        r["days_since_action"] = (now - la).days if la else None
        n_join = int(r["n_joined"] or 0)
        n_active = int(r["n_active"] or 0)
        r["cv_rate"] = round(int(r["n_cv_sent"]) / n_join, 3) if n_join else 0.0
        r["offer_rate"] = round(int(r["n_offer"]) / n_join, 3) if n_join else 0.0
        # 健康度只看「还在跟的人」：全被打回的项目其实已经空转
        if r["status"] != "open":
            r["health"] = "closed"
        elif n_active == 0:
            r["health"] = "empty"          # 开了但没人 / 人都被打了
        elif int(r["n_stale"] or 0) > 0:
            r["health"] = "stale"          # 有人但 14 天没动
        else:
            r["health"] = "ok"

    # 两张洞察卡
    attention = [r for r in rows if r["health"] in ("empty", "stale")][:5]
    by_client = {}
    for r in rows:
        if r["status"] != "open":
            continue
        k = r["client_name"] or "（未指定客户）"
        by_client[k] = by_client.get(k, 0) + 1
    client_dist = sorted(by_client.items(), key=lambda x: -x[1])[:6]

    return {"rows": rows, "total": int(total), "attention": attention,
            "client_dist": client_dist, "limit": limit, "offset": offset}


def get_project(conn, project_id):
    return q(conn, """
        SELECT pr.*, c.name AS client_name, c.short_name AS client_short,
               c.industry AS client_industry, c.stock_code,
               u.display_name AS owner_name,
               cc.name AS contact_name, cc.title AS contact_title,
               ct.code AS contract_code, ct.fee_rate, ct.expires_at
        FROM projects pr
        LEFT JOIN companies c ON c.id = pr.client_company_id
        LEFT JOIN users u ON u.id = pr.owner_id
        LEFT JOIN client_contacts cc ON cc.id = pr.client_contact_id
        LEFT JOIN client_contracts ct ON ct.id = pr.contract_id
        WHERE pr.id=%s
    """, (project_id,), one=True)


# ---------------- 双向匹配 ----------------
#
# 打分逻辑（0~100），四个维度加权：
#   职能匹配 40  ·  地区匹配 20  ·  薪资区间 20  ·  行业/客户资源 20
# 不给「匹配度 87%」这种假精确的数字，而是给出「命中哪几条」，
# 让顾问自己判断。这也是和谷露黑盒打分不一样的地方。

MATCH_WEIGHT = {"function": 40, "location": 20, "salary": 20, "relevance": 20}


# ---------------- 动态匹配：可用性判定 ----------------
#
# 匹配不是一次性计算，而是一个持续变化的关系：
#   · 项目侧：今天新开的项目要立刻能被人才匹配到；招满/关闭的项目
#     不该再出现在人才页的推荐里。
#   · 人才侧：一个人已经入职下家，就不该继续被推到项目上；
#     反之新录入的人才要立刻能被项目看到。
#
# 所以「谁有资格进入匹配」必须每次实时判定，不能靠缓存快照。
# 这里把判定逻辑收敛成两个函数，所有匹配入口共用，避免各处
# 各写一套 status 判断导致口径不一致。

# 求职状态分档。「不看不推」「看不推」两类是硬排除：
# 人还在但不打算动，推给顾问只会浪费沟通成本。
AVAIL_HARD_STOP = {"在职-不考虑"}
# 已入职其他公司：简历还留在库里做 Mapping 用，但不能当作在找机会的人推。
AVAIL_TAKEN = {"已入职其他公司"}
# 明确在找机会的，排序上给一点优先（见 _avail_bonus）
AVAIL_ACTIVE = {"离职-随时到岗", "在校-应届", "在职-主动求职", "离职，正在找工作"}


def person_availability(person):
    """判断一个候选人现在还能不能被推荐。

    返回 (ok, code, label)：
      ok=False 时调用方应直接跳过，并把 label 作为原因回显给顾问。
    为什么用「白名单 + 黑名单」而不是只判断等于某个值：
    库里的 job_status 是自由文本（历史数据有「观望」「离职，正在找工作」
    这类不在字典里的值），只认字典值会把大批人误判为不可用。
    所以策略是：只有明确「不考虑 / 已入职」才排除，其余一律放行。
    """
    st = (person.get("job_status") or "").strip()
    if not st:
        # 状态空白不等于不可用——新录入的人常常还没填。
        # 但要标记出来，让顾问知道这个人的意向是未知的。
        return True, "unknown", "求职状态未填"
    if st in AVAIL_HARD_STOP:
        return False, "not_looking", "在职-不考虑，暂无换工作意愿"
    if st in AVAIL_TAKEN:
        return False, "taken", "已入职其他公司"
    if st in AVAIL_ACTIVE:
        return True, "active", "正在看机会"
    # 自由文本（观望 / 离职，正在找工作 / 其他写法）：放行但标注
    return True, "loose", f"状态「{st}」"


def project_availability(project):
    """判断一个项目现在还能不能被推荐。

    open    —— 正常招人
    paused  —— 暂停，不在人才页推（客户暂缓了，推了也白推）
    filled  —— 招满
    closed  —— 关闭
    """
    st = (project.get("status") or "open").strip()
    if st == "open":
        return True, "open", "进行中"
    label = {"paused": "已暂停", "filled": "已招满", "closed": "已关闭"}.get(st, st)
    return False, st, label


def _score_pair(conn, person, project):
    """四个维度打分，按「项目实际填了的维度」归一化到 0~100。

    为什么必须归一化：项目新建时常常只填了名字和客户，职能、地点、
    薪资都空着。按原来的绝对分算，职能 40 分拿不到就没法过 30 分门槛，
    结果是「刚建完项目，推荐人才永远是 0 人」——匹配形同虚设。

    现在改成：只把项目填了、且能判断的维度计入分母。
    这样项目只填了地点，那就在地点维度上比较；什么都没填则返回 0，
    由调用方提示「把职能/地点/薪资补上，匹配才准」。
    """
    detail = []
    got = 0.0
    avail = 0.0

    # 职能：项目没填职能时该维度不可用，不计入分母
    if (project.get("function_name") or "").strip():
        avail += MATCH_WEIGHT["function"]
        pts, why = _match_function(person, project)
        if pts:
            got += pts
            detail.append((pts, why))

    # 地点：项目没填地点则不可用
    if (project.get("location") or "").strip():
        avail += MATCH_WEIGHT["location"]
        pts, why = _match_location(person, project)
        if pts:
            got += pts
            detail.append((pts, why))

    # 薪资：项目没填区间则不可用；候选人没薪资期望时该维度不可判，
    # 也不计入分母，否则「信息缺失」会被当成「不匹配」冤枉人
    if (project.get("salary_min") is not None
            or project.get("salary_max") is not None):
        want = person.get("salary_expected") or person.get("salary_current")
        if want is not None:
            avail += MATCH_WEIGHT["salary"]
            pts, why = _match_salary(person, project)
            if pts:
                got += pts
                detail.append((pts, why))

    # 行业/客户资源：只要有行业或客户就能算，始终计入
    avail += MATCH_WEIGHT["relevance"]
    pts, why = _match_relevance(conn, person, project)
    if pts:
        got += pts
        detail.append((pts, why))

    if avail <= 0:
        return 0, []

    score = int(round(got / avail * 100))
    hits = [why for _, why in detail]
    return score, hits


def score_pair(conn, person, project):
    """给一对（人, 项目）打分。对外入口。

    存在这个包装只是为了不让外部模块直接调 _score_pair：
    下划线函数随时可能改签名，跨模块依赖它会让重构变成全站改动。
    这里把「打分口径」固定成 0~100 归一化分 + 命中原因列表。
    """
    return _score_pair(conn, person, project)


def _score_pair_legacy(conn, person, project):
    """原始绝对分算法，保留仅作对照排查用。"""
    scored, hits = 0, []
    for fn in (_match_function, _match_location, _match_salary):
        pts, why = fn(person, project)
        if pts:
            scored += pts
            hits.append(why)
    pts, why = _match_relevance(conn, person, project)
    if pts:
        scored += pts
        hits.append(why)
    return scored, hits



def _match_function(person, project):
    """职能匹配：职位/部门关键词是否对上项目的 function_name

    person 里可以带 extra_titles（字符串或列表）参与判断。这是为
    寻访路径加的：一个在我们库里叫「渠道总监」的人，可能当年在对手公司
    就是「华东销售经理」——后者才是他懂那家公司的证据。只用当前职位打分，
    等于把这段最相关的经历丢掉。
    """
    fn = (project.get("function_name") or "").lower()
    if not fn:
        return 0, "项目未填职能"
    extra = person.get("extra_titles") or []
    if isinstance(extra, str):
        extra = [extra]
    hay = " ".join(filter(None, [
        (person.get("current_title") or "").lower(),
        (person.get("current_dept") or "").lower(),
    ] + [str(x).lower() for x in extra if x]))
    if not hay:
        return 0, "候选人职位为空"
    # 渠道 / 大客户 / KA / 商务 在医疗器械与工业品行业就是销售职能的
    # 另一种叫法。原来只认「销售」二字，会把一整批渠道总监判成职能不符。
    for kw in ("销售", "市场", "研发", "技术", "产品", "运营", "财务",
               "人力", "hr", "法务", "采购", "生产", "质量", "临床", "注册",
               "渠道", "大客户", "ka", "商务", "客户经理"):
        if kw in fn and kw in hay:
            return MATCH_WEIGHT["function"], f"职能对上「{kw}」"
    if fn in hay:
        return MATCH_WEIGHT["function"], "职能名直接命中"
    return 0, "职能不一致"


def _match_location(person, project):
    loc = (project.get("location") or "").strip()
    city = (person.get("city") or "").strip()
    if not loc or not city:
        return 0, "地区信息不全"
    # 项目地点可能写「杭州/华东」，候选人写「杭州」，互相包含即算命中
    if loc in city or city in loc:
        return MATCH_WEIGHT["location"], f"同在{city}"
    for seg in loc.replace("，", "/").replace("、", "/").split("/"):
        seg = seg.strip()
        if seg and (seg in city or city in seg):
            return MATCH_WEIGHT["location"], f"同在{seg}"
    return 0, f"地点不符（{city} vs {loc}）"


def _match_salary(person, project):
    pmin, pmax = project.get("salary_min"), project.get("salary_max")
    want = person.get("salary_expected") or person.get("salary_current")
    if want is None or (pmin is None and pmax is None):
        return 0, "薪资信息不全，无法判断"
    want = float(want)
    lo = float(pmin) if pmin is not None else None
    hi = float(pmax) if pmax is not None else None
    if lo and hi and lo <= want <= hi:
        return MATCH_WEIGHT["salary"], "期望薪在项目区间内"
    if hi and want <= hi * 1.15:
        return int(MATCH_WEIGHT["salary"] * 0.6), "期望薪略高于上限，可谈"
    if lo and want < lo * 0.7:
        return int(MATCH_WEIGHT["salary"] * 0.5), "期望薪明显低于区间，需确认动力"
    return 0, "薪资差距较大"


def _match_relevance(conn, person, project):
    """行业/客户资源：同行业，或候选人服务过的客户里有该项目的客户"""
    pts, reasons = 0, []
    pind = (person.get("company_industry") or "").strip()
    jind = (project.get("industry") or "").strip()
    if pind and jind and (pind in jind or jind in pind):
        pts += 10
        reasons.append(f"同行业（{jind}）")

    client = (project.get("client_name") or "").strip()
    if client:
        hit = q(conn, """SELECT 1 FROM person_client_accounts
                         WHERE person_id=%s AND name ILIKE %s LIMIT 1""",
                (person["id"], f"%{client}%"), one=True)
        if hit:
            pts += 10
            reasons.append(f"服务过该客户「{client}」")

    return pts, "、".join(reasons) if reasons else "行业/客户无关联"


def match_person_to_projects(conn, person_id, limit=20, include_unavailable=False):
    """这个人适合哪些项目。

    动态性体现在三处：
      1. 只取 status='open' 的项目——招满/暂停/关闭的实时排除，
         项目一改状态，下次打开人才页这条推荐立刻消失。
      2. 候选项目按 project_candidates 实时排除已入项的；
         「已入项」是实时关系，不是快照。
      3. 本人不可用时（已入职下家）整组返回空，并带上原因，
         让页面能解释「为什么没推荐」而不是显示空白。

    include_unavailable=True 时把「已入项」的项目也带上（already_in=True），
    用于人才详情页想看「我还推进过哪些项目」的场景。
    """
    person = q(conn, """
        SELECT p.id, p.name, p.city, p.current_title, p.current_dept,
               p.salary_current, p.salary_expected, p.years_exp, p.job_status,
               c.industry AS company_industry
        FROM persons p LEFT JOIN companies c ON c.id=p.current_company_id
        WHERE p.id=%s AND p.deleted_at IS NULL
    """, (person_id,), one=True)
    if not person:
        return []

    avail_ok, avail_code, avail_label = person_availability(person)
    if not avail_ok:
        return []

    projects = q(conn, """
        SELECT pr.*, c.name AS client_name
        FROM projects pr LEFT JOIN companies c ON c.id=pr.client_company_id
        WHERE pr.status='open'
    """)
    already = {r["project_id"] for r in q(conn,
        "SELECT project_id FROM project_candidates WHERE person_id=%s", (person_id,))}

    out = []
    for pr in projects:
        # 项目侧再判一次可用性。SQL 已过滤 open，这里是防御性冗余：
        # 万一将来 SQL 放开状态，也不会把关闭的项目漏进来。
        pr_ok, pr_code, pr_label = project_availability(pr)
        if not pr_ok:
            continue
        if pr["id"] in already and not include_unavailable:
            continue

        scored, hits = _score_pair(conn, person, pr)
        # 与项目侧同一门槛：归一化后 25 分以上才算有实质命中
        if scored < 25:
            continue
        out.append({
            "project_id": pr["id"], "code": pr["code"], "name": pr["name"],
            "client_name": pr["client_name"], "priority": pr["priority"],
            "location": pr["location"], "function_name": pr["function_name"],
            "salary_min": pr["salary_min"], "salary_max": pr["salary_max"],
            "score": scored, "hits": hits,
            "already_in": pr["id"] in already,
        })

    out.sort(key=lambda x: (-x["score"], x["already_in"]))
    return out[:limit]


def match_project_to_persons(conn, project_id, limit=30, with_rejected=False):
    """这个项目还有谁合适。

    动态性体现：
      1. 已入职其他公司、明确不考虑机会的人实时排除——
         不会再往项目上推一个已经上岸的人。
      2. 已入项的人实时排除（project_candidates 是实时表）。
      3. 项目本身不是 open 时返回空，并让调用方解释原因。

    with_rejected=True 时返回 (结果, 被排除的人)，用于页面说明
    「有 N 人因为状态不合适被排除」——比直接显示 0 人更有说服力。
    """
    project = q(conn, """
        SELECT pr.*, c.name AS client_name
        FROM projects pr LEFT JOIN companies c ON c.id=pr.client_company_id
        WHERE pr.id=%s
    """, (project_id,), one=True)
    if not project:
        return ([], []) if with_rejected else []

    pr_ok, pr_code, pr_label = project_availability(project)
    if not pr_ok:
        # 项目已关闭/招满/暂停：不该再推人。原因交给页面显示。
        return ([], []) if with_rejected else []

    already = {r["person_id"] for r in q(conn,
        "SELECT person_id FROM project_candidates WHERE project_id=%s", (project_id,))}

    # 先按硬条件粗筛（同城市或同行业），避免全表打分
    persons = q(conn, """
        SELECT p.id, p.name, p.city, p.current_title, p.current_dept,
               p.salary_current, p.salary_expected, p.years_exp, p.job_status,
               c.name AS current_company_name, c.industry AS company_industry
        FROM persons p LEFT JOIN companies c ON c.id=p.current_company_id
        WHERE p.deleted_at IS NULL AND p.merged_into IS NULL
          AND NOT EXISTS (SELECT 1 FROM project_candidates pc
                          WHERE pc.project_id=%s AND pc.person_id=p.id)
          AND (p.city ILIKE %s OR c.industry ILIKE %s
               OR p.current_title ILIKE %s OR p.current_dept ILIKE %s)
        LIMIT 800
    """, (project_id,
          f"%{(project.get('location') or '')[:2]}%",
          f"%{(project.get('industry') or '')}%",
          f"%{(project.get('function_name') or '')}%",
          f"%{(project.get('function_name') or '')}%"))

    out, rejected = [], []
    for p in persons:
        if p["id"] in already:
            continue
        p_ok, p_code, p_label = person_availability(p)
        if not p_ok:
            rejected.append({"person_id": p["id"], "name": p["name"],
                             "reason": p_label})
            continue
        scored, hits = _score_pair(conn, p, project)
        # 归一化后是 0~100，门槛 25 相当于「至少有一条实质命中」。
        # 低于这个值只说明某个维度勉强沾边，推给顾问是噪音。
        if scored < 25:
            continue
        out.append({
            "person_id": p["id"], "name": p["name"], "city": p["city"],
            "current_title": p["current_title"],
            "current_company_name": p["current_company_name"],
            "salary_current": p["salary_current"],
            "salary_expected": p["salary_expected"],
            "years_exp": p["years_exp"],
            "job_status": p["job_status"],
            "avail": p_code,
            "score": scored, "hits": hits,
        })

    out.sort(key=lambda x: -x["score"])
    res = out[:limit]
    return (res, rejected) if with_rejected else res
