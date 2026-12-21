-- 迁移：MCP 接入（Token 表 + 账号级开关）
--
-- 背景：人才地图开放 MCP 之后，外部 AI 客户端（WorkBuddy 等）要能用自己的
-- 身份读数据，但又不能让它拿到某个人的账号密码。做法是按账号签发 token：
--   1) 每个 token 绑定到唯一的 user_id，能看到的字段完全由该账号的角色权限决定
--      （联系方式、薪资照常按权限返回或脱敏），不额外放宽任何数据范围。
--   2) 存两份：token_hash 用于鉴权查询（不可逆），token_enc 是明文经 core.encrypt
--      加密的副本，只在这位账号自己的设置页解密显示——这样「重新生成后旧 token
--      就再也看不到」的问题不存在，用户随时能翻回自己的 token。
--   3) 吊销不删行：revoked_at 置时间即失效，保留审计线索。
--
-- can_mcp 是账号级开关，与角色权限正交：关掉后该账号所有 token 立即 401，
-- 重新打开即恢复，不影响网页登录。默认只给 admin 开，避免批量放出去。
--
-- 执行：psql -d <你的库名> -f sql/006_mcp.sql

BEGIN;

-- ---------- 1. 账号级 MCP 权限开关 ----------
ALTER TABLE users
    ADD COLUMN IF NOT EXISTS can_mcp boolean NOT NULL DEFAULT false;

COMMENT ON COLUMN users.can_mcp IS
    '该账号签发的 MCP token 是否可用；关闭后立即 401，与角色权限叠加生效';

-- 默认只给 admin 角色开启（其余账号由管理员在「设置 → 账号」里按需打开）
UPDATE users u
   SET can_mcp = true
  FROM roles r
 WHERE u.role_id = r.id
   AND r.code = 'admin'
   AND u.can_mcp = false;

-- ---------- 2. Token 表 ----------
CREATE TABLE IF NOT EXISTS mcp_tokens (
    id           bigserial   PRIMARY KEY,
    name         text        NOT NULL,
    token_hash   text        NOT NULL UNIQUE,
    user_id      integer     NOT NULL REFERENCES users(id),
    created_at   timestamptz NOT NULL DEFAULT now(),
    last_used_at timestamptz,
    revoked_at   timestamptz,
    token_enc    text
);

COMMENT ON TABLE mcp_tokens IS
    'MCP 接入 token；一行一个 token，吊销用 revoked_at 不删行';
COMMENT ON COLUMN mcp_tokens.token_hash IS
    'token 的 SHA-256，鉴权查询用；不可逆，泄露也无法还原明文';
COMMENT ON COLUMN mcp_tokens.token_enc IS
    'token 明文经 core.encrypt 加密的副本；仅绑定账号本人在设置页可见';
COMMENT ON COLUMN mcp_tokens.revoked_at IS
    '非空表示已吊销，鉴权时立即失效；保留行以留审计线索';

-- 按账号查自己的 token 是最常见的查询
CREATE INDEX IF NOT EXISTS idx_mcp_tokens_user
    ON mcp_tokens (user_id) WHERE revoked_at IS NULL;

-- ---------- 3. MCP 全局开关（存 app_config，admin 可切） ----------
-- core._ensure_config_table 会在首次用到时自动建表，这里显式补一行默认值。
CREATE TABLE IF NOT EXISTS app_config (
    key        text        PRIMARY KEY,
    value      text,
    is_secret  boolean     NOT NULL DEFAULT false,
    updated_at timestamptz NOT NULL DEFAULT now(),
    updated_by int
);

INSERT INTO app_config (key, value, is_secret)
VALUES ('TM_MCP_ENABLED', 'true', false)
ON CONFLICT (key) DO NOTHING;

COMMENT ON TABLE app_config IS
    '运行时配置（界面可改），优先级高于 env 文件；is_secret 的项不在页面回显明文';

COMMIT;

-- 验证：
--   \d mcp_tokens
--   SELECT username, can_mcp FROM users ORDER BY id;
--   SELECT key, value FROM app_config WHERE key = 'TM_MCP_ENABLED';
