# wowo 人才地图

面向猎头公司与招聘团队的人才数据管理工具。核心是把「人」「项目」「客户」三件事放在同一张图上，让顾问能看清一个人现在在哪、曾经在哪、和哪个在招岗位对得上。

## 它解决什么问题

猎头业务的痛点不是「记不住人」，而是「记了但用不上」：

- 简历散在邮箱、微信、各种文件夹里，找一个人要翻三处
- 同一个人被不同顾问重复联系，客户体验很差
- 项目在招的岗位和人选的背景对不上，靠人脑硬记
- 候选人推进到哪一步、谁在跟进、卡了多久，只有当事人知道

这个系统把这四件事收进一个库：人才档案带完整履历与来源留痕，项目按阶段推进候选人，客户与项目建立归属关系，Mapping 把目标公司的组织架构画出来。

## 主要功能

| 模块 | 说明 |
|---|---|
| 人才 | 简历解析入档、多级筛选（行业/职能/城市/学历/薪资/年限）、归属与锁定防撞单 |
| 项目 | 手工录入或导入，候选人按阶段推进，全程留痕 |
| 客户 | 客户与项目建立归属，联系人独立管理 |
| Mapping | 目标公司组织架构脑图，可标注在库状态 |
| 智能匹配 | 基于岗位要求与人选背景打分，并说明推荐理由 |
| 报表 | 顾问产出、项目进展、渠道有效性 |
| 审计 | 关键操作留痕，审计记录不可修改删除 |

## 技术栈

- Python 3.10+，**零 Web 框架**（标准库 `http.server`）
- PostgreSQL 12+
- Jinja2 模板
- 原生 HTML/CSS/JS，无前端构建步骤

选择零框架的原因很直接：这类内部系统的访问量以「几十人」计，引入框架带来的运维与升级成本，远大于它解决的问题。整个服务是一个可直接读懂的 Python 进程。

## 快速开始

### 1. 准备数据库

```bash
createdb wowo_talentmap
psql -d wowo_talentmap -f sql/001_schema.sql
psql -d wowo_talentmap -f sql/002_seed_dicts.sql
```

`001_schema.sql` 建 32 张表、函数与触发器；`002_seed_dicts.sql` 导入行业、职能、学历等基础字典（约 300 条）。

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
export TM_ADMIN_PWD='your-strong-password'
python3 seed_admin.py
```

生成的账号是 `admin`，首次登录会强制改密。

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
| `TM_ADMIN_PWD` | 初始化 admin 的密码 | 内置默认值 |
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
├── sql/                 建表与基础数据
├── conf/                配置文件（不入库）
├── templates/           Jinja2 模板
└── static/              前端资源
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

- 密码用 PBKDF2 加盐哈希存储，数据库中不存明文
- 联系人等敏感字段用 Fernet 加密，密钥在 `conf/secret.key`，**不要提交到仓库**
- 会话令牌只存哈希，Cookie 为 HttpOnly + SameSite=Lax
- 审计记录由数据库触发器保护，不可修改或删除
- 权限分五档角色，数据可见范围分「全部 / 本团队 / 本人」

## 已知限制

- 简历解析依赖外部模型接口，没有配置时相关按钮不可用，其余功能不受影响
- 导出 PDF 尚未实现
- 联系人加密字段的批量导出需二次授权

## 许可

内部项目，未附开源许可证。使用前请与作者联系。
