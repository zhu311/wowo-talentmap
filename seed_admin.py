#!/usr/bin/env python3
"""初始化角色与管理员账号（幂等，可重复执行）

用法：
    TM_DB_DSN=... python3 seed_admin.py
首次登录密码取环境变量 TM_ADMIN_PWD，未设置则用内置默认值。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import core
from core import q

ROLES = [
    # code, name, data_scope, can_edit, can_view_salary, can_view_contact,
    # can_export, can_approve_export, can_manage_users, can_view_audit,
    # can_manage_dicts
    ("admin",    "系统管理员", "all",   True,  True,  True,  True,  True,  True,  True,  True),
    ("manager",  "团队主管",   "team",  True,  True,  True,  True,  True,  False, True,  False),
    ("consultant", "顾问",     "own",   True,  True,  True,  True,  False, False, False, False),
    ("researcher", "寻访员",   "own",   True,  False, True,  False, False, False, False, False),
    ("viewer",   "只读",       "all",   False, False, False, False, False, False, False, False),
]


def main():
    conn = core.get_conn()
    try:
        for (code, name, scope, edit, sal, contact, exp, appr, musers,
             audit, mdicts) in ROLES:
            q(conn, """
                INSERT INTO roles (code, name, data_scope, can_edit,
                    can_view_salary, can_view_contact, can_export,
                    can_approve_export, can_manage_users, can_view_audit,
                    can_manage_dicts)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                ON CONFLICT (code) DO UPDATE SET
                    name=EXCLUDED.name, data_scope=EXCLUDED.data_scope,
                    can_edit=EXCLUDED.can_edit,
                    can_view_salary=EXCLUDED.can_view_salary,
                    can_view_contact=EXCLUDED.can_view_contact,
                    can_export=EXCLUDED.can_export,
                    can_approve_export=EXCLUDED.can_approve_export,
                    can_manage_users=EXCLUDED.can_manage_users,
                    can_view_audit=EXCLUDED.can_view_audit,
                    can_manage_dicts=EXCLUDED.can_manage_dicts
            """, (code, name, scope, edit, sal, contact, exp, appr, musers,
                  audit, mdicts))
        print(f"角色就绪：{[r[0] for r in ROLES]}")

        admin_role = q(conn, "SELECT id FROM roles WHERE code='admin'", one=True)["id"]
        exist = q(conn, "SELECT id FROM users WHERE username='admin'", one=True)
        if exist:
            print(f"管理员已存在（id={exist['id']}），跳过")
        else:
            pwd = os.environ.get("TM_ADMIN_PWD", "请通过TM_ADMIN_PWD环境变量设置")
            h, s = core.hash_password(pwd)
            row = q(conn, """INSERT INTO users
                (username, display_name, password_hash, password_salt,
                 role_id, is_active, must_change_pwd)
                VALUES ('admin','管理员',%s,%s,%s,TRUE,TRUE) RETURNING id""",
                    (h, s, admin_role), one=True)
            print(f"管理员已创建：admin / {pwd}（id={row['id']}，首次登录需改密）")

        conn.commit()
        return 0
    except Exception as e:
        conn.rollback()
        print(f"失败：{e}")
        return 1
    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main())
