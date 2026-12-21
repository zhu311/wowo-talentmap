# wowo 人才地图

面向猎头公司与招聘团队的人才数据管理工具。核心是把「人」「项目」「客户」三件事放在同一张图上，让顾问能看清一个人现在在哪、曾经在哪、和哪个在招岗位对得上。

开源 MIT 协议，可自建部署。纯 Python 标准库实现 Web 层，无前端构建步骤，
一个进程加一个 PostgreSQL 就能跑起来。

> **适合谁用**：想把人才数据收回自己手里的猎头团队、需要私有化部署的招聘部门、
> 想研究「招聘领域业务系统怎么设计」的开发者。
>
> **不适合谁用**：需要开箱即用的 SaaS、要移动端 App、要对接第三方招聘平台的场景。

## 它解决什么问题

猎头业务的痛点不是「记不住人」，而是「记了但用不上」：

- 简历散在邮箱、微信、各种文件夹里，找一个人要翻三处
- 同一个人被不同顾问重复联系，客户体验很差
- 项目在招的岗位和人选的背景对不上，靠人脑硬记
- 候选人推进到哪一步、谁在跟进、卡了多久，只有当事人知道

这个系统把这四件事收进一个库：人才档案带完整履历与来源留痕，项目按阶段推进候选人，客户与项目建立归属关系，Mapping 从履历里推出人与人、公司与公司的关系。

### Mapping 是怎么算出来的

关系不是手画的，是从 `person_experiences` 自连接算出来的。三个前提写在 `relations.py` 头部：

1. **不引入图数据库。** 几人到几千人的量级，PostgreSQL 足够。多一套图库就多一份备份、多一个运维面。
2. **不做全库两两组合。** O(n²) 在千人规模就是百万对，而且全库图本来也没法看。所有计算都带范围（scope）。
3. **不声称「他们认识」。** 同公司同时间只代表有共事可能——一个在上海做销售、一个在北京做研发，三年没打过照面很正常。所以输出的是「共事强度」分档，交给顾问判断。

关系类型与判定粒度：

| 关系 | 怎么判 | 强度 |
|---|---|---|
| 共事 `teammate` | 同期同部门 / 同期 ≥3 个月 / 时间不重叠 | strong / medium / weak |
| 同行 `peer` | 互为竞争对手 / 同三级细分赛道 / 同二级行业但赛道不同 | strong / strong / weak |
| 流动 `flow` | 同一人相邻两段履历的公司变更，聚合 | — |

**为什么同行判定要细分到三级赛道**：一级行业（医疗/医药/器械）下装着药企、器械、流通、服务，把这些人连成同行，图会糊成一团。二级仍然太粗——同一个「医疗器械」下既有口腔种植体也有生物样本库耗材，这两个市场的人互相不认。所以关系按 `market_segments`（三级）算，二级只在赛道缺失时兜底降级为弱关系，一级只用于展示分组。

宁可少一条边，也不要一条错的边：错的关系会让顾问打电话时说错话。

### 寻访路径：从项目出发，而不是从图出发

Mapping 那三张图回答的是「这些人和公司是什么关系」。看完觉得有道理，
但合上页面，顾问还是不知道明天该打给谁。所以另有一层 `sourcing.py`：

    客户 → 客户的竞争对手 → 对手公司里我库里有谁 → 打电话

入口在项目详情页的「竞对挖人」（`/projects/<id>/sourcing`）。三个判断：

- **前员工比现任更有价值。** 现任得说服他动；前员工已经证明了自己会离开
  那家公司，而且懂那家的业务、客户、内部结构，挖过来能直接用。
  所以名单里现任与前员工分开两组，前员工排在前面，可挖性分 +8。
- **竞对必须双向查。** `company_competitors` 是 (公司, 对手) 的有向记录，
  但「A 把 B 当对手」和「B 把 A 当对手」是同一件事。只查一个方向会漏一半。
- **同赛道用来补齐。** 客户建档时不一定把对手填全。同一三级赛道但没被标成
  竞对的公司也进清单，只是关系标为「同细分赛道」、加权少一点。

分数是「可挖性」不是「匹配度」：匹配分说明他符合项目要求，在其上加
前员工 8、竞对 5、同赛道 2，只用来决定先打哪个电话。对外的文案里不出现
「匹配度 87%」这种假精确。

断链时有话说。四种空态分别指向不同动作，而不是一句「暂无数据」：

| 情况 | 页面告诉你 |
|---|---|
| 项目没客户 | 去编辑项目补客户（把状态改回 open 也没用，客户是空的） |
| 客户没竞对、也没挂赛道 | 给客户挂三级赛道，或去公司档案建竞对 |
| 对手找出来了但里面没人 | 路径是通的，缺的是这些公司的人，去档案页录入 |
| 有人但没过匹配门槛 | 项目条件写窄了，或去人才库按条件直筛（那页不受门槛限制） |


## 主要功能

| 模块 | 说明 |
|---|---|
| 人才 | 简历解析入档、17 维筛选（行业/职能/城市/学历/薪资/年限/年龄/性别…）、归属与锁定防撞单 |
| 项目 | 手工录入或导入，候选人按阶段推进，全程留痕 |
| 客户 | 客户与项目建立归属，联系人独立管理 |
| Mapping | 公司族谱 + 共事网络 / 竞争格局 / 人才流动三张关系图，全部由履历推导 |
| 寻访路径 | 从项目的客户出发，沿竞对关系找出该挖的公司与具体的人（前员工优先） |
| 智能匹配 | 基于岗位要求与人选背景打分，并说明推荐理由 |
| 报表 | 顾问产出、项目进展、渠道有效性 |
| 审计 | 关键操作留痕，审计记录不可修改删除 |
| MCP 接入 | 外部 AI 客户端（WorkBuddy 等）只读访问，按账号 token 鉴权，权限与网页端一致 |

## 技术栈

- Python 3.10+，**零 Web 框架**（标准库 `http.server`）
- PostgreSQL 12+
- Jinja2 模板
- 原生 HTML/CSS/JS，无前端构建步骤
- MCP 服务（可选）：`mcp` + `uvicorn`，独立进程，只读

选择零框架的原因很直接：这类内部系统的访问量以「几十人」计，引入框架带来的运维与升级成本，远大于它解决的问题。整个服务是一个可直接读懂的 Python 进程。

## 快速开始

> 下面是最小可跑通的步骤。**完整部署指南**（含数据库权限、systemd、
> HTTPS、备份、升级、常见问题）见 [DEPLOY.md](DEPLOY.md)，第一次部署建议直接看那份。

### 1. 准备数据库

```bash
createdb wowo_talentmap
psql -d wowo_talentmap -f sql/001_schema.sql
psql -d wowo_talentmap -f sql/002_seed_dicts.sql
```

`001_schema.sql` 建 32 张表、函数与触发器；`002_seed_dicts.sql` 导入行业、职能、学历等基础字典（约 300 条）。

也可以用脚本一键完成（会自动处理 pg_dump 的 COPY 数据块）：

```bash
TM_DB_DSN='dbname=wowo_talentmap user=wowo password=... host=127.0.0.1' \
  python3 tools/init_db.py
```

**表属主必须是应用连接的那个用户**。如果你用 `postgres` 执行建表、再用另一个用户跑服务，匹配页会报 `must be owner of table match_notes`：

```bash
# 建表时就用应用用户，或者建完把属主改过去
for t in match_notes match_runs app_config; do
  psql -d wowo_talentmap -c "ALTER TABLE $t OWNER TO wowo"
done
```

### 2. 安装依赖

```bash
pip install psycopg2-binary jinja2 cryptography
```

### 3. 配置

```bash
cp conf/db.env.example conf/db.env
cp conf/llm.env.example conf/llm.env
```

编辑 `conf/db.env` 填入数据库连接串。`conf/llm.env` 是模型接入配置，只有用到简历解析和智能匹配才需要填：

```
TM_LLM_BASE_URL=https://your-gateway.example.com/v1
TM_LLM_API_KEY=sk-...
TM_LLM_MODEL=your-fast-model
TM_LLM_MODEL_COMPLEX=your-strong-model
```

也可以登录后在「设置 → 模型配置」里填，数据库里的值优先级高于文件。

### 4. 初始化管理员

```bash
export TM_ADMIN_PWD='你的强密码（至少12位，含字母和数字）'
python3 seed_admin.py
```

生成的账号是 `admin`。**本项目不提供默认口令**：`TM_ADMIN_PWD` 未设置时脚本会
直接报错退出，密码强度不足也会被拒绝。这样做是因为默认密码一旦写进源码，
随仓库公开就等于把每个部署的管理员入口贴在网上。

登录后可在顶栏进入「修改密码」页更换。改密后其他设备上的会话会立即失效。

### 5. 启动

```bash
python3 server.py
```

默认监听 `127.0.0.1:8010`，用 `TM_V2_PORT` 改端口，用 `TM_URL_PREFIX` 改反代前缀（例如挂在 `/v2` 下）。

### 环境变量一览

| 变量 | 作用 | 默认 |
|---|---|---|
| `TM_DB_DSN` | 数据库连接串 | 读 `conf/db.env` |
| `TM_V2_PORT` | 监听端口 | `8010` |
| `TM_URL_PREFIX` | 反代路径前缀 | 空（根路径） |
| `TM_CONF_DIR` | 配置文件目录 | `conf/` |
| `TM_ADMIN_PWD` | 初始化 admin 的密码 | **无默认，必须设置** |
| `TM_LLM_*` | 模型接入参数 | 读 `conf/llm.env` |

## 目录结构

```
├── server.py            Web 服务与路由
├── core.py              配置、数据库、加密、审计
├── authv2.py            认证与会话
├── bizv2.py             业务逻辑：人才/项目/客户
├── match_engine.py      匹配打分
├── ai.py                模型调用与简历解析编排
├── resume_parse.py      简历文本抽取
├── report.py            报表与导出
├── seed_admin.py        初始化角色与管理员
├── mcp/                 MCP 只读服务（可选，独立进程，见 mcp/README.md）
├── tools/init_db.py     一键建库并导入基础字典
├── sql/                 建表与基础数据
├── conf/                配置文件（不入库）
├── templates/           Jinja2 模板
├── static/              前端资源
└── DEPLOY.md            完整部署指南
```

## 部署建议

生产环境用 systemd 托管，配置文件放在代码目录之外：

```ini
[Service]
User=www-data
WorkingDirectory=/srv/wowo-talentmap
EnvironmentFile=/etc/wowo-talentmap/db.env
EnvironmentFile=/etc/wowo-talentmap/llm.env
Environment=TM_CONF_DIR=/etc/wowo-talentmap
ExecStart=/usr/bin/python3 /srv/wowo-talentmap/server.py
Restart=always
```

前面挂一层 nginx 做 TLS 终止即可，进程本身只监听回环地址。

## 安全说明

- 密码用 PBKDF2-SHA256（26 万轮）加盐哈希存储，数据库中不存明文
- 联系人等敏感字段用 Fernet 加密，密钥在 `conf/secret.key`（首次运行自动生成，
  权限 600），**不要提交到仓库，但一定要备份**——丢失后已有密文无法解密
- 会话令牌只存哈希，Cookie 为 HttpOnly + SameSite=Lax（HTTPS 下自动加 Secure）
- 新增「修改密码」页面（`/password`），改密后其他设备的会话立即失效
- `must_change_pwd` 为真时，除改密页外所有请求都会被重定向到改密页
- 登录连续失败 5 次锁定 15 分钟
- 审计记录由数据库触发器保护，不可修改或删除
- 权限分五档角色，数据可见范围分「全部 / 本团队 / 本人」
- 响应头带 CSP、X-Frame-Options、X-Content-Type-Options
- MCP token 双份存储：SHA-256 哈希鉴权 + 加密明文供本人回看；吊销置 `revoked_at`
  不删行，保留审计线索。MCP 读取的数据范围与网页端完全一致，不放宽任何字段
- MCP 服务开了 DNS rebinding 防护，只接受回环地址与 `TM_MCP_ALLOWED_HOSTS` 白名单

**部署时请务必做到：**

1. 用强密码初始化管理员（见上文第 4 步，脚本会校验强度，不提供默认口令）
2. 服务只监听回环地址，对外由 nginx 做 TLS 终止
3. `conf/` 目录放在代码目录之外，并通过 `TM_CONF_DIR` 指定
4. 数据库不要直接暴露到公网

## 已知限制

- 简历解析与智能匹配依赖外部模型接口，没有配置时相关按钮不可用，其余功能不受影响
- 尚未支持向量召回与重排，匹配走「规则实时打分 + LLM 写理由」，
  设计取舍见 [MATCHING_ENGINE.md](MATCHING_ENGINE.md)
- 导出 PDF 依赖可选组件，未安装时导出不可用
- 联系人加密字段的批量导出需二次授权
- 无内置的「忘记密码」流程，管理员密码丢失需直接改数据库：
  `python3 -c "import core; h,s=core.hash_password('新密码'); print(h,s)"`
  再把 `password_hash` / `password_salt` 更新到 `users` 表

## 参与贡献

欢迎提 Issue 和 Pull Request。提交前请确认：

- 不要提交任何真实的人才数据、客户信息或凭据
- 数据库结构变更请同时更新 `sql/001_schema.sql`
- 涉及权限判断的改动请在 PR 描述里说明影响范围

发现安全漏洞请不要开公开 Issue，处理方式见 [SECURITY.md](SECURITY.md)。

## 许可

本项目使用 [MIT License](LICENSE)。

分发的第三方组件及其许可证见 [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md)。

