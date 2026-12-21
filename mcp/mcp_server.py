#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""人才地图 MCP 服务（只读）

- FastMCP streamable HTTP，默认监听 127.0.0.1:8860/mcp（TM_MCP_PORT 可改）；
- 对外由 nginx HTTPS 反代（https://<你的域名>/mcp）；
- 鉴权：Authorization: Bearer <token> 或 X-API-Key: <token>；
  token 存在数据库 mcp_tokens（哈希），绑定到真实 users 账号，按角色权限返回敏感信息；
- 工具实现见 tm_data.py，每次调用写 audit_logs。
"""
import os
import sys
import time
import traceback
from typing import Optional

BASE = os.path.dirname(os.path.abspath(__file__))
if BASE not in sys.path:
    sys.path.insert(0, BASE)

from starlette.responses import JSONResponse
import uvicorn
from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings

import tm_data as D

PORT = int(os.environ.get("TM_MCP_PORT", "8860"))

server = MCPServer(
    name="talent-map",
    title="人才地图",
    description="人才地图系统只读 MCP：搜索人才/项目/企业档案，规则智能匹配，寻访路径与人才关系图谱。",
    instructions=(
        "这是人才地图系统（猎头业务）的只读 MCP 入口。"
        "可按条件搜索人才、查看人才详情与经历、查看项目及其候选人漏斗、"
        "对项目/人才做规则匹配、查询企业档案与竞对、生成寻源路径、查看关系图谱。"
        "所有工具只读，不提供新增/修改/推进阶段/发送消息能力。"
        "联系人电话邮箱等敏感字段受 token 绑定账号的角色权限控制："
        "get_talent 返回脱敏预览，完整联系方式需调用 get_talent_contacts（会记审计）；"
        "无 can_view_salary 权限时薪资字段为 null。"
        "匹配结果只是规则打分与排序，不替代顾问判断；关系图谱的「共事强度」"
        "只代表履历时间重叠，不代表双方认识。"
    ),
)


def _invoke(tool_name, params, fn):
    """统一包一层：取当前请求的 actor、打开只读连接、写审计、兜住异常。"""
    actor = D.ACTOR_CTX.get()
    if not actor:
        return {"ok": False, "code": "unauthorized", "error": "未认证的 MCP 请求"}
    t0 = time.time()
    conn = None
    ok = False
    try:
        conn = D.core.get_conn()
        result = fn(conn, actor)
        if not isinstance(result, dict):
            result = {"result": result}
        result.setdefault("ok", True)
        ok = True
    except PermissionError as e:
        result = {"ok": False, "code": "forbidden", "error": str(e)}
    except ValueError as e:
        result = {"ok": False, "code": "bad_request", "error": str(e)}
    except Exception as e:
        traceback.print_exc()
        result = {"ok": False, "code": "internal_error",
                  "error": f"服务内部错误：{type(e).__name__}: {e}"}
    finally:
        if conn is not None:
            try:
                conn.rollback()
            except Exception:
                pass
            try:
                conn.close()
            except Exception:
                pass
    ms = int((time.time() - t0) * 1000)
    D.write_audit(
        actor, tool_name, params, ok, ms, result,
        ip=actor.get("_client_ip"), ua=actor.get("_client_ua"),
    )
    return D.jsonable(result)


# ============================================================
# 工具：总览
# ============================================================

@server.tool()
def tm_overview() -> dict:
    """人才地图数据总览：人才/项目/企业/档案数量、最近更新时间，以及当前 token 绑定账号的角色与敏感字段权限。"""
    return _invoke("tm_overview", {}, D.overview)


# ============================================================
# 工具：人才
# ============================================================

@server.tool()
def search_talents(
    keyword: str = "",
    city: str = "",
    company: str = "",
    title: str = "",
    industry: str = "",
    function: str = "",
    education: str = "",
    status: str = "",
    salary_min: Optional[float] = None,
    salary_max: Optional[float] = None,
    years_min: Optional[float] = None,
    years_max: Optional[float] = None,
    page: int = 1,
    limit: int = 20,
) -> dict:
    """按条件搜索人才库（分页）。keyword 模糊匹配姓名/职位/公司/学校/专业/意向；status 如「离职-随时到岗」「在职-主动求职」；education 如「本科」「硕士」；薪资/年限为数值区间（薪资为月薪数值，按库内口径）。单页最多 50 条。返回精简列表，完整档案用 get_talent。"""
    params = {
        "keyword": keyword, "city": city, "company": company, "title": title,
        "industry": industry, "function": function, "education": education,
        "status": status, "salary_min": salary_min, "salary_max": salary_max,
        "years_min": years_min, "years_max": years_max, "page": page,
        "limit": limit,
    }
    return _invoke("search_talents", params,
                   lambda c, a: D.search_talents(c, a, **{k: v for k, v in params.items()}))


@server.tool()
def get_talent(person_id: int) -> dict:
    """查看单个人才的完整档案：基本信息、工作经历、技能、近期事件、跟进项目、字段溯源、渠道、联系方式脱敏预览（完整联系方式用 get_talent_contacts）。"""
    return _invoke("get_talent", {"person_id": person_id},
                   lambda c, a: D.get_talent(c, a, person_id))


@server.tool()
def get_talent_contacts(person_id: int) -> dict:
    """【敏感】获取单个人才的完整联系方式（电话/邮箱/微信等）。需要账号具备 can_view_contact 权限；本次访问会记审计日志。仅在确实需要联系候选人时调用。"""
    return _invoke("get_talent_contacts", {"person_id": person_id},
                   lambda c, a: D.get_talent_contacts(c, a, person_id))


# ============================================================
# 工具：项目
# ============================================================

@server.tool()
def list_projects(status: str = "", keyword: str = "", page: int = 1,
                  limit: int = 20) -> dict:
    """项目列表（分页），带漏斗数字（推荐/面试/Offer/活跃/停滞）与健康度。status 可为 open/paused/filled/closed，留空为全部；keyword 匹配项目名/编号/客户名。"""
    params = {"status": status, "keyword": keyword, "page": page, "limit": limit}
    return _invoke("list_projects", params,
                   lambda c, a: D.list_projects(c, a, **params))


@server.tool()
def get_project(project_id: int) -> dict:
    """查看单个项目详情：JD 字段、客户/联系人/合同信息、阶段漏斗、项目候选人列表（含阶段与停滞天数）。"""
    return _invoke("get_project", {"project_id": project_id},
                   lambda c, a: D.get_project(c, a, project_id))


@server.tool()
def match_for_project(project_id: int, limit: int = 10) -> dict:
    """【规则匹配】给项目推荐合适的人才：实时按职能/地区/薪资/行业四维打分排序，自动排除已入项、已入职、明确不考虑的人；不调大模型、不写库。返回分数、命中项 hits、被排除人数，以及已缓存的大模型理由（若有）。"""
    return _invoke("match_for_project", {"project_id": project_id, "limit": limit},
                   lambda c, a: D.match_for_project(c, a, project_id, limit))


@server.tool()
def match_for_talent(person_id: int, limit: int = 10) -> dict:
    """【规则匹配】给人才推荐合适的在招项目：实时按四维打分排序，只看 open 项目并排除已入项；人才已入职其他公司或「在职-不考虑」时返回空并说明原因。不调大模型、不写库。"""
    return _invoke("match_for_talent", {"person_id": person_id, "limit": limit},
                   lambda c, a: D.match_for_talent(c, a, person_id, limit))


# ============================================================
# 工具：企业
# ============================================================

@server.tool()
def search_companies(keyword: str = "", industry: str = "", page: int = 1,
                     limit: int = 20) -> dict:
    """搜索企业：keyword 匹配企业名称/简称，industry 匹配行业；返回企业 id/名称/行业/规模/是否客户/父公司/库内现任人数/是否有档案/竞对数量。"""
    params = {"keyword": keyword, "industry": industry, "page": page, "limit": limit}
    return _invoke("search_companies", params,
                   lambda c, a: D.search_companies(c, a, **params))


@server.tool()
def get_company(company_id: int) -> dict:
    """查看单个企业的完整信息：企业基础字段、企业档案画像（定位/业务/产品/优势/风险等，可能为空）、竞对列表、组织架构树、当前在库人员列表、历史校友人数。"""
    return _invoke("get_company", {"company_id": company_id},
                   lambda c, a: D.get_company(c, a, company_id))


# ============================================================
# 工具：寻访路径
# ============================================================

@server.tool()
def sourcing_path(project_id: int, min_score: int = 25,
                  limit_per_company: int = 8) -> dict:
    """【寻访路径】从项目出发推导挖人路线：客户 → 竞争对手/同赛道公司 → 这些公司里我库里有谁（现任与曾任，含可挖性分与匹配分）。项目无客户、非 open、无竞对或库里没人时会返回 reason 说明原因。min_score 为匹配分门槛（0-100，默认 25）。"""
    params = {"project_id": project_id, "min_score": min_score,
              "limit_per_company": limit_per_company}
    return _invoke("sourcing_path", params,
                   lambda c, a: D.sourcing_path(c, a, **params))


# ============================================================
# 工具：关系图谱
# ============================================================

@server.tool()
def get_relations(company_id: Optional[int] = None,
                  person_id: Optional[int] = None,
                  min_strength: str = "weak",
                  limit: int = 30) -> dict:
    """【关系图谱】按一家公司或一个人计算履历关系：共事关系 teammates（同公司时间重叠）、同行关系 peers（跨竞对/同赛道）、人才流动 flows（公司间跳槽）。company_id 与 person_id 必须二选一；min_strength 取 weak/medium/strong；结果按强度/时间截断。注意：共事强度只代表履历重叠，不等于双方认识。"""
    params = {"company_id": company_id, "person_id": person_id,
              "min_strength": min_strength, "limit": limit}
    return _invoke("get_relations", params,
                   lambda c, a: D.get_relations(c, a, **params))


# ============================================================
# ASGI：Token 鉴权中间件
# ============================================================

class TokenAuthMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        # 设置页总开关（仅 admin 可操作）：关闭时所有请求立即 503，token 暂不生效
        try:
            if not D.mcp_enabled():
                resp = JSONResponse(
                    {"error": "mcp_disabled",
                     "detail": "MCP 服务已被管理员在设置页关闭"},
                    status_code=503,
                )
                await resp(scope, receive, send)
                return
        except Exception:
            traceback.print_exc()

        headers = {k.lower(): v for k, v in scope.get("headers") or []}
        auth = headers.get(b"authorization", b"").decode("latin-1").strip()
        xkey = headers.get(b"x-api-key", b"").decode("latin-1").strip()
        token = auth[7:].strip() if auth.lower().startswith("bearer ") else xkey

        actor = None
        if token:
            try:
                actor = D.resolve_token(token)
            except Exception:
                traceback.print_exc()
                actor = None

        if not actor:
            resp = JSONResponse(
                {"error": "unauthorized",
                 "detail": "缺少或无效的 MCP token（也可能 token 已吊销，或绑定账号未开启 MCP 权限）；请使用 Authorization: Bearer <token> 或 X-API-Key: <token>"},
                status_code=401,
                headers={"WWW-Authenticate": "Bearer"},
            )
            await resp(scope, receive, send)
            return

        # 审计用的客户端信息（nginx 传 X-Real-IP / X-Forwarded-For）
        ip = headers.get(b"x-real-ip", b"").decode("latin-1").strip()
        if not ip:
            xff = headers.get(b"x-forwarded-for", b"").decode("latin-1")
            ip = xff.split(",")[0].strip() if xff else ""
        if not ip and scope.get("client"):
            ip = scope["client"][0]
        ua = headers.get(b"user-agent", b"").decode("latin-1")
        actor["_client_ip"] = ip[:100]
        actor["_client_ua"] = ua[:300]

        tok = D.ACTOR_CTX.set(actor)
        try:
            await self.app(scope, receive, send)
        finally:
            D.ACTOR_CTX.reset(tok)


# 只允许经 nginx 转发的域名 / IP Host，以及本机回环直连；
# nginx 用 $host 传 Host（不带端口），这里两种写法都保留。
# 部署方通过 TM_MCP_ALLOWED_HOSTS 追加自己的域名/IP（逗号分隔），
# 例：TM_MCP_ALLOWED_HOSTS=tm.example.com,10.0.0.5
_ALLOWED_HOSTS = [
    "127.0.0.1", "127.0.0.1:*", "localhost", "localhost:*",
]
for _h in (os.environ.get("TM_MCP_ALLOWED_HOSTS") or "").split(","):
    _h = _h.strip()
    if _h:
        _ALLOWED_HOSTS.extend([_h, _h + ":*"])
app = TokenAuthMiddleware(
    server.streamable_http_app(
        streamable_http_path="/mcp",
        host="127.0.0.1",
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=_ALLOWED_HOSTS,
        ),
    )
)

if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning",
                access_log=False)
