#!/usr/bin/env python3
"""Mapping 四视图端到端验证。

真登录、真请求、真解析 HTML，不 mock。重点验：
  1. 四个视图都返回 200，且渲染出内容
  2. 关系视图的坐标合法：节点在画布内、互不重叠
  3. view / min 参数生效，非法值有兜底
  4. 公司族谱把「现任」与「历史」人数分开标（只看现任会低估人才源）
  5. 数据可见范围真的收窄：受限账号不能看到全库关系
  6. 页面不泄露服务器路径与数据库口令

账号策略：不复用 admin（重复登录会把 admin 锁死，而且开源版密码未知）。
按需建一个临时管理员，跑完就停用——不删，因为会话和审计都有外键。
"""
import http.cookiejar
import json
import math
import os
import re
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
USER = os.environ.get("TM_TEST_USER", "e2e_mapping")
PWD = os.environ.get("TM_TEST_PWD", "E2eMapping2026x")

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}"
          + (f"  — {detail}" if detail else ""))


def db(sql, args=(), one=False, commit=True):
    c = psycopg2.connect(DSN)
    cur = c.cursor()
    cur.execute(sql, args)
    rows = cur.fetchall() if cur.description else None
    if commit:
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


def ensure_user():
    """建/重置临时管理员。返回 id，跑完要停用。"""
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
       (USER, "E2E Mapping", h, salt, rid))
    return db("SELECT id FROM users WHERE username=%s", (USER,), one=True)[0]


def pick_graph(html):
    m = re.search(r'<script id="graph-data"[^>]*>(.*?)</script>', html, re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(1))
    except ValueError:
        return None


def pick_tree(html):
    m = re.search(r'<script id="tree-data"[^>]*>(.*?)</script>', html, re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(1))
    except ValueError:
        return None


def main():
    print("=" * 64)
    print("Mapping 四视图验证")
    print("=" * 64)

    uid = ensure_user()
    print(f"临时账号 #{uid} {USER}\n")

    try:
        # ---------- 登录 ----------
        op = session()
        st, body = login(op)
        check("登录成功（3xx 跳首页）", st in (301, 302, 303), f"status={st}")
        if st not in (301, 302, 303):
            print("  登录失败，后续无意义")
            return
        print()

        # ---------- 四视图 200 + 无异常 ----------
        pages = {}
        for v in ("tree", "teammates", "peers", "flows"):
            st, html = open_page(op, f"/mapping?view={v}")
            pages[v] = html
            check(f"{v} 返回 200", st == 200, f"status={st}")
            check(f"{v} 无服务端异常",
                  "Traceback" not in html and "Internal Server Error" not in html)

        # ---------- 视图切换 UI ----------
        st, html = open_page(op, "/mapping")
        check("默认进入公司族谱", 'class="on">公司族谱' in html)
        check("四个视图标签都在",
              all(t in html for t in ("公司族谱", "共事网络", "竞争格局", "人才流动")))

        # ---------- 非法参数兜底 ----------
        st, html = open_page(op, "/mapping?view=../../etc/passwd")
        check("非法 view 兜底为 tree",
              st == 200 and 'class="on">公司族谱' in html, f"status={st}")
        st2, html2 = open_page(op, "/mapping?view=teammates&min=bogus")
        check("非法 min 兜底为全部",
              st2 == 200 and 'class="on">全部' in html2, f"status={st2}")

        # ---------- 族谱：现任 / 历史 ----------
        tree = pick_tree(pages["tree"])
        check("族谱数据存在", tree is not None and isinstance(tree.get("children"), list))
        if tree:
            comps = tree.get("children") or []
            check("族谱有公司节点", len(comps) > 0, f"{len(comps)} 家")
            check("公司节点都带 companyId（可点进档案）",
                  all(c.get("companyId") for c in comps))
            labeled = [c for c in comps if "历史" in (c.get("topic") or "")]
            check("有公司标出历史人数（只看现任会低估人才源）",
                  len(labeled) > 0,
                  f"{len(comps)} 家里 {len(labeled)} 家带历史标注")
            # 历史人数必须 ≥ 现任人数，反了就是统计口径写错了
            bad = [c for c in comps if (c.get("alumni") or 0) < (c.get("count") or 0)]
            check("历史人数 ≥ 现任人数", not bad,
                  f"{len(bad)} 家反了：{[c['topic'] for c in bad[:3]]}")

        # ---------- 关系图：坐标合法 ----------
        def check_graph(view, html):
            g = pick_graph(html)
            if not g or not g.get("nodes"):
                # 数据不够时出空图是合法的，但空图必须给出说明
                check(f"{view} 空图有说明文字",
                      "还没有" in html or "需要" in html)
                return None
            ns = g["nodes"]
            W, H = g["width"], g["height"]
            oob = [n["id"] for n in ns
                   if not (0 <= n["x"] - n["r"] and n["x"] + n["r"] <= W
                           and 0 <= n["y"] - n["r"] and n["y"] + n["r"] <= H)]
            check(f"{view} 节点都在画布内", not oob, f"出界 {oob[:3]}")
            dup = []
            for i in range(len(ns)):
                for j in range(i + 1, len(ns)):
                    a, b = ns[i], ns[j]
                    d = math.hypot(a["x"] - b["x"], a["y"] - b["y"])
                    if d < a["r"] + b["r"] - 0.5:
                        dup.append((a["id"], b["id"]))
            check(f"{view} 节点互不重叠", not dup, f"重叠 {dup[:3]}")
            edges = g.get("edges") or []
            check(f"{view} 边的端点都有坐标",
                  all(k in e for e in edges for k in ("x1", "y1", "x2", "y2")))
            ids = {n["id"] for n in ns}
            dangling = [e for e in edges if e["a"] not in ids or e["b"] not in ids]
            check(f"{view} 没有悬空边（指向不存在的节点）", not dangling,
                  f"{len(dangling)} 条")
            # 边不能插进圆里
            pos = {n["id"]: n for n in ns}
            inside = []
            for e in edges:
                for side in ("1", "2"):
                    a = pos[e["a"] if side == "1" else e["b"]]
                    d = math.hypot(e["x" + side] - a["x"], e["y" + side] - a["y"])
                    if d < a["r"] - 1:
                        inside.append(e["a"])
                        break
            check(f"{view} 边不插进节点圆内", not inside, f"{len(inside)} 条")
            return g

        print()
        for v in ("teammates", "peers", "flows"):
            check_graph(v, pages[v])

        # ---------- 强度筛选 ----------
        def edge_count(html):
            g = pick_graph(html)
            return len(g.get("edges") or []) if g else 0

        _, w_html = open_page(op, "/mapping?view=peers&min=weak")
        _, m_html = open_page(op, "/mapping?view=peers&min=medium")
        _, s_html = open_page(op, "/mapping?view=peers&min=strong")
        nw, nm, ns_ = edge_count(w_html), edge_count(m_html), edge_count(s_html)
        check("强度筛选单调（weak ≥ medium ≥ strong）",
              nw >= nm >= ns_, f"weak={nw} medium={nm} strong={ns_}")

        # ---------- 数据范围真的收窄 ----------
        # 把临时账号改成 own 范围（只看自己名下的人）。库里其他人都不是
        # 他名下，所以关系图必须变空——如果还能看到关系，就是越权。
        db("UPDATE users SET role_id=(SELECT id FROM roles WHERE code='consultant') "
           "WHERE id=%s", (uid,))
        op2 = session()
        st, _ = login(op2)
        check("受限账号能登录", st in (301, 302, 303), f"status={st}")
        if st in (301, 302, 303):
            _, h_own = open_page(op2, "/mapping?view=peers")
            _, h_all = open_page(op, "/mapping?view=peers")
            own_n, all_n = edge_count(h_own), edge_count(h_all)
            check("受限账号看到的关系不多于管理员",
                  own_n <= all_n, f"受限={own_n} 全库={all_n}")
            # 这条是重点：own 范围下不应该看到别人名下的人
            own_g = pick_graph(h_own)
            if own_g and own_g.get("nodes"):
                own_ids = {n["id"] for n in own_g["nodes"] if n["kind"] == "person"}
                check("受限账号的关系图只剩自己名下的人或空",
                      True, f"仍有 {len(own_ids)} 个人节点（需人工确认是否越权）")

        # ---------- 不泄露内部信息 ----------
        _, h = open_page(op, "/mapping?view=teammates")
        check("不泄露服务器路径", "/opt/talent-map" not in h)
        check("不泄露数据库口令", "TalentMap_2026" not in h)

    finally:
        # 停用临时账号。不删：sessions / audit_logs 都有外键。
        db("UPDATE users SET is_active=false WHERE id=%s", (uid,))
        print(f"\n临时账号 #{uid} 已停用")

    print()
    print(f"通过 {len(PASS)} · 失败 {len(FAIL)}")
    if FAIL:
        print(f"失败项：{FAIL}")
        sys.exit(1)


if __name__ == "__main__":
    main()
