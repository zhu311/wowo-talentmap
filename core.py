"""人才地图系统 · 核心库：配置、数据库、加密、审计
零外部 Web 框架依赖，仅用标准库 + psycopg2 + cryptography
"""
import base64
import hashlib
import hmac
import json
import os
import secrets
import sys
import time
from datetime import datetime, timezone

import psycopg2
import psycopg2.extras
from cryptography.fernet import Fernet

BASE_DIR = os.environ.get("TM_BASE_DIR", os.path.dirname(os.path.abspath(__file__)))
CONF_DIR = os.environ.get("TM_CONF_DIR", os.path.join(BASE_DIR, "conf"))
ENV_FILE = os.path.join(CONF_DIR, "llm.env")
KEY_FILE = os.path.join(CONF_DIR, "secret.key")
DB_ENV_FILE = os.path.join(CONF_DIR, "db.env")


# ---------------- 配置 ----------------

def load_env():
    cfg = {}
    if os.path.exists(ENV_FILE):
        for line in open(ENV_FILE, encoding="utf-8"):
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                cfg[k.strip()] = v.strip()
    for k in ("TM_LLM_BASE_URL", "TM_LLM_API_KEY", "TM_LLM_MODEL",
              "TM_LLM_MODEL_COMPLEX"):
        if k in os.environ:
            cfg[k] = os.environ[k]
    return cfg


ENV = load_env()


# ---------------- 运行时配置（数据库覆盖） ----------------
#
# 为什么要有这一层：
# 模型接入参数原本只存在于 conf/llm.env 文件里，改一次 key 就得登服务器
# 编辑文件再重启进程。业务上「换一个 key 试试」「额度用完了换通道」是常见操作，
# 每次都运维介入不现实，所以改成可以在设置页里改。
#
# 优先级：数据库 > 环境变量 / env 文件。
# 数据库是最后写入的那一份，界面上看到什么就用什么——这样才不会出现
# 「页面显示已保存，实际还在用旧 key」这种最让人怀疑系统的状态。
#
# 缓存 5 秒而不是常驻：设置页保存后立刻生效，不用重启；
# 同时避免每个请求都查一次库（LLM 调用本来就慢，但页面渲染很频繁）。

_CFG_CACHE = {"at": 0.0, "data": {}}
_CFG_TTL = 5.0

CONFIG_KEYS = ("TM_LLM_BASE_URL", "TM_LLM_API_KEY", "TM_LLM_MODEL",
               "TM_LLM_MODEL_COMPLEX")


def _ensure_config_table(conn):
    q(conn, """
        CREATE TABLE IF NOT EXISTS app_config (
            key         text PRIMARY KEY,
            value       text,
            is_secret   boolean NOT NULL DEFAULT false,
            updated_at  timestamptz NOT NULL DEFAULT now(),
            updated_by  int
        )
    """)


def load_config(conn=None, force=False):
    """取运行时配置：env 文件打底，数据库覆盖。

    返回的字典里 key 都是 TM_LLM_* 这一套，调用方不用关心来源。
    """
    now = time.time()
    if not force and now - _CFG_CACHE["at"] < _CFG_TTL:
        return _CFG_CACHE["data"]

    data = dict(ENV)
    own = conn is None
    if own:
        try:
            conn = get_conn()
        except Exception:
            return data
    try:
        rows = q(conn, "SELECT key, value FROM app_config")
        for r in rows or []:
            if r["key"] in CONFIG_KEYS and r["value"] not in (None, ""):
                data[r["key"]] = r["value"]
            elif r["value"] is not None:
                data[r["key"]] = r["value"]
    except Exception:
        # 表还没建 / 库连不上时退化为只用 env 文件，不让设置页的问题拖垮整站
        pass
    finally:
        if own and conn is not None:
            try:
                conn.close()
            except Exception:
                pass

    _CFG_CACHE["at"] = now
    _CFG_CACHE["data"] = data
    return data


def save_config(conn, items, user_id=None):
    """写入配置。items 是 {key: value} 字典。

    空字符串表示「清除覆盖，回退到 env 文件」——
    留空就删行，而不是存一个空串：空串会把 env 里的有效配置顶掉，
    表现出来就是「我什么都没改，怎么突然不能用了」。
    """
    _ensure_config_table(conn)
    for k, v in items.items():
        v = (v or "").strip()
        if v == "":
            q(conn, "DELETE FROM app_config WHERE key=%s", (k,))
        else:
            q(conn, """
                INSERT INTO app_config (key, value, is_secret, updated_at, updated_by)
                VALUES (%s, %s, %s, now(), %s)
                ON CONFLICT (key) DO UPDATE
                   SET value=EXCLUDED.value, updated_at=now(),
                       updated_by=EXCLUDED.updated_by
            """, (k, v, k.endswith("API_KEY") or "SECRET" in k.upper(), user_id))
    invalidate_config()


def invalidate_config():
    _CFG_CACHE["at"] = 0.0
    _CFG_CACHE["data"] = {}


def _db_dsn():
    """数据库连接串：环境变量 TM_DB_DSN > conf/db.env > 本地默认。

    默认值不带密码：开源仓库里不能出现任何真实凭据，
    密码由部署方通过环境变量或 conf/db.env 提供（见 .env.example）。
    """
    dsn = os.environ.get("TM_DB_DSN")
    if dsn:
        return dsn
    # 读文件失败（不存在、无权限）不能让服务崩在启动阶段：
    # 用 systemd EnvironmentFile 注入时本就不需要走这里；
    # 手工启动漏带环境变量时，给一句能看懂的提示比抛堆栈有用。
    try:
        with open(DB_ENV_FILE, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line.startswith("TM_DB_DSN="):
                    return line.split("=", 1)[1].strip()
    except OSError as e:
        sys.stderr.write(
            "未读到 %s（%s），回退到默认连接串；"
            "请确认 TM_DB_DSN 环境变量或该文件的读取权限。\n"
            % (DB_ENV_FILE, e))
    return "dbname=wowo_talentmap host=127.0.0.1 port=5432"


def get_conn():
    conn = psycopg2.connect(_db_dsn())
    conn.autocommit = False
    return conn


class DB:
    """上下文管理器：自动提交/回滚"""

    def __init__(self):
        self.conn = None

    def __enter__(self):
        self.conn = get_conn()
        return self.conn

    def __exit__(self, exc_type, exc, tb):
        try:
            if exc_type:
                self.conn.rollback()
            else:
                self.conn.commit()
        finally:
            self.conn.close()
        return False


def q(conn, sql, params=None, one=False):
    with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute(sql, params or ())
        if one:
            return cur.fetchone()
        if cur.description:
            return cur.fetchall()
        return None


# ---------------- 加密（联系方式等敏感字段） ----------------

def _ensure_key_file():
    """确保加密密钥存在，首次运行时自动生成。

    这个文件之前是「必须有、但没人创建」的状态：README 的部署步骤没提，
    代码里也没有生成逻辑，结果新部署一保存联系人就 FileNotFoundError。
    开源后每个自建部署都会踩，所以在读取处兜住：
    目录不存在就建，密钥不存在就生成 32 字节随机 hex。

    密钥一旦生成就不能再变：联系方式密文、去重哈希都依赖它，
    换掉等于让历史数据的手机号全部无法解密、去重全部失效。
    """
    path = KEY_FILE
    d = os.path.dirname(path)
    if d and not os.path.isdir(d):
        os.makedirs(d, mode=0o700, exist_ok=True)
    if not os.path.exists(path) or os.path.getsize(path) == 0:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(secrets.token_hex(32))
        sys.stderr.write(
            f"已生成新的加密密钥：{path}\n"
            "请立即备份该文件——丢失后已有的联系方式密文将无法解密。\n")
    return path


def _fernet():
    key = open(_ensure_key_file(), encoding="utf-8").read().strip()
    # 32 字节 hex → Fernet key
    raw = hashlib.sha256(key.encode()).digest()
    return Fernet(base64.urlsafe_b64encode(raw))


def encrypt(plain: str) -> str:
    if plain is None:
        return None
    return _fernet().encrypt(plain.encode()).decode()


def decrypt(token: str) -> str:
    if token is None:
        return None
    return _fernet().decrypt(token.encode()).decode()


def blind_hash(value: str) -> str:
    """不可逆哈希，用于去重/查找"""
    key = open(_ensure_key_file(), encoding="utf-8").read().strip()
    return hmac.new(key.encode(), value.encode(), hashlib.sha256).hexdigest()


def mask_contact(value: str, ctype: str = "phone") -> str:
    """脱敏显示"""
    if not value:
        return ""
    if ctype == "phone" and len(value) >= 7:
        return value[:3] + "*" * (len(value) - 7) + value[-4:]
    if ctype == "email" and "@" in value:
        name, dom = value.split("@", 1)
        head = name[:1] if name else ""
        return f"{head}***@{dom}"
    if len(value) <= 4:
        return "*" * len(value)
    return value[:2] + "*" * (len(value) - 4) + value[-2:]


# ---------------- 密码 ----------------

def hash_password(password: str, salt: str = None):
    if salt is None:
        salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(),
                            salt.encode(), 260000)
    return dk.hex(), salt


def verify_password(password: str, hash_hex: str, salt: str) -> bool:
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(),
                            salt.encode(), 260000)
    return hmac.compare_digest(dk.hex(), hash_hex)


# ---------------- 会话 token ----------------

def new_session_token() -> str:
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


# ---------------- 审计 ----------------

def audit(conn, user_id, username, action, object_type=None, object_id=None,
          ip=None, ua=None, detail=None):
    """写审计日志（只增）"""
    q(conn, """
        INSERT INTO audit_logs (user_id, username, action, object_type,
            object_id, ip_address, user_agent, detail)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
    """, (user_id, username, action, object_type,
          str(object_id) if object_id is not None else None,
          ip, ua, json.dumps(detail, ensure_ascii=False) if detail else None))


def now_utc():
    return datetime.now(timezone.utc)
