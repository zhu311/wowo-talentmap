# 部署指南

面向**第一次自建部署**的人。按顺序做一遍即可跑起来。

基线是 Ubuntu 22.04 / 24.04；macOS 也能跑，见最后的「本地试用」。

如果你只是想先看看界面长什么样，跳到最后的「本地试用」。

---

## 0. 先确认这套东西适合你

| 你的情况 | 建议 |
|---|---|
| 猎头团队，想把人才库放自己服务器 | ✅ 适合 |
| 企业招聘部门，需要私有化部署 | ✅ 适合 |
| 个人研究招聘系统怎么做 | ✅ 适合 |
| 要开箱即用的 SaaS，不想碰命令行 | ❌ 不适合 |
| 需要手机 App | ❌ 不适合 |
| 没有服务器也不打算买 | ❌ 不适合（见「最低配置」） |

**最低配置**：1 核 2G、20G 硬盘、Ubuntu 22.04+。真实使用建议 2 核 4G。
数据库和程序可以放同一台机器，几十人规模不需要拆开。

---

## 1. 准备数据库

### 装 PostgreSQL

```bash
sudo apt update
sudo apt install -y postgresql postgresql-contrib
sudo systemctl enable --now postgresql
```

### 建库和账号

**关键点：应用连库用的用户，必须是建表的人。** 如果用 `postgres` 建表、
再用另一个用户跑服务，后面匹配页会报 `must be owner of table`。
所以这里直接让应用账号自己建表。

```bash
sudo -u postgres psql <<'SQL'
CREATE USER wowo WITH PASSWORD '换成你自己的强密码';
CREATE DATABASE wowo_talentmap OWNER wowo ENCODING 'UTF8';
SQL
```

### 导入表结构与基础字典

```bash
# 把仓库代码放到 /opt/wowo-talentmap（或任何你喜欢的目录）
sudo mkdir -p /opt/wowo-talentmap
sudo chown $USER /opt/wowo-talentmap
git clone https://github.com/zhu311/wowo-talentmap.git /opt/wowo-talentmap
cd /opt/wowo-talentmap

# 用应用账号导入
PGPASSWORD='你刚才设的密码' psql -h 127.0.0.1 -U wowo -d wowo_talentmap \
  -f sql/001_schema.sql
PGPASSWORD='你刚才设的密码' psql -h 127.0.0.1 -U wowo -d wowo_talentmap \
  -f sql/002_seed_dicts.sql
```

导入成功的话，`001` 会建 32 张表，`002` 会灌入约 300 条字典
（行业、岗位职能、专业、学历等）。可以用这个确认：

```bash
PGPASSWORD='...' psql -h 127.0.0.1 -U wowo -d wowo_talentmap \
  -c "select count(*) from pg_tables where schemaname='public';"
# 期望 32
```

---

## 2. 安装 Python 依赖

```bash
sudo apt install -y python3 python3-pip
pip3 install --user psycopg2-binary jinja2 cryptography
```

**可选**：需要导出 PDF 才装。

```bash
pip3 install --user weasyprint
```

不装也能用，只是导出按钮会提示组件未就绪。

**可选**：需要开放 MCP（让 WorkBuddy 等外部 AI 客户端只读访问）才装。

```bash
pip3 install --user "mcp" uvicorn starlette
```

不装也能用，只是 `mcp/` 那部分起不来，网页端完全不受影响。
MCP 服务是独立进程，单独占一个端口（默认 8020），与 v2 网页进程互不依赖。
装完还要跑 `sql/006_mcp.sql` 建 token 表，再给账号开 MCP 权限，详见 `mcp/README.md`。

---

## 3. 配置

```bash
cd /opt/wowo-talentmap
cp conf/db.env.example conf/db.env
cp conf/llm.env.example conf/llm.env
chmod 600 conf/*.env
```

编辑 `conf/db.env`，填你真实的连接串：

```
TM_DB_DSN=dbname=wowo_talentmap user=wowo password=你的密码 host=127.0.0.1 port=5432
```

### 关于 `conf/llm.env`（可以先跳过）

这个文件是**简历解析和智能匹配**用的，接任意 OpenAI 兼容接口：

```
TM_LLM_BASE_URL=https://your-gateway.example.com/v1
TM_LLM_API_KEY=sk-...
TM_LLM_MODEL=你的快模型
TM_LLM_MODEL_COMPLEX=你的强模型
```

不填的话这两个功能不可用，**其余功能完全正常**：人才档案、项目推进、
客户管理、Mapping、报表、审计都能用，只是简历要手工录入。

也可以启动后登录，在「设置 → 模型配置」里填，优先级高于文件。

### 关于 `conf/secret.key`（不用管，但要知道）

联系人手机号、邮箱这些字段是**加密存储**的。首次运行时程序会自动生成
`conf/secret.key` 并打印提示。

🔴 **这个文件必须备份，且不能丢、不能换。**

丢了会怎样：已经存进去的手机号全部解不开，去重也会全部失效——
因为这些密文和哈希都是用这唯一一把密钥算出来的。备份它，和备份数据库一样重要。

---

## 4. 创建管理员

```bash
cd /opt/wowo-talentmap
TM_ADMIN_PWD='你的强密码' python3 seed_admin.py
```

要求：至少 12 位，同时包含字母和数字。脚本会检查，不合格直接拒绝。

```
未设置      -> 拒绝: 未设置 TM_ADMIN_PWD...
太短        -> 拒绝: TM_ADMIN_PWD 太短（6 位），至少 12 位。
只有字母    -> 拒绝: TM_ADMIN_PWD 需同时包含字母和数字。
合规        -> 通过
```

**本项目不提供默认口令。** 这不是为了刁难：默认密码一旦写进源码，
随仓库公开就等于把每个部署的管理员入口贴在 GitHub 上。

账号名固定是 `admin`。这个命令是幂等的，重复执行不会重建已有账号。

---

## 5. 启动

先用前台跑一次，确认没问题：

```bash
cd /opt/wowo-talentmap
python3 server.py
```

看到这两行就算成功：

```
match engine schema: ok
app_config schema: ok
wowo-talentmap listening on 127.0.0.1:8010
```

浏览器打开 `http://127.0.0.1:8010`，用 `admin` + 你设的密码登录。

---

## 6. 配成开机自启

生产环境别用前台跑。用 systemd：

```bash
sudo mkdir -p /etc/wowo-talentmap
sudo cp /opt/wowo-talentmap/conf/db.env /etc/wowo-talentmap/db.env
sudo cp /opt/wowo-talentmap/conf/llm.env /etc/wowo-talentmap/llm.env
sudo cp /opt/wowo-talentmap/conf/secret.key /etc/wowo-talentmap/secret.key
sudo chmod 600 /etc/wowo-talentmap/*
```

> 配置文件挪到代码目录之外，是为了让 `git pull` 升级代码时不会覆盖你的配置和密钥。

```bash
sudo tee /etc/systemd/system/wowo-talentmap.service > /dev/null <<'EOF'
[Unit]
Description=wowo 人才地图
After=network.target postgresql.service

[Service]
User=www-data
WorkingDirectory=/opt/wowo-talentmap
Environment=TM_CONF_DIR=/etc/wowo-talentmap
ExecStart=/usr/bin/python3 /opt/wowo-talentmap/server.py
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
EOF

sudo systemctl daemon-reload
sudo systemctl enable --now wowo-talentmap
sudo systemctl status wowo-talentmap
```

> `User=www-data` 需要能读代码目录和 `/etc/wowo-talentmap`。
> 如果报权限错，`sudo chown -R www-data:www-data /opt/wowo-talentmap`。

---

## 7. 配 HTTPS（别跳过）

程序只监听回环地址，对外必须由 nginx 做 TLS 终止。**人才数据不能走明文 HTTP。**

```bash
sudo apt install -y nginx
```

有域名的话（推荐，Let's Encrypt 免费证书）：

```bash
sudo apt install -y certbot python3-certbot-nginx
sudo tee /etc/nginx/sites-available/wowo-talentmap > /dev/null <<'EOF'
server {
    listen 80;
    server_name 你的域名.com;

    location / {
        proxy_pass http://127.0.0.1:8010;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        client_max_body_size 20m;
    }
}
EOF
sudo ln -s /etc/nginx/sites-available/wowo-talentmap /etc/nginx/sites-enabled/
sudo nginx -t && sudo systemctl reload nginx
sudo certbot --nginx -d 你的域名.com
```

只有 IP、没域名的话，用自签证书也能跑，但浏览器每次都会警告「不受信任」。
对内部系统可以接受，长期建议弄个域名。

> `X-Forwarded-For` 那行别删。程序靠它记录真实登录 IP 用于审计，
> 它只信任来自本机 nginx 的这个头，防止伪造。

---

## 8. 部署完成后必做的四件事

1. **按实际组织调整账号体系**：登录后进「设置」，把团队、角色改成你团队的样子
2. **备份 `secret.key`**：复制到密码管理器或离线存储
3. **配数据库自动备份**（见下）
4. **确认对外只有 443**：`sudo ufw allow 443 && sudo ufw allow 22 && sudo ufw enable`，
   数据库 5432 绝对不要放行

### 数据库备份

```bash
sudo tee /etc/cron.daily/wowo-talentmap-backup > /dev/null <<'EOF'
#!/bin/sh
set -e
D=/var/backups/wowo-talentmap
mkdir -p "$D"
PGPASSWORD='你的密码' pg_dump -h 127.0.0.1 -U wowo wowo_talentmap \
  | gzip > "$D/db-$(date +%F).sql.gz"
# 只留最近 14 天
find "$D" -name 'db-*.sql.gz' -mtime +14 -delete
EOF
sudo chmod +x /etc/cron.daily/wowo-talentmap-backup
```

**注意 `secret.key` 不在数据库备份里**，要单独备份。恢复时两者必须配套：
只有数据库没有密钥，联系方式解不开；只有密钥没有数据库，什么都没了。

---

## 9. 升级

```bash
cd /opt/wowo-talentmap
git pull
sudo systemctl restart wowo-talentmap
```

配置和密钥在 `/etc/wowo-talentmap`，不受影响。

如果新版改了表结构，`sql/` 下会有新的迁移脚本，按文件名顺序执行即可。

### 升级后自查

仓库里有两个验证脚本，不需要手工点页面：

```bash
# 全站冒烟：所有页面都要 200，不出现 Traceback
sudo -u wowo env TM_DB_DSN="$(grep ^TM_DB_DSN= /etc/wowo-talentmap/db.env | cut -d= -f2-)" \
     TM_BASE=https://你的域名 python3 smoke_v2.py

# Mapping 四视图：关系图坐标、强度筛选、数据范围收窄
sudo -u wowo env TM_DB_DSN="同上" TM_BASE=https://你的域名 python3 verify_mapping.py

# 寻访路径：入口通、名单对得上库、空态有说明、不越权不泄露
sudo -u wowo env TM_DB_DSN="同上" TM_BASE=https://你的域名 python3 verify_sourcing.py
```

三个脚本都会临时建一个 `e2e_*` 管理员账号，跑完自动停用。不删是因为
会话表和审计表都有外键指向 users，删用户会连带清掉审计记录。

**注意 `TM_BASE` 用 https**：验证脚本走 Cookie 登录，而 Cookie 带 `Secure`
属性，HTTP 下客户端根本不会保存，表现成「登录成功但下一页又是登录页」。

`verify_sourcing.py` 需要库里至少有一条「客户挂了三级赛道 + 项目处于 open」，
否则它会打印跳过并返回码 2——这不是失败，是没数据可验。想手工看效果，
建一个项目、给客户挂上 `market_segments`，再在对手公司的档案里录两个人。

关系计算层、布局层、寻访路径另有纯逻辑单元测试，不需要数据库：

```bash
python3 test_relations.py     # 22 项：时间边界、升职合并、三级判定降级
python3 test_graph_layout.py  # 16 项：节点不重叠、不出界、确定性
python3 test_sourcing.py      # 19 项：双向竞对、前员工优先、门槛与空态
```

---

## 常见问题

**Q：通过 HTTPS 访问，但审计日志里记录的 IP 都是 127.0.0.1？**
nginx 没传 `X-Forwarded-For`。补上那两行 `proxy_set_header` 后重启 nginx。
程序只信任来自本机 nginx 的这个头（防伪造），所以反代配置不对就会记成回环地址。

**Q：怎么确认 HTTPS 真的生效了？**
浏览器地址栏是锁头、并且 `http://` 会自动跳到 `https://`。
另外可以看 Cookie：开发者工具 → Application → Cookies，会话 Cookie 应当有
`Secure` 标记。它在程序里是这样判断的——只有当请求来自本机、且带了
`X-Forwarded-Proto: https` 才会加上。所以 **nginx 那行 `proxy_set_header
X-Forwarded-Proto $scheme;` 不能省**，省了不会报错，但 Cookie 会退化成非 Secure。

**Q：匹配页面报 `must be owner of table match_notes`？**
建表用户和运行服务的数据库用户不是同一个。用第 1 步的方式重来，
或者把表属主改过去：

```bash
for t in match_notes match_runs app_config; do
  PGPASSWORD='...' psql -h 127.0.0.1 -U postgres -d wowo_talentmap \
    -c "ALTER TABLE $t OWNER TO wowo"
done
```

**Q：简历解析/智能匹配按钮是灰的？**
没配 `conf/llm.env`，或者配的接口不通。其余功能不受影响。

**Q：启动日志里出现「未读到 …/db.env，回退到默认连接串」？**
两种情况：文件不存在，或者**服务运行用户没有权限读它**。
用 systemd 部署时 `EnvironmentFile=` 由 systemd 以 root 读取后再注入，
所以正式部署不受影响；这个提示通常出现在你手工 `python3 server.py` 时。
要么带上环境变量启动：

```bash
TM_DB_DSN="dbname=wowo_talentmap user=wowo password=... host=127.0.0.1" \
  python3 server.py
```

要么确认文件权限允许运行用户读取（`chmod 640` + 把属组给运行用户，
或 `setfacl -m u:运行用户:r-- conf/db.env`）。
注意别为了省事 `chmod 644`——那等于把数据库口令对机器上所有用户公开。

**Q：手工启动时报 `Address already in use`？**
8010 已被占用，多半是 systemd 已经在跑这个服务。
先 `systemctl status` 确认，然后用 `systemctl restart` 重启，
**不要再手工起一个进程**——两个进程抢同一个端口，只会让 systemd 反复重启失败。

**Q：忘记 admin 密码了？**
没有「找回密码」流程（这是刻意不做，避免邮箱成为新的攻击面）。直接改库：

```bash
cd /opt/wowo-talentmap
python3 -c "import core; h,s=core.hash_password('新密码'); print(h); print(s)"
```

把输出的两行分别写进 `users` 表的 `password_hash` 和 `password_salt`，
同时 `must_change_pwd` 置 FALSE。

**Q：换服务器怎么迁移？**
需要搬三样：数据库 dump、`/etc/wowo-talentmap/` 整个目录（含 `secret.key`）、
代码。少搬密钥会导致联系方式全部无法解密。

---

## 本地试用（不部署，先看效果）

在 macOS 或 Linux 上，用嵌入式 Postgres 跑一遍，不污染系统：

```bash
# 1. 依赖
pip3 install --only-binary=:all: psycopg2-binary jinja2 cryptography

# 2. 嵌入式 Postgres（约 145MB，免安装）
mkdir -p /tmp/pgtest && cd /tmp/pgtest && npm init -y
npm install @embedded-postgres/darwin-x64   # Linux 换成 @embedded-postgres/linux-x64

PGBIN=/tmp/pgtest/node_modules/@embedded-postgres/darwin-x64/native/bin
$PGBIN/initdb -D /tmp/pgdata -U wowo --auth=trust -E UTF8
$PGBIN/pg_ctl -D /tmp/pgdata -l /tmp/pg.log -o "-p 55432 -k /tmp" start

# 3. 建库导表（嵌入式包不带 psql，用项目自带脚本）
python3 -c "
import psycopg2
c=psycopg2.connect(host='/tmp',port=55432,user='wowo',dbname='postgres')
c.autocommit=True; c.cursor().execute('CREATE DATABASE wowo_talentmap'); c.close()"

cd /opt/wowo-talentmap
python3 tools/init_db.py --dsn "dbname=wowo_talentmap user=wowo host=/tmp port=55432"
# 期望输出：初始化完成：32 张表，8 类字典 / 312 条字典项

# 4. 起服务
TM_DB_DSN="dbname=wowo_talentmap user=wowo host=/tmp port=55432" \
TM_ADMIN_PWD='LocalTest2026x' python3 seed_admin.py
TM_DB_DSN="dbname=wowo_talentmap user=wowo host=/tmp port=55432" python3 server.py
```

打开 `http://127.0.0.1:8010` 即可。

> 本机直连时 `is_https()` 返回 False，Cookie 不加 `Secure`，扫码登录、
> 登录态都正常，可以直接用 `http://127.0.0.1:8010` 试用。
> 只有经过反代时才需要照着第 7 节配 `X-Forwarded-Proto`。
