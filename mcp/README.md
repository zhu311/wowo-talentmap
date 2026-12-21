# MCP 接入

让外部 AI 客户端（WorkBuddy、Claude 等）只读访问人才地图，**权限与网页端完全一致**：
能看哪些字段由账号角色决定，联系方式、薪资照常按权限返回或脱敏，
不因为走 MCP 就多看到一点。

## 它是独立进程

```
mcp/
├── mcp_server.py    # MCP 服务（HTTP，默认 127.0.0.1:8020，/mcp 路径）
├── tm_data.py       # 只读数据层，复用 v2 的 bizv2 / match_engine / sourcing / relations
└── issue_token.py   # 命令行签发 token（应急用；日常在设置页点按钮）
```

与 v2 网页进程互不依赖：网页挂了 MCP 还能用，MCP 起不来网页也不受影响。
它只读业务表，唯一的写入是 `audit_logs`（审计留痕）和 `mcp_tokens.last_used_at`。

## 三步装好

**1. 建表**

```bash
psql -d <你的库名> -f sql/006_mcp.sql
```

这会建 `mcp_tokens` 表、给 `users` 加 `can_mcp` 开关（默认只给 admin 开）。

**2. 装依赖并启动**

```bash
pip3 install --user "mcp" uvicorn starlette
cd mcp && TM_V2_DIR=/path/to/v2 python3 mcp_server.py
```

`TM_V2_DIR` 指向 v2 应用目录。若 `mcp/` 与 `v2/` 同级部署，可以省略（默认取上一级）。
建议写成 systemd 服务，跟网页进程一样配开机自启。

**3. 拿 token**

登录网页 → 设置 → 「我的 MCP Token」→ 点按钮生成。
**重新生成会立刻吊销该账号所有旧 token**，其他电脑要同步换。

## 客户端怎么配

WorkBuddy → 连接器管理 → 自定义连接器：

```json
{
  "mcpServers": {
    "talent-map": {
      "type": "streamableHttp",
      "url": "https://<你的域名>/mcp",
      "headers": {
        "Authorization": "Bearer <你的 Token>"
      }
    }
  }
}
```

## 几个必知的点

**Host 白名单**：服务开了 DNS rebinding 防护，只接受回环地址和
`TM_MCP_ALLOWED_HOSTS` 里列出的域名/IP。反代穿过来的是 `$host`，所以要加上你实际用的域名：

```bash
TM_MCP_ALLOWED_HOSTS=tm.example.com,10.0.0.5
```

**两级开关**，任一关掉 token 立即失效（401）：
- 账号级 `users.can_mcp`：设置页「账号」里由 admin 单独开关
- 全局 `TM_MCP_ENABLED`：设置页里 admin 可一键全停（返回 503）

**token 存两份**：`token_hash`（SHA-256，鉴权查询用，不可逆）和
`token_enc`（明文加密副本，只在本人设置页解密显示）。所以 token 不是"签发后只可见一次"，
用户随时能翻回自己的。

**令牌前缀是 `tmcp_`**，方便在日志里识别和扫描泄露。

## 应急：命令行签发

设置页打不开时用（例如还没配好管理员）：

```bash
python3 issue_token.py --user admin --name laptop --out .secrets/admin.token
```

`.secrets/` 已在 `.gitignore` 里，不会误提交。**明文 token 不要贴进群聊或工单。**
