"""人才地图 v2 · 认证、会话、RBAC

与 v1 的差别：
  · v2 roles 用布尔列（can_edit / can_view_contact / can_view_salary …）+ data_scope
  · v2 users 没有 last_login_ip 列
  · sessions 表结构兼容，直接复用

对外统一产出 actor dict：
    {"id", "username", "display_name", "role_code", "role_name",
     "data_scope", "team_id", "perms": {...}}
bizv2 / 模板都只认这个结构。
"""
import secrets

import core
from core import q

SESSION_HOURS = 12
MAX_FAILED = 5
LOCK_MINUTES = 15

# v2 roles 的布尔列 → 内部 perm 名
ROLE_COLS = {
    "can_edit": "edit",
    "can_manage_users": "manage_users",
    "can_manage_dicts": "manage_dicts",
    "can_view_audit": "view_audit",
    "can_view_contact": "view_contact",
    "can_view_salary": "view_salary",
    "can_export": "export",
    "can_approve_export": "approve_export",
}

USER_SQL = f"""
    SELECT u.*, r.code AS role_code, r.name AS role_name,
           r.data_scope, {', '.join('r.' + c for c in ROLE_COLS)}
    FROM users u JOIN roles r ON r.id = u.role_id
"""


def audit_login(conn, user_id, username, action, ip=None, ua=None, detail=None):
    """登录相关审计（v2 列名）"""
    import json
    q(conn, """INSERT INTO audit_logs
                  (user_id, username, action, ip_address, user_agent, detail)
               VALUES (%s,%s,%s,%s,%s,%s)""",
      (user_id, username, action, ip, ua,
       json.dumps(detail, ensure_ascii=False) if detail else None))


def _public_user(u):
    if not u:
        return None
    perms = {name: bool(u.get(col)) for col, name in ROLE_COLS.items()}
    # data_scope=all 视同 view_all，模板与 bizv2 都按这个判断
    perms["view_all"] = (u.get("data_scope") or "own") == "all"
    return {
        "id": u["id"],
        "username": u["username"],
        "display_name": u["display_name"] or u["username"],
        "role_code": u["role_code"],
        "role_name": u["role_name"],
        "data_scope": u.get("data_scope") or "own",
        "team_id": u.get("team_id"),
        "perms": perms,
        "must_change_pwd": u.get("must_change_pwd", False),
        # 账号级 MCP 权限（设置页「账号」里由 admin 单独开关；与角色权限正交）
        "can_mcp": bool(u.get("can_mcp")),
    }


def login(conn, username, password, ip=None, ua=None):
    """返回 (ok, message, token, actor)"""
    u = q(conn, USER_SQL + " WHERE u.username=%s", (username,), one=True)
    if not u:
        audit_login(conn, None, username, "login_failed", ip, ua,
                    {"reason": "user_not_found"})
        return False, "用户名或密码错误", None, None

    if not u["is_active"]:
        audit_login(conn, u["id"], username, "login_failed", ip, ua,
                    {"reason": "inactive"})
        return False, "账号已停用，请联系管理员", None, None

    if u["locked_until"] and u["locked_until"] > core.now_utc():
        audit_login(conn, u["id"], username, "login_failed", ip, ua,
                    {"reason": "locked"})
        return False, "账号已锁定，请稍后再试", None, None

    if not core.verify_password(password, u["password_hash"], u["password_salt"]):
        failed = (u["failed_logins"] or 0) + 1
        if failed >= MAX_FAILED:
            q(conn, """UPDATE users SET failed_logins=%s,
                       locked_until=now() + (%s || ' minutes')::interval
                       WHERE id=%s""", (failed, LOCK_MINUTES, u["id"]))
            audit_login(conn, u["id"], username, "account_locked", ip, ua,
                        {"failed": failed})
            return False, f"密码错误过多，账号已锁定 {LOCK_MINUTES} 分钟", None, None
        q(conn, "UPDATE users SET failed_logins=%s WHERE id=%s", (failed, u["id"]))
        audit_login(conn, u["id"], username, "login_failed", ip, ua,
                    {"reason": "bad_password", "failed": failed})
        return False, "用户名或密码错误", None, None

    token = core.new_session_token()
    q(conn, """INSERT INTO sessions (token_hash, user_id, ip_address,
               user_agent, expires_at)
               VALUES (%s,%s,%s,%s, now() + (%s || ' hours')::interval)""",
      (core.hash_token(token), u["id"], ip, ua, SESSION_HOURS))
    q(conn, """UPDATE users SET failed_logins=0, locked_until=NULL,
               last_login_at=now() WHERE id=%s""", (u["id"],))
    audit_login(conn, u["id"], username, "login", ip, ua)

    return True, "登录成功", token, _public_user(u)


def logout(conn, token, ip=None, ua=None):
    h = core.hash_token(token)
    s = q(conn, "SELECT user_id FROM sessions WHERE token_hash=%s", (h,), one=True)
    if s:
        q(conn, "UPDATE sessions SET revoked_at=now() WHERE token_hash=%s", (h,))
        audit_login(conn, s["user_id"], None, "logout", ip, ua)


def get_user_by_token(conn, token):
    if not token:
        return None
    u = q(conn, USER_SQL + """
        JOIN sessions s ON s.user_id = u.id
        WHERE s.token_hash=%s
          AND s.revoked_at IS NULL
          AND s.expires_at > now()
          AND u.is_active = TRUE
    """, (core.hash_token(token),), one=True)
    if not u:
        return None
    actor = _public_user(u)
    # 记下当前会话的 token 哈希：改密时要用它把「其他会话」踢掉、
    # 同时留住当前这条，否则用户改完密码自己也被登出。
    actor["_token"] = token
    return actor


def has_perm(actor, perm):
    return bool(actor and (actor.get("perms") or {}).get(perm))


MIN_PWD_LEN = 12


def check_pwd_strength(pwd):
    """校验新密码强度。返回错误文案，通过则返回 None。"""
    if not pwd:
        return "请输入新密码"
    if len(pwd) < MIN_PWD_LEN:
        return f"新密码至少 {MIN_PWD_LEN} 位"
    if not any(c.isalpha() for c in pwd) or not any(c.isdigit() for c in pwd):
        return "新密码需同时包含字母和数字"
    if pwd.isdigit() or pwd.isalpha():
        return "新密码不能是纯数字或纯字母"
    return None


def change_password(conn, actor, old_pwd, new_pwd, confirm=None,
                    ip=None, ua=None):
    """修改当前登录用户自己的密码。

    返回 (ok, message)。成功后：
      · 清掉 must_change_pwd
      · **吊销该用户其他所有会话**——密码变了，之前在别的设备上
        登着的会话就不该继续有效，否则改密等于没改
      · 保留当前这条会话，避免刚改完就被踢回登录页
    """
    if confirm is not None and new_pwd != confirm:
        return False, "两次输入的新密码不一致"

    err = check_pwd_strength(new_pwd)
    if err:
        return False, err

    u = q(conn, "SELECT id, password_hash, password_salt FROM users WHERE id=%s",
          (actor["id"],), one=True)
    if not u:
        return False, "账号不存在"

    if not core.verify_password(old_pwd or "", u["password_hash"], u["password_salt"]):
        audit_login(conn, u["id"], actor["username"], "pwd_change_failed",
                    ip, ua, {"reason": "bad_old_password"})
        return False, "原密码不正确"

    if core.verify_password(new_pwd, u["password_hash"], u["password_salt"]):
        return False, "新密码不能与原密码相同"

    h, s = core.hash_password(new_pwd)
    q(conn, """UPDATE users SET password_hash=%s, password_salt=%s,
               must_change_pwd=FALSE, failed_logins=0, locked_until=NULL
               WHERE id=%s""", (h, s, u["id"]))
    q(conn, """UPDATE sessions SET revoked_at=now()
               WHERE user_id=%s AND revoked_at IS NULL
                 AND token_hash IS DISTINCT FROM %s""",
      (u["id"], core.hash_token(actor.get("_token") or "")))
    audit_login(conn, u["id"], actor["username"], "pwd_changed", ip, ua)
    return True, "密码已更新，其他设备上的登录已失效"


def require_perm(actor, perm):
    if not has_perm(actor, perm):
        raise PermissionError(f"缺少权限：{perm}")


def list_roles(conn):
    return q(conn, """SELECT id, code, name, data_scope, can_edit,
                             can_manage_users, can_view_audit, can_view_contact,
                             can_view_salary, can_export, can_approve_export
                      FROM roles ORDER BY id""")


def list_users(conn):
    return q(conn, """
        SELECT u.id, u.username, u.display_name, u.is_active, u.role_id,
               u.team_id, u.last_login_at, u.must_change_pwd, u.can_mcp,
               r.name AS role_name, r.code AS role_code, t.name AS team_name
        FROM users u
        LEFT JOIN roles r ON r.id = u.role_id
        LEFT JOIN teams t ON t.id = u.team_id
        ORDER BY u.id
    """)
