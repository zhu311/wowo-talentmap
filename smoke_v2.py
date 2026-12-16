#!/usr/bin/env python3
"""全站页面冒烟：登录后逐个访问所有页面，断言不出现 500。

为什么单独做这一层：单元测试保证逻辑对，页面验证保证某个功能对，
但改一处代码可能把别的页面弄挂（比如动了 _map_people_scope 影响了
数据范围函数）。冒烟跑一遍全部页面，成本低、覆盖广。

走 HTTPS + 临时管理员：Cookie 带 Secure，HTTP 下客户端不会保存。
"""
import http.cookiejar
import os
import ssl
import sys
import urllib.error
import urllib.parse
import urllib.request

# 脚本里导 core 是为了复用它算密码哈希，不重复实现一遍。
# 默认从环境变量找应用目录，找不到再退回脚本自身所在目录。
sys.path.insert(0, os.environ.get("TM_APP_DIR")
                or os.path.dirname(os.path.abspath(__file__)))
import psycopg2
import core

BASE = os.environ.get("TM_BASE", "https://127.0.0.1")
DSN = os.environ.get("TM_DB_DSN", "")
USER = os.environ.get("TM_TEST_USER", "e2e_smoke")
PWD = os.environ.get("TM_TEST_PWD", "E2eSmoke2026x")

import re

PAGES = [
    "/", "/talent", "/talent/new", "/projects", "/projects/new",
    "/clients", "/clients/new", "/mapping", "/mapping?view=teammates",
    "/mapping?view=peers", "/mapping?view=flows",
    "/company-profiles", "/reports", "/settings", "/dicts", "/audit",
    "/password",
]


def db(sql, args=(), one=False):
    c = psycopg2.connect(DSN)
    cur = c.cursor()
    cur.execute(sql, args)
    rows = cur.fetchall() if cur.description else None
    c.commit()
    c.close()
    return (rows[0] if rows else None) if one else rows


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


CTX = ssl.create_default_context()
CTX.check_hostname = False
CTX.verify_mode = ssl.CERT_NONE


def main():
    rid = db("SELECT id FROM roles WHERE code='admin'", one=True)[0]
    h, salt = core.hash_password(PWD)
    row = db("SELECT id FROM users WHERE username=%s", (USER,), one=True)
    if row:
        db("""UPDATE users SET password_hash=%s, password_salt=%s, role_id=%s,
                     is_active=true, must_change_pwd=false,
                     failed_logins=0, locked_until=NULL WHERE id=%s""",
           (h, salt, rid, row[0]))
        uid = row[0]
    else:
        db("""INSERT INTO users (username, display_name, password_hash,
                                password_salt, role_id, is_active, must_change_pwd)
              VALUES (%s,%s,%s,%s,%s,true,false)""",
           (USER, "E2E Smoke", h, salt, rid))
        uid = db("SELECT id FROM users WHERE username=%s", (USER,), one=True)[0]

    fails = []
    try:
        cj = http.cookiejar.CookieJar()
        op = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(cj),
            urllib.request.HTTPSHandler(context=CTX),
            NoRedirect())
        # NoRedirect 拦截 3xx 的方式是抛 HTTPError（urllib 的内部约定），
        # 所以登录成功要按异常分支处理，不能只看返回值。
        try:
            r = op.open(BASE + "/login", data=urllib.parse.urlencode(
                {"username": USER, "password": PWD}).encode())
            code = r.status
        except urllib.error.HTTPError as e:
            code = e.code
        if code not in (301, 302, 303):
            print(f"登录失败 status={code}")
            return 1

        for p in PAGES:
            try:
                resp = op.open(BASE + p, timeout=40)
                code = resp.status
                body = resp.read().decode("utf-8", "replace")
            except urllib.error.HTTPError as e:
                code = e.code
                body = e.read().decode("utf-8", "replace")
            ok = code == 200 and "Traceback" not in body \
                and "Internal Server Error" not in body
            print(f"  [{'PASS' if ok else 'FAIL'}] {code} {p}")
            if not ok:
                fails.append((p, code))
                # 把错误摘要打出来，不然只看到 500 不知道哪行
                m = re.search(r"(Traceback[\s\S]{0,600})", body)
                if m:
                    print("       " + m.group(1).replace("\n", "\n       ")[:600])
    finally:
        db("UPDATE users SET is_active=false WHERE id=%s", (uid,))

    print()
    print(f"{len(PAGES) - len(fails)}/{len(PAGES)} 通过")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
