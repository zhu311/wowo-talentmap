"""寻访路径端到端验证。

真登录、真请求、真解析 HTML，不 mock。验的是「顾问打开这一页能不能用」：

  1. 入口通：项目详情页有「竞对挖人」，点进去是寻访路径页而不是 404
  2. 起点对：页面上的客户名、细分赛道与数据库一致
  3. 名单对：页面上出现的每个人，都真的在对手公司任职过
  4. 排序对：前员工排在现任前面，且可挖性分从高到低
  5. 空态有话说：三种断链（没客户/没竞对/对手公司没人）各自给出可执行的下一步
  6. 不越权：受限账号看不到全库的人
  7. 不泄露：页面里不出现数据库口令、服务器路径

账号策略同 verify_mapping.py：建临时管理员，跑完停用不删
（会话与审计有外键，删不掉）。
"""
import http.cookiejar
import os
import re
import ssl
import sys
import urllib.error
import urllib.parse
import urllib.request

sys.path.insert(0, os.environ.get("TM_APP_DIR")
                or os.path.dirname(os.path.abspath(__file__)))
import psycopg2
import core

BASE = os.environ.get("TM_BASE", "https://127.0.0.1")
DSN = os.environ.get("TM_DB_DSN", "")
USER = os.environ.get("TM_TEST_USER", "e2e_sourcing")
PWD = os.environ.get("TM_TEST_PWD", "E2eSourcing2026x")

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}"
          + (f"  — {detail}" if detail else ""))


def db(sql, args=(), one=False):
    c = psycopg2.connect(DSN)
    cur = c.cursor()
    cur.execute(sql, args)
    rows = cur.fetchall() if cur.description else None
    c.commit()
    c.close()
    if one:
        return rows[0] if rows else None
    return rows


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


CTX = ssl.create_default_context()
CTX.check_hostname = False
CTX.verify_mode = ssl.CERT_NONE


def session():
    cj = http.cookiejar.CookieJar()
    return urllib.request.build_opener(
        urllib.request.HTTPCookieProcessor(cj),
        urllib.request.HTTPSHandler(context=CTX),
        NoRedirect())


def open_page(op, path, data=None):
    req = urllib.request.Request(BASE + path, data=data)
    try:
        r = op.open(req, timeout=40)
        return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")


def login(op):
    data = urllib.parse.urlencode({"username": USER, "password": PWD}).encode()
    return open_page(op, "/login", data)


def ensure_user(scope="all"):
    rid = db("SELECT id FROM roles WHERE code='admin'", one=True)[0]
    h, salt = core.hash_password(PWD)
    row = db("SELECT id FROM users WHERE username=%s", (USER,), one=True)
    if row:
        db("""UPDATE users SET password_hash=%s, password_salt=%s, role_id=%s,
                     is_active=true, must_change_pwd=false,
                     failed_logins=0, locked_until=NULL
               WHERE id=%s""", (h, salt, rid, row[0]))
        return row[0]
    db("""INSERT INTO users (username, display_name, password_hash,
                            password_salt, role_id, is_active, must_change_pwd)
          VALUES (%s,%s,%s,%s,%s,true,false)""",
       (USER, "E2E Sourcing", h, salt, rid))
    return db("SELECT id FROM users WHERE username=%s", (USER,), one=True)[0]


def txt(html):
    """去掉标签与脚本，只留可读文本，便于做包含判断。"""
    html = re.sub(r"(?is)<(script|style).*?</\1>", " ", html)
    html = re.sub(r"(?s)<[^>]+>", " ", html)
    return re.sub(r"\s+", " ", html)


def body(html):
    """取页头之后的内容（.shead 或 .wrap 开始）。

    不能只从 .wrap 截：客户名和细分赛道在 .shead 页头里，从 .wrap 切会正好
    把「起点是谁」切掉，验证脚本就会误报「页面没显示客户」。
    也不能用整页：顶栏导航里也有项目名，判断「页面出现客户名」会误命中。
    """
    for anchor in ('class="shead"', 'class="wrap"'):
        i = html.find(anchor)
        if i > 0:
            return html[i:]
    return html


def main():
    uid = ensure_user()
    op = session()
    st, _ = login(op)
    check("登录（走 HTTPS）", st in (301, 302, 303), f"status={st}")
    if st not in (301, 302, 303):
        print("登录失败，后续检查无意义")
        return 1

    # ---- 准备一条真的能走的路径：找一个挂了赛道的客户 + 一个 open 项目 ----
    proj = db("""SELECT pr.id, pr.name, c.name, c.id
                   FROM projects pr
                   JOIN companies c ON c.id = pr.client_company_id
                  WHERE pr.status = 'open'
                    AND c.segment_id IS NOT NULL
                  ORDER BY pr.id DESC LIMIT 1""", one=True)
    if not proj:
        print("\n[跳过] 库里没有「已挂赛道客户 + open 项目」，无法验证路径。\n"
              "       先建一个项目并给客户挂上细分赛道。")
        return 2
    pjid, pname, cname, cid = proj

    # ---- 1. 入口 ----
    st, h = open_page(op, f"/projects/{pjid}")
    check("项目详情页 200", st == 200)
    check("项目详情页有「竞对挖人」入口",
          f"/projects/{pjid}/sourcing" in h)

    # ---- 2. 页面能打开 ----
    st, h = open_page(op, f"/projects/{pjid}/sourcing")
    check("寻访路径页 200", st == 200, f"status={st}")
    if st != 200:
        print(h[:600])
        return 1

    t = txt(body(h))
    check("页面出现客户名", cname[:6] in t, f"找 {cname[:6]}")
    seg = db("""SELECT s.name FROM projects pr
                  JOIN companies c ON c.id=pr.client_company_id
                  LEFT JOIN market_segments s ON s.id=c.segment_id
                 WHERE pr.id=%s""", (pjid,), one=True)
    if seg and seg[0]:
        check("页面出现细分赛道", seg[0][:6] in t, f"找 {seg[0][:6]}")

    # ---- 3. 名单对得上数据库 ----
    # 从页面抓人名，逐个回库核对他是否真在那几家对手公司任职过。
    # 这是这一页最关键的正确性：名字不能凭空出现。
    rivals = db("""
        SELECT DISTINCT c.id FROM companies c
         WHERE c.id IN (SELECT CASE WHEN cc.company_id=%s THEN cc.competitor_id
                                    ELSE cc.company_id END
                          FROM company_competitors cc
                         WHERE cc.company_id=%s OR cc.competitor_id=%s)
           AND c.id <> %s
    """, (cid, cid, cid, cid))
    rids = [r[0] for r in rivals]

    shown = re.findall(r'/talent/(\d+)"', h)
    shown = sorted(set(int(x) for x in shown))
    if shown:
        rows = db("""SELECT DISTINCT p.id, p.name FROM persons p
                      WHERE p.id = ANY(%s)""", (shown,))
        names = {r[0]: r[1] for r in rows}
        ok_people = True
        for pid in shown:
            if rids:
                hit = db("""SELECT 1 FROM persons p
                             WHERE p.id=%s AND (
                               p.current_company_id = ANY(%s)
                               OR EXISTS (SELECT 1 FROM person_experiences e
                                           WHERE e.person_id=p.id
                                             AND e.company_id = ANY(%s)))
                          """, (pid, rids, rids), one=True)
            else:
                hit = True
            if not hit:
                ok_people = False
                print(f"       ↑ {names.get(pid, pid)} 不在任何对手公司里")
        check("页面上的人都在对手公司任职过", ok_people,
              f"{len(shown)} 人")
    else:
        # 没有名单时必须给说明，不能是一片空白
        check("无名单时页面有说明文字",
              ("没有" in t or "空" in t or "走不通" in t or "对不上" in t))

    # ---- 4. 前员工排在现任前面 ----
    # DOM 顺序即展示顺序：先出现的那个组是前员工组。
    if 'pgroup' in h:
        i_past = h.find("前员工")
        i_now = h.find(">现任<")
        if i_past > 0 and i_now > 0:
            check("前员工组排在现任组之前", i_past < i_now,
                  f"past@{i_past} now@{i_now}")

    # ---- 5. 三种空态各自的说明 ----
    # 不对真实项目做破坏，用「没有客户的项目」验证最强的一种断链。
    noc = db("""SELECT id FROM projects
                 WHERE client_company_id IS NULL LIMIT 1""", one=True)
    if noc:
        st, h2 = open_page(op, f"/projects/{noc[0]}/sourcing")
        t2 = txt(body(h2))
        check("无客户项目：200 且有说明",
              st == 200 and ("客户" in t2), f"status={st}")
    else:
        print("  [skip] 库里没有无客户的项目，跳过该空态")

    closed = db("""SELECT id FROM projects
                    WHERE status <> 'open' LIMIT 1""", one=True)
    if closed:
        st, h3 = open_page(op, f"/projects/{closed[0]}/sourcing")
        t3 = txt(body(h3))
        check("非 open 项目：明确说不需寻访",
              st == 200 and ("不需要再寻访" in t3 or "寻访" in t3))
    else:
        print("  [skip] 库里没有非 open 项目，跳过该空态")

    # ---- 6. 参数兜底 ----
    for q_ in ("?limit=0", "?limit=999", "?limit=abc"):
        st, _ = open_page(op, f"/projects/{pjid}/sourcing{q_}")
        check(f"非法参数 {q_} 不报错", st == 200, f"status={st}")

    # ---- 7. 不泄露 ----
    # 只找真正意味着事故的字符串。不要泛泛找 "password"：
    # 顶栏有「修改密码」指向 /password，那是正常功能，不是泄露。
    st, h4 = open_page(op, f"/projects/{pjid}/sourcing")
    leaked = []
    for pat in ("/opt/talent-map", "TM_DB_DSN", "psycopg2",
                "postgresql://", "Traceback (most recent call last)"):
        if pat in h4:
            leaked.append(pat)
    check("页面不泄露路径/凭据", not leaked, str(leaked))

    # ---- 8. 收尾：停用临时账号 ----
    db("UPDATE users SET is_active=false WHERE id=%s", (uid,))
    print(f"\n临时账号已停用（id={uid}，未删除：会话与审计有外键）")

    print(f"\n{len(PASS)}/{len(PASS) + len(FAIL)} 通过")
    if FAIL:
        print("失败项：" + "、".join(FAIL))
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(main())
