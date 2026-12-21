"""人才地图 v2 · Web 服务

零框架：http.server + jinja2 + psycopg2
监听 127.0.0.1:8010，由 nginx 反代

视图：
  GET  /                      仪表盘
  GET  /talent                人才列表（15 维搜索）
  GET  /talent/<id>           人才详情（三栏）
  GET  /projects              项目列表（带漏斗数字）
  GET  /projects/<id>         项目详情（6 段漏斗）
  GET  /mapping               人才地图
  GET  /clients               客户
  GET  /reports               报表
  GET  /settings              设置
  GET  /login  POST /login    登录
  POST /logout                退出
  POST /api/advance           推进阶段（留痕）
  POST /api/confirm-field     确认字段溯源
"""
import hashlib
import json
import os
import re
import secrets
import sys
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

APP_DIR = os.path.dirname(os.path.abspath(__file__))
# core.py 等模块与本文件同级；需要额外的模块目录时用 TM_APP_DIR 指定，
# 不把部署机的绝对路径写死在代码里。
if os.environ.get("TM_APP_DIR"):
    sys.path.insert(0, os.environ["TM_APP_DIR"])
sys.path.insert(0, APP_DIR)

import psycopg2
import psycopg2.extras
import core
from core import q

import authv2 as A
import bizv2 as B

try:
    import ai
    import resume_parse
    _AI_IMPORTED = True
except Exception:
    ai = None
    resume_parse = None
    _AI_IMPORTED = False


def llm_ready():
    """模型是否可用，每次调用实时判断。

    原来这是一个启动时算一次的常量 TM_LLM_OK。加上「设置页配 token」之后就错了：
    用户在页面上填好 key，进程没重启，常量还是 False，页面继续显示「未配置」——
    人会以为保存失败，反复保存，最后彻底不信这个功能。
    改成函数，配置一改立刻反映在界面上。
    """
    if not _AI_IMPORTED:
        return False
    cfg = core.load_config()
    return bool(cfg.get("TM_LLM_BASE_URL") and cfg.get("TM_LLM_API_KEY"))


def _mask_key(k):
    """API key 只显示头尾，够用来确认"是不是我以为的那把"，又不泄露。"""
    if not k:
        return ""
    if len(k) <= 10:
        return k[:2] + "***"
    return f"{k[:6]}…{k[-4:]}"

# 智能匹配引擎。它依赖 ai（大模型精排），ai 不可用时引擎自动退化为纯规则，
# 所以这里不做 try/except——引擎本身必须可导入，否则整个匹配能力消失。
import match_engine as M

# 关系计算层与图谱布局。都是纯逻辑模块，不依赖数据库连接之外的东西。
import relations
import graph_layout

# 寻访路径：从项目出发沿竞对关系找人。与 relations 的分工见该模块头部说明。
import sourcing

# 关系类型的显示名。放在模块级而不是模板里：模型和模板都要用，
# 而且改文案时能一次改全，不会出现「这边叫同行、那边叫竞争」。
_STRENGTH_CN = {"strong": "强", "medium": "中", "weak": "弱"}
_STRENGTH_ORDER = {"strong": 3, "medium": 2, "weak": 1}
_REL_CN = {
    "rival": "互为竞争对手",
    "same_segment": "同一细分赛道",
    "same_industry": "同一二级行业",
}

# PDF 导出依赖 weasyprint；缺库时降级为 503，不影响其他页面
try:
    import report
    TM_PDF_OK = True
    TM_PDF_ERR = ""
except Exception as _e:
    report = None
    TM_PDF_OK = False
    TM_PDF_ERR = str(_e)

from jinja2 import Environment, FileSystemLoader, select_autoescape

BASE_DIR = APP_DIR
TPL_DIR = os.path.join(BASE_DIR, "templates")
COOKIE = "tm_session_v2"
PORT = int(os.environ.get("TM_V2_PORT", "8010"))
# 反代前缀（如 /v2）。空表示挂在根路径。
# 所有链接都带这个前缀，才能与 v1 共用 443 而不打架。
PREFIX = (os.environ.get("TM_URL_PREFIX") or "").rstrip("/")
# 对外访问地址（部署方按实际填，如 https://tm.example.com）。
# 只用于在设置页展示 MCP 接入端点，留空则按当前请求的 Host 推导。
PUBLIC_BASE = (os.environ.get("TM_PUBLIC_BASE") or "").rstrip("/")

env = Environment(
    loader=FileSystemLoader(TPL_DIR),
    autoescape=select_autoescape(["html"]),
)
env.filters["money"] = lambda v: f"{int(v):,}" if v not in (None, "") else "—"
env.filters["pct"] = lambda v: f"{v * 100:.0f}%" if v is not None else "—"


def _today():
    from datetime import datetime, timezone, timedelta
    return datetime.now(timezone(timedelta(hours=8))).strftime("%Y%m%d")


def render(name, **ctx):
    ctx.setdefault("user", None)
    ctx.setdefault("nav", "")
    ctx.setdefault("flash", None)
    ctx.setdefault("B", B)
    ctx.setdefault("U", PREFIX)      # 模板里所有链接前缀
    return env.get_template(name).render(**ctx)


def get_conn():
    dsn = os.environ.get("TM_DB_DSN")
    if not dsn:
        raise RuntimeError("未配置 TM_DB_DSN")
    conn = psycopg2.connect(dsn)
    conn.autocommit = False
    return conn


def match_view(conn, side, subject_id, limit=None, use_llm=False, actor=None):
    """详情页匹配区的统一入口。

    关键点：**排序每次实时算，不读快照。**
    项目今天关闭、人才刚刚入职，下次打开页面立刻就不推了。
    大模型写的「理由」是另一回事，按配对缓存在 match_notes 里，
    这里默认只读缓存（use_llm=False），所以打开页面既快又不花钱。

    字段归一：模板统一读 score / reason / risks / action，
    规则层给的是 score，引擎层也是 score，不再有两套字段名。
    """
    r = M.run_match(conn, side, subject_id, actor=actor,
                    use_llm=use_llm, limit=limit)
    if not r.get("ok"):
        return {"items": [], "rejected": [], "subject": {}, "engine": "rule",
                "note": r.get("error")}

    items = r.get("items") or []
    for it in items:
        # score 统一成引擎口径（规则分本身，不再叠加排名奖励）。
        # 原因：排名奖励会让「规则 32 分但模型排第 1」显示成 42 分，
        # 顾问看到两个数字对不上会怀疑系统；而排序已经由模型表达，
        # 不需要在分数上再体现一次。
        it["score"] = it.get("score") or 0
    if limit:
        items = items[:limit]

    return {"items": items, "rejected": r.get("rejected") or [],
            "subject": r.get("subject") or {}, "engine": r.get("engine"),
            "note": r.get("note"), "n_llm": r.get("n_llm", 0),
            "llm_top_n": r.get("llm_top_n")}


def dict_cursor(conn):
    return conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)


class Handler(BaseHTTPRequestHandler):
    server_version = "WowoTalentMap"
    sys_version = ""
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))

    # ---------- 基础 ----------
    def _mcp_endpoint(self):
        """MCP 接入端点，用于设置页展示。

        优先级：TM_PUBLIC_BASE 显式配置 > 当前请求的 Host 推导。
        开源仓库里不能写死某台机器的地址，所以这里一律动态生成。
        """
        base = PUBLIC_BASE
        if not base:
            host = (self.headers.get("Host") or "").strip()
            if not host:
                return "/mcp"
            scheme = "https" if (self.is_https() or
                                 self.headers.get("X-Forwarded-Proto") == "https") else "http"
            base = f"{scheme}://{host}"
        return f"{base}{PREFIX}/mcp"

    def client_ip(self):
        peer = self.client_address[0]
        if peer in ("127.0.0.1", "::1"):
            xff = self.headers.get("X-Forwarded-For")
            if xff:
                return xff.split(",")[0].strip()
        return peer

    def is_https(self):
        if self.client_address[0] in ("127.0.0.1", "::1"):
            return (self.headers.get("X-Forwarded-Proto") or "").lower() == "https"
        return False

    def ua(self):
        return (self.headers.get("User-Agent") or "")[:300]

    def get_cookie(self, name):
        raw = self.headers.get("Cookie") or ""
        for part in raw.split(";"):
            if "=" in part:
                k, v = part.split("=", 1)
                if k.strip() == name:
                    return v.strip()
        return None

    def send_html(self, body, status=200, extra_headers=None):
        data = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Frame-Options", "SAMEORIGIN")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy",
            "default-src 'self'; style-src 'self' 'unsafe-inline'; "
            "script-src 'self' 'unsafe-inline'; img-src 'self' data:; "
            "form-action 'self'; frame-ancestors 'self'; base-uri 'self'; "
            "object-src 'none'")
        for k, v in (extra_headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def send_json(self, obj, status=200):
        data = json.dumps(obj, ensure_ascii=False, default=str).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def redirect(self, location, extra_headers=None):
        self.send_response(303)
        self.send_header("Location", location)
        self.send_header("Content-Length", "0")
        for k, v in (extra_headers or {}).items():
            self.send_header(k, v)
        self.end_headers()

    def send_file(self, data, filename, ctype="application/pdf"):
        """下载响应。Content-Disposition 用 RFC 5987 编码，
        保证中文文件名在 Chrome / Safari 下都不乱码。"""
        from urllib.parse import quote
        ascii_fallback = "report.pdf"
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header(
            "Content-Disposition",
            f"attachment; filename=\"{ascii_fallback}\"; "
            f"filename*=UTF-8''{quote(filename)}")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(data)

    # ---------- 静态资源 ----------
    # 只托管 static/ 下的白名单文件，避免路径穿越。
    STATIC_OK = {
        "mind-elixir.js": "application/javascript; charset=utf-8",
        "mind-elixir.css": "text/css; charset=utf-8",
        # 标志是纯矢量 SVG，不含脚本，可作为图片资源安全托管。
        # 这里只放被页面直接引用的几个，不整目录开放。
        "favicon.svg": "image/svg+xml",
        "wowo-logo-horizontal.svg": "image/svg+xml",
        "wowo-logo-horizontal-reverse.svg": "image/svg+xml",
        "wowo-logo-mark.svg": "image/svg+xml",
        "wowo-logo-mark-reverse.svg": "image/svg+xml",
    }

    def send_static(self, name):
        ctype = self.STATIC_OK.get(name)
        if not ctype:
            return self.send_html(render("error.html", user=None, code=404,
                                         message="资源不存在"), 404)
        path = os.path.join(BASE_DIR, "static", name)
        try:
            with open(path, "rb") as fh:
                data = fh.read()
        except OSError:
            return self.send_html(render("error.html", user=None, code=404,
                                         message="资源缺失"), 404)
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        # 库文件不会频繁变，允许缓存一天
        self.send_header("Cache-Control", "public, max-age=86400")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(data)

    def read_form(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n <= 0:
            return {}
        raw = self.rfile.read(n)
        ctype = (self.headers.get("Content-Type") or "").lower()
        if ctype.startswith("application/json"):
            try:
                return json.loads(raw.decode("utf-8"))
            except Exception:
                return {}
        d = parse_qs(raw.decode("utf-8", "replace"), keep_blank_values=True)
        return {k: v[0] for k, v in d.items()}

    # ---------- multipart（文件上传）----------
    MAX_UPLOAD = 40 * 1024 * 1024      # 单次请求总上限

    def read_multipart(self):
        """解析 multipart/form-data。

        返回 (fields: dict[str,str], files: list[dict])，files 每项含
        name / filename / data(bytes)。
        """
        ctype = self.headers.get("Content-Type") or ""
        if "multipart/form-data" not in ctype.lower():
            return self.read_form(), []

        m = re.search(r'boundary="?([^";]+)"?', ctype, re.I)
        if not m:
            raise ValueError("multipart 缺少 boundary")
        boundary = m.group(1).encode()

        n = int(self.headers.get("Content-Length") or 0)
        if n <= 0:
            return {}, []
        if n > self.MAX_UPLOAD:
            raise ValueError(f"上传内容超过 {self.MAX_UPLOAD // 1024 // 1024}MB 上限")
        raw = self.rfile.read(n)

        fields, files = {}, []
        sep = b"--" + boundary
        for part in raw.split(sep):
            part = part.strip(b"\r\n")
            if not part or part in (b"--", b""):
                continue
            if b"\r\n\r\n" not in part:
                continue
            head, body = part.split(b"\r\n\r\n", 1)
            headers = head.decode("utf-8", "replace")

            disp = ""
            for line in headers.split("\r\n"):
                if line.lower().startswith("content-disposition"):
                    disp = line
                    break
            if not disp:
                continue

            fn = re.search(r'filename="([^"]*)"', disp)
            nm = re.search(r'name="([^"]*)"', disp)
            if not nm:
                continue
            field = nm.group(1)

            if fn and fn.group(1):
                files.append({
                    "name": field,
                    "filename": fn.group(1),
                    "data": body.rstrip(b"\r\n"),
                })
            else:
                fields[field] = body.decode("utf-8", "replace").strip()
        return fields, files

    def cookie_header(self, token, max_age=None):
        parts = [f"{COOKIE}={token}", "HttpOnly", "SameSite=Lax", "Path=/"]
        if self.is_https():
            parts.append("Secure")
        if max_age is not None:
            parts.append(f"Max-Age={max_age}")
        return "; ".join(parts)

    # ---------- 分发 ----------
    def do_GET(self):
        self.dispatch("GET")

    def do_POST(self):
        self.dispatch("POST")

    def dispatch(self, method):
        u = urlparse(self.path)
        path = u.path.rstrip("/") or "/"

        # 去掉反代前缀，让下游路由始终按 /talent 这种形式匹配
        if PREFIX and path.startswith(PREFIX):
            path = path[len(PREFIX):].rstrip("/") or "/"

        g = {k: v[0] for k, v in parse_qs(u.query).items()}

        conn = get_conn()
        try:
            actor = A.get_user_by_token(conn, self.get_cookie(COOKIE))

            # 静态资源不需要登录（登录页也可能引用），但仍是同源加载
            if path.startswith("/static/"):
                return self.send_static(path[len("/static/"):])

            if path == "/login":
                if method == "POST":
                    return self.do_login(conn)
                return self.send_html(render("login.html", error=None))

            if path == "/logout" and method == "POST":
                A.logout(conn, self.get_cookie(COOKIE), self.client_ip(), self.ua())
                conn.commit()
                return self.redirect(PREFIX + "/login",
                                     {"Set-Cookie": self.cookie_header("", 0)})

            if not actor:
                return self.redirect(PREFIX + "/login")

            # 强制改密：must_change_pwd 为真时，除了改密页和登录态维持，
            # 其他请求一律挡回去。之前这个字段只写进会话、没有任何地方读它，
            # 等于「承诺了强制改密但没有实现」——现在补上真正的闸门。
            if actor.get("must_change_pwd"):
                allowed = ("/password", "/api/password", "/logout",
                           "/static/")
                if not any(path == a or path.startswith(a) for a in allowed):
                    return self.redirect(PREFIX + "/password")

            if method == "POST":
                return self.do_post(conn, actor, path, g)

            return self.do_get(conn, actor, path, g)

        except PermissionError as e:
            try:
                conn.rollback()
            except Exception:
                pass
            return self.send_html(
                render("error.html", user=None, code=403,
                       message=str(e) or "无权限执行该操作"), 403)
        except Exception:
            try:
                conn.rollback()
            except Exception:
                pass
            traceback.print_exc()
            return self.send_html(
                render("error.html", user=None, code=500,
                       message="服务内部错误，已记录日志"), 500)
        finally:
            try:
                conn.close()
            except Exception:
                pass

    # ---------- 登录 ----------
    def do_login(self, conn):
        f = self.read_form()
        username = (f.get("username") or "").strip()
        password = f.get("password") or ""
        ok, msg, token, actor = A.login(conn, username, password,
                                        self.client_ip(), self.ua())
        conn.commit()
        if not ok:
            return self.send_html(render("login.html", error=msg))
        return self.redirect(PREFIX + "/",
                             {"Set-Cookie": self.cookie_header(token)})

    # ---------- POST ----------
    def do_post(self, conn, actor, path, g):
        # 上传类接口走 multipart，其余走普通表单
        if path in ("/api/talent-import", "/api/talent-import-commit"):
            try:
                f, files = self.read_multipart()
            except ValueError as e:
                return self.send_json({"ok": False, "error": str(e)}, 400)
            return self.api_talent_import(conn, actor, path, f, files)

        f = self.read_form()

        if path == "/api/password":
            return self.api_change_password(conn, actor, f)

        if path == "/api/create-person":
            return self.api_create_person(conn, actor, f)

        if path == "/api/add-event":
            return self.api_add_event(conn, actor, f)

        if path == "/api/create-project":
            return self.api_create_project(conn, actor, f)

        if path == "/api/update-project":
            return self.api_update_project(conn, actor, f)

        if path == "/api/create-client":
            return self.api_create_client(conn, actor, f)

        if path == "/api/create-contact":
            return self.api_create_contact(conn, actor, f)

        if path == "/api/add-org-unit":
            return self.api_add_org_unit(conn, actor, f)

        if path == "/api/dict-save":
            return self.api_dict_save(conn, actor, f)

        if path == "/api/mcp-toggle":
            return self.api_mcp_toggle(conn, actor, f)

        if path == "/api/user-mcp-toggle":
            return self.api_user_mcp_toggle(conn, actor, f)

        if path == "/api/user-active-toggle":
            return self.api_user_active_toggle(conn, actor, f)

        if path == "/api/my-mcp-token":
            return self.api_my_mcp_token(conn, actor, f)

        if path == "/api/llm-config":
            return self.api_llm_config(conn, actor, f)

        if path == "/api/llm-test":
            return self.api_llm_test(conn, actor, f)

        if path == "/api/dict-delete":
            return self.api_dict_delete(conn, actor, f)

        if path == "/api/dict-reorder":
            return self.api_dict_reorder(conn, actor, f)

        if path == "/api/client-enrich":
            return self.api_client_enrich(conn, actor, f)

        if path == "/api/client-save":
            return self.api_client_save(conn, actor, f)

        if path == "/api/client-promote":
            return self.api_client_promote(conn, actor, f)

        if path == "/api/create-subsidiaries":
            return self.api_create_subsidiaries(conn, actor, f)

        if path == "/api/company-profile-ai":
            return self.api_company_profile_ai(conn, actor, f)

        if path == "/api/company-profile-save":
            return self.api_company_profile_save(conn, actor, f)

        if path == "/api/company-competitor-remove":
            return self.api_company_competitor_remove(conn, actor, f)

        if path == "/api/advance":
            pc_id = int(f.get("pc_id") or 0)
            to_stage = (f.get("to_stage") or "").strip()
            note = (f.get("note") or "").strip()
            force = f.get("force") in ("1", "on", "true", "yes")
            reason = (f.get("reject_reason") or "").strip()
            salary = f.get("offer_salary")
            salary = float(salary) if salary else None
            fee = f.get("fee_amount")
            fee = float(fee) if fee else None

            if not actor["perms"].get("edit"):
                return self.send_json({"ok": False, "error": "无编辑权限"}, 403)

            try:
                r = B.advance_stage(conn, actor, pc_id, to_stage, note=note,
                                    force=force, reject_reason=reason,
                                    offer_salary=salary, fee_amount=fee,
                                    ip=self.client_ip(), ua=self.ua())
                conn.commit()
                return self.send_json({"ok": True, **r,
                                       "label": B.STAGE_LABELS.get(r["to_stage"])})
            except Exception as e:
                conn.rollback()
                return self.send_json({"ok": False, "error": str(e)}, 400)

        if path == "/api/confirm-field":
            if not actor["perms"].get("edit"):
                return self.send_json({"ok": False, "error": "无编辑权限"}, 403)
            try:
                conf = B.confirm_field(conn, actor, f.get("entity_type"),
                                       int(f.get("entity_id")),
                                       f.get("field_name"),
                                       ip=self.client_ip(), ua=self.ua())
                conn.commit()
                return self.send_json({"ok": True, "confidence": conf})
            except Exception as e:
                conn.rollback()
                return self.send_json({"ok": False, "error": str(e)}, 400)

        if path == "/api/add-candidate":
            if not actor["perms"].get("edit"):
                return self.send_json({"ok": False, "error": "无编辑权限"}, 403)
            try:
                pc = B.add_candidate(conn, actor, int(f.get("project_id")),
                                     int(f.get("person_id")),
                                     note=f.get("note"),
                                     ip=self.client_ip(), ua=self.ua())
                conn.commit()
                return self.send_json({"ok": True, "pc_id": pc})
            except Exception as e:
                conn.rollback()
                return self.send_json({"ok": False, "error": str(e)}, 400)

        if path == "/api/smart-match-run":
            return self.api_smart_match_run(conn, actor, f)

        return self.send_json({"ok": False, "error": "未知接口"}, 404)

    # ---------- 新增人才 ----------
    def api_talent_import(self, conn, actor, path, f, files):
        """文件导入：解析 → 返回预览（不落库）；确认后再提交"""
        if not actor["perms"].get("edit"):
            return self.send_json({"ok": False, "error": "无编辑权限"}, 403)

        dry = (f.get("dry") or "1") == "1"

        # ---- 阶段一：只解析预览 ----
        if path == "/api/talent-import" or dry:
            if not files:
                return self.send_json({"ok": False, "error": "没有收到文件"}, 400)

            results = []
            for fl in files:
                ext = os.path.splitext(fl["filename"] or "")[1].lower()

                # Excel：一行一人，逐行解析（批量导入的核心场景）
                if ext in (".xlsx", ".xls") and resume_parse:
                    try:
                        rows = resume_parse.extract_rows(fl["filename"], fl["data"])
                    except resume_parse.ParseError as e:
                        results.append({"filename": fl["filename"], "ok": False,
                                        "error": str(e)})
                        continue
                    except Exception as e:
                        results.append({"filename": fl["filename"], "ok": False,
                                        "error": f"读取表格失败：{e}"})
                        continue

                    if not rows:
                        results.append({"filename": fl["filename"], "ok": False,
                                        "error": "表格里没有找到有效数据行"})
                        continue

                    for row in rows:
                        label = (f"{fl['filename']} · {row['sheet']} "
                                 f"第 {row['row_no']} 行")
                        if not llm_ready():
                            results.append({"filename": label, "ok": False,
                                            "error": "未配置大模型，无法自动抽取",
                                            "text_preview": row["text"][:800]})
                            continue
                        try:
                            r = ai.parse_resume(conn, actor, row["text"],
                                                origin=label,
                                                ip=self.client_ip(), ua=self.ua())
                            conn.commit()
                            results.append({
                                "filename": label, "ok": True,
                                "person_id": r["person_id"],
                                "is_update": r["is_update"],
                                "name": r["name"],
                                "counts": r["counts"],
                                "extracted": r["extracted"],
                            })
                        except Exception as e:
                            conn.rollback()
                            results.append({"filename": label, "ok": False,
                                            "error": f"解析失败：{e}",
                                            "text_preview": row["text"][:800]})
                    continue

                # 其余格式：整份文件一份简历
                item = {"filename": fl["filename"]}
                try:
                    text, meta = resume_parse.extract(fl["filename"], fl["data"])
                    item["meta"] = meta
                    if not llm_ready():
                        item["ok"] = False
                        item["error"] = ("未配置大模型，无法自动抽取。"
                                         "请用「手工录入」或配置 TM_LLM_* 后重试")
                        item["text_preview"] = text[:1500]
                    else:
                        r = ai.parse_resume(conn, actor, text,
                                            person_name=None,
                                            origin=fl["filename"],
                                            ip=self.client_ip(), ua=self.ua())
                        conn.commit()
                        item["ok"] = True
                        item["person_id"] = r["person_id"]
                        item["is_update"] = r["is_update"]
                        item["name"] = r["name"]
                        item["counts"] = r["counts"]
                        item["extracted"] = r["extracted"]
                except resume_parse.ParseError as e:
                    conn.rollback()
                    item["ok"] = False
                    item["error"] = str(e)
                except PermissionError as e:
                    conn.rollback()
                    item["ok"] = False
                    item["error"] = str(e)
                except Exception as e:
                    conn.rollback()
                    item["ok"] = False
                    item["error"] = f"解析失败：{e}"
                results.append(item)

            ok_n = sum(1 for x in results if x.get("ok"))
            return self.send_json({"ok": True, "parsed": ok_n,
                                   "total": len(results), "results": results})

        return self.send_json({"ok": False, "error": "未知导入动作"}, 404)

    def api_create_project(self, conn, actor, f):
        """新建项目。项目编号自动生成，规则 PJ-<年>-<三位流水>。

        编号必须服务端生成：前端生成会在并发下撞唯一约束，
        而 projects.code 上有 UNIQUE，撞了就整单失败。
        """
        if not actor["perms"].get("edit"):
            return self.send_json({"ok": False, "error": "无编辑权限"}, 403)

        name = (f.get("name") or "").strip()
        if not name:
            return self.send_json({"ok": False, "error": "项目名称不能为空"}, 400)
        if len(name) > 255:
            return self.send_json({"ok": False, "error": "项目名称过长"}, 400)

        # 客户：选已有客户，或同步录入新客户。项目必须挂在客户下——
        # 岗位需求方是猎头业务的起点，没有甲方的项目无法推进。
        client_id = None
        raw_cid = (f.get("client_company_id") or "").strip()
        client_name = (f.get("client_name") or "").strip()
        if raw_cid:
            try:
                client_id = int(raw_cid)
            except ValueError:
                client_id = None
            if client_id:
                # 只接受真客户：候选人任职公司不能直接当甲方
                exists = q(conn, """SELECT id, name FROM companies
                                    WHERE id=%s AND is_client""",
                           (client_id,), one=True)
                if not exists:
                    return self.send_json({
                        "ok": False,
                        "error": "所选客户不存在或不是客户（公司档案需先转为客户）"},
                        400)
        elif client_name:
            # 建项目时同步录入的新客户：as_client=True 才会进客户列表。
            # 复用 ensure_company 的按名归一，避免「XX（杭州）」和「XX」建两家。
            client_id, _ = ai.ensure_company(conn, actor, client_name,
                                             None, self.client_ip(), self.ua(),
                                             as_client=True)

        if not client_id:
            return self.send_json({
                "ok": False,
                "error": "项目必须关联客户：请选择已有客户，或填写新客户名称"},
                400)

        for key, label in (("salary_min", "薪资下限"), ("salary_max", "薪资上限"),
                           ("headcount", "招聘人数")):
            v = (f.get(key) or "").strip()
            if v and not re.fullmatch(r"\d{1,9}", v):
                return self.send_json({"ok": False,
                                       "error": f"{label}必须是数字"}, 400)

        priority = (f.get("priority") or "B").strip().upper()
        if priority not in ("A", "B", "C"):
            priority = "B"

        from datetime import datetime, timezone, timedelta
        year = datetime.now(timezone(timedelta(hours=8))).year

        # 取当年最大流水号 +1。用 SELECT ... FOR UPDATE 之外的写法也行，
        # 因为 UNIQUE 约束是最后一道防线，真撞了会重试。
        code = None
        for _ in range(5):
            row = q(conn, """SELECT code FROM projects
                             WHERE code LIKE %s
                             ORDER BY code DESC LIMIT 1""",
                    (f"PJ-{year}-%",), one=True)
            seq = 1
            if row:
                tail = row["code"].rsplit("-", 1)[-1]
                if tail.isdigit():
                    seq = int(tail) + 1
            code = f"PJ-{year}-{seq:03d}"
            dup = q(conn, "SELECT 1 FROM projects WHERE code=%s", (code,), one=True)
            if not dup:
                break
            code = None
        if not code:
            return self.send_json({"ok": False,
                                   "error": "项目编号生成失败，请重试"}, 500)

        headcount = (f.get("headcount") or "").strip()

        try:
            row = q(conn, """INSERT INTO projects
                     (code, name, client_company_id, industry, function_name,
                      location, salary_min, salary_max, headcount, priority,
                      description, requirement, owner_id, status, opened_at)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'open',CURRENT_DATE)
                   RETURNING id, code""",
                  (code, name, client_id,
                   (f.get("industry") or "").strip() or None,
                   (f.get("function_name") or "").strip() or None,
                   (f.get("location") or "").strip() or None,
                   (f.get("salary_min") or "").strip() or None,
                   (f.get("salary_max") or "").strip() or None,
                   int(headcount) if headcount else 1,
                   priority,
                   (f.get("description") or "").strip() or None,
                   (f.get("requirement") or "").strip() or None,
                   actor["id"]), one=True)
        except Exception as e:
            conn.rollback()
            # 唯一约束冲突给出可读提示，不把 traceback 抛给前端
            if "projects_code_key" in str(e):
                return self.send_json({"ok": False,
                                       "error": "项目编号冲突，请重试"}, 409)
            raise

        B.audit(conn, actor["id"], actor["username"], "create_project",
                "project", row["id"], self.client_ip(), self.ua(),
                {"code": row["code"], "name": name})
        conn.commit()

        return self.send_json({"ok": True, "project_id": row["id"],
                               "code": row["code"], "name": name})

    def api_update_project(self, conn, actor, f):
        """修改项目。只改传上来的字段，没传的保持原值。

        为什么不复用 create：新建时编号、状态、创建人都是固定的，
        修改时这些不该动（编号改了对外沟通的引用就断了）。
        所以这里字段白名单是写死的，不走通用的「有什么写什么」。
        """
        if not actor["perms"].get("edit"):
            return self.send_json({"ok": False, "error": "无编辑权限"}, 403)

        try:
            pid = int(f.get("project_id") or 0)
        except (TypeError, ValueError):
            return self.send_json({"ok": False, "error": "项目 ID 无效"}, 400)
        if not pid:
            return self.send_json({"ok": False, "error": "缺少项目 ID"}, 400)

        old = q(conn, "SELECT * FROM projects WHERE id=%s", (pid,), one=True)
        if not old:
            return self.send_json({"ok": False, "error": "项目不存在"}, 404)

        # 归属校验：非全量数据范围的账号只能改自己负责的项目
        if not actor["perms"].get("view_all") and old["owner_id"] != actor["id"]:
            return self.send_json(
                {"ok": False, "error": "只能修改自己负责的项目"}, 403)

        name = (f.get("name") or "").strip()
        if not name:
            return self.send_json({"ok": False, "error": "项目名称不能为空"}, 400)
        if len(name) > 255:
            return self.send_json({"ok": False, "error": "项目名称过长"}, 400)

        # 客户可换：选已有客户，或填新客户名同步建档
        client_id = old["client_company_id"]
        raw_cid = (f.get("client_company_id") or "").strip()
        client_name = (f.get("client_name") or "").strip()
        if raw_cid:
            try:
                client_id = int(raw_cid)
            except ValueError:
                return self.send_json({"ok": False, "error": "客户 ID 无效"}, 400)
            # 只接受真客户，与新建项目保持一致
            if not q(conn, """SELECT 1 FROM companies
                              WHERE id=%s AND is_client""", (client_id,), one=True):
                return self.send_json({
                    "ok": False,
                    "error": "所选客户不存在或不是客户（公司档案需先转为客户）"},
                    400)
        elif client_name:
            client_id, _ = ai.ensure_company(conn, actor, client_name,
                                             None, self.client_ip(), self.ua(),
                                             as_client=True)

        if not client_id:
            return self.send_json({
                "ok": False,
                "error": "项目必须关联客户：请选择已有客户，或填写新客户名称"},
                400)

        for key, label in (("salary_min", "薪资下限"), ("salary_max", "薪资上限"),
                           ("headcount", "招聘人数")):
            v = (f.get(key) or "").strip()
            if v and not re.fullmatch(r"\d{1,9}", v):
                return self.send_json({"ok": False,
                                       "error": f"{label}必须是数字"}, 400)

        priority = (f.get("priority") or old["priority"] or "B").strip().upper()
        if priority not in ("A", "B", "C"):
            priority = "B"

        status = (f.get("status") or old["status"] or "open").strip()
        if status not in ("open", "paused", "filled", "closed"):
            status = old["status"]

        # 状态从非关闭态切到 filled/closed 时补 closed_at；
        # 切回 open 要清掉，否则详情页会显示"已关闭"却状态是开放
        closed_at = old["closed_at"]
        if status in ("filled", "closed"):
            if not closed_at:
                closed_at = "now()"
        else:
            closed_at = None

        smin = (f.get("salary_min") or "").strip()
        smax = (f.get("salary_max") or "").strip()
        hc = (f.get("headcount") or "").strip()

        q(conn, """UPDATE projects SET
                     name=%s, client_company_id=%s, industry=%s,
                     function_name=%s, location=%s,
                     salary_min=%s, salary_max=%s, headcount=%s,
                     priority=%s, status=%s,
                     description=%s, requirement=%s,
                     owner_id=%s, closed_at=%s, updated_at=now()
                   WHERE id=%s""",
          (name, client_id,
           (f.get("industry") or "").strip() or None,
           (f.get("function_name") or "").strip() or None,
           (f.get("location") or "").strip() or None,
           smin or None, smax or None, int(hc) if hc else 1,
           priority, status,
           (f.get("description") or "").strip() or None,
           (f.get("requirement") or "").strip() or None,
           int(f["owner_id"]) if (f.get("owner_id") or "").isdigit()
           else old["owner_id"],
           None if closed_at is None else
           (closed_at if closed_at != "now()" else None),
           pid))

        if closed_at == "now()":
            q(conn, "UPDATE projects SET closed_at=now() WHERE id=%s", (pid,))

        # 只记变化项，审计日志才有可读性
        changed = {}
        for k in ("name", "industry", "function_name", "location",
                  "salary_min", "salary_max", "headcount", "priority", "status"):
            before, after = old.get(k), f.get(k)
            if after is not None and str(before or "") != str(after or ""):
                changed[k] = {"from": str(before or ""), "to": str(after or "")}

        B.audit(conn, actor["id"], actor["username"], "update_project",
                "project", pid, self.client_ip(), self.ua(),
                {"code": old["code"], "changes": changed})
        conn.commit()

        return self.send_json({"ok": True, "project_id": pid,
                               "code": old["code"]})

    def api_smart_match_run(self, conn, actor, f):
        """在详情页点「智能匹配」时调用：实时排序 + 让模型补写理由。

        参数：side（project2person | person2project）、subject_id、
              force（1 = 丢弃已有理由重写）

        和打开页面时的区别只有一点：这里 use_llm=True。
        排序在两边都是实时算的——匹配必须是动态的，项目今天开、
        明天关，人才今天在找、明天入职，都不能靠缓存撑着。
        真正值得缓存的是模型写的理由（纯文本、贵、慢），
        而且按配对缓存，所以重复点击只为新增配对付费。
        """
        side = (f.get("side") or "").strip()
        if side not in ("project2person", "person2project"):
            return self.send_json(
                {"ok": False, "error": "side 必须是 project2person 或 person2project"}, 400)

        try:
            sid = int(f.get("subject_id") or 0)
        except (TypeError, ValueError):
            return self.send_json({"ok": False, "error": "subject_id 无效"}, 400)
        if not sid:
            return self.send_json({"ok": False, "error": "缺少 subject_id"}, 400)

        force = (f.get("force") in ("1", "true", "on", "yes"))
        use_llm = ai is not None

        try:
            r = M.run_match(conn, side, sid, actor=actor,
                            use_llm=use_llm, force=force)
            conn.commit()
            if not r.get("ok"):
                return self.send_json(r, 400)

            # 模板/前端统一读 score，这里补一次口径
            for it in (r.get("items") or []):
                it["score"] = it.get("score") or 0
            return self.send_json(r)
        except Exception as e:
            conn.rollback()
            traceback.print_exc()
            return self.send_json({"ok": False, "error": f"匹配失败：{e}"}, 500)

    def api_create_client(self, conn, actor, f):
        """新建客户（公司实体）。

        客户就是 companies 表的一行——人才库的任职公司、项目的甲方
        共用同一张表，这样「这家公司我认识谁」和「这家公司有几个项目」
        才能拉到一起。
        """
        if not actor["perms"].get("edit"):
            return self.send_json({"ok": False, "error": "无编辑权限"}, 403)

        name = (f.get("name") or "").strip()
        if not name:
            return self.send_json({"ok": False, "error": "公司名称不能为空"}, 400)
        if len(name) > 255:
            return self.send_json({"ok": False, "error": "公司名称过长"}, 400)

        # 重名检查：归一后比对，避免「XX（杭州）」和「XX」被当两家
        dup = ai._norm_company(name)
        exists = q(conn, """SELECT id, name FROM companies
                            WHERE regexp_replace(name, '[（(][^）)]*[）)]', '', 'g')=%s
                            LIMIT 1""", (dup,), one=True)
        if exists:
            return self.send_json({
                "ok": False,
                "error": f"已存在同名公司「{exists['name']}」",
                "company_id": exists["id"],
            }, 409)

        parent_id = None
        raw_pid = (f.get("parent_id") or "").strip()
        if raw_pid:
            try:
                parent_id = int(raw_pid)
                if not q(conn, "SELECT 1 FROM companies WHERE id=%s",
                         (parent_id,), one=True):
                    parent_id = None
            except ValueError:
                parent_id = None

        # 行业取自字典：先解析 id，再同时写文本冗余，保证既有查询不用改
        ind_name = (f.get("industry") or "").strip()[:64] or None
        ind_id = None
        if ind_name:
            irow = q(conn, "SELECT id FROM industries WHERE name=%s",
                     (ind_name,), one=True)
            if not irow:
                return self.send_json({
                    "ok": False,
                    "error": f"行业「{ind_name}」不在字典里，请先在设置→行业字典中添加"},
                    400)
            ind_id = irow["id"]

        row = q(conn, """INSERT INTO companies
                           (name, short_name, parent_id, industry, industry_id,
                            scale, revenue, stock_code, website, note, is_client)
                         VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,true)
                         RETURNING id, name""",
                (name,
                 (f.get("short_name") or "").strip()[:64] or None,
                 parent_id,
                 ind_name, ind_id,
                 (f.get("scale") or "").strip()[:32] or None,
                 (f.get("revenue") or "").strip()[:64] or None,
                 (f.get("stock_code") or "").strip()[:32] or None,
                 (f.get("website") or "").strip()[:255] or None,
                 (f.get("note") or "").strip() or None), one=True)

        B.audit(conn, actor["id"], actor["username"], "create_client",
                "company", row["id"], self.client_ip(), self.ua(),
                {"name": name})
        conn.commit()

        return self.send_json({"ok": True, "company_id": row["id"],
                               "name": row["name"]})

    def api_create_contact(self, conn, actor, f):
        """新增客户联系人。手机/邮箱加密存，与人才联系方式同一套策略。"""
        if not actor["perms"].get("edit"):
            return self.send_json({"ok": False, "error": "无编辑权限"}, 403)

        try:
            company_id = int(f.get("company_id") or 0)
        except (TypeError, ValueError):
            return self.send_json({"ok": False, "error": "客户 ID 无效"}, 400)

        if not q(conn, "SELECT 1 FROM companies WHERE id=%s",
                 (company_id,), one=True):
            return self.send_json({"ok": False, "error": "客户不存在"}, 404)

        name = (f.get("name") or "").strip()
        if not name:
            return self.send_json({"ok": False, "error": "联系人姓名不能为空"}, 400)

        phone = (f.get("phone") or "").strip()
        email = (f.get("email") or "").strip()

        row = q(conn, """INSERT INTO client_contacts
                           (company_id, name, title, dept, phone_enc, email_enc, note)
                         VALUES (%s,%s,%s,%s,%s,%s,%s)
                         RETURNING id""",
                (company_id, name[:64],
                 (f.get("title") or "").strip()[:128] or None,
                 (f.get("dept") or "").strip()[:128] or None,
                 core.encrypt(phone) if phone else None,
                 core.encrypt(email) if email else None,
                 (f.get("note") or "").strip() or None), one=True)

        B.audit(conn, actor["id"], actor["username"], "create_contact",
                "company", company_id, self.client_ip(), self.ua(),
                {"contact_id": row["id"], "name": name})
        conn.commit()

        return self.send_json({"ok": True, "contact_id": row["id"]})

    def api_add_org_unit(self, conn, actor, f):
        """新增组织架构单元。

        组织架构是判断「岗位归谁管、决策链多长」的基础，
        所以除了名字还要记 parent_id 和 function_tags；
        parent_uncertain 用来标记「这条父子关系是推断的不是明写的」，
        跟溯源置信度是同一套思路，避免把猜测当事实。
        """
        if not actor["perms"].get("edit"):
            return self.send_json({"ok": False, "error": "无编辑权限"}, 403)

        try:
            company_id = int(f.get("company_id") or 0)
        except (TypeError, ValueError):
            return self.send_json({"ok": False, "error": "客户 ID 无效"}, 400)

        if not q(conn, "SELECT 1 FROM companies WHERE id=%s",
                 (company_id,), one=True):
            return self.send_json({"ok": False, "error": "客户不存在"}, 404)

        name = (f.get("name") or "").strip()
        if not name:
            return self.send_json({"ok": False, "error": "部门名称不能为空"}, 400)
        if len(name) > 128:
            return self.send_json({"ok": False, "error": "部门名称过长"}, 400)

        parent_id = f.get("parent_id")
        if parent_id not in (None, ""):
            try:
                parent_id = int(parent_id)
            except (TypeError, ValueError):
                parent_id = None
            # 父部门必须属于同一家公司，否则会跨公司串树
            ok = q(conn, """SELECT 1 FROM org_units
                            WHERE id=%s AND company_id=%s""",
                   (parent_id, company_id), one=True)
            if not ok:
                return self.send_json({"ok": False,
                                       "error": "上级部门不存在或不属于该客户"}, 400)
        else:
            parent_id = None

        tags = f.get("tags")
        if isinstance(tags, str):
            tags = [s.strip() for s in tags.replace("，", ",").split(",") if s.strip()]
        if not isinstance(tags, list):
            tags = []
        tags = [str(t)[:32] for t in tags][:8]

        # 同公司同名同父级去重，避免手抖点两次建出两个一样的部门
        dup = q(conn, """SELECT id FROM org_units
                         WHERE company_id=%s AND name=%s
                           AND parent_id IS NOT DISTINCT FROM %s
                         LIMIT 1""", (company_id, name[:128], parent_id), one=True)
        if dup:
            return self.send_json({"ok": False,
                                   "error": f"同级下已存在「{name}」",
                                   "org_unit_id": dup["id"]}, 409)

        # level 顺着父级往下算，没有父级就是 1
        level = 1
        if parent_id:
            prow = q(conn, "SELECT COALESCE(level,1) AS lv FROM org_units WHERE id=%s",
                     (parent_id,), one=True)
            level = (prow["lv"] if prow else 1) + 1

        row = q(conn, """INSERT INTO org_units
                           (company_id, name, parent_id, parent_uncertain,
                            function_tags, level, sort_order)
                         VALUES (%s,%s,%s,%s,%s,%s,%s)
                         RETURNING id""",
                (company_id, name[:128], parent_id,
                 bool(f.get("uncertain")), tags or None, level, 0), one=True)

        B.audit(conn, actor["id"], actor["username"], "create_org_unit",
                "company", company_id, self.client_ip(), self.ua(),
                {"org_unit_id": row["id"], "name": name,
                 "parent_id": parent_id, "level": level})
        conn.commit()

        return self.send_json({"ok": True, "org_unit_id": row["id"],
                               "name": name, "level": level})

    # ---------- 模型接入配置 ----------
    def api_my_mcp_token(self, conn, actor, f):
        """设置页 · 我的 MCP Token：给当前登录账号生成（或重新生成）token。

        仅本人可操作，要求账号已开通 users.can_mcp；不支持给他人代生成。
        重新生成会吊销该账号所有旧 token（旧 token 立即 401）。
        鉴权仍用 SHA-256 哈希查询；明文用 core.encrypt 加密存 token_enc，
        只在该账号自己的设置页解密显示（token 不再只有签发那一次可见）。
        """
        if not actor.get("can_mcp"):
            return self.send_json(
                {"ok": False,
                 "error": "当前账号未开通 MCP 权限，请联系管理员在「设置 → 账号」开启"},
                403)
        uid = actor["id"]
        name = "设置页生成"
        token = "tmcp_" + secrets.token_urlsafe(32)
        token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
        token_enc = core.encrypt(token)

        revoked = q(conn, """
            UPDATE mcp_tokens SET revoked_at = now()
             WHERE user_id = %s AND revoked_at IS NULL
            RETURNING id
        """, (uid,)) or []
        row = q(conn, """
            INSERT INTO mcp_tokens (name, token_hash, token_enc, user_id)
            VALUES (%s, %s, %s, %s)
            RETURNING id
        """, (name, token_hash, token_enc, uid), one=True)
        tid = row["id"]
        # 明文绝不进审计/日志
        B.audit(conn, actor["id"], actor["username"], "mcp_token_issue", "user",
                uid, self.client_ip(), self.ua(),
                {"token_id": tid, "name": name, "revoked_count": len(revoked)})
        conn.commit()
        return self.send_json({"ok": True, "token": token, "token_id": tid,
                               "name": name, "revoked_count": len(revoked)})

    def api_user_mcp_toggle(self, conn, actor, f):
        """设置页 · 账号 MCP 权限开关（仅 admin 可操作）。

        users.can_mcp 决定「该账号签发的 MCP token 是否可用」：
        关闭后该账号的所有 MCP token 立即 401，重新打开即恢复；
        与角色权限（联系方式/薪资/数据范围）叠加生效。仅改这个布尔，不影响网页登录。
        """
        if actor.get("role_code") != "admin":
            return self.send_json(
                {"ok": False, "error": "仅 admin 可修改账号 MCP 权限"}, 403)
        try:
            uid = int(f.get("user_id") or 0)
        except (TypeError, ValueError):
            uid = 0
        if uid <= 0:
            return self.send_json({"ok": False, "error": "缺少有效的 user_id"}, 400)
        raw = (f.get("enabled") or "").strip().lower()
        if raw not in ("0", "1", "true", "false", "on", "off"):
            return self.send_json(
                {"ok": False, "error": "enabled 只能是 1 或 0"}, 400)
        enabled = raw in ("1", "true", "on")
        u = q(conn, "SELECT id, username FROM users WHERE id=%s", (uid,), one=True)
        if not u:
            return self.send_json({"ok": False, "error": "账号不存在"}, 404)
        q(conn, "UPDATE users SET can_mcp=%s WHERE id=%s", (enabled, uid))
        B.audit(conn, actor["id"], actor["username"], "user_mcp_toggle", "user",
                uid, self.client_ip(), self.ua(),
                {"target_user": u["username"], "enabled": enabled})
        conn.commit()
        return self.send_json({"ok": True, "user_id": uid,
                               "username": u["username"], "can_mcp": enabled})

    def api_user_active_toggle(self, conn, actor, f):
        """设置页 · 账号启用/停用开关（需 manage_users 权限）。

        停用后：该账号无法登录、已有会话立即失效（会话校验带 u.is_active=TRUE，
        这里同时把现存 sessions 标记 revoked），其 MCP token 立即 401；
        重新启用后账号可正常登录，原 MCP token 也恢复可用（若仍开启 can_mcp）。
        不允许停用当前登录的自己，避免管理员把自己锁在外面。
        """
        if not (actor.get("perms") or {}).get("manage_users"):
            return self.send_json(
                {"ok": False, "error": "仅管理员可启用/停用账号"}, 403)
        try:
            uid = int(f.get("user_id") or 0)
        except (TypeError, ValueError):
            uid = 0
        if uid <= 0:
            return self.send_json({"ok": False, "error": "缺少有效的 user_id"}, 400)
        raw = (f.get("enabled") or "").strip().lower()
        if raw not in ("0", "1", "true", "false", "on", "off"):
            return self.send_json(
                {"ok": False, "error": "enabled 只能是 1 或 0"}, 400)
        enabled = raw in ("1", "true", "on")
        u = q(conn, "SELECT id, username, is_active FROM users WHERE id=%s",
              (uid,), one=True)
        if not u:
            return self.send_json({"ok": False, "error": "账号不存在"}, 404)
        if not enabled and uid == actor["id"]:
            return self.send_json(
                {"ok": False, "error": "不能停用当前登录的账号"}, 400)
        q(conn, "UPDATE users SET is_active=%s WHERE id=%s", (enabled, uid))
        revoked = []
        if not enabled:
            revoked = q(conn, """
                UPDATE sessions SET revoked_at = now()
                 WHERE user_id = %s AND revoked_at IS NULL
                RETURNING id
            """, (uid,)) or []
        B.audit(conn, actor["id"], actor["username"], "user_active_toggle", "user",
                uid, self.client_ip(), self.ua(),
                {"target_user": u["username"], "enabled": enabled,
                 "revoked_sessions": len(revoked)})
        conn.commit()
        return self.send_json({
            "ok": True, "user_id": uid, "username": u["username"],
            "is_active": enabled,
            "message": ("账号已启用" if enabled
                        else "账号已停用，现有会话与登录状态已失效"),
        })

    def api_mcp_toggle(self, conn, actor, f):
        """设置页 · MCP 服务总开关（仅 admin 角色可见/可操作）。

        开关值写 app_config.TM_MCP_ENABLED（1/0）；MCP 服务每个请求实时查这个值，
        关闭后无需重启 MCP 服务立即对所有 token 返回 503，直到重新打开。
        """
        if actor.get("role_code") != "admin":
            return self.send_json(
                {"ok": False, "error": "仅 admin 可操作 MCP 开关"}, 403)
        raw = (f.get("enabled") or "").strip().lower()
        if raw not in ("0", "1", "true", "false", "on", "off"):
            return self.send_json(
                {"ok": False, "error": "enabled 只能是 1 或 0"}, 400)
        enabled = raw in ("1", "true", "on")
        core._ensure_config_table(conn)
        q(conn, """
            INSERT INTO app_config (key, value, is_secret, updated_at, updated_by)
            VALUES ('TM_MCP_ENABLED', %s, false, now(), %s)
            ON CONFLICT (key) DO UPDATE
               SET value=EXCLUDED.value, updated_at=now(),
                   updated_by=EXCLUDED.updated_by
        """, ("1" if enabled else "0", actor.get("id")))
        B.audit(conn, actor["id"], actor["username"], "mcp_toggle", None, None,
                self.client_ip(), self.ua(), {"enabled": enabled})
        conn.commit()
        core.invalidate_config()
        return self.send_json({"ok": True, "enabled": enabled,
                               "message": "MCP 服务已开启" if enabled
                                          else "MCP 服务已关闭，所有 token 立即失效"})

    def api_llm_config(self, conn, actor, f):
        """保存模型接入参数。

        为什么权限卡在 manage_users 而不是 manage_dicts：
        API key 是会产生费用、也能被拿去滥用的凭据，字典维护权限不该顺带拿到它。
        """
        if not actor["perms"].get("manage_users"):
            return self.send_json(
                {"ok": False, "error": "模型配置仅限系统管理员"}, 403)

        items = {}
        base = (f.get("base_url") or "").strip()
        key = (f.get("api_key") or "").strip()
        model = (f.get("model") or "").strip()
        model_cx = (f.get("model_complex") or "").strip()

        if base and not (base.startswith("http://") or base.startswith("https://")):
            return self.send_json(
                {"ok": False, "error": "Base URL 需以 http:// 或 https:// 开头"}, 400)
        # 末尾斜杠会导致拼出 //chat/completions，有的网关直接 404
        items["TM_LLM_BASE_URL"] = base.rstrip("/")
        items["TM_LLM_MODEL"] = model
        items["TM_LLM_MODEL_COMPLEX"] = model_cx

        # 前端留空表示「不改」，不是「清空」。
        # 页面上本来就不回显明文 key，如果留空当清空处理，
        # 用户只改个模型名就会顺手把 key 弄丢。
        if key:
            items["TM_LLM_API_KEY"] = key

        core.save_config(conn, items, actor.get("id"))
        conn.commit()
        return self.send_json({"ok": True, "ready": llm_ready()})

    def api_llm_test(self, conn, actor, f):
        """用当前配置发一次最小请求，验证 key / 网关 / 模型名是否真的能用。

        只存不测是不够的：key 填错了照样"保存成功"，等到有人点生成匹配理由
        才发现不行，那时候已经不知道是哪一步出的问题。
        """
        if not actor["perms"].get("manage_users"):
            return self.send_json(
                {"ok": False, "error": "模型配置仅限系统管理员"}, 403)
        if not _AI_IMPORTED:
            return self.send_json(
                {"ok": False, "error": "ai 模块未加载，无法测试"}, 400)

        cfg = core.load_config(conn, force=True)
        if not (cfg.get("TM_LLM_BASE_URL") and cfg.get("TM_LLM_API_KEY")):
            return self.send_json(
                {"ok": False, "error": "Base URL 或 API Key 还没配置"}, 400)

        model = cfg.get("TM_LLM_MODEL") or ""
        channel = "简单任务"
        if (f.get("model_kind") or "") == "complex":
            model = cfg.get("TM_LLM_MODEL_COMPLEX") or model
            channel = "复杂任务"

        try:
            t0 = time.time()
            out = ai.call_llm(
                "只回复两个字：可用",
                system="你是连通性测试。请严格只回复「可用」两个字。",
                model=model or None, json_mode=False, max_tokens=16,
                timeout=45, retries=1)
            ms = int((time.time() - t0) * 1000)
            # call_llm 返回 (内容, usage, 实际模型)，不是纯字符串
            text, usage, used_model = out if isinstance(out, tuple) else (out, {}, model)
            return self.send_json({
                "ok": True, "ms": ms, "channel": channel,
                "model": used_model or model or "(默认)",
                "reply": (text or "").strip()[:60],
                "tokens": (usage or {}).get("total_tokens"),
            })
        except Exception as e:
            return self.send_json({
                "ok": False, "channel": channel, "model": model or "(默认)",
                "error": f"{type(e).__name__}: {e}"[:400],
            }, 200)

    # ---------- 字典维护（通用，一套逻辑管所有字典）----------
    def api_dict_save(self, conn, actor, f):
        """新增或修改字典条目。

        dtype 决定是哪一本字典，所以同一套校验对行业/岗位/专业/学历全部适用。
        行业还额外要同步 companies.industry 冗余文本，这个分支保留在最后。
        """
        if not actor["perms"].get("manage_dicts"):
            return self.send_json(
                {"ok": False, "error": "字典维护仅限系统管理员"}, 403)

        dtype = (f.get("dtype") or "").strip()
        t = q(conn, "SELECT * FROM dict_types WHERE code=%s", (dtype,), one=True)
        if not t:
            return self.send_json({"ok": False, "error": "字典类型不存在"}, 400)

        name = (f.get("name") or "").strip()
        if not name:
            return self.send_json({"ok": False,
                                   "error": f"{t['name']}名称不能为空"}, 400)
        if len(name) > 128:
            return self.send_json({"ok": False, "error": "名称过长（≤128 字）"}, 400)

        raw_id = f.get("id")
        try:
            iid = int(raw_id) if raw_id not in (None, "", 0) else None
        except (TypeError, ValueError):
            iid = None

        # 父级：只有 has_parent 的字典才允许
        parent_id = None
        parent_level = 0
        raw_p = f.get("parent_id")
        if raw_p not in (None, "", 0, "0"):
            if not t["has_parent"]:
                return self.send_json({
                    "ok": False,
                    "error": f"{t['name']}是扁平字典，不支持层级"}, 400)
            try:
                parent_id = int(raw_p)
            except (TypeError, ValueError):
                parent_id = None
            if parent_id:
                p = q(conn, "SELECT id, level, dtype FROM dict_items WHERE id=%s",
                      (parent_id,), one=True)
                if not p or p["dtype"] != dtype:
                    return self.send_json({"ok": False,
                                           "error": "上级条目不存在或不属于该字典"}, 400)
                # 不限层数：数据库是 parent_id 自引用，本来就能挂任意深。
                # 只拦一种情况——把某个条目挂到它自己的子孙下面，
                # 那会形成环，整棵树渲染时直接死循环。
                parent_level = p["level"] or 1
                if iid:
                    desc = q(conn, """
                        WITH RECURSIVE sub AS (
                            SELECT id FROM dict_items WHERE parent_id=%s
                            UNION ALL
                            SELECT d.id FROM dict_items d
                            JOIN sub ON d.parent_id = sub.id
                        ) SELECT id FROM sub""", (iid,))
                    if parent_id == iid or parent_id in {r["id"] for r in desc}:
                        return self.send_json({
                            "ok": False,
                            "error": "不能把条目挂到它自己或它的下级下面（会形成循环）"}, 400)

        # 同字典同父级下不允许重名（跨大类可以同名）
        sql = """SELECT id FROM dict_items
                 WHERE dtype=%s AND name=%s
                   AND parent_id IS NOT DISTINCT FROM %s"""
        params = [dtype, name, parent_id]
        if iid:
            sql += " AND id<>%s"
            params.append(iid)
        dup = q(conn, sql + " LIMIT 1", params, one=True)
        if dup:
            return self.send_json({"ok": False,
                                   "error": f"同级下已存在「{name}」",
                                   "item_id": dup["id"]}, 409)

        code = (f.get("code") or "").strip()[:32] or None
        note = (f.get("note") or "").strip() or None
        try:
            sort_order = int(f.get("sort_order") or 0)
        except (TypeError, ValueError):
            sort_order = 0
        is_active = bool(f.get("is_active", True))
        # 层级跟着父级走，不写死 1/2——三级、四级都按实际深度算。
        level = (parent_level + 1) if parent_id else 1

        if iid:
            old = q(conn, """SELECT name, dtype, parent_id, level
                             FROM dict_items WHERE id=%s""",
                    (iid,), one=True)
            if not old:
                return self.send_json({"ok": False, "error": "条目不存在"}, 404)
            q(conn, """UPDATE dict_items
                       SET name=%s, parent_id=%s, code=%s, level=%s,
                           sort_order=%s, is_active=%s, note=%s, updated_at=now()
                       WHERE id=%s""",
              (name, parent_id, code, level, sort_order, is_active, note, iid))
            # 改了父级或层级后，所有子孙的 level 都要跟着重算，
            # 否则层级字段和实际父子关系对不上，缩进和统计都会错。
            if parent_id != old.get("parent_id") or level != old.get("level"):
                q(conn, """
                    WITH RECURSIVE sub AS (
                        SELECT id, %s::int AS lv FROM dict_items WHERE parent_id=%s
                        UNION ALL
                        SELECT d.id, sub.lv + 1 FROM dict_items d
                        JOIN sub ON d.parent_id = sub.id
                    )
                    UPDATE dict_items t SET level = sub.lv, updated_at = now()
                    FROM sub WHERE t.id = sub.id""", (level + 1, iid))
            # 行业改名要同步业务表的冗余文本，否则列表页显示旧名
            if dtype == "industry" and old["name"] != name:
                q(conn, """UPDATE companies SET industry=%s, updated_at=now()
                           WHERE industry=%s""", (name, old["name"]))
                q(conn, """UPDATE projects SET industry=%s, updated_at=now()
                           WHERE industry=%s""", (name, old["name"]))
                q(conn, """UPDATE companies SET industry_id=%s, updated_at=now()
                           WHERE industry=%s""", (iid, name))
            action = "update_dict"
        else:
            row = q(conn, """INSERT INTO dict_items
                               (dtype, name, parent_id, code, level,
                                sort_order, is_active, note)
                             VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
                             RETURNING id""",
                    (dtype, name, parent_id, code, level,
                     sort_order, is_active, note), one=True)
            iid = row["id"]
            action = "create_dict"

        B.audit(conn, actor["id"], actor["username"], action,
                "dict", iid, self.client_ip(), self.ua(),
                {"dtype": dtype, "name": name, "parent_id": parent_id})
        conn.commit()
        return self.send_json({"ok": True, "item_id": iid, "name": name,
                               "dtype": dtype})

    def api_dict_delete(self, conn, actor, f):
        """删除字典条目。被业务数据引用的不允许删，只能停用。

        这是刻意设计：直接删会让历史数据变成孤儿值，报表口径断开。
        停用后新建不再可选，历史数据完好无损。
        """
        if not actor["perms"].get("manage_dicts"):
            return self.send_json(
                {"ok": False, "error": "字典维护仅限系统管理员"}, 403)

        try:
            iid = int(f.get("id") or 0)
        except (TypeError, ValueError):
            return self.send_json({"ok": False, "error": "ID 无效"}, 400)

        # 这里必须把 id / parent_id 一起选出来：_dict_usage 会读这两个键
        # 做「子条目引用折算到父条目」的统计，缺键会直接 KeyError。
        row = q(conn, """SELECT id, name, dtype, parent_id FROM dict_items
                         WHERE id=%s""", (iid,), one=True)
        if not row:
            return self.send_json({"ok": False, "error": "条目不存在"}, 404)
        dtype, name = row["dtype"], row["name"]

        n_sub = q(conn, "SELECT count(*) AS n FROM dict_items WHERE parent_id=%s",
                  (iid,), one=True)["n"]
        usage = self._dict_usage(conn, dtype, [row])
        n_ref = usage.get(name, 0)

        if n_sub or n_ref:
            parts = []
            if n_ref:
                parts.append(f"{n_ref} 条业务数据")
            if n_sub:
                parts.append(f"{n_sub} 个子条目")
            return self.send_json({
                "ok": False,
                "error": f"「{name}」正被 {'、'.join(parts)}使用，不能删除。"
                         f"建议改为「停用」——停用后新建不再可选，历史数据不受影响。",
                "in_use": True,
            }, 409)

        q(conn, "DELETE FROM dict_items WHERE id=%s", (iid,))
        B.audit(conn, actor["id"], actor["username"], "delete_dict",
                "dict", iid, self.client_ip(), self.ua(),
                {"dtype": dtype, "name": name})
        conn.commit()
        return self.send_json({"ok": True})

    def api_dict_reorder(self, conn, actor, f):
        """上移/下移：交换同父级下相邻两条的 sort_order。

        排序对顾问很重要——常用的行业/岗位放前面，选起来快。
        用交换而不是重排全表，避免并发时把别人的顺序冲掉。
        """
        if not actor["perms"].get("manage_dicts"):
            return self.send_json(
                {"ok": False, "error": "字典维护仅限系统管理员"}, 403)

        try:
            iid = int(f.get("id") or 0)
        except (TypeError, ValueError):
            return self.send_json({"ok": False, "error": "ID 无效"}, 400)
        direction = (f.get("dir") or "").strip()
        if direction not in ("up", "down"):
            return self.send_json({"ok": False, "error": "方向参数无效"}, 400)

        cur = q(conn, """SELECT id, dtype, parent_id, sort_order
                         FROM dict_items WHERE id=%s""", (iid,), one=True)
        if not cur:
            return self.send_json({"ok": False, "error": "条目不存在"}, 404)

        op = "<" if direction == "up" else ">"
        order = "DESC" if direction == "up" else "ASC"
        nb = q(conn, f"""SELECT id, sort_order FROM dict_items
                         WHERE dtype=%s
                           AND parent_id IS NOT DISTINCT FROM %s
                           AND (sort_order, id) {op} (%s, %s)
                         ORDER BY sort_order {order}, id {order}
                         LIMIT 1""",
               (cur["dtype"], cur["parent_id"], cur["sort_order"], cur["id"]),
               one=True)
        if not nb:
            return self.send_json({"ok": True, "moved": False})

        q(conn, "UPDATE dict_items SET sort_order=%s WHERE id=%s",
          (nb["sort_order"], cur["id"]))
        q(conn, "UPDATE dict_items SET sort_order=%s WHERE id=%s",
          (cur["sort_order"], nb["id"]))
        conn.commit()
        return self.send_json({"ok": True, "moved": True})


    def api_client_enrich(self, conn, actor, f):
        """调大模型推断客户公开信息，返回预览，不直接落库。

        设计上刻意分成「推断 → 预览 → 确认保存」两步：
        模型是回忆不是查询，结果可能过时或错。让用户先看到置信度和依据，
        确认后再写库，避免把幻觉直接灌进客户档案。
        """
        if not actor["perms"].get("edit"):
            return self.send_json({"ok": False, "error": "无编辑权限"}, 403)

        name = (f.get("name") or "").strip()
        if not name:
            return self.send_json({"ok": False, "error": "公司名称不能为空"}, 400)
        if not llm_ready():
            return self.send_json({
                "ok": False,
                "error": "未配置大模型，无法自动补全。可手工填写。"}, 503)
        # 已有画像：只补空字段，已填的返回现值供前端对比
        cid = None
        raw_cid = f.get("company_id")
        if raw_cid not in (None, ""):
            try:
                cid = int(raw_cid)
            except (TypeError, ValueError):
                cid = None
        existing = None
        if cid:
            existing = q(conn, """SELECT id, name, short_name, industry,
                                         industry_id, scale, revenue,
                                         stock_code, website, note, parent_id
                                  FROM companies WHERE id=%s""", (cid,), one=True)

        # 行业清单喂给模型，限制它只能从系统已有行业里选
        opts = [r["name"] for r in q(conn, """
            SELECT name FROM industries WHERE is_active=true
            ORDER BY level, sort_order, name
        """)]

        try:
            data = ai.enrich_company(name, industry_options=opts)
        except Exception as e:
            traceback.print_exc()
            return self.send_json({"ok": False,
                                   "error": f"大模型调用失败：{e}"}, 502)

        # 子公司：尝试匹配系统内是否已存在同名公司
        subsid = data.get("subsidiaries") or []
        if not isinstance(subsid, list):
            subsid = []
        matched = []
        for sn in subsid[:20]:
            sn = str(sn).strip()
            if not sn:
                continue
            # 归一：去掉括号注释、空格，用于模糊匹配
            norm = re.sub(r"[（(][^）)]*[）)]", "", sn).strip()
            hit = q(conn, """SELECT id, name FROM companies
                             WHERE name=%s
                                OR regexp_replace(name,'[（(][^）)]*[）)]','','g')=%s
                             LIMIT 1""", (sn, norm), one=True)
            matched.append({"name": sn, "company_id": hit["id"] if hit else None,
                            "exists": bool(hit)})
        data["subsidiaries"] = matched

        # 标出哪些字段系统里已经有值（保存时不覆盖）
        if existing:
            data["_existing"] = {k: existing.get(k) for k in
                                 ("short_name", "industry", "scale", "revenue",
                                  "stock_code", "website", "note")}

        B.audit(conn, actor["id"], actor["username"], "enrich_client",
                "company", cid or 0, self.client_ip(), self.ua(),
                {"name": name, "confidence": data.get("confidence")})
        conn.commit()

        return self.send_json({"ok": True, "data": data, "model": data.get("_model")})

    def api_client_save(self, conn, actor, f):
        """保存补全结果（也用于编辑现有客户档案）。

        只写用户勾选确认过的字段；industry 同时写 industry_id 和文本冗余，
        保证既有按文本筛选的查询不用改。
        """
        if not actor["perms"].get("edit"):
            return self.send_json({"ok": False, "error": "无编辑权限"}, 403)

        try:
            cid = int(f.get("company_id") or 0)
        except (TypeError, ValueError):
            return self.send_json({"ok": False, "error": "客户 ID 无效"}, 400)
        if not q(conn, "SELECT 1 FROM companies WHERE id=%s", (cid,), one=True):
            return self.send_json({"ok": False, "error": "客户不存在"}, 404)

        fields = f.get("fields") or {}
        if not isinstance(fields, dict):
            return self.send_json({"ok": False, "error": "参数格式错误"}, 400)

        sets, params = [], []
        for col, maxlen in (("short_name", 64), ("scale", 32),
                            ("revenue", 64), ("stock_code", 32),
                            ("website", 255), ("note", None)):
            if col in fields:
                v = (fields.get(col) or "").strip()
                v = v[:maxlen] if (maxlen and v) else (v or None)
                sets.append(f"{col}=%s")
                params.append(v or None)

        # 行业：优先按 id 关联字典，再回填文本
        changed_industry = False
        if "industry" in fields:
            ind_name = (fields.get("industry") or "").strip()
            if ind_name:
                irow = q(conn, "SELECT id FROM industries WHERE name=%s",
                         (ind_name,), one=True)
                sets.append("industry_id=%s")
                params.append(irow["id"] if irow else None)
                sets.append("industry=%s")
                params.append(ind_name)
            else:
                sets.append("industry_id=NULL")
                sets.append("industry=NULL")
            changed_industry = True

        if not sets:
            return self.send_json({"ok": False, "error": "没有要保存的字段"}, 400)

        params.append(cid)
        q(conn, f"UPDATE companies SET {', '.join(sets)}, updated_at=now() "
                f"WHERE id=%s", params)

        B.audit(conn, actor["id"], actor["username"], "update_client",
                "company", cid, self.client_ip(), self.ua(),
                {"fields": list(fields.keys()), "industry": changed_industry})
        conn.commit()
        return self.send_json({"ok": True, "company_id": cid})

    def api_client_promote(self, conn, actor, f):
        """把已有公司档案显式转为客户。

        候选人的任职公司默认只是公司档案（is_client=false），不进客户列表。
        当其中某家真的成了我的客户时，用这个接口就地提升——档案只有一份，
        不会重复建档，候选人履历里的公司链接也保持有效。

        反向（取消客户身份）走同一接口，unpromote=1：只在它没有任何项目、
        联系人、合同关联时允许，否则这些业务数据会失去归属。
        """
        if not actor["perms"].get("edit"):
            return self.send_json({"ok": False, "error": "无编辑权限"}, 403)

        try:
            cid = int(f.get("company_id") or 0)
        except (TypeError, ValueError):
            return self.send_json({"ok": False, "error": "公司 ID 无效"}, 400)
        if not q(conn, "SELECT 1 FROM companies WHERE id=%s", (cid,), one=True):
            return self.send_json({"ok": False, "error": "公司不存在"}, 404)

        unpromote = str(f.get("unpromote") or "").strip() in ("1", "true", "on")

        if unpromote:
            blockers = q(conn, """
                SELECT (SELECT count(*) FROM projects WHERE client_company_id=%s) AS n_prj,
                       (SELECT count(*) FROM client_contacts WHERE company_id=%s) AS n_cc,
                       (SELECT count(*) FROM client_contracts WHERE company_id=%s) AS n_ct
            """, (cid, cid, cid), one=True)
            if blockers and (blockers["n_prj"] or blockers["n_cc"]
                             or blockers["n_ct"]):
                return self.send_json({
                    "ok": False,
                    "error": f"该公司还有 {blockers['n_prj']} 个项目、"
                             f"{blockers['n_cc']} 个联系人、"
                             f"{blockers['n_ct']} 份合同，不能取消客户身份",
                }, 409)

        q(conn, "UPDATE companies SET is_client=%s, updated_at=now() WHERE id=%s",
          (not unpromote, cid))
        B.audit(conn, actor["id"], actor["username"],
                "unpromote_client" if unpromote else "promote_client",
                "company", cid, self.client_ip(), self.ua(),
                {"is_client": not unpromote})
        conn.commit()
        return self.send_json({"ok": True, "company_id": cid,
                               "is_client": not unpromote})

    def api_create_subsidiaries(self, conn, actor, f):
        """批量把推断出的子公司建档并挂到母公司下。

        已存在的同名公司不新建，只补 parent_id（原来没有才补），
        避免一个集团反复导入造出一堆重复公司。
        """
        if not actor["perms"].get("edit"):
            return self.send_json({"ok": False, "error": "无编辑权限"}, 403)

        try:
            parent_id = int(f.get("parent_id") or 0)
        except (TypeError, ValueError):
            return self.send_json({"ok": False, "error": "母公司 ID 无效"}, 400)
        if not q(conn, "SELECT 1 FROM companies WHERE id=%s", (parent_id,), one=True):
            return self.send_json({"ok": False, "error": "母公司不存在"}, 404)

        names = f.get("names") or []
        if not isinstance(names, list) or not names:
            return self.send_json({"ok": False, "error": "没有要建档的子公司"}, 400)

        created, linked, skipped = [], [], []
        for raw in names[:30]:
            nm = str(raw).strip()[:255]
            if not nm:
                continue
            norm = re.sub(r"[（(][^）)]*[）)]", "", nm).strip()
            hit = q(conn, """SELECT id, parent_id FROM companies
                             WHERE name=%s
                                OR regexp_replace(name,'[（(][^）)]*[）)]','','g')=%s
                             LIMIT 1""", (nm, norm), one=True)
            if hit:
                if hit["id"] == parent_id:
                    continue
                if not hit["parent_id"]:
                    q(conn, "UPDATE companies SET parent_id=%s, updated_at=now() "
                            "WHERE id=%s", (parent_id, hit["id"]))
                    linked.append(nm)
                else:
                    skipped.append(nm)
                continue
            row = q(conn, """INSERT INTO companies (name, parent_id, note)
                             VALUES (%s,%s,%s) RETURNING id""",
                    (nm, parent_id, "AI 补全时推断的子公司，待核实"), one=True)
            created.append({"name": nm, "id": row["id"]})

        B.audit(conn, actor["id"], actor["username"], "create_subsidiaries",
                "company", parent_id, self.client_ip(), self.ua(),
                {"created": [c["name"] for c in created],
                 "linked": linked, "skipped": skipped})
        conn.commit()

        return self.send_json({"ok": True, "created": created,
                               "linked": linked, "skipped": skipped})

    def api_add_event(self, conn, actor, f):
        """新增一条交互流水（备注/电话/邮件/会面/微信）。

        流水是顾问判断候选人的原始依据，必须能追溯到人，
        所以写库同时留审计；失败要让前端看到原因而不是静默。
        """
        if not actor["perms"].get("edit"):
            return self.send_json({"ok": False, "error": "无编辑权限"}, 403)

        try:
            person_id = int(f.get("person_id") or 0)
        except (TypeError, ValueError):
            return self.send_json({"ok": False, "error": "人才 ID 无效"}, 400)

        content = (f.get("content") or "").strip()
        if not content:
            return self.send_json({"ok": False, "error": "内容不能为空"}, 400)
        if len(content) > 4000:
            return self.send_json({"ok": False, "error": "内容过长（上限 4000 字）"}, 400)

        etype = (f.get("etype") or "note").strip()
        # 表上有 CHECK 约束，只允许 note/call/email/meeting/quick
        if etype not in ("note", "call", "email", "meeting", "quick"):
            etype = "note"
        quick_tag = (f.get("quick_tag") or "").strip()[:32] or None

        # 确认人才存在且未删除
        person = q(conn, """SELECT id, name FROM persons
                            WHERE id=%s AND deleted_at IS NULL""",
                   (person_id,), one=True)
        if not person:
            return self.send_json({"ok": False, "error": "人才不存在"}, 404)

        row = q(conn, """INSERT INTO person_events
                           (person_id, etype, content, quick_tag, created_by)
                         VALUES (%s,%s,%s,%s,%s) RETURNING id""",
                (person_id, etype, content, quick_tag, actor["id"]), one=True)

        B.audit(conn, actor["id"], actor["username"], "add_event",
                "person", person_id, self.client_ip(), self.ua(),
                {"event_id": row["id"], "etype": etype, "tag": quick_tag})
        conn.commit()

        return self.send_json({"ok": True, "event_id": row["id"],
                               "person_name": person["name"]})

    def api_create_person(self, conn, actor, f):
        """手工录入单个人才"""
        if not actor["perms"].get("edit"):
            return self.send_json({"ok": False, "error": "无编辑权限"}, 403)

        name = (f.get("name") or "").strip()
        if not name:
            return self.send_json({"ok": False, "error": "姓名必填"}, 400)

        # 只取表单里出现的字段，空串→None（不写空值污染库）
        cols = ["gender", "city", "education_level", "school", "major",
                "current_title", "current_level", "current_dept",
                "reports_to_name", "team_size", "years_exp",
                "salary_current", "salary_expected", "salary_expected_note",
                "job_status", "intent", "source_channel", "birth_date"]
        fields = {}
        for k in cols:
            v = (f.get(k) or "").strip()
            if not v:
                continue
            if k in ("team_size",):
                try:
                    v = int(v)
                except ValueError:
                    continue
            elif k in ("salary_current", "salary_expected", "years_exp"):
                try:
                    v = float(v)
                except ValueError:
                    continue
            fields[k] = v

        # 公司名 → companies 实体（不存在则建）
        co_name = (f.get("current_company") or "").strip()
        try:
            if co_name:
                cid, _created = ai.ensure_company(conn, actor, co_name, None,
                                                  self.client_ip(), self.ua())
                if cid:
                    fields["current_company_id"] = cid

            pid = B.create_person_v2(conn, actor, {"name": name, **fields},
                                     ip=self.client_ip(), ua=self.ua())

            # 联系方式（加密存储）
            for ctype, key in (("phone", "phone"), ("email", "email"),
                               ("wechat", "wechat")):
                val = (f.get(key) or "").strip()
                if not val:
                    continue
                q(conn, """INSERT INTO person_contacts
                           (person_id, ctype, value_enc, value_hash, is_primary)
                           VALUES (%s,%s,%s,%s,true)""",
                  (pid, ctype, core.encrypt(val), core.blind_hash(val)))

            # 可选：直接入项
            pj = (f.get("project_id") or "").strip()
            if pj:
                try:
                    B.add_candidate(conn, actor, int(pj), pid,
                                    note="手工录入时直接入项",
                                    ip=self.client_ip(), ua=self.ua())
                except Exception:
                    pass

            conn.commit()
            return self.send_json({"ok": True, "person_id": pid, "name": name})
        except Exception as e:
            conn.rollback()
            return self.send_json({"ok": False, "error": str(e)}, 400)


    # ---------- GET ----------
    def do_get(self, conn, actor, path, g):
        parts = [p for p in path.split("/") if p]

        if not parts:
            return self.page_dashboard(conn, actor)

        head = parts[0]
        if head == "talent":
            if len(parts) > 1 and parts[1] == "new":
                return self.page_talent_new(conn, actor)
            # /talent/company/<id> —— 公司档案页。必须放在详情之前判断，
            # 否则 parts[1]="company" 会被当成人才 id 交给详情页。
            if len(parts) > 2 and parts[1] == "company":
                return self.page_company_detail(conn, actor, parts[2], g)
            if len(parts) > 1:
                return self.page_talent_detail(conn, actor, parts[1], g)
            return self.page_talent_list(conn, actor, g)
        if head == "projects":
            if len(parts) > 1 and parts[1] == "new":
                return self.page_project_new(conn, actor)
            # /projects/<id>/sourcing —— 寻访路径。必须放在详情之前判断，
            # 否则 parts[1] 会被当成项目 id 交给详情页。
            if len(parts) > 2 and parts[2] == "sourcing":
                return self.page_project_sourcing(conn, actor, parts[1], g)
            # /projects/<id>/edit —— 必须放在详情之前判断，
            # 否则 parts[1] 会被当成 id 交给详情页
            if len(parts) > 2 and parts[2] == "edit":
                return self.page_project_edit(conn, actor, parts[1])
            if len(parts) > 1:
                return self.page_project_detail(conn, actor, parts[1], g)
            return self.page_project_list(conn, actor, g)
        if head == "clients":
            if len(parts) > 1 and parts[1] == "new":
                return self.page_client_new(conn, actor)
            if len(parts) > 1:
                return self.page_client_detail(conn, actor, parts[1], g)
            return self.page_clients(conn, actor, g)
        if head == "export":
            return self.do_export(conn, actor, parts)
        if head == "mapping":
            return self.page_mapping(conn, actor, g)
        if head == "reports":
            return self.page_reports(conn, actor, g)
        if head == "settings":
            return self.page_settings(conn, actor, g)
        if head == "password":
            return self.page_password(conn, actor, g)
        if head == "dicts":
            return self.page_dicts(conn, actor, g)
        if head == "company-profiles":
            if len(parts) > 1:
                return self.page_company_profile(conn, actor, parts[1], g)
            return self.page_company_profiles(conn, actor, g)
        if head == "audit":
            return self.page_audit(conn, actor, g)

        return self.send_html(render("error.html", user=actor, code=404,
                                     message="页面不存在"), 404)

    # ---------- PDF 导出 ----------
    def do_export(self, conn, actor, parts):
        """GET /export/project/<id>.pdf | /export/person/<id>.pdf

        导出是敏感动作：每条记录写 exports 表 + 审计日志，
        做到「谁在什么时候导了谁」可追溯。
        """
        if not A.has_perm(actor, "export"):
            return self.send_html(render("error.html", user=actor, code=403,
                                         message="无导出权限，请联系管理员开通"), 403)
        if not TM_PDF_OK:
            return self.send_html(render("error.html", user=actor, code=503,
                                         message=f"PDF 组件未就绪：{TM_PDF_ERR}"), 503)

        if len(parts) < 3:
            return self.send_html(render("error.html", user=actor, code=404,
                                         message="导出路径不完整"), 404)

        kind = parts[1]
        raw = parts[2]
        sid = raw[:-4] if raw.endswith(".pdf") else raw
        try:
            oid = int(sid)
        except ValueError:
            return self.send_html(render("error.html", user=actor, code=400,
                                         message="ID 无效"), 400)

        try:
            if kind == "project":
                pdf, meta = report.build_project_report(conn, actor, oid)
                fname = f"人才推荐报告-{meta['project_name']}-{_today()}.pdf"
            elif kind == "person":
                pdf, meta = report.build_person_report(conn, actor, oid)
                fname = f"候选人评估报告-{meta['person_name']}-{_today()}.pdf"
            elif kind == "client":
                pdf, meta = report.build_client_report(conn, actor, oid)
                fname = f"客户深度报告-{meta['company_name']}-{_today()}.pdf"
            else:
                return self.send_html(render("error.html", user=actor, code=404,
                                             message="不支持的导出类型"), 404)
        except ValueError as e:
            return self.send_html(render("error.html", user=actor, code=404,
                                         message=str(e)), 404)
        except Exception:
            traceback.print_exc()
            return self.send_html(render("error.html", user=actor, code=500,
                                         message="报告生成失败，请查看服务日志"), 500)

        # 留痕：exports 表 + 审计
        # 用 bizv2.audit（v2 列名 entity_type/entity_id）；
        # core.audit 是 v1 遗留签名（object_type），不能用于 v2 表。
        try:
            q(conn, """INSERT INTO exports
                         (requester_id, export_type, target_id, project_id,
                          status, reason, approved_at, approver_id)
                       VALUES (%s,%s,%s,%s,'approved',%s,now(),%s)""",
              (actor["id"], meta["type"] + "_pdf", oid,
               oid if meta["type"] == "project" else None,
               f"在线导出（{meta.get('footnotes', 0)} 条来源脚注）",
               actor["id"]))
            B.audit(conn, actor["id"], actor["username"], "export_pdf",
                    meta["type"], oid, self.client_ip(), self.ua(),
                    {"filename": fname, "bytes": len(pdf),
                     "footnotes": meta.get("footnotes", 0)})
            conn.commit()
        except Exception:
            # 留痕失败不应阻断下载，但要回滚避免污染事务
            traceback.print_exc()
            try:
                conn.rollback()
            except Exception:
                pass

        return self.send_file(pdf, fname)

    # ---------- 页面：仪表盘 ----------
    def page_dashboard(self, conn, actor):
        stats = {
            "persons": q(conn, "SELECT count(*) n FROM persons "
                               "WHERE deleted_at IS NULL", one=True)["n"],
            "projects": q(conn, "SELECT count(*) n FROM projects "
                                "WHERE status='open'", one=True)["n"],
            "active_pc": q(conn, """SELECT count(*) n FROM project_candidates
                                    WHERE stage NOT IN ('split_done','rejected')""",
                           one=True)["n"],
            "stale": q(conn, """SELECT count(*) n FROM project_candidates
                                WHERE stage NOT IN ('split_done','rejected')
                                  AND stage_updated_at < now() - interval '14 days'""",
                       one=True)["n"],
        }

        # 最近动作（本项目里最值得看的一栏）
        # 默认只看 10 条，够扫一眼；要看全量去项目页的阶段流水
        recent = q(conn, """
            SELECT sl.created_at, sl.from_stage, sl.to_stage, sl.note,
                   u.display_name AS op,
                   p.name AS person_name, p.id AS person_id,
                   pr.code AS project_code, pr.name AS project_name, pr.id AS project_id
            FROM stage_logs sl
            JOIN project_candidates pc ON pc.id = sl.pc_id
            JOIN persons p ON p.id = pc.person_id
            JOIN projects pr ON pr.id = pc.project_id
            LEFT JOIN users u ON u.id = sl.operator_id
            ORDER BY sl.id DESC LIMIT 10
        """)
        recent_total = q(conn, "SELECT count(*) n FROM stage_logs", one=True)["n"]

        # 需要管一下的项目
        lp = B.list_projects(conn, actor, {"needs_attention": True}, limit=5)

        # 低置信度字段待核实
        low = q(conn, """
            SELECT DISTINCT ON (fp.entity_type, fp.entity_id, fp.field_name)
                   fp.entity_type, fp.entity_id, fp.field_name, fp.confidence,
                   p.name AS person_name
            FROM field_provenance fp
            LEFT JOIN persons p ON p.id = fp.entity_id AND fp.entity_type='person'
            WHERE fp.confidence < 0.5 AND fp.verify_status <> 'confirmed'
            ORDER BY fp.entity_type, fp.entity_id, fp.field_name,
                     fp.collected_at DESC
            LIMIT 8
        """)

        return self.send_html(render("dashboard.html", user=actor, nav="dashboard",
                                     stats=stats, recent=recent,
                                     recent_total=recent_total,
                                     attention=lp["attention"],
                                     client_dist=lp["client_dist"],
                                     low_conf=low))

    # ---------- 页面：人才列表 ----------
    def _talent_filter(self, g):
        """把 querystring 解析成筛选字典。

        列表页和详情页都必须走这一个函数：
        详情页左边也要显示同一棵筛选树，如果两边各解析一遍，
        迟早出现「列表页按 y_min 筛了，详情页左栏却不认」这种错位。
        """
        f = {
            "keyword": g.get("keyword"), "name": g.get("name"),
            "company": g.get("company"), "title": g.get("title"),
            "industry": g.get("industry"), "function": g.get("function"),
            "city": g.get("city"), "education": g.get("education"),
            "status": g.get("status"), "tag": g.get("tag"),
            "contacted": g.get("contacted"), "owner": g.get("owner"),
            "locked": g.get("locked"), "gender": g.get("gender"),
        }
        if g.get("y_min") or g.get("y_max"):
            f["years"] = [g.get("y_min") or None, g.get("y_max") or None]
        if g.get("a_min") or g.get("a_max"):
            f["age"] = [g.get("a_min") or None, g.get("a_max") or None]
        if g.get("s_min") or g.get("s_max"):
            f["salary"] = [g.get("s_min") or None, g.get("s_max") or None]
        return f

    def page_talent_list(self, conn, actor, g):
        f = self._talent_filter(g)

        try:
            page = max(1, int(g.get("page") or 1))
        except ValueError:
            page = 1
        limit = 50
        res = B.search_persons(conn, actor, f, sort=g.get("sort") or "recent",
                               limit=limit, offset=(page - 1) * limit)

        # 分页链接保留筛选条件（去掉 page 自身）
        qs = "&".join(f"{k}={v}" for k, v in g.items()
                      if k != "page" and v not in (None, ""))

        return self.send_html(render("talent_list.html", user=actor, nav="talent",
                                     res=res, f=f, g=g, page=page, qs=qs,
                                     tree=self._talent_tree(conn, actor, f),
                                     dims=B.SEARCH_DIMS))

    # ---------- 页面：新增人才 ----------
    def page_talent_new(self, conn, actor):
        # 可入项的项目（手工录入时可直接挂项目）
        projects = q(conn, """
            SELECT id, code, name FROM projects
            WHERE status='open' ORDER BY
              CASE priority WHEN 'A' THEN 0 WHEN 'B' THEN 1 ELSE 2 END, id DESC
            LIMIT 100
        """)
        return self.send_html(render("talent_new.html", user=actor, nav="talent",
                                     projects=projects, llm_ok=llm_ready(),
                                     supported=sorted(resume_parse.SUPPORTED)
                                     if resume_parse else []))

    # ---------- 页面：人才详情 ----------
    def page_talent_detail(self, conn, actor, sid, g):
        try:
            pid = int(sid)
        except ValueError:
            return self.send_html(render("error.html", user=actor, code=404,
                                         message="人才不存在"), 404)

        person = B.get_person(conn, actor, pid)
        if not person:
            return self.send_html(render("error.html", user=actor, code=404,
                                         message="人才不存在或已合并"), 404)

        exps = B.get_experiences(conn, pid)
        prov = B.get_provenance(conn, "person", pid)

        # 当前在跟的项目
        my_projects = q(conn, """
            SELECT pc.id AS pc_id, pc.stage, pc.stage_updated_at,
                   pr.id AS project_id, pr.code, pr.name, pr.location,
                   c.name AS client_name,
                   EXTRACT(day FROM now() - pc.stage_updated_at)::int AS days_in_stage
            FROM project_candidates pc
            JOIN projects pr ON pr.id = pc.project_id
            LEFT JOIN companies c ON c.id = pr.client_company_id
            WHERE pc.person_id=%s
            ORDER BY pc.stage_updated_at DESC
        """, (pid,))

        events = q(conn, """
            SELECT ev.*, u.display_name AS by_name
            FROM person_events ev LEFT JOIN users u ON u.id = ev.created_by
            WHERE ev.person_id=%s ORDER BY ev.created_at DESC LIMIT 60
        """, (pid,))

        contacts = q(conn, """SELECT * FROM person_contacts
                              WHERE person_id=%s ORDER BY is_primary DESC""", (pid,))
        if not actor["perms"].get("view_contact"):
            contacts = []
        else:
            # value_enc 是 Fernet 密文，展示前解密；解不开就降级显示掩码，
            # 不把异常抛给页面（历史数据可能用了旧密钥）
            for c in contacts:
                try:
                    c["value_dec"] = core.decrypt(c["value_enc"])
                except Exception:
                    # 解密失败（多半是历史数据用了旧密钥），给明确提示而不是空白
                    c["value_dec"] = "（解密失败，请联系管理员）"
                c["ctype_label"] = {"phone": "手机", "email": "邮箱",
                                    "wechat": "微信", "other": "其他"}.get(
                                        c["ctype"], c["ctype"])

        exp_extra = q(conn, """SELECT * FROM person_experiences
                               WHERE person_id=%s ORDER BY is_current DESC,
                               sort_order, start_ym DESC NULLS LAST""", (pid,))
        clients = q(conn, """SELECT * FROM person_client_accounts
                             WHERE person_id=%s ORDER BY id""", (pid,))
        channels = q(conn, """SELECT * FROM person_channels
                              WHERE person_id=%s ORDER BY province""", (pid,))
        skills = q(conn, """SELECT skill FROM person_skills
                            WHERE person_id=%s ORDER BY skill""", (pid,))

        # 匹配区：排序实时算，理由读缓存（不自动调模型，省钱）
        mv = match_view(conn, "person2project", pid, limit=8)

        company = None
        if person.get("current_company_id"):
            company = B.get_company(conn, person["current_company_id"])

        return self.send_html(render("talent_detail.html", user=actor, nav="talent",
                                     p=person, exps=exp_extra, prov=prov,
                                     my_projects=my_projects, events=events,
                                     contacts=contacts, clients=clients,
                                     channels=channels, skills=skills,
                                     matches=mv["items"],
                                     match_subject=mv["subject"],
                                     match_engine=mv["engine"],
                                     match_llm_ok=llm_ready(),
                                     rejected_count=len(mv["rejected"]),
                                     company=company,
                                     stage_labels=B.STAGE_LABELS,
                                     stage_next=B.STAGE_NEXT,
                                     # 左侧筛选栏：用与列表页完全相同的一套口径，
                                     # 保证"从列表点进来时，左栏的数字和状态一模一样"。
                                     f=self._talent_filter(g),
                                     tree=self._talent_tree(
                                         conn, actor, self._talent_filter(g)),
                                     back_qs=self._back_qs(g)))

    # ---------- 页面：公司档案 ----------
    def page_company_detail(self, conn, actor, sid, g):
        """公司档案页：候选人履历里的公司，从人才详情点进来。

        为什么不能直接跳客户 360：客户页讲的是「这家公司作为客户我们做到哪一步」
        （在招项目/联系人/合同），而这里要看的是「这家公司是什么来头、
        我们库里有谁在这家待过」。候选人老东家绝大多数根本不是客户，
        跳过去只会看到一个空壳业务面，还容易让人误以为它是客户。

        所以这个页面留在人才模块里（nav=talent、左栏还是人才筛选树），
        只在真的是客户时给一个进客户 360 的入口。
        """
        try:
            cid = int(sid)
        except (TypeError, ValueError):
            return self.send_html(render("error.html", user=actor, code=404,
                                         message="公司不存在"), 404)

        co = q(conn, """
            SELECT c.*, p.name AS parent_name
            FROM companies c LEFT JOIN companies p ON p.id = c.parent_id
            WHERE c.id=%s
        """, (cid,), one=True)
        if not co:
            return self.send_html(render("error.html", user=actor, code=404,
                                         message="公司不存在"), 404)

        subs = q(conn, """
            SELECT c.id, c.name, c.short_name, c.industry, c.scale,
                   (SELECT count(*) FROM persons x
                    WHERE x.current_company_id=c.id AND x.deleted_at IS NULL
                      AND x.merged_into IS NULL) AS n_person
            FROM companies c WHERE c.parent_id=%s ORDER BY c.id
        """, (cid,))

        # 人才可见范围与列表页保持同一口径，否则这里会看到列表里看不到的人
        sc_sql, sc_params = B._data_scope_clause(actor)
        sc_and = f" AND {sc_sql}" if sc_sql else ""

        # 当前在这家公司的人
        current = q(conn, f"""
            SELECT p.id, p.name, p.current_title, p.current_dept, p.city,
                   p.education_level, p.years_exp, p.job_status,
                   u.display_name AS owner_name
            FROM persons p LEFT JOIN users u ON u.id = p.owner_id
            WHERE p.current_company_id=%s AND p.deleted_at IS NULL
              AND p.merged_into IS NULL {sc_and}
            ORDER BY p.updated_at DESC NULLS LAST, p.id DESC
            LIMIT 200
        """, [cid] + sc_params)

        # 曾经在这家公司、现在不在的人：按履历里的 company_id 关联
        past = q(conn, f"""
            SELECT p.id, p.name, p.current_title, p.city,
                   e.title AS exp_title, e.dept AS exp_dept,
                   e.start_ym, e.end_ym, e.is_current,
                   c2.name AS now_company_name
            FROM person_experiences e
            JOIN persons p ON p.id = e.person_id
            LEFT JOIN companies c2 ON c2.id = p.current_company_id
            WHERE e.company_id=%s
              AND p.deleted_at IS NULL AND p.merged_into IS NULL
              AND (p.current_company_id IS DISTINCT FROM %s)
              {sc_and}
            ORDER BY e.start_ym DESC NULLS LAST, p.id DESC
            LIMIT 200
        """, [cid, cid] + sc_params)

        # 返回层级：公司档案是从某个人的详情页点进来的，返回就该回到那个人，
        # 而不是把人甩回人才列表（用户会觉得「我刚才看的那个人呢？」）。
        # from 只认整数 id，且必须是当前用户看得见的人，否则退回列表。
        back_person = None
        from_pid = g.get("from")
        if from_pid:
            try:
                back_person = B.get_person(conn, actor, int(from_pid))
            except (TypeError, ValueError):
                back_person = None

        # 有没有深度档案：决定入口按钮上要不要标「已建档」。
        # 单独查一次，而不是 JOIN 进上面的公司查询——上面那条还要给
        # 母子公司用，混进来容易列名打架。
        has_profile = bool(q(conn, "SELECT 1 FROM company_profiles "
                                   "WHERE company_id=%s", (cid,), one=True))

        return self.send_html(render("company_detail.html", user=actor,
                                     nav="talent", co=co, subs=subs,
                                     current=current, past=past,
                                     has_profile=has_profile,
                                     back_person=back_person,
                                     f=self._talent_filter(g),
                                     tree=self._talent_tree(
                                         conn, actor, self._talent_filter(g)),
                                     # from 是导航参数，不能混进返回列表的筛选串
                                     back_qs=self._back_qs(g, skip=("from",))))

    def _has_col(self, conn, table, col):
        r = q(conn, """SELECT 1 FROM information_schema.columns
                       WHERE table_schema='public' AND table_name=%s
                         AND column_name=%s""", (table, col), one=True)
        return bool(r)

    # ---------- 页面：公司档案（设置入口） ----------
    def page_company_profiles(self, conn, actor, g):
        """公司档案列表：从设置页进来，集中维护所有公司的深度档案。

        为什么单独开一页而不是塞进设置页：档案是业务数据（一家公司一屏正文），
        塞进设置页会把「系统配置」和「业务内容」搅在一起。
        设置页只放入口。
        """
        if not actor["perms"].get("edit"):
            return self.send_html(
                render("error.html", user=actor, code=403,
                       message="公司档案维护需要编辑权限。"), 403)

        kw = (g.get("keyword") or "").strip()
        only = (g.get("only") or "").strip()   # all / has / none

        where = ["1=1"]
        params = []
        if kw:
            where.append("(c.name ILIKE %s OR c.short_name ILIKE %s)")
            params += ["%%%s%%" % kw, "%%%s%%" % kw]
        if only == "has":
            where.append("p.company_id IS NOT NULL")
        elif only == "none":
            where.append("p.company_id IS NULL")

        rows = q(conn, f"""
            SELECT c.id, c.name, c.short_name, c.industry, c.is_client,
                   (p.company_id IS NOT NULL) AS has_profile,
                   p.updated_at AS profile_updated_at,
                   p.source AS profile_source,
                   p.confidence AS profile_confidence,
                   (SELECT count(*) FROM company_competitors cc
                    WHERE cc.company_id=c.id) AS n_competitors,
                   (SELECT count(*) FROM persons x
                    WHERE x.current_company_id=c.id AND x.deleted_at IS NULL
                      AND x.merged_into IS NULL) AS n_person
            FROM companies c
            LEFT JOIN company_profiles p ON p.company_id=c.id
            WHERE {' AND '.join(where)}
            ORDER BY (p.company_id IS NOT NULL) DESC,
                     (p.updated_at IS NULL), p.updated_at DESC NULLS LAST,
                     c.name
            LIMIT 500
        """, params)

        stats = q(conn, """
            SELECT count(*) AS n_company,
                   (SELECT count(*) FROM company_profiles) AS n_profile,
                   (SELECT count(*) FROM company_competitors) AS n_link
            FROM companies
        """, one=True)

        return self.send_html(render("company_profiles.html", user=actor,
                                     nav="settings", rows=rows,
                                     stats=stats, keyword=kw, only=only,
                                     llm_ok=llm_ready()))

    def page_company_profile(self, conn, actor, cid, g):
        """单家公司的档案详情与编辑页。"""
        if not actor["perms"].get("edit"):
            return self.send_html(
                render("error.html", user=actor, code=403,
                       message="公司档案维护需要编辑权限。"), 403)

        try:
            cid = int(cid)
        except (TypeError, ValueError):
            return self.send_html(render("error.html", user=actor, code=404,
                                         message="公司不存在"), 404)

        co = q(conn, """SELECT c.*, pa.name AS parent_name
                        FROM companies c
                        LEFT JOIN companies pa ON pa.id=c.parent_id
                        WHERE c.id=%s""", (cid,), one=True)
        if not co:
            return self.send_html(render("error.html", user=actor, code=404,
                                         message="公司不存在"), 404)

        prof = q(conn, "SELECT * FROM company_profiles WHERE company_id=%s",
                 (cid,), one=True) or {}

        comps = q(conn, """
            SELECT cc.competitor_id AS id, cc.note, c.name, c.short_name,
                   c.industry, c.is_client,
                   (cp.company_id IS NOT NULL) AS has_profile
            FROM company_competitors cc
            JOIN companies c ON c.id = cc.competitor_id
            LEFT JOIN company_profiles cp ON cp.company_id = c.id
            WHERE cc.company_id=%s
            ORDER BY c.name
        """, (cid,))

        # 反向：谁把这家公司列为竞争对手
        rivals = q(conn, """
            SELECT cc.company_id AS id, cc.note, c.name
            FROM company_competitors cc
            JOIN companies c ON c.id = cc.company_id
            WHERE cc.competitor_id=%s
            ORDER BY c.name
        """, (cid,))

        return self.send_html(render("company_profile.html", user=actor,
                                     nav="settings", co=co, prof=prof,
                                     comps=comps, rivals=rivals,
                                     template=ai.PROFILE_TEMPLATE if ai else [],
                                     list_fields=(ai.PROFILE_LIST_FIELDS
                                                  if ai else []),
                                     llm_ok=llm_ready(),
                                     saved=(g.get("saved") == "1"),
                                     created=(g.get("created") or "").strip()))

    def api_company_profile_ai(self, conn, actor, f):
        """调大模型生成公司档案，返回预览，不直接落库。

        和客户补全同一个思路：模型是回忆不是查询，结果可能过时或错。
        让用户先看到置信度、确认后再写库，避免把幻觉灌进档案。
        """
        if not actor["perms"].get("edit"):
            return self.send_json({"ok": False, "error": "无编辑权限"}, 403)
        if not llm_ready():
            return self.send_json({
                "ok": False,
                "error": "未配置大模型，无法自动生成。可手工填写。"}, 503)

        try:
            cid = int(f.get("company_id") or 0)
        except (TypeError, ValueError):
            return self.send_json({"ok": False, "error": "公司 ID 无效"}, 400)
        co = q(conn, "SELECT id, name FROM companies WHERE id=%s", (cid,),
               one=True)
        if not co:
            return self.send_json({"ok": False, "error": "公司不存在"}, 404)

        existing = q(conn, "SELECT * FROM company_profiles WHERE company_id=%s",
                     (cid,), one=True) or {}

        opts = [r["name"] for r in q(conn, """
            SELECT name FROM industries WHERE is_active=true
            ORDER BY level, sort_order, name
        """)]

        try:
            data = ai.research_company(co["name"], existing=existing,
                                       industry_options=opts)
        except Exception as e:
            traceback.print_exc()
            return self.send_json({"ok": False,
                                   "error": f"大模型调用失败：{e}"}, 502)

        # 竞争对手：标出库里是否已有同名公司，前端据此提示「建档 / 关联已有」
        comps = []
        for c in data.get("competitors") or []:
            nm = (c.get("name") or "").strip()
            if not nm:
                continue
            norm = re.sub(r"[（(][^）)]*[）)]", "", nm).strip()
            hit = q(conn, """SELECT id, name FROM companies
                             WHERE name=%s
                                OR regexp_replace(name,'[（(][^）)]*[）)]','','g')=%s
                             LIMIT 1""", (nm, norm), one=True)
            comps.append({"name": nm, "note": c.get("note") or "",
                          "company_id": hit["id"] if hit else None,
                          "exists": bool(hit)})
        data["competitors"] = comps

        # 标出哪些字段已经有人工填写的值：前端默认不勾选，避免覆盖人工内容
        data["_existing"] = {k: existing.get(k) for k in
                             (ai.PROFILE_FIELDS if ai else [])}

        B.audit(conn, actor["id"], actor["username"], "research_company",
                "company", cid, self.client_ip(), self.ua(),
                {"name": co["name"], "confidence": data.get("confidence")})
        conn.commit()

        return self.send_json({"ok": True, "data": data,
                               "model": data.get("_model")})

    def api_company_profile_save(self, conn, actor, f):
        """保存公司档案。只写前端传上来的字段，没传的不动。

        竞争对手同时处理：库里没有的公司自动建档（is_client=false，
        绝不能因为是竞争对手就变成客户），再写关联。
        """
        if not actor["perms"].get("edit"):
            return self.send_json({"ok": False, "error": "无编辑权限"}, 403)

        try:
            cid = int(f.get("company_id") or 0)
        except (TypeError, ValueError):
            return self.send_json({"ok": False, "error": "公司 ID 无效"}, 400)
        co = q(conn, "SELECT id, name FROM companies WHERE id=%s", (cid,),
               one=True)
        if not co:
            return self.send_json({"ok": False, "error": "公司不存在"}, 404)

        fields = f.get("fields") or {}
        if not isinstance(fields, dict):
            return self.send_json({"ok": False, "error": "参数格式错误"}, 400)

        allowed = set(ai.PROFILE_FIELDS if ai else []) | {"strengths",
                                                          "weaknesses"}

        # 值分两类记：带参数的（col, value）和不带参数的（col, SQL 表达式，
        # 比如 now()）。以前只用 sets 记字符串，再靠 split("=") 拆列名拼
        # INSERT，一旦混进 now() 这种没有参数值的表达式，占位符和参数个数
        # 就对不上，直接 IndexError 500。分开记就不可能再错位。
        pairs = []      # [(col, value)]
        exprs = []      # [(col, "now()")]
        for k, v in fields.items():
            if k not in allowed:
                continue
            v = ("" if v is None else str(v)).strip()
            pairs.append((k, v or None))

        source = (f.get("source") or "manual").strip()
        if source not in ("manual", "ai", "ai_edited"):
            source = "manual"
        pairs.append(("source", source))
        if source in ("ai", "ai_edited"):
            pairs.append(("confidence",
                          (f.get("confidence") or "")[:16] or None))
            pairs.append(("confidence_note",
                          (f.get("confidence_note") or "")[:500] or None))
            pairs.append(("model", (f.get("model") or "")[:64] or None))
            exprs.append(("generated_at", "now()"))
        pairs.append(("updated_by", actor["id"]))
        exprs.append(("updated_at", "now()"))

        exists = q(conn, "SELECT 1 FROM company_profiles WHERE company_id=%s",
                   (cid,), one=True)
        if exists:
            sets = [f"{c}=%s" for c, _ in pairs] + [f"{c}={e}" for c, e in exprs]
            q(conn, f"UPDATE company_profiles SET {', '.join(sets)} "
                    f"WHERE company_id=%s", [v for _, v in pairs] + [cid])
        else:
            cols = [c for c, _ in pairs] + [c for c, _ in exprs]
            vals = [v for _, v in pairs]
            ph = ["%s"] * len(pairs) + [e for _, e in exprs]
            q(conn, f"INSERT INTO company_profiles (company_id, {', '.join(cols)}) "
                    f"VALUES (%s, {', '.join(ph)})", [cid] + vals)

        # 竞争对手：整体替换这份关联表
        created, linked = [], []
        if isinstance(f.get("competitors"), list):
            q(conn, "DELETE FROM company_competitors WHERE company_id=%s",
              (cid,))
            for it in f["competitors"][:30]:
                if isinstance(it, str):
                    nm, note = it.strip(), ""
                elif isinstance(it, dict):
                    nm = (it.get("name") or "").strip()
                    note = (it.get("note") or "").strip()
                else:
                    continue
                if not nm:
                    continue
                nm = nm[:255]
                norm = re.sub(r"[（(][^）)]*[）)]", "", nm).strip()
                hit = q(conn, """SELECT id FROM companies
                                 WHERE name=%s
                                    OR regexp_replace(name,'[（(][^）)]*[）)]','','g')=%s
                                 LIMIT 1""", (nm, norm), one=True)
                if hit:
                    comp_id = hit["id"]
                    linked.append(nm)
                else:
                    row = q(conn, """INSERT INTO companies (name, note, is_client)
                                     VALUES (%s,%s,false) RETURNING id""",
                            (nm, "公司档案的竞争对手"), one=True)
                    comp_id = row["id"]
                    created.append(nm)
                if comp_id == cid:
                    continue
                q(conn, """INSERT INTO company_competitors
                           (company_id, competitor_id, note)
                           VALUES (%s,%s,%s)
                           ON CONFLICT (company_id, competitor_id)
                           DO UPDATE SET note=EXCLUDED.note""",
                  (cid, comp_id, note[:200] or None))

        B.audit(conn, actor["id"], actor["username"], "save_company_profile",
                "company", cid, self.client_ip(), self.ua(),
                {"name": co["name"], "source": source,
                 "competitors_created": len(created)})
        conn.commit()

        return self.send_json({"ok": True, "created": created,
                               "linked": linked})

    def api_company_competitor_remove(self, conn, actor, f):
        """解除一条竞争对手关联（不删公司档案本身）。"""
        if not actor["perms"].get("edit"):
            return self.send_json({"ok": False, "error": "无编辑权限"}, 403)
        try:
            cid = int(f.get("company_id") or 0)
            comp_id = int(f.get("competitor_id") or 0)
        except (TypeError, ValueError):
            return self.send_json({"ok": False, "error": "参数无效"}, 400)
        q(conn, """DELETE FROM company_competitors
                   WHERE company_id=%s AND competitor_id=%s""", (cid, comp_id))
        conn.commit()
        return self.send_json({"ok": True})

    def _back_qs(self, g, skip=()):
        """「返回上一级」要带回的查询串。

        详情页本身不接收筛选参数以外的查询串（id 在 path 里），
        但用户从「产业=制造 且 城市=杭州」的列表点进来时，
        返回必须回到那个筛选结果，而不是清空重来。
        所以把详情页收到的查询串原样带到返回链接上。

        skip：导航参数（比如公司档案页的 from=人才id）不能混进返回链接，
        否则「返回人才列表」会带上一个列表页不认识的参数。
        """
        return "&".join(f"{k}={v}" for k, v in g.items()
                        if v not in (None, "") and k not in skip)

    # ---------- 页面：新建项目 ----------
    def page_project_new(self, conn, actor):
        if not actor["perms"].get("edit"):
            return self.send_html(render("error.html", user=actor, code=403,
                                         message="无编辑权限"), 403)
        clients = q(conn, """SELECT id, name FROM companies
                             WHERE is_client
                             ORDER BY name LIMIT 500""")
        return self.send_html(render("project_new.html", user=actor,
                                     nav="project", clients=clients))

    def page_project_edit(self, conn, actor, sid):
        """编辑项目。字段候选与新建页同源，避免两处下拉不一致。"""
        if not actor["perms"].get("edit"):
            return self.send_html(render("error.html", user=actor, code=403,
                                         message="无编辑权限"), 403)
        try:
            pid = int(sid)
        except (TypeError, ValueError):
            return self.send_html(render("error.html", user=actor, code=404,
                                         message="项目不存在"), 404)

        pr = q(conn, """
            SELECT pr.*, c.name AS client_name
            FROM projects pr LEFT JOIN companies c ON c.id=pr.client_company_id
            WHERE pr.id=%s
        """, (pid,), one=True)
        if not pr:
            return self.send_html(render("error.html", user=actor, code=404,
                                         message="项目不存在"), 404)

        if not actor["perms"].get("view_all") and pr["owner_id"] != actor["id"]:
            return self.send_html(
                render("error.html", user=actor, code=403,
                       message="只能修改自己负责的项目"), 403)

        clients = q(conn, """SELECT id, name FROM companies
                             WHERE is_client
                             ORDER BY name LIMIT 500""")
        owners = q(conn, """SELECT id, username, display_name FROM users
                            WHERE is_active ORDER BY id""")
        return self.send_html(render("project_edit.html", user=actor,
                                     nav="project", pr=pr, clients=clients,
                                     owners=owners,
                                     industries=self._dict_tree(conn, "industry")))

    # ---------- 页面：新建客户 ----------
    def page_client_new(self, conn, actor):
        if not actor["perms"].get("edit"):
            return self.send_html(render("error.html", user=actor, code=403,
                                         message="无编辑权限"), 403)
        parents = q(conn, """SELECT id, name FROM companies
                             WHERE is_client AND parent_id IS NULL
                             ORDER BY name LIMIT 300""")
        return self.send_html(render("client_new.html", user=actor,
                                     nav="clients", parents=parents,
                                     industries=self._dict_tree(conn, "industry")))

    # ---------- 左侧筛选树 ----------
    def _talent_tree(self, conn, actor, f):
        """人才页左树：行业 → 公司 → 人数；地区、学历、状态各一组。

        每个节点都带 count 和对应的查询参数，点一下就是筛选。
        计数用同一套可见性条件（data_scope），否则树上的数字会比列表多。
        """
        f = f or {}
        scope_sql, scope_params = B._data_scope_clause(actor)
        base = "p.deleted_at IS NULL AND p.merged_into IS NULL"
        if scope_sql:
            base += f" AND {scope_sql}"

        def grp(col_expr, label_expr, limit=40):
            return q(conn, f"""
                SELECT {label_expr} AS label, count(*) AS n
                FROM persons p
                LEFT JOIN companies c ON c.id = p.current_company_id
                WHERE {base} AND {col_expr} IS NOT NULL AND {col_expr} <> ''
                GROUP BY 1 ORDER BY 2 DESC, 1 LIMIT {limit}
            """, scope_params)

        industries = grp("c.industry", "c.industry")
        cities = grp("p.city", "p.city", 25)
        edus = grp("p.education_level", "p.education_level", 15)
        statuses = grp("p.job_status", "p.job_status", 10)

        # 公司树：按行业分组，每组下挂公司（带人数）
        companies = q(conn, f"""
            SELECT c.industry, c.id, c.short_name, c.name, count(p.id) AS n
            FROM companies c
            JOIN persons p ON p.current_company_id = c.id
            WHERE {base}
            GROUP BY c.industry, c.id, c.short_name, c.name
            HAVING count(p.id) > 0
            ORDER BY c.industry NULLS LAST, count(p.id) DESC
            LIMIT 300
        """, scope_params)

        # 「全部人才」那个节点要显示总数。这里必须按同一套可见性条件单算一次，
        # 不能拿列表页的 res.total 顶替——详情页也要用这份树，
        # 而详情页没有列表结果集，拿不到 total。
        total = q(conn, f"SELECT count(*) AS n FROM persons p WHERE {base}",
                  scope_params, one=True)

        tree = {"industries": industries, "cities": cities,
                "edus": edus, "statuses": statuses, "companies": companies,
                "n_total": total["n"] if total else 0}
        return tree

    def _project_tree(self, conn, actor, f):
        """项目页左树：状态 / 优先级 / 客户 / 行业 四组，各带计数。"""
        def grp(col, label=None, limit=40):
            return q(conn, f"""
                SELECT {col} AS label, count(*) AS n
                FROM projects
                WHERE {col} IS NOT NULL AND {col} <> ''
                GROUP BY 1 ORDER BY 2 DESC, 1 LIMIT {limit}
            """)

        statuses = grp("status")
        priorities = grp("priority", limit=5)
        industries = grp("industry", limit=25)
        clients = q(conn, """
            SELECT c.id, c.name, c.short_name, count(pr.id) AS n,
                   count(pr.id) FILTER (WHERE pr.status='open') AS n_open
            FROM companies c
            JOIN projects pr ON pr.client_company_id = c.id
            GROUP BY c.id, c.name, c.short_name
            ORDER BY count(pr.id) DESC, c.name
            LIMIT 200
        """)
        total = q(conn, "SELECT count(*) AS n FROM projects", one=True)
        return {"statuses": statuses, "priorities": priorities,
                "industries": industries, "clients": clients,
                "n_total": total["n"] if total else 0}

    def _client_tree(self, conn, actor, f):
        """客户页左树：行业 / 母公司族谱 / 有无进行中项目。"""
        industries = q(conn, """
            SELECT industry AS label, count(*) AS n
            FROM companies
            WHERE is_client
              AND industry IS NOT NULL AND industry <> ''
            GROUP BY 1 ORDER BY 2 DESC, 1 LIMIT 30
        """)
        # 族谱：母公司 → 子公司
        roots = q(conn, """
            SELECT c.id, c.name, c.short_name, c.industry,
                   (SELECT count(*) FROM companies x
                    WHERE x.parent_id=c.id AND x.is_client) AS n_sub,
                   (SELECT count(*) FROM projects pr WHERE pr.client_company_id=c.id) AS n_prj,
                   (SELECT count(*) FROM persons p
                    WHERE p.current_company_id=c.id AND p.deleted_at IS NULL) AS n_psn
            FROM companies c
            WHERE c.is_client AND c.parent_id IS NULL
            ORDER BY n_prj DESC, n_psn DESC, c.name
            LIMIT 100
        """)
        subs = q(conn, """
            SELECT c.parent_id, c.id, c.name, c.short_name,
                   (SELECT count(*) FROM projects pr WHERE pr.client_company_id=c.id) AS n_prj,
                   (SELECT count(*) FROM persons p
                    WHERE p.current_company_id=c.id AND p.deleted_at IS NULL) AS n_psn
            FROM companies c
            WHERE c.is_client AND c.parent_id IS NOT NULL
            ORDER BY c.name
        """)
        sub_map = {}
        for s in subs:
            sub_map.setdefault(s["parent_id"], []).append(s)

        active = q(conn, """
            SELECT count(DISTINCT c.id) AS n
            FROM companies c JOIN projects pr ON pr.client_company_id=c.id
            WHERE c.is_client AND pr.status='open'
        """, one=True)
        total = q(conn, "SELECT count(*) n FROM companies WHERE is_client",
                  one=True)

        return {"industries": industries, "roots": roots, "sub_map": sub_map,
                "n_active": active["n"] if active else 0,
                "n_total": total["n"] if total else 0}

    # ---------- 页面：项目列表 ----------
    def _project_filter(self, g):
        """项目页筛选字典。列表页与详情页共用，理由同 _talent_filter。"""
        return {
            "keyword": g.get("keyword"), "status": g.get("status"),
            "priority": g.get("priority"), "industry": g.get("industry"),
            "city": g.get("city"), "owner": g.get("owner"),
            "stage": g.get("stage"), "client": g.get("client"),
            "needs_attention": g.get("needs_attention"),
        }

    def page_project_list(self, conn, actor, g):
        f = self._project_filter(g)
        try:
            page = max(1, int(g.get("page") or 1))
        except ValueError:
            page = 1
        limit = 50
        lp = B.list_projects(conn, actor, f, limit=limit,
                             offset=(page - 1) * limit)

        # 筛选链接要保留「其它」维度（keyword），但不保留正在切换的那一维
        keep_keys = {"keyword"}
        qs_base = "".join(f"{k}={v}&" for k, v in g.items()
                          if k in keep_keys and v) 
        qs = "&".join(f"{k}={v}" for k, v in g.items()
                      if k != "page" and v not in (None, ""))

        return self.send_html(render("project_list.html", user=actor, nav="project",
                                     lp=lp, f=f, g=g, page=page,
                                     qs_base=qs_base, qs=qs,
                                     tree=self._project_tree(conn, actor, f),
                                     stage_labels=B.STAGE_LABELS,
                                     stage_order=B.STAGE_ORDER))

    # ---------- 页面：项目详情 ----------
    def page_project_detail(self, conn, actor, sid, g):
        try:
            pjid = int(sid)
        except ValueError:
            return self.send_html(render("error.html", user=actor, code=404,
                                         message="项目不存在"), 404)

        proj = B.get_project(conn, pjid)
        if not proj:
            return self.send_html(render("error.html", user=actor, code=404,
                                         message="项目不存在"), 404)

        stage = g.get("stage") or None
        cands = B.list_project_candidates(conn, pjid, stage=stage)
        funnel = B.project_funnel(conn, pjid)
        # 匹配区：排序实时算，理由读缓存（不自动调模型，省钱）
        mv = match_view(conn, "project2person", pjid, limit=10)

        # 全员时间线（合同层面看整条流水）
        timeline = q(conn, """
            SELECT sl.*, u.display_name AS op,
                   p.name AS person_name, p.id AS person_id,
                   COALESCE(CASE sl.from_stage WHEN 'joined' THEN '已入项'
                       WHEN 'cv_sent' THEN '已推荐'
                       WHEN 'client_interview' THEN '客户面试'
                       WHEN 'offer' THEN 'Offer' WHEN 'onboarded' THEN '已入职'
                       WHEN 'split_done' THEN '分成完成' WHEN 'rejected' THEN '已淘汰'
                       ELSE sl.from_stage END, '新入项') AS from_label,
                   CASE sl.to_stage WHEN 'joined' THEN '已入项'
                       WHEN 'cv_sent' THEN '已推荐'
                       WHEN 'client_interview' THEN '客户面试'
                       WHEN 'offer' THEN 'Offer' WHEN 'onboarded' THEN '已入职'
                       WHEN 'split_done' THEN '分成完成' WHEN 'rejected' THEN '已淘汰'
                       ELSE sl.to_stage END AS to_label
            FROM stage_logs sl
            JOIN project_candidates pc ON pc.id = sl.pc_id
            JOIN persons p ON p.id = pc.person_id
            LEFT JOIN users u ON u.id = sl.operator_id
            WHERE pc.project_id=%s
            ORDER BY sl.id DESC LIMIT 80
        """, (pjid,))

        # 左侧原来是「项目切换列表」，现在换成筛选栏（与列表页同一份）。
        # 那套切换列表的查询随之删掉——留着不用只是白白多查一次库。
        # 需要换项目就点「返回项目列表」，那里能看到全部项目并筛选。

        return self.send_html(render("project_detail.html", user=actor,
                                     nav="project", pr=proj, cands=cands,
                                     funnel=funnel,
                                     matches=mv["items"],
                                     match_subject=mv["subject"],
                                     match_engine=mv["engine"],
                                     match_llm_ok=llm_ready(),
                                     rejected_count=len(mv["rejected"]),
                                     timeline=timeline, cur_stage=stage,
                                     stage_labels=B.STAGE_LABELS,
                                     stage_order=B.STAGE_ORDER,
                                     stage_next=B.STAGE_NEXT,
                                     # 左筛选栏：与列表页同一口径
                                     f=self._project_filter(g),
                                     tree=self._project_tree(
                                         conn, actor, self._project_filter(g)),
                                     g=g, back_qs=self._back_qs(g)))

    # ---------- 页面：寻访路径 ----------
    def page_project_sourcing(self, conn, actor, sid, g):
        """项目 → 客户 → 竞对 → 人。

        和 Mapping 那几张关系图的区别：那几张回答「这些公司/人是什么关系」，
        这一页回答「明天先打给谁」。少了客户这一环，整条路径不成立，
        所以这里宁可给明确的空态说明，也不返回一张空表。
        """
        try:
            pjid = int(sid)
        except (TypeError, ValueError):
            return self.send_html(render("error.html", user=actor, code=404,
                                         message="项目不存在"), 404)

        try:
            limit_per_company = max(1, min(30, int(g.get("limit") or 8)))
        except ValueError:
            limit_per_company = 8

        res = sourcing.sourcing_path(conn, pjid, actor=actor,
                                     limit_per_company=limit_per_company)
        if res is None:
            return self.send_html(render("error.html", user=actor, code=404,
                                         message="项目不存在"), 404)

        return self.send_html(render(
            "sourcing.html", user=actor, nav="project",
            pr=res["project"], client=res["client"],
            routes=res["routes"], reason=res["reason"],
            stats=res["stats"], limit_per_company=limit_per_company))

    # ---------- 页面：客户 ----------
    def _client_filter(self, g):
        """客户页筛选字典。keyword 单独返回，因为模板里对它有特殊用法。"""
        return {"keyword": (g.get("keyword") or "").strip(),
                "industry": (g.get("industry") or "").strip(),
                "active": (g.get("active") or "").strip()}

    def page_clients(self, conn, actor, g):
        cf = self._client_filter(g)
        kw, industry, active = cf["keyword"], cf["industry"], cf["active"]
        # 只认 is_client：候选人任职公司不是客户，混进来会让客户列表失真
        conds, params = ["c.is_client"], []
        if kw:
            conds.append("c.name ILIKE %s")
            params.append(f"%{kw}%")
        if industry:
            conds.append("c.industry = %s")
            params.append(industry)
        if active == "1":
            conds.append("EXISTS (SELECT 1 FROM projects j "
                         "WHERE j.client_company_id=c.id AND j.status='open')")
        elif active == "0":
            conds.append("NOT EXISTS (SELECT 1 FROM projects j "
                         "WHERE j.client_company_id=c.id AND j.status='open')")
        rows = q(conn, f"""
            SELECT c.*, p.name AS parent_name,
                   (SELECT count(*) FROM persons x
                    WHERE x.current_company_id=c.id AND x.deleted_at IS NULL) AS person_count,
                   (SELECT count(*) FROM projects j WHERE j.client_company_id=c.id) AS project_count,
                   (SELECT count(*) FROM projects j WHERE j.client_company_id=c.id
                    AND j.status='open') AS open_projects,
                   (SELECT count(*) FROM client_contacts cc WHERE cc.company_id=c.id) AS contact_count,
                   (SELECT count(*) FROM org_units ou WHERE ou.company_id=c.id) AS org_count
            FROM companies c LEFT JOIN companies p ON p.id=c.parent_id
            WHERE {' AND '.join(conds)}
            ORDER BY project_count DESC, person_count DESC, c.id
            LIMIT 200
        """, params)
        return self.send_html(render("clients.html", user=actor, nav="clients",
                                     rows=rows, keyword=kw,
                                     tree=self._client_tree(conn, actor, cf),
                                     # 详情链接要带着当前筛选进详情页，
                                     # 否则详情页的「返回上一级」只能回到未筛选的列表
                                     qs="&".join(f"{k}={v}" for k, v in g.items()
                                                 if v not in (None, "")),
                                     f={"industry": industry, "active": active}))

    # ---------- 页面：客户详情 ----------
    def page_client_detail(self, conn, actor, sid, g):
        """客户 360：基本情况 + 行业定位 + 组织架构 + 合作面。

        客户详情跟人才详情的信息诉求不同：人才看「这个人的履历和进展」，
        客户看「这家公司是什么来头、谁是决策人、我们做到哪一步」。
        所以左边给档案（基本情况/行业定位/组织架构），右边给业务面
        （在招项目/联系人/合同/历史人才），左边宽右边窄。
        """
        try:
            cid = int(sid)
        except (TypeError, ValueError):
            return self.send_html(render("error.html", user=actor, code=404,
                                         message="客户不存在"), 404)

        co = q(conn, """
            SELECT c.*, p.name AS parent_name, p.id AS parent_id,
                   (SELECT count(*) FROM companies x
                    WHERE x.parent_id=c.id) AS sub_count
            FROM companies c LEFT JOIN companies p ON p.id = c.parent_id
            WHERE c.id=%s
        """, (cid,), one=True)
        if not co:
            return self.send_html(render("error.html", user=actor, code=404,
                                         message="客户不存在"), 404)

        # 子公司（族谱向下一层）：带完整档案字段，详情页要展示
        subs = q(conn, """
            SELECT c.id, c.name, c.short_name, c.industry, c.scale, c.revenue,
                   c.stock_code, c.website, c.note,
                   (SELECT count(*) FROM projects j
                    WHERE j.client_company_id=c.id) AS n_prj,
                   (SELECT count(*) FROM projects j
                    WHERE j.client_company_id=c.id AND j.status='open') AS n_open,
                   (SELECT count(*) FROM persons p
                    WHERE p.current_company_id=c.id AND p.deleted_at IS NULL
                      AND p.merged_into IS NULL) AS n_person,
                   (SELECT count(*) FROM client_contacts cc
                    WHERE cc.company_id=c.id) AS n_contact
            FROM companies c WHERE c.parent_id=%s ORDER BY c.id
        """, (cid,))

        # 母公司详情（用于往上钻取）
        parent = None
        if co.get("parent_id"):
            parent = q(conn, """
                SELECT id, name, short_name, industry, scale
                FROM companies WHERE id=%s
            """, (co["parent_id"],), one=True)

        # 组织架构：一次拉平，模板里按 parent_id 建树，避免 N+1
        org = q(conn, """
            SELECT id, name, parent_id, parent_uncertain, function_tags,
                   level, sort_order
            FROM org_units WHERE company_id=%s
            ORDER BY sort_order, id
        """, (cid,))
        org_by_parent = {}
        for u in org:
            u["children"] = []
        by_id = {u["id"]: u for u in org}
        roots = []
        for u in org:
            pid = u["parent_id"]
            if pid and pid in by_id:
                by_id[pid]["children"].append(u)
            else:
                roots.append(u)

        # 在招项目
        projects = q(conn, """
            SELECT pr.id, pr.code, pr.name, pr.status, pr.priority,
                   pr.location, pr.salary_min, pr.salary_max, pr.headcount,
                   pr.function_name, pr.opened_at,
                   (SELECT count(*) FROM project_candidates pc
                    WHERE pc.project_id=pr.id) AS n_cand,
                   (SELECT count(*) FROM project_candidates pc
                    WHERE pc.project_id=pr.id
                      AND pc.stage NOT IN ('split_done','rejected')) AS n_active
            FROM projects pr WHERE pr.client_company_id=%s
            ORDER BY CASE pr.status WHEN 'open' THEN 0 ELSE 1 END,
                     CASE pr.priority WHEN 'A' THEN 0 WHEN 'B' THEN 1 ELSE 2 END,
                     pr.id DESC
        """, (cid,))

        # 联系人（解密在下面按权限处理）
        contacts = q(conn, """
            SELECT id, name, title, dept, phone_enc, email_enc, note
            FROM client_contacts WHERE company_id=%s ORDER BY id
        """, (cid,))
        if not actor["perms"].get("view_contact"):
            contacts = []
        else:
            for c in contacts:
                for k in ("phone_enc", "email_enc"):
                    raw = c.get(k)
                    if not raw:
                        c[k.replace("_enc", "")] = ""
                        continue
                    try:
                        c[k.replace("_enc", "")] = core.decrypt(raw)
                    except Exception:
                        c[k.replace("_enc", "")] = "（解密失败）"

        # 合同
        contracts = q(conn, """
            SELECT id, code, title, fee_rate, signed_at, expires_at, note
            FROM client_contracts WHERE company_id=%s
            ORDER BY signed_at DESC NULLS LAST, id DESC
        """, (cid,))

        # 这家公司在人才库里的分布：人数 / 职能 / 城市
        talents = q(conn, """
            SELECT p.id, p.name, p.current_title, p.city, p.job_status,
                   p.education_level
            FROM persons p
            WHERE p.current_company_id=%s AND p.deleted_at IS NULL
              AND p.merged_into IS NULL
            ORDER BY p.id DESC LIMIT 50
        """, (cid,))
        n_talent = q(conn, """SELECT count(*) AS n FROM persons
                              WHERE current_company_id=%s AND deleted_at IS NULL
                                AND merged_into IS NULL""",
                     (cid,), one=True)["n"]
        talent_funcs = q(conn, """
            SELECT COALESCE(p.current_dept, '未标注') AS label, count(*) AS n
            FROM persons p
            WHERE p.current_company_id=%s AND p.deleted_at IS NULL
              AND p.merged_into IS NULL
            GROUP BY 1 ORDER BY n DESC LIMIT 8
        """, (cid,))
        talent_cities = q(conn, """
            SELECT COALESCE(p.city, '未知') AS label, count(*) AS n
            FROM persons p
            WHERE p.current_company_id=%s AND p.deleted_at IS NULL
              AND p.merged_into IS NULL
            GROUP BY 1 ORDER BY n DESC LIMIT 8
        """, (cid,))

        # 同行业其他客户，便于横向对比「这个行业我们还有谁」
        # 排除自己、母公司、子公司——同集团不算同业
        peers = q(conn, """
            SELECT c.id, c.name, c.short_name,
                   (SELECT count(*) FROM projects j
                    WHERE j.client_company_id=c.id AND j.status='open') AS n_open
            FROM companies c
            WHERE c.industry IS NOT NULL AND c.industry = %s AND c.id <> %s
              AND c.id IS DISTINCT FROM %s
              AND c.parent_id IS DISTINCT FROM %s
              AND c.id NOT IN (SELECT x.id FROM companies x WHERE x.parent_id=%s)
            ORDER BY n_open DESC, c.id LIMIT 12
        """, (co["industry"], cid, co.get("parent_id"), cid, cid)) if co.get("industry") else []

        return self.send_html(render("client_detail.html", user=actor,
                                     nav="clients", co=co, subs=subs,
                                     org_roots=roots, org_n=len(org),
                                     projects=projects, contacts=contacts,
                                     contracts=contracts, talents=talents,
                                     n_talent=n_talent,
                                     talent_funcs=talent_funcs,
                                     talent_cities=talent_cities,
                                     peers=peers, parent=parent,
                                     industries=self._dict_tree(conn, "industry"),
                                     # 左筛选栏：与客户列表页同一口径
                                     f=self._client_filter(g),
                                     keyword=self._client_filter(g)["keyword"],
                                     tree=self._client_tree(
                                         conn, actor, self._client_filter(g)),
                                     back_qs=self._back_qs(g)))

    # ---------- 页面：Mapping ----------
    #
    # 四个视图共用一份关系计算结果，只是取不同的子集来画：
    #   tree       公司族谱（脑图）——「这家公司我认识谁」，最常看的
    #   teammates  共事网络——两人在同一家公司的时间重叠，能相互印证
    #   peers      竞争格局——人在对手公司之间怎么分布，扫赛道用
    #   flows      人才流动——谁给谁供人，招聘最有用的那个信号
    #
    # 为什么不合成一张大图：四种关系叠在一起，边数一多就分不清哪条是共事
    # 哪条是竞对。分开看，每张图只回答一个问题。
    MAP_VIEWS = ("tree", "teammates", "peers", "flows")

    def _map_people_scope(self, conn, actor):
        """按数据可见范围筛出可参与计算的 person_id。

        返回 None 表示不限制（管理员）。返回 [] 表示一个人都看不到，
        调用方要据此直接给空图。这里不能把 [] 当成「不限制」传下去——
        relations.compute_relations 把 person_ids=None 理解为全库，
        传空列表则是「指定了 0 个人」，两者语义相反，搞混就是越权。
        """
        clause, params = B._data_scope_clause(actor)
        if not clause:
            return None
        rows = q(conn, "SELECT p.id FROM persons p "
                       "WHERE p.deleted_at IS NULL AND p.merged_into IS NULL "
                       "AND " + clause, params)
        return [r["id"] for r in (rows or [])]

    MAP_VIEWS = ("tree", "teammates", "peers", "flows")

    def page_mapping(self, conn, actor, g):
        """Mapping：公司族谱 + 三种关系视图。"""
        view = (g.get("view") or "tree").strip()
        if view not in self.MAP_VIEWS:
            view = "tree"
        min_strength = (g.get("min") or "weak").strip()
        if min_strength not in ("weak", "medium", "strong"):
            min_strength = "weak"

        # 关系只在一个范围里算。全库算在千人以上就是百万对，而且图也没法看。
        vis = self._map_people_scope(conn, actor)
        # 一个人都看不到：不传给 compute_relations，直接给空图。
        # 传 None 会被理解成「不限制」，等于把全库的人都算进来。
        blocked = (vis == [])

        rel = None
        rel_err = ""
        if not blocked:
            try:
                rel = relations.compute_relations(
                    conn,
                    person_ids=vis,
                    min_strength=min_strength,
                )
            except Exception as e:
                # 关系算不出来不该让整个页面 500。
                # 顾问打开 Mapping 是要看分布，不是来调 bug 的；
                # 把错误显示在页面上，其余部分照常可用。
                rel_err = f"{type(e).__name__}: {e}"

        stats = {"people": 0, "companies": 0, "teammates": 0,
                 "peers": 0, "flows": 0}
        graph = None
        tree = None

        if view == "tree":
            tree, stats = self._map_tree(conn, actor, g)
        elif rel:
            stats = rel["stats"]
            graph = self._map_graph(conn, view, rel, min_strength)

        return self.send_html(render(
            "mapping.html", user=actor, nav="mapping",
            view=view, min_strength=min_strength,
            tree=tree, graph=graph, stats=stats,
            rel_err=rel_err, views=self.MAP_VIEWS,
            q=g.get("q") or "", tag=g.get("tag") or "",
        ))

    def _map_tree(self, conn, actor, g):
        """公司族谱：公司为父节点、人才为子节点。

        额外带两个人数：
          people  现任（current_company_id 指向它）
          alumni  历史（在这家公司任职过，含已离职）

        只显示现任人数会严重低估一家公司在我们库里的分量：一家公司
        现任 1 人、历史 8 人，说明这里是我们的人才源，但图上只有 1 个点，
        顾问根本不会去点它。历史人数才是 Mapping 该给的信号。
        """
        companies = q(conn, """
            SELECT c.id, c.name, c.short_name, c.industry, c.segment_id,
                   s.name AS segment_name,
                   (SELECT count(*) FROM persons p
                    WHERE p.current_company_id=c.id AND p.deleted_at IS NULL
                      AND p.merged_into IS NULL) AS people,
                   (SELECT count(DISTINCT e.person_id)
                      FROM person_experiences e
                      JOIN persons p2 ON p2.id = e.person_id
                     WHERE e.company_id=c.id AND p2.deleted_at IS NULL
                       AND p2.merged_into IS NULL) AS alumni
            FROM companies c
            LEFT JOIN market_segments s ON s.id = c.segment_id
            ORDER BY c.industry NULLS LAST, c.id
            LIMIT 300
        """)

        company_ids = [c["id"] for c in companies]
        people = q(conn, """
            SELECT p.id, p.name, p.current_company_id, p.current_title,
                   p.city, p.job_status,
                   (SELECT max(fp.confidence) FROM field_provenance fp
                    WHERE fp.entity_type='person' AND fp.entity_id=p.id
                      AND fp.field_name='current_title') AS title_conf
            FROM persons p
            WHERE p.deleted_at IS NULL AND p.merged_into IS NULL
              AND p.current_company_id = ANY(%s)
            ORDER BY p.current_company_id, p.id
        """, (company_ids,)) if company_ids else []

        by_company = {}
        for p in people:
            by_company.setdefault(p["current_company_id"], []).append({
                "id": p["id"],
                "name": p["name"],
                "title": p["current_title"] or "",
                "city": p["city"] or "",
                "status": p["job_status"] or "",
                "conf": ("hi" if (p["title_conf"] or 0) >= 0.8
                         else "mid" if (p["title_conf"] or 0) >= 0.5
                         else "lo" if p["title_conf"] is not None else "none"),
            })

        nodes = []
        for c in companies:
            kids = by_company.get(c["id"], [])
            alumni = c["alumni"] or 0
            # 既没有现任也没有历史履历的公司进图就是空壳，直接跳过
            if not kids and not alumni:
                continue
            children = [{
                "id": f"p-{k['id']}",
                "topic": k["name"] + (f"　{k['title']}" if k["title"] else ""),
                "conf": k["conf"],
                "personId": k["id"],
                "city": k["city"],
            } for k in kids]
            label = c["short_name"] or c["name"]
            n_now, n_all = len(children), max(alumni, len(children))
            # 差额就是「履历里有、但人已经走了」的人数，直接标在节点上
            if n_all > n_now:
                label += f"（{n_now} 现任 / {n_all} 历史）"
            nodes.append({
                "id": f"c-{c['id']}",
                "topic": label,
                "fullName": c["name"],
                "industry": c["segment_name"] or c["industry"] or "",
                "companyId": c["id"],
                "count": n_now,
                "alumni": n_all,
                "children": children,
            })

        root = {
            "id": "root",
            "topic": f"人才地图（{len(people)} 人 / {len(nodes)} 家公司）",
            "children": nodes,
        }
        return root, {
            "people": len(people),
            "companies": len(nodes),
            "total_companies": len(companies),
        }

    def _map_graph(self, conn, view, rel, min_strength):
        """把关系结果转成布局层要的节点 + 边。"""
        people = rel["people"]
        companies = rel["companies"]

        def pnode(pid):
            p = people.get(pid) or {}
            cid = p.get("current_company_id")
            co = companies.get(cid) or {}
            # 人按「现在所在公司」分组，没有现任就按最近一段履历的公司
            group = co.get("short_name") or co.get("name") or "在职公司不明"
            return {
                "id": f"p{pid}",
                "label": p.get("name") or f"#{pid}",
                "sub": (co.get("name") or "") +
                       (f" · {co.get('segment_name')}" if co.get("segment_name") else ""),
                "kind": "person",
                "group": group,
                "link": f"{PREFIX}/talent/{pid}",
            }

        def cnode(cid):
            c = companies.get(cid) or {}
            name = c.get("name") or f"#{cid}"
            short = c.get("short_name")
            return {
                "id": f"c{cid}",
                "label": short or name,
                # 没有简称时 label 就是全名，sub 再放一遍会让 tooltip
                # 出现「万格 | 万格」这种重复，看着像 bug。这时 sub 换成
                # 行业信息，反而更有用。
                "sub": name if (short and short != name) else "",
                "kind": "company",
                "group": c.get("segment_name") or c.get("industry_name") or "行业不明",
                "link": f"{PREFIX}/company-profiles/{cid}",
            }

        nodes, edges = [], []

        if view == "teammates":
            seen = set()
            for t in rel["teammates"]:
                for pid in (t["a"], t["b"]):
                    if pid not in seen:
                        seen.add(pid)
                        nodes.append(pnode(pid))
                edges.append({
                    "a": f"p{t['a']}", "b": f"p{t['b']}",
                    "kind": "teammate", "strength": t["strength"],
                    "label": str(t["overlap_months"] or 0),
                    "title": (f"{t['company']}｜{_STRENGTH_CN.get(t['strength'], '')}"
                              f"｜重叠 {t['overlap_months']} 个月"),
                })

        elif view == "peers":
            # 人是节点、公司是分组。同行关系画在一对人之间看不出「哪家公司
            # 对哪家公司」，所以这里改成画公司对公司：同一条边上的所有人
            # 都在这两家公司之间流动或互为对手，扫赛道时更有用。
            agg = {}
            for x in rel["peers"]:
                key = (x["a_company_id"], x["b_company_id"])
                if key[0] > key[1]:
                    key = (key[1], key[0])
                slot = agg.setdefault(key, {
                    "relation": x["relation"],
                    "strength": x["strength"],
                    "persons": [],
                })
                # 同一对公司可能既有竞对又有同赛道，取强的那条
                rank = {"rival": 3, "same_segment": 2, "same_industry": 1}
                if rank.get(x["relation"], 0) > rank.get(slot["relation"], 0):
                    slot["relation"] = x["relation"]
                if (_STRENGTH_ORDER.get(x["strength"], 0) >
                        _STRENGTH_ORDER.get(slot["strength"], 0)):
                    slot["strength"] = x["strength"]
                slot["persons"].append(x["a"])
            for (ca, cb), v in agg.items():
                edges.append({
                    "a": f"c{ca}", "b": f"c{cb}",
                    "kind": v["relation"], "strength": v["strength"],
                    "label": str(len(v["persons"])),
                    "title": (f"{_REL_CN.get(v['relation'], v['relation'])}"
                              f"｜{len(v['persons'])} 人"),
                })
            want = set()
            for e in edges:
                want.add(e["a"][1:])
                want.add(e["b"][1:])
            nodes = [cnode(int(c)) for c in sorted(want)]

        elif view == "flows":
            for f in rel["flows"]:
                edges.append({
                    "a": f"c{f['from_company_id']}",
                    "b": f"c{f['to_company_id']}",
                    "kind": "flow", "strength": "medium",
                    "label": str(f["count"]),
                    "title": f"{f['count']} 人从这家流向那家",
                })
            want = set()
            for e in edges:
                want.add(e["a"][1:])
                want.add(e["b"][1:])
            nodes = [cnode(int(c)) for c in sorted(want)]

        # 去掉没有边的孤立节点：关系图里一个点孤零零摆着没有意义，
        # 反而让人以为「有关系但没画出来」。
        linked = set()
        for e in edges:
            linked.add(e["a"])
            linked.add(e["b"])
        nodes = [n for n in nodes if n["id"] in linked]

        # link_edges 只返回边（带坐标），布局结果要单独合并回来。
        # 直接 `return link_edges(layout(...), edges)` 会把整个 graph 变成
        # 一个边数组，模板里 graph.nodes 永远是空的——图上什么都没有。
        laid = graph_layout.layout(nodes)
        laid["edges"] = graph_layout.link_edges(laid, edges)
        return laid

    # ---------- 页面：报表 ----------
    def page_reports(self, conn, actor, g):
        by_stage = q(conn, """
            SELECT stage, count(*) n FROM project_candidates GROUP BY stage
        """)
        by_client = q(conn, """
            SELECT c.name, count(DISTINCT pr.id) projects,
                   count(pc.id) candidates
            FROM companies c
            JOIN projects pr ON pr.client_company_id=c.id
            LEFT JOIN project_candidates pc ON pc.project_id=pr.id
            GROUP BY c.id, c.name
            ORDER BY candidates DESC LIMIT 20
        """)
        prov_stat = q(conn, """
            SELECT count(*) total,
                   count(*) FILTER (WHERE confidence < 0.5) low,
                   count(*) FILTER (WHERE verify_status='confirmed') confirmed,
                   count(*) FILTER (WHERE collected_at < now() - interval '365 days') stale
            FROM field_provenance
        """, one=True)
        return self.send_html(render("reports.html", user=actor, nav="reports",
                                     by_stage=by_stage, by_client=by_client,
                                     prov_stat=prov_stat,
                                     stage_labels=B.STAGE_LABELS,
                                     stage_order=B.STAGE_ORDER))

    # ---------- 页面：设置 ----------
    def page_settings(self, conn, actor, g):
        # 所有登录用户都能进设置页：普通账号只看到「我的 MCP Token」；
        # 角色/账号/模型配置/字典等管理区块仍按权限在模板里隐藏。
        p = actor["perms"]
        manage_users = bool(p.get("manage_users"))
        roles = A.list_roles(conn) if manage_users else []
        users = A.list_users(conn) if manage_users else []

        # 我的 MCP Token：只查当前登录账号自己的有效 token，仅本人可见
        my_tokens = []
        for r in q(conn, """
                SELECT id, name, token_enc, created_at, last_used_at
                  FROM mcp_tokens
                 WHERE user_id = %s AND revoked_at IS NULL
                 ORDER BY id DESC
        """, (actor["id"],)) or []:
            plain = None
            if r.get("token_enc"):
                try:
                    plain = core.decrypt(r["token_enc"])
                except Exception:
                    plain = None
            my_tokens.append({
                "id": r["id"],
                "name": r["name"],
                "token": plain,
                "created_at": r["created_at"],
                "last_used_at": r["last_used_at"],
            })

        # 模型接入配置：只给能管用户的管理员看（里面有 API key）
        llm_cfg = {}
        env_cfg = dict(core.ENV)
        if p.get("manage_users"):
            core._ensure_config_table(conn)
            cur = core.load_config(conn, force=True)
            rows = q(conn, "SELECT c.key, c.updated_at, c.is_secret, "
                           "u.display_name AS by_name "
                           "FROM app_config c LEFT JOIN users u ON u.id=c.updated_by")
            saved_at = {r["key"]: r for r in rows or []}
            llm_cfg = {
                "base": cur.get("TM_LLM_BASE_URL") or "",
                # key 不回传明文：页面上只需要知道"有没有配"，
                # 真正要改的时候整串重填。把密钥渲染进 HTML 等于把它留在
                # 浏览器缓存、代理日志、截图里，风险远大于那点便利。
                "key_set": bool(cur.get("TM_LLM_API_KEY")),
                "key_hint": _mask_key(cur.get("TM_LLM_API_KEY") or ""),
                "model": cur.get("TM_LLM_MODEL") or "",
                "model_complex": cur.get("TM_LLM_MODEL_COMPLEX") or "",
                "saved_at": saved_at,
                "from_db": {k for k in core.CONFIG_KEYS if k in saved_at},
                "ready": llm_ready(),
                "env_has_base": bool(env_cfg.get("TM_LLM_BASE_URL")),
                "env_has_key": bool(env_cfg.get("TM_LLM_API_KEY")),
            }

        # MCP 总开关：admin 可切换；其他账号只在「我的 MCP Token」里看到是否被关闭
        core._ensure_config_table(conn)
        row = q(conn, "SELECT value FROM app_config "
                      "WHERE key='TM_MCP_ENABLED'", one=True)
        v = (row or {}).get("value")
        mcp_enabled = True if v is None else (
            str(v).strip().lower() not in ("0", "false", "off", "no", "disabled"))

        return self.send_html(render("settings.html", user=actor, nav="settings",
                                     roles=roles, users=users, llm=llm_cfg,
                                     my_tokens=my_tokens,
                                     mcp_enabled=mcp_enabled,
                                     mcp_endpoint=self._mcp_endpoint()))

    # ---------- 页面：修改密码 ----------

    def page_password(self, conn, actor, g):
        """任何人只能改自己的密码，所以不设权限门槛，只要登录即可。"""
        return self.send_html(render("password.html", user=actor, nav="",
                                     ok=None, error=None))

    def api_change_password(self, conn, actor, f):
        ok, msg = A.change_password(
            conn, actor,
            f.get("old_password") or "",
            f.get("new_password") or "",
            f.get("confirm_password"),
            self.client_ip(), self.ua())
        conn.commit()
        if not ok:
            return self.send_html(render("password.html", user=actor, nav="",
                                         ok=None, error=msg), 400)
        # 密码改了，当前会话本身仍然有效（其他会话已被吊销）。
        # 让用户回到首页，避免停在改密页上反复提交。
        return self.redirect(PREFIX + "/?pwd=1")

    # ---------- 页面：字典管理 ----------
    def page_dicts(self, conn, actor, g):
        """统一字典管理：一个界面管所有字典。

        字典会越来越多（行业、岗位、专业、学历…），每种建独立表和后端
        会让代码线性膨胀。这里用 dict_types + dict_items 两张表，
        加一类字典只是加一行配置，界面自动多一个标签页。
        """
        # 字典是全系统下拉取值的唯一来源，改一个值影响所有页面。
        # 所以只有系统管理员能进——普通顾问能编辑业务数据，但不能动字典。
        if not actor["perms"].get("manage_dicts"):
            return self.send_html(
                render("error.html", user=actor, code=403,
                       message="字典维护仅限系统管理员。如需调整行业、岗位等选项，"
                               "请联系管理员。"), 403)
        cur = (g.get("type") or "").strip()
        types = q(conn, """
            SELECT t.*,
                   (SELECT count(*) FROM dict_items i
                    WHERE i.dtype=t.code AND i.is_active) AS n_active,
                   (SELECT count(*) FROM dict_items i
                    WHERE i.dtype=t.code) AS n_all
            FROM dict_types t ORDER BY t.sort_order, t.code
        """)
        if not types:
            return self.send_html(render("error.html", user=actor, code=404,
                                         message="尚未配置任何字典"), 404)
        codes = [t["code"] for t in types]
        if cur not in codes:
            cur = codes[0]

        meta = next(t for t in types if t["code"] == cur)
        items = q(conn, """
            SELECT * FROM dict_items WHERE dtype=%s
            ORDER BY level, sort_order, name
        """, (cur,))

        by_id = {r["id"]: r for r in items}
        for r in items:
            r["children"] = []
        roots = []
        for r in items:
            pid = r["parent_id"]
            if pid and pid in by_id:
                by_id[pid]["children"].append(r)
            else:
                roots.append(r)

        # 深度按实际父子关系算，不信 level 字段（历史数据里有过写错的）。
        # 模板用 depth 做缩进和「还有几层」判断。
        def _mark_depth(node, d=1, seen=None):
            seen = seen or set()
            node["depth"] = d
            if node["id"] in seen:
                node["children"] = []
                return
            seen.add(node["id"])
            for c in node["children"]:
                _mark_depth(c, d + 1, seen)
        for r in roots:
            _mark_depth(r)
        max_depth = max((r.get("depth") or 1 for r in items), default=1)
        n_leaf = sum(1 for r in items if not r["children"])

        # 每个条目被多少业务数据引用——删除前必须知道
        usage = self._dict_usage(conn, cur, items)

        return self.send_html(render("dicts.html", user=actor, nav="settings",
                                     types=types, cur=cur, meta=meta,
                                     roots=roots, items=items,
                                     usage=usage, max_depth=max_depth,
                                     n_leaf=n_leaf,
                                     n_active=sum(1 for r in items if r["is_active"]),
                                     n_all=len(items)))

    def _dict_usage(self, conn, dtype, items):
        """统计字典条目被业务数据引用的次数。

        字典看着能随便删，一删历史客户的行业就空了，报表口径直接断掉。
        所以删除前必须查引用，界面上也要显示出来。
        """
        usage = {}

        def bump(name, n):
            if n:
                usage[name] = usage.get(name, 0) + n

        if dtype == "industry":
            rows = q(conn, """
                SELECT industry AS name, count(*) AS n FROM companies
                WHERE industry IS NOT NULL GROUP BY 1
            """)
            for r in rows:
                bump(r["name"], r["n"])
            rows = q(conn, """
                SELECT industry AS name, count(*) AS n FROM projects
                WHERE industry IS NOT NULL GROUP BY 1
            """)
            for r in rows:
                bump(r["name"], r["n"])
        elif dtype == "education":
            rows = q(conn, """
                SELECT education_level AS name, count(*) AS n FROM persons
                WHERE education_level IS NOT NULL AND deleted_at IS NULL
                GROUP BY 1
            """)
            for r in rows:
                bump(r["name"], r["n"])
        elif dtype == "major":
            rows = q(conn, """
                SELECT major AS name, count(*) AS n FROM persons
                WHERE major IS NOT NULL AND deleted_at IS NULL GROUP BY 1
            """)
            for r in rows:
                bump(r["name"], r["n"])
        elif dtype == "job_status":
            rows = q(conn, """
                SELECT job_status AS name, count(*) AS n FROM persons
                WHERE job_status IS NOT NULL AND deleted_at IS NULL GROUP BY 1
            """)
            for r in rows:
                bump(r["name"], r["n"])
        elif dtype == "scale":
            rows = q(conn, """
                SELECT scale AS name, count(*) AS n FROM companies
                WHERE scale IS NOT NULL GROUP BY 1
            """)
            for r in rows:
                bump(r["name"], r["n"])
        elif dtype == "function":
            rows = q(conn, """
                SELECT function_name AS name, count(*) AS n FROM projects
                WHERE function_name IS NOT NULL GROUP BY 1
            """)
            for r in rows:
                bump(r["name"], r["n"])
        elif dtype == "source":
            rows = q(conn, """
                SELECT source_channel AS name, count(*) AS n FROM persons
                WHERE source_channel IS NOT NULL AND deleted_at IS NULL
                GROUP BY 1
            """)
            for r in rows:
                bump(r["name"], r["n"])

        # 子条目算作父条目的间接引用。
        # 这里全部走 .get()：调用方可能只传了 {name, dtype} 这类精简行，
        # 用下标访问会抛 KeyError 变成 500，得不偿失。
        for it in items:
            pid = it.get("parent_id")
            if pid and usage.get(it.get("name")):
                parent = next((x for x in items
                               if x.get("id") == pid), None)
                if parent:
                    usage[parent["name"]] = usage.get(parent["name"], 0) + \
                                            usage[it["name"]]
        return usage

    def _dict_tree(self, conn, dtype, only_active=True):
        """给业务页面用的字典树（下拉选项）。

        统一走 dict_items，业务页面不再各自拼 industry/education 查询。

        支持任意层级：数据库是 parent_id 自引用，本来就没有层数上限。
        这里递归组装 children，模板只负责按深度缩进渲染，
        不要再写死「大类 → 子项」两层——写死的话三级条目在表单里
        根本出不来，用户只能选到大类。

        is_active 必须一起选出来：模板靠它过滤停用项，
        少了这个字段 Jinja 里 `{% if s.is_active %}` 恒为假，
        会把所有子项全部过滤掉——表现出来的现象就是「只有大类」。
        """
        cond = "AND is_active" if only_active else ""
        rows = q(conn, f"""
            SELECT id, name, parent_id, level, sort_order, code, is_active
            FROM dict_items WHERE dtype=%s {cond}
            ORDER BY level, sort_order, name
        """, (dtype,))
        by_id = {r["id"]: r for r in rows}
        for r in rows:
            r["children"] = []
        roots = []
        for r in rows:
            pid = r["parent_id"]
            if pid and pid in by_id:
                by_id[pid]["children"].append(r)
            else:
                roots.append(r)

        # 层级深度用于缩进（1=大类）。不依赖数据库的 level 字段——
        # 历史数据里 level 有过写错的情况，按实际父子关系算才可靠。
        def _depth(node, d=1, seen=None):
            seen = seen or set()
            node["depth"] = d
            if node["id"] in seen:   # 防御脏数据造成的环
                node["children"] = []
                return
            seen.add(node["id"])
            for c in node["children"]:
                _depth(c, d + 1, seen)
        for r in roots:
            _depth(r)

        return {"tree": roots, "all": rows, "n": len(rows)}

    # ---------- 页面：审计 ----------
    def page_audit(self, conn, actor, g):
        if not actor["perms"].get("view_audit"):
            return self.send_html(render("error.html", user=actor, code=403,
                                         message="无权限查看审计日志"), 403)
        try:
            page = max(1, int(g.get("page") or 1))
        except ValueError:
            page = 1
        limit = 100
        rows = q(conn, """
            SELECT * FROM audit_logs ORDER BY id DESC LIMIT %s OFFSET %s
        """, (limit, (page - 1) * limit))
        total = q(conn, "SELECT count(*) n FROM audit_logs", one=True)["n"]
        return self.send_html(render("audit.html", user=actor, nav="settings",
                                     rows=rows, page=page, total=total))


def main():
    # 启动即建匹配引擎的表。幂等 DDL，失败不阻断启动——
    # 匹配能力挂掉不该让整个系统起不来，页面会自己提示。
    try:
        _c = get_conn()
        try:
            M.ensure_schema(_c)
        finally:
            _c.close()
        sys.stderr.write("match engine schema: ok\n")
    except Exception as e:
        sys.stderr.write(f"match engine schema 初始化失败（匹配页面将不可用）：{e}\n")

    # 运行时配置表（模型接入参数）。同样幂等、同样不阻断启动：
    # 建表失败只是设置页存不了配置，不该让整站起不来。
    try:
        _c = get_conn()
        try:
            core._ensure_config_table(_c)
            _c.commit()
        finally:
            _c.close()
        sys.stderr.write("app_config schema: ok\n")
    except Exception as e:
        sys.stderr.write(f"app_config schema 初始化失败（设置页无法保存配置）：{e}\n")

    srv = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    sys.stderr.write(f"wowo-talentmap listening on 127.0.0.1:{PORT}\n")
    srv.serve_forever()


if __name__ == "__main__":
    main()
