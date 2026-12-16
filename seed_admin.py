#!/usr/bin/env python3
"""初始化角色与管理员账号（幂等，可重复执行）

用法：
    TM_DB_DSN=... TM_ADMIN_PWD='...' python3 seed_admin.py

管理员初始密码必须由环境变量 TM_ADMIN_PWD 提供，**没有内置默认值**。
原因：默认值一旦写进代码，随仓库公开就意味着所有人都知道这个部署的
初始口令；而「首次登录强制改密」并不能兜底——它只在你真的实现了改密
功能、且改密前拦住其他所有请求时才成立。宁可让脚本在这里失败，也不要
留下一个人人皆知的口令。
"""
import os
import re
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


MIN_PWD_LEN = 12


def read_admin_pwd():
    """读取并校验管理员初始密码。返回 (pwd, err)。"""
    pwd = os.environ.get("TM_ADMIN_PWD") or ""
    if not pwd:
        return None, (
            "未设置 TM_ADMIN_PWD。请先指定管理员初始密码，例如：\n"
            "    TM_ADMIN_PWD='一个足够长的强密码' python3 seed_admin.py\n"
            "（本项目不提供默认口令，避免默认密码随源码一起泄露）"
        )
    if len(pwd) < MIN_PWD_LEN:
        return None, f"TM_ADMIN_PWD 太短（{len(pwd)} 位），至少 {MIN_PWD_LEN} 位。"
    if not re.search(r"[A-Za-z]", pwd) or not re.search(r"\d", pwd):
        return None, "TM_ADMIN_PWD 需同时包含字母和数字。"
    return pwd, None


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
            pwd, err = read_admin_pwd()
            if err:
                conn.rollback()
                print(f"失败：{err}")
                return 1
            h, s = core.hash_password(pwd)
            row = q(conn, """INSERT INTO users
                (username, display_name, password_hash, password_salt,
                 role_id, is_active, must_change_pwd)
                VALUES ('admin','管理员',%s,%s,%s,TRUE,FALSE) RETURNING id""",
                    (h, s, admin_role), one=True)
            # 密码由部署者自己设定，已满足强度要求，不再强制改密；
            # 若强行置 must_change_pwd=TRUE 而系统没有改密入口，账号会被永久卡死。
            print(f"管理员已创建：admin（id={row['id']}）。"
                  f"密码为你设置的 TM_ADMIN_PWD，请妥善保存。")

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
