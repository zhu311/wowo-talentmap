"""人才地图 MCP · 只读数据访问层

复用 v2 应用目录的现有业务模块（bizv2 / match_engine / sourcing / relations），
保证 MCP 与 Web 页面口径一致。所有函数只读业务表；唯一写入是 audit_logs（审计）
与 mcp_tokens.last_used_at，建议由独立的只读数据库角色授权控制。
"""
import contextvars
import hashlib
import json
import os
import sys
import time
import traceback
from decimal import Decimal
from datetime import date, datetime

# v2 应用目录：默认取本文件所在目录的上一级（mcp/ 与 v2/ 同级部署时无需配置）
V2_DIR = os.environ.get("TM_V2_DIR") or os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))
if V2_DIR not in sys.path:
    sys.path.insert(0, V2_DIR)

import core  # noqa: E402
from core import q  # noqa: E402
import authv2 as A  # noqa: E402
import bizv2 as B  # noqa: E402
import match_engine as M  # noqa: E402
import sourcing as S  # noqa: E402
import relations as R  # noqa: E402

ACTOR_CTX = contextvars.ContextVar("tm_mcp_actor", default=None)


# ============================================================
# 基础工具
# ============================================================

def jsonable(obj):
    """转成 JSON 可序列化的结构；丢弃内部以下划线开头的键。"""
    if isinstance(obj, dict):
        return {str(k): jsonable(v) for k, v in obj.items()
                if not str(k).startswith("_")}
    if isinstance(obj, (list, tuple, set)):
        return [jsonable(x) for x in obj]
    if isinstance(obj, Decimal):
        return float(obj)
    if isinstance(obj, (datetime, date)):
        return obj.isoformat()
    if isinstance(obj, bytes):
        return obj.decode("utf-8", "replace")
    return obj


def hash_token(token: str) -> str:
    return hashlib.sha256((token or "").encode("utf-8")).hexdigest()


def _mask_person_salary(actor, obj):
    """无 can_view_salary 权限时，把人才侧薪资字段置空（递归处理）。"""
    if A.has_perm(actor, "view_salary"):
        return obj
    person_salary_keys = {
        "salary_current", "salary_expected", "salary_expected_note",
        "salary_current_type",
    }

    def walk(x):
        if isinstance(x, dict):
            out = {}
            for k, v in x.items():
                if k in person_salary_keys:
                    out[k] = None
                else:
                    out[k] = walk(v)
            return out
        if isinstance(x, list):
            return [walk(v) for v in x]
        return x

    return walk(obj)


def _clamp_int(v, lo, hi, default):
    try:
        n = int(v)
    except (TypeError, ValueError):
        n = default
    return max(lo, min(hi, n))


def _scope_clause(actor, alias="p"):
    """按账号 data_scope 生成人员范围 SQL 片段（admin=all）。"""
    scope = (actor.get("data_scope") or "own").lower()
    if scope == "all":
        return "TRUE", []
    if scope == "team" and actor.get("team_id"):
        return (f"({alias}.owner_id = %s OR {alias}.owner_id IN "
                f"(SELECT id FROM users WHERE team_id = %s))",
                [actor["id"], actor["team_id"]])
    return f"{alias}.owner_id = %s", [actor["id"]]


def _person_visible(conn, actor, person):
    scope = (actor.get("data_scope") or "own").lower()
    if scope == "all":
        return True
    owner = person.get("owner_id")
    if scope == "team" and actor.get("team_id"):
        if owner == actor["id"]:
            return True
        row = q(conn, "SELECT team_id FROM users WHERE id=%s", (owner,), one=True)
        return bool(row and row.get("team_id") == actor["team_id"])
    return owner == actor["id"]


def _project_visible(conn, actor, project):
    scope = (actor.get("data_scope") or "own").lower()
    if scope == "all":
        return True
    owner = project.get("owner_id")
    if scope == "team" and actor.get("team_id"):
        if owner == actor["id"]:
            return True
        row = q(conn, "SELECT team_id FROM users WHERE id=%s", (owner,), one=True)
        return bool(row and row.get("team_id") == actor["team_id"])
    return owner == actor["id"]


# ============================================================
# 总开关（设置页 admin 可切）
# ============================================================

def mcp_enabled() -> bool:
    """读取 app_config.TM_MCP_ENABLED；没有配置时默认开启。

    每次请求都直接查库、不做进程内缓存，保证设置页一点关闭立刻生效。
    """
    conn = core.get_conn()
    try:
        row = q(conn, "SELECT value FROM app_config WHERE key='TM_MCP_ENABLED'",
                one=True)
        if not row or row.get("value") is None:
            return True
        return str(row["value"]).strip().lower() not in (
            "0", "false", "off", "no", "disabled")
    finally:
        conn.close()


# ============================================================
# Token → 账号（RBAC actor）
# ============================================================

def resolve_token(token: str):
    """校验 MCP token，返回绑定账号的 actor 字典；无效返回 None。"""
    if not token or len(token) < 16:
        return None
    conn = core.get_conn()
    try:
        row = q(conn, """
            SELECT t.id AS token_id, t.name AS token_name,
                   u.*, r.code AS role_code, r.name AS role_name,
                   r.data_scope,
                   r.can_edit, r.can_manage_users, r.can_manage_dicts,
                   r.can_view_audit, r.can_view_contact, r.can_view_salary,
                   r.can_export, r.can_approve_export
            FROM mcp_tokens t
            JOIN users u ON u.id = t.user_id
            JOIN roles r ON r.id = u.role_id
            WHERE t.token_hash = %s
              AND t.revoked_at IS NULL
              AND u.is_active = TRUE
              AND u.can_mcp = TRUE
        """, (hash_token(token),), one=True)
        if not row:
            conn.rollback()
            return None
        actor = A._public_user(row)
        actor["token_id"] = row["token_id"]
        actor["token_name"] = row["token_name"]
        try:
            q(conn, "UPDATE mcp_tokens SET last_used_at = now() WHERE id=%s",
              (actor["token_id"],))
            conn.commit()
        except Exception:
            conn.rollback()
        return actor
    finally:
        conn.close()


def write_audit(actor, tool, params, ok, ms, result, ip=None, ua=None):
    """每次工具调用写一条 audit_logs；失败只打日志，不影响工具返回。"""
    try:
        summary = {}
        if isinstance(result, dict):
            for k in ("code", "error"):
                if result.get(k):
                    summary[k] = str(result[k])[:300]
            for k in ("total", "count", "note"):
                if k in result and not isinstance(result[k], (dict, list)):
                    summary[k] = result[k]
            for k in ("items", "talents", "projects", "companies",
                      "candidates", "contacts", "teammates", "peers",
                      "flows", "routes"):
                v = result.get(k)
                if isinstance(v, list):
                    summary[f"n_{k}"] = len(v)
        detail = {
            "tool": tool,
            "params": _trim_params(params),
            "ok": bool(ok),
            "duration_ms": ms,
            "summary": summary,
        }
        conn = core.get_conn()
        try:
            q(conn, """INSERT INTO audit_logs
                          (user_id, username, action, entity_type, entity_id,
                           ip_address, user_agent, detail)
                       VALUES (%s,%s,%s,%s,%s,%s,%s,%s)""",
              (actor.get("id"), actor.get("username"), f"mcp.{tool}",
               "other", None, ip, (ua or "")[:300],
               json.dumps(detail, ensure_ascii=False)))
            conn.commit()
        finally:
            conn.close()
    except Exception:
        print(f"[mcp-audit-failed] tool={tool}", file=sys.stderr)
        traceback.print_exc()


def _trim_params(params):
    out = {}
    for k, v in (params or {}).items():
        if isinstance(v, str) and len(v) > 200:
            out[k] = v[:200] + "…"
        else:
            out[k] = v
    return out


# ============================================================
# 1. 总览
# ============================================================

def overview(conn, actor):
    row = q(conn, """
        SELECT
          (SELECT count(*) FROM persons WHERE deleted_at IS NULL AND merged_into IS NULL) AS persons,
          (SELECT count(*) FROM projects) AS projects,
          (SELECT count(*) FROM projects WHERE status = 'open') AS projects_open,
          (SELECT count(*) FROM companies) AS companies,
          (SELECT count(*) FROM company_profiles) AS company_profiles,
          (SELECT count(*) FROM project_candidates) AS candidates,
          (SELECT count(*) FROM person_contacts) AS contact_rows,
          (SELECT max(updated_at) FROM persons) AS persons_updated_at,
          (SELECT max(updated_at) FROM projects) AS projects_updated_at,
          (SELECT max(updated_at) FROM companies) AS companies_updated_at,
          (SELECT count(*) FROM dict_items) AS dict_items,
          (SELECT count(*) FROM industries) AS industries
    """, one=True)
    # 可用人数按 bizv2.person_availability 的统一口径实时算（库里 job_status 是自由文本，
    # 不能只认字典值；空状态也算「未知但可用」）
    statuses = q(conn, """
        SELECT job_status FROM persons
        WHERE deleted_at IS NULL AND merged_into IS NULL
    """)
    row["persons_active"] = sum(
        1 for r in statuses if B.person_availability(r)[0]
    )
    return {
        "ok": True,
        "overview": row,
        "account": {
            "username": actor.get("username"),
            "role": actor.get("role_name"),
            "data_scope": actor.get("data_scope"),
            "can_view_contact": A.has_perm(actor, "view_contact"),
            "can_view_salary": A.has_perm(actor, "view_salary"),
            "can_mcp": bool(actor.get("can_mcp")),
        },
        "note": "只读 MCP：不提供写入/推进阶段/发送消息能力。",
    }


# ============================================================
# 2. 人才搜索
# ============================================================

def search_talents(conn, actor, keyword="", city="", company="", title="",
                   industry="", function="", education="", status="",
                   salary_min=None, salary_max=None, years_min=None,
                   years_max=None, page=1, limit=20):
    page = max(1, _clamp_int(page, 1, 100000, 1))
    limit = _clamp_int(limit, 1, 50, 20)
    f = {}
    for k, v in (("keyword", keyword), ("city", city), ("company", company),
                 ("title", title), ("industry", industry), ("function", function),
                 ("education", education), ("status", status)):
        if isinstance(v, str) and v.strip():
            f[k] = v.strip()
    if salary_min is not None or salary_max is not None:
        f["salary"] = [salary_min, salary_max]
    if years_min is not None or years_max is not None:
        f["years"] = [years_min, years_max]

    res = B.search_persons(conn, actor, f, sort="recent", limit=limit,
                           offset=(page - 1) * limit)
    rows = _mask_person_salary(actor, res["rows"])
    out = {
        "ok": True,
        "total": res["total"],
        "page": page,
        "limit": limit,
        "dims_used": res.get("dims_used", []),
        "talents": rows,
    }
    if not A.has_perm(actor, "view_salary"):
        out["salary_masked"] = True
    return out


# ============================================================
# 3. 人才详情
# ============================================================

def get_talent(conn, actor, person_id):
    pid = _clamp_int(person_id, 1, 10 ** 9, 0)
    p = B.get_person(conn, actor, pid)
    if not p:
        raise ValueError(f"人才 person_id={pid} 不存在或已删除")
    if not _person_visible(conn, actor, p):
        raise PermissionError("当前 MCP 账号无权查看该人才（不在数据范围内）")

    exps = B.get_experiences(conn, pid)
    skills = [r["skill"] for r in q(
        conn, "SELECT skill FROM person_skills WHERE person_id=%s ORDER BY skill", (pid,))]
    events = q(conn, """
        SELECT etype, content, quick_tag, created_at
        FROM person_events WHERE person_id=%s
        ORDER BY created_at DESC LIMIT 20
    """, (pid,))
    prov = q(conn, """
        SELECT field_name, confidence, verify_status, collected_at
        FROM field_provenance
        WHERE entity_type='person' AND entity_id=%s
        ORDER BY field_name
    """, (pid,))
    channels = q(conn, """
        SELECT province, status, agents_count, created_at
        FROM person_channels WHERE person_id=%s ORDER BY id DESC LIMIT 20
    """, (pid,))
    projects = q(conn, """
        SELECT pr.id AS project_id, pr.code, pr.name, pr.status,
               pc.stage, pc.stage_updated_at
        FROM project_candidates pc JOIN projects pr ON pr.id = pc.project_id
        WHERE pc.person_id=%s
        ORDER BY pc.created_at DESC
    """, (pid,))

    can_contact = A.has_perm(actor, "view_contact")
    contacts = []
    contact_rows = q(conn, """
        SELECT ctype, value_enc, is_primary FROM person_contacts
        WHERE person_id=%s ORDER BY is_primary DESC, id
    """, (pid,))
    if can_contact:
        for c in contact_rows:
            try:
                val = core.decrypt(c["value_enc"])
                contacts.append({
                    "ctype": c["ctype"],
                    "value_masked": core.mask_contact(val, c["ctype"]),
                    "is_primary": bool(c["is_primary"]),
                })
            except Exception:
                contacts.append({"ctype": c["ctype"], "value_masked": None,
                                 "is_primary": bool(c["is_primary"])})

    out = {
        "ok": True,
        "talent": _mask_person_salary(actor, p),
        "experiences": exps,
        "skills": skills,
        "recent_events": events,
        "projects": projects,
        "provenance": prov,
        "channels": channels,
        "contacts_count": len(contact_rows),
        "contacts": contacts,
        "contacts_note": ("已脱敏预览；完整联系方式请调用 get_talent_contacts（会记审计）"
                          if can_contact and contact_rows else
                          ("无联系方式" if not contact_rows else
                           "当前账号无查看联系方式权限")),
    }
    if not A.has_perm(actor, "view_salary"):
        out["salary_masked"] = True
    return out


# ============================================================
# 4. 联系方式（敏感，独立工具）
# ============================================================

def get_talent_contacts(conn, actor, person_id):
    if not A.has_perm(actor, "view_contact"):
        raise PermissionError("当前 MCP 账号没有 can_view_contact 权限，无法查看联系方式")
    pid = _clamp_int(person_id, 1, 10 ** 9, 0)
    p = B.get_person(conn, actor, pid)
    if not p:
        raise ValueError(f"人才 person_id={pid} 不存在或已删除")
    if not _person_visible(conn, actor, p):
        raise PermissionError("当前 MCP 账号无权查看该人才（不在数据范围内）")
    rows = q(conn, """
        SELECT ctype, value_enc, is_primary, created_at
        FROM person_contacts WHERE person_id=%s
        ORDER BY is_primary DESC, id
    """, (pid,))
    contacts = []
    for r in rows:
        try:
            val = core.decrypt(r["value_enc"])
        except Exception:
            val = None
        contacts.append({
            "ctype": r["ctype"], "value": val,
            "is_primary": bool(r["is_primary"]),
        })
    return {
        "ok": True,
        "person_id": pid,
        "name": p.get("name"),
        "contacts": contacts,
        "note": "联系方式属敏感信息，本次访问已写入审计日志（mcp.get_talent_contacts）。",
    }


# ============================================================
# 5/6. 项目
# ============================================================

PROJECT_LIST_COLS = (
    "id", "code", "name", "client_name", "client_short", "status", "priority",
    "location", "function_name", "industry", "salary_min", "salary_max",
    "headcount", "owner_name", "health", "n_joined", "n_cv_sent",
    "n_interview", "n_offer", "n_rejected", "n_active", "n_stale",
    "created_at", "updated_at",
)


def list_projects(conn, actor, status="", keyword="", page=1, limit=20):
    page = max(1, _clamp_int(page, 1, 100000, 1))
    limit = _clamp_int(limit, 1, 50, 20)
    f = {}
    if isinstance(status, str) and status.strip() and status != "any":
        f["status"] = status.strip()
    if isinstance(keyword, str) and keyword.strip():
        f["keyword"] = keyword.strip()
    res = B.list_projects(conn, actor, f, limit=limit, offset=(page - 1) * limit)
    rows = [{k: r.get(k) for k in PROJECT_LIST_COLS} for r in res["rows"]]
    return {
        "ok": True,
        "total": res["total"],
        "page": page,
        "limit": limit,
        "projects": rows,
    }


def get_project(conn, actor, project_id):
    pid = _clamp_int(project_id, 1, 10 ** 9, 0)
    pr = B.get_project(conn, pid)
    if not pr:
        raise ValueError(f"项目 project_id={pid} 不存在")
    if not _project_visible(conn, actor, pr):
        raise PermissionError("当前 MCP 账号无权查看该项目（不在数据范围内）")
    cands = B.list_project_candidates(conn, pid, limit=100)
    cands = _mask_person_salary(actor, cands)
    funnel = B.project_funnel(conn, pid)
    out = {"ok": True, "project": pr, "funnel": funnel, "candidates": cands}
    if not A.has_perm(actor, "view_salary"):
        out["salary_masked"] = True
    return out


# ============================================================
# 7/8. 智能匹配（只读：规则实时排序 + 读理由缓存）
# ============================================================

def _match(conn, actor, side, subject_id, limit):
    limit = _clamp_int(limit, 1, 30, 10)
    items, rejected, subj = M.rule_rank(conn, side, subject_id, limit=limit)
    out = {
        "ok": True,
        "side": side,
        "subject": subj,
        "engine": "rule",
        "items": [],
        "rejected": [],
        "rejected_count": len(rejected or []),
        "note": "",
    }
    if subj.get("ok") and items:
        M._attach_labels(conn, side, items)
        ids = [M.it_target(it) for it in items]
        notes = M.get_notes(conn, side, subject_id, ids)
        for it in items:
            n = notes.get(M.it_target(it))
            if n:
                it["cached_reason"] = {
                    "reason": n.get("reason"), "risks": n.get("risks"),
                    "action": n.get("action"), "confidence": n.get("confidence"),
                    "model": n.get("model"), "created_at": n.get("created_at"),
                }
        out["items"] = _mask_person_salary(actor, items)
    if rejected:
        out["rejected"] = _mask_person_salary(actor, [
            {"person_id": r.get("person_id"), "name": r.get("name"),
             "reason": r.get("reason")} for r in rejected[:20]
        ])
    if not subj.get("ok"):
        out["note"] = subj.get("label") or "主体当前不可用，不推荐"
    elif not items:
        out["note"] = ("没有达到门槛的候选（或候选均已入项）；"
                       "不代表库里没人，可能是条件较窄或状态不合适。")
    if not A.has_perm(actor, "view_salary"):
        out["salary_masked"] = True
    return out


def match_for_project(conn, actor, project_id, limit=10):
    pid = _clamp_int(project_id, 1, 10 ** 9, 0)
    pr = B.get_project(conn, pid)
    if not pr:
        raise ValueError(f"项目 project_id={pid} 不存在")
    if not _project_visible(conn, actor, pr):
        raise PermissionError("当前 MCP 账号无权查看该项目（不在数据范围内）")
    return _match(conn, actor, "project2person", pid, limit)


def match_for_talent(conn, actor, person_id, limit=10):
    pid = _clamp_int(person_id, 1, 10 ** 9, 0)
    p = B.get_person(conn, actor, pid)
    if not p:
        raise ValueError(f"人才 person_id={pid} 不存在或已删除")
    if not _person_visible(conn, actor, p):
        raise PermissionError("当前 MCP 账号无权查看该人才（不在数据范围内）")
    return _match(conn, actor, "person2project", pid, limit)


# ============================================================
# 9/10. 企业
# ============================================================

def _company_where(keyword, industry, params):
    conds = ["1=1"]
    if isinstance(keyword, str) and keyword.strip():
        kw = f"%{keyword.strip()}%"
        conds.append("(c.name ILIKE %s OR c.short_name ILIKE %s)")
        params += [kw, kw]
    if isinstance(industry, str) and industry.strip():
        conds.append("c.industry ILIKE %s")
        params.append(f"%{industry.strip()}%")
    return " AND ".join(conds)


def search_companies(conn, actor, keyword="", industry="", page=1, limit=20):
    page = max(1, _clamp_int(page, 1, 100000, 1))
    limit = _clamp_int(limit, 1, 50, 20)
    params = []
    where = _company_where(keyword, industry, params)
    total = q(conn, f"SELECT count(*) AS n FROM companies c WHERE {where}",
              params, one=True)["n"]
    rows = q(conn, f"""
        SELECT c.id, c.name, c.short_name, c.industry, c.scale, c.is_client,
               c.parent_id, p.name AS parent_name,
               (SELECT count(*) FROM persons x
                WHERE x.current_company_id = c.id AND x.deleted_at IS NULL) AS person_count,
               (SELECT count(*) FROM company_competitors cc
                WHERE cc.company_id = c.id) AS competitor_count,
               EXISTS (SELECT 1 FROM company_profiles cp
                       WHERE cp.company_id = c.id) AS has_profile
        FROM companies c
        LEFT JOIN companies p ON p.id = c.parent_id
        WHERE {where}
        ORDER BY person_count DESC, c.id
        LIMIT %s OFFSET %s
    """, params + [limit, (page - 1) * limit])
    return {"ok": True, "total": int(total), "page": page, "limit": limit,
            "companies": rows}


def get_company(conn, actor, company_id):
    cid = _clamp_int(company_id, 1, 10 ** 9, 0)
    co = B.get_company(conn, cid)
    if not co:
        raise ValueError(f"企业 company_id={cid} 不存在")
    profile = q(conn, "SELECT * FROM company_profiles WHERE company_id=%s",
                (cid,), one=True)
    competitors = q(conn, """
        SELECT cc.competitor_id AS id, c.name, c.short_name, c.industry,
               cc.note, cc.created_at
        FROM company_competitors cc
        JOIN companies c ON c.id = cc.competitor_id
        WHERE cc.company_id=%s
        ORDER BY c.name
    """, (cid,))
    org = B.get_org_tree(conn, cid)
    people = q(conn, """
        SELECT p.id, p.name, p.current_title, p.city, p.job_status,
               p.years_exp, p.updated_at
        FROM persons p
        WHERE p.current_company_id=%s AND p.deleted_at IS NULL
        ORDER BY p.id LIMIT 50
    """, (cid,))
    alumni_count = q(conn, """
        SELECT count(DISTINCT e.person_id) AS n
        FROM person_experiences e JOIN persons p ON p.id = e.person_id
        WHERE e.company_id=%s AND p.deleted_at IS NULL
    """, (cid,), one=True)["n"]
    return {
        "ok": True,
        "company": co,
        "profile": profile,
        "competitors": competitors,
        "org_units": org,
        "people_now_count": len(people),
        "people_now": people,
        "alumni_count": int(alumni_count),
    }


# ============================================================
# 11. 寻访路径
# ============================================================

def sourcing_path(conn, actor, project_id, min_score=25, limit_per_company=8):
    pid = _clamp_int(project_id, 1, 10 ** 9, 0)
    pr = B.get_project(conn, pid)
    if not pr:
        raise ValueError(f"项目 project_id={pid} 不存在")
    if not _project_visible(conn, actor, pr):
        raise PermissionError("当前 MCP 账号无权查看该项目（不在数据范围内）")
    res = S.sourcing_path(
        conn, pid, actor=actor,
        min_score=_clamp_int(min_score, 0, 100, 25),
        limit_per_company=_clamp_int(limit_per_company, 1, 15, 8),
    )
    if res is None:
        raise ValueError(f"项目 project_id={pid} 不存在或无法推导寻访路径")
    res = _mask_person_salary(actor, res)
    out = {"ok": True}
    out.update(res)
    return out


# ============================================================
# 12. 关系图谱
# ============================================================

def get_relations(conn, actor, company_id=None, person_id=None,
                  min_strength="weak", limit=30):
    if (company_id is None) == (person_id is None):
        raise ValueError("company_id 与 person_id 必须二选一")
    if min_strength not in ("weak", "medium", "strong"):
        min_strength = "weak"
    limit = _clamp_int(limit, 1, 50, 30)
    scope_clause, scope_params = _scope_clause(actor, "p")
    focus_pid = None

    if company_id is not None:
        cid = _clamp_int(company_id, 1, 10 ** 9, 0)
        if not B.get_company(conn, cid):
            raise ValueError(f"企业 company_id={cid} 不存在")
        pids = [r["id"] for r in q(conn, f"""
            SELECT DISTINCT p.id FROM persons p
            WHERE p.deleted_at IS NULL AND p.merged_into IS NULL
              AND {scope_clause}
              AND (p.current_company_id = %s OR EXISTS (
                    SELECT 1 FROM person_experiences e
                    WHERE e.person_id = p.id AND e.company_id = %s))
        """, scope_params + [cid, cid])]
        scope_desc = {"by": "company", "company_id": cid}
    else:
        pid = _clamp_int(person_id, 1, 10 ** 9, 0)
        p = B.get_person(conn, actor, pid)
        if not p:
            raise ValueError(f"人才 person_id={pid} 不存在或已删除")
        if not _person_visible(conn, actor, p):
            raise PermissionError("当前 MCP 账号无权查看该人才（不在数据范围内）")
        co_rows = q(conn, """
            SELECT DISTINCT company_id FROM person_experiences
            WHERE person_id=%s AND company_id IS NOT NULL
        """, (pid,))
        co_ids = [r["company_id"] for r in co_rows]
        if p.get("current_company_id") and p["current_company_id"] not in co_ids:
            co_ids.append(p["current_company_id"])
        if not co_ids:
            pids = [pid]
        else:
            pids = [r["id"] for r in q(conn, f"""
                SELECT DISTINCT p.id FROM persons p
                WHERE p.deleted_at IS NULL AND p.merged_into IS NULL
                  AND {scope_clause}
                  AND (p.id = %s OR p.current_company_id = ANY(%s)
                       OR EXISTS (SELECT 1 FROM person_experiences e
                                  WHERE e.person_id = p.id
                                    AND e.company_id = ANY(%s)))
            """, scope_params + [pid, co_ids, co_ids])]
        focus_pid = pid
        scope_desc = {"by": "person", "person_id": pid}

    if len(pids) < 2:
        return {"ok": True, "scope": scope_desc, "min_strength": min_strength,
                "stats": {"persons": len(pids), "companies": 0, "teammates": 0,
                          "peers": 0, "flows": 0, "computable": False},
                "people": [], "companies": [], "teammates": [], "peers": [],
                "flows": [], "note": "范围内少于 2 人，无法形成可计算的关系。"}

    rel = R.compute_relations(conn, person_ids=pids, min_strength=min_strength)
    teammates = rel.get("teammates") or []
    peers = rel.get("peers") or []
    flows = rel.get("flows") or []
    if focus_pid is not None:
        teammates = [x for x in teammates
                     if x.get("a") == focus_pid or x.get("b") == focus_pid]
        peers = [x for x in peers
                 if x.get("a") == focus_pid or x.get("b") == focus_pid]
    stats = dict(rel.get("stats") or {})
    stats.update({"teammates_returned": min(len(teammates), limit),
                  "peers_returned": min(len(peers), limit),
                  "flows_returned": min(len(flows), limit)})
    people = list((rel.get("people") or {}).values())
    companies = list((rel.get("companies") or {}).values())
    return {
        "ok": True,
        "scope": scope_desc,
        "min_strength": min_strength,
        "stats": stats,
        "people": people[:100],
        "companies": companies[:100],
        "teammates": teammates[:limit],
        "peers": peers[:limit],
        "flows": flows[:limit],
        "truncated": any(len(x) > limit for x in (teammates, peers, flows)),
        "note": ("共事强度只表示同公司时间重叠，不等于「他们认识」，请人工判断。"
                 if teammates else "范围内没有达到强度门槛的共事关系。"),
    }
