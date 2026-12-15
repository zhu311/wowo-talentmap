"""人才地图 v2 · PDF 报告生成

核心差异点：每个关键字段都带来源脚注，末页列出来源表。
谷露这类系统导出的 PDF 只有结论，没有「谁说的、什么时候、信不信得过」。
这里把溯源做实——客户追问「这人现在到底是不是总监」时，能翻到第 N 条脚注。

用法：
    from report import build_project_report, build_person_report
    pdf_bytes, meta = build_project_report(conn, actor, project_id)

依赖：weasyprint（系统已装 61.1）+ fonts-noto-cjk
注意：WeasyPrint 不支持 flex/grid 的高级特性，只用 table + block 布局，
      这点和浏览器渲染不一样，写模板时不能照抄 Web CSS。
"""
import html
import io
from datetime import datetime, timezone, timedelta

import core
from core import q

# 北京时间
CST = timezone(timedelta(hours=8))


def _now_str():
    return datetime.now(CST).strftime("%Y-%m-%d %H:%M")


def _d(v, fmt="%Y-%m-%d"):
    """日期安全格式化"""
    if not v:
        return "—"
    try:
        return v.strftime(fmt)
    except AttributeError:
        return str(v)


def _e(s):
    """HTML 转义，None → 空串"""
    if s is None:
        return ""
    return html.escape(str(s))


def _money(v):
    if v in (None, ""):
        return "—"
    try:
        return f"{int(float(v)):,}"
    except (TypeError, ValueError):
        return str(v)


def _sal_range(p):
    lo, hi = p.get("salary_min"), p.get("salary_max")
    if lo and hi:
        return f"{_money(lo)}–{_money(hi)}"
    if lo:
        return f"{_money(lo)} 起"
    if hi:
        return f"最高 {_money(hi)}"
    return "面议"


class FootnoteBook:
    """脚注账簿：同一 (字段, 来源) 只登记一次，编号按出现顺序自增。

    设计意图：报告正文用上标 [1][2]，末页列来源表。
    重复引用同一来源时复用编号，避免脚注表臃肿。
    """

    def __init__(self):
        self.items = []       # [{no, field_label, source_title, provider, stype_label,
                              #   reliability, confidence, collected_at, collector, verify}]
        self._key2no = {}

    def cite(self, field_label, prov):
        """登记一条溯源，返回上标 HTML；无溯源返回带标记的占位"""
        if not prov:
            return '<sup class="noprov">无来源</sup>'
        key = (field_label, prov.get("source_id"), prov.get("confidence"))
        if key in self._key2no:
            no = self._key2no[key]
            return f'<sup class="fn">[{no}]</sup>'
        no = len(self.items) + 1
        self._key2no[key] = no
        self.items.append({
            "no": no,
            "field_label": field_label,
            "source_title": prov.get("source_title") or "未命名来源",
            "provider": prov.get("provider") or "",
            "stype_label": prov.get("source_type_label") or "",
            "reliability": prov.get("reliability"),
            "confidence": prov.get("confidence"),
            "confidence_level": prov.get("confidence_level") or "",
            "collected_at": _d(prov.get("collected_at")),
            "collector": prov.get("collector_name") or "",
            "verify_status": prov.get("verify_status") or "",
            "freshness_label": prov.get("freshness_label") or "",
        })
        return f'<sup class="fn">[{no}]</sup>'


VERIFY_LABELS = {
    "confirmed": "已确认",
    "model_extracted": "模型抽取",
    "unverified": "未核实",
    "disputed": "有争议",
    "expired": "已过期",
}


# ---------------- 公共 CSS ----------------
BASE_CSS = """
@page {
  size: A4;
  margin: 18mm 16mm 20mm 16mm;
  @bottom-center {
    content: "第 " counter(page) " 页 / 共 " counter(pages) " 页";
    font-size: 8pt; color: #8B939C;
    font-family: "Noto Sans CJK SC", sans-serif;
  }
  @bottom-right {
    content: "人才地图 · 内部资料";
    font-size: 8pt; color: #B0B6BC;
    font-family: "Noto Sans CJK SC", sans-serif;
  }
}
* { box-sizing: border-box; }
body {
  font-family: "Noto Sans CJK SC", "Noto Sans CJK JP", sans-serif;
  font-size: 9.5pt; line-height: 1.55; color: #1A1D21; margin: 0;
}
h1 { font-size: 17pt; font-weight: 700; margin: 0 0 3mm 0; letter-spacing: .2pt; }
h2 {
  font-size: 11pt; font-weight: 700; margin: 7mm 0 2.5mm 0;
  padding-bottom: 1.2mm; border-bottom: 1.2pt solid #1A1D21;
  page-break-after: avoid;
}
h3 { font-size: 10pt; font-weight: 700; margin: 4mm 0 1.8mm 0; page-break-after: avoid; }
.sub { font-size: 8.5pt; color: #5A6169; }
.meta { font-size: 8pt; color: #8B939C; }
.hr { border-top: .6pt solid #E5E8EB; margin: 3mm 0; }

/* 封面信息块 */
.cover { border-left: 3pt solid #B3261E; padding-left: 5mm; margin-bottom: 8mm; }
.cover .tag {
  display: inline-block; background: #1A1D21; color: #fff;
  font-size: 7.5pt; padding: .8mm 2.2mm; border-radius: 1mm; margin-bottom: 2.5mm;
}

/* 表格 */
table { width: 100%; border-collapse: collapse; margin: 2mm 0 3mm 0; }
th {
  text-align: left; font-size: 8pt; font-weight: 700; color: #5A6169;
  border-bottom: .8pt solid #D0D5DB; padding: 1.6mm 2mm; background: #F8F9FA;
}
td {
  font-size: 9pt; padding: 1.6mm 2mm; border-bottom: .5pt solid #E5E8EB;
  vertical-align: top;
}
tr { page-break-inside: avoid; }
td.k { color: #5A6169; width: 26%; font-size: 8.5pt; }
td.v { font-weight: 500; }
.num { text-align: right; font-variant-numeric: tabular-nums; }

/* 脚注上标 */
sup.fn {
  font-size: 6.5pt; color: #1F5FD0; font-weight: 600;
  vertical-align: super; line-height: 0; margin-left: .3mm;
}
sup.noprov {
  font-size: 6pt; color: #B3261E; font-weight: 500;
  vertical-align: super; line-height: 0; margin-left: .3mm;
}

/* 置信度色块 */
.conf { font-size: 7.5pt; padding: .4mm 1.4mm; border-radius: .8mm; white-space: nowrap; }
.conf-hi  { background: #EAF4EF; color: #1F7A4D; }
.conf-mid { background: #FBF3E6; color: #A8630A; }
.conf-lo  { background: #FBECEB; color: #B3261E; }

/* 低置信度告警框 */
.warn {
  background: #FBF3E6; border-left: 2.5pt solid #A8630A;
  padding: 2.5mm 3mm; margin: 3mm 0; font-size: 8.5pt;
}
.warn b { color: #A8630A; }
.note {
  background: #F8F9FA; border-left: 2.5pt solid #D0D5DB;
  padding: 2.5mm 3mm; margin: 3mm 0; font-size: 8.5pt; color: #5A6169;
}

/* 阶段漏斗条 */
.funnel { width: 100%; border-collapse: collapse; margin: 2mm 0; }
.funnel td { border: none; padding: 1.2mm 0; }
.funnel .lbl { font-size: 8.5pt; color: #5A6169; width: 22mm; }
.funnel .bw { width: 100%; }
.funnel .bar { height: 3.5mm; background: #E5E8EB; border-radius: .8mm; }
.funnel .bar i { display: block; height: 100%; background: #1A1D21; border-radius: .8mm; }
.funnel .n { font-size: 8.5pt; font-weight: 700; width: 16mm; text-align: right; }

/* 脚注表 */
.fn-table th { font-size: 7.5pt; padding: 1.2mm 1.5mm; }
.fn-table td { font-size: 7.5pt; padding: 1.2mm 1.5mm; line-height: 1.45; }
.fn-table .no { width: 8mm; color: #1F5FD0; font-weight: 700; }

.pb { page-break-before: always; }
.footer-note {
  margin-top: 6mm; padding-top: 2.5mm; border-top: .6pt solid #E5E8EB;
  font-size: 7.5pt; color: #8B939C; line-height: 1.5;
}
"""


def _html_doc(title, body):
    return f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8"><title>{_e(title)}</title>
<style>{BASE_CSS}</style></head><body>{body}</body></html>"""


def _conf_badge(prov):
    if not prov:
        return ""
    c = prov.get("confidence")
    if c is None:
        return ""
    lvl = prov.get("confidence_level") or ""
    cls = "conf-hi" if c >= 0.8 else ("conf-mid" if c >= 0.5 else "conf-lo")
    return f'<span class="conf {cls}">{c:.2f} {lvl}</span>'


def _footnote_table(fb):
    """生成末页来源表。无来源时给出明确说明而不是空白。"""
    if not fb.items:
        return """
<h2>来源说明</h2>
<div class="note">
本报告涉及的关键字段暂无来源记录。所有结论均来自顾问录入，未经二次核验。
建议在系统中补充溯源（谁说的、何时、可信度），报告的可信度才会随数据积累提升。
</div>"""
    rows = []
    for it in fb.items:
        st = VERIFY_LABELS.get(it["verify_status"], it["verify_status"])
        rel = ""
        if it["reliability"]:
            rel = "★" * int(it["reliability"]) + "☆" * (5 - int(it["reliability"]))
        rows.append(f"""<tr>
<td class="no">[{it['no']}]</td>
<td><b>{_e(it['field_label'])}</b></td>
<td>{_e(it['source_title'])}<br><span class="meta">{_e(it['stype_label'])}</span></td>
<td>{_e(it['provider'])}</td>
<td class="num">{_e(rel)}</td>
<td class="num">{_e(st)}</td>
<td class="num">{_e(it['collected_at'])}</td>
<td>{_e(it['collector'])}</td>
</tr>""")

    return f"""
<h2 class="pb">来源表（脚注索引）</h2>
<table class="fn-table">
<thead><tr>
<th>#</th><th>字段</th><th>来源</th><th>提供方</th><th class="num">可靠度</th>
<th class="num">核实状态</th><th class="num">采集时间</th><th>采集人</th>
</tr></thead>
<tbody>{''.join(rows)}</tbody>
</table>
<div class="footer-note">
可靠度：★★★★★ 为最高（顾问一手沟通、本人确认）；★★ 及以下为模型抽取或公开信息，需人工核实。<br>
本报告由人才地图系统自动生成，所有带 [n] 标记的字段均可在上表追溯到具体来源。
报告中标注「无来源」的字段表示系统中尚未记录溯源，不代表字段错误，但建议补充核实。
</div>"""


# ---------------- 项目报告 ----------------
def build_project_report(conn, actor, project_id):
    """项目人才推荐报告：候选人清单 + 每人关键字段溯源脚注"""
    pr = q(conn, """
        SELECT pr.*, c.name AS client_name, c.industry AS client_industry,
               u.display_name AS owner_name
        FROM projects pr
        LEFT JOIN companies c ON c.id = pr.client_company_id
        LEFT JOIN users u ON u.id = pr.owner_id
        WHERE pr.id=%s
    """, (project_id,), one=True)
    if not pr:
        raise ValueError("项目不存在")

    cands = q(conn, """
        SELECT pc.id AS pc_id, pc.stage, pc.stage_updated_at, pc.offer_salary,
               pc.cv_sent_at, pc.interview_at, pc.offer_at, pc.onboard_at,
               p.id AS person_id, p.name, p.gender, p.city, p.education_level,
               p.school, p.major, p.years_exp, p.current_title, p.current_level,
               p.current_dept, p.reports_to_name, p.team_size,
               p.salary_current, p.salary_expected, p.job_status,
               co.name AS company_name
        FROM project_candidates pc
        JOIN persons p ON p.id = pc.person_id
        LEFT JOIN companies co ON co.id = p.current_company_id
        WHERE pc.project_id=%s AND p.deleted_at IS NULL
        ORDER BY CASE pc.stage
                   WHEN 'offer' THEN 0 WHEN 'onboarded' THEN 1
                   WHEN 'client_interview' THEN 2 WHEN 'cv_sent' THEN 3
                   ELSE 4 END,
                 pc.stage_updated_at DESC
    """, (project_id,))

    funnel = q(conn, """
        SELECT stage, count(*) n FROM project_candidates
        WHERE project_id=%s GROUP BY stage
    """, (project_id,))
    fmap = {r["stage"]: r["n"] for r in funnel}

    # 全员溯源一次性拉出，按人分组（避免 N+1 查询）
    prov_map = {}
    if cands:
        pids = [c["person_id"] for c in cands]
        rows = q(conn, """
            SELECT DISTINCT ON (fp.entity_id, fp.field_name)
                   fp.*, s.stype, s.title AS source_title, s.provider,
                   s.reliability, u.display_name AS collector_name
            FROM field_provenance fp
            JOIN sources s ON s.id = fp.source_id
            LEFT JOIN users u ON u.id = fp.collected_by
            WHERE fp.entity_type='person' AND fp.entity_id = ANY(%s)
            ORDER BY fp.entity_id, fp.field_name, fp.collected_at DESC, fp.id DESC
        """, (pids,))
        now = core.now_utc()
        for r in rows:
            from bizv2 import SOURCE_TYPES
            days = (now - r["collected_at"]).days
            conf = float(r["confidence"])
            prov_map.setdefault(r["entity_id"], {})[r["field_name"]] = {
                "source_id": r["source_id"],
                "source_title": r["source_title"],
                "provider": r["provider"],
                "reliability": r["reliability"],
                "source_type_label": SOURCE_TYPES.get(r["stype"], r["stype"]),
                "confidence": conf,
                "confidence_level": "高" if conf >= 0.8 else ("中" if conf >= 0.5 else "低"),
                "verify_status": r["verify_status"],
                "collector_name": r["collector_name"],
                "collected_at": r["collected_at"],
                "days_old": days,
                "freshness_label": (f"已 {days} 天未更新" if days > 365
                                    else f"采集于 {days} 天前"),
            }

    from bizv2 import STAGE_LABELS, STAGE_ORDER
    fb = FootnoteBook()

    # --- 项目概况 ---
    body = [f"""
<div class="cover">
  <div class="tag">人才推荐报告</div>
  <h1>{_e(pr['name'])}</h1>
  <div class="sub">
    项目编号 {_e(pr['code'])} · 客户 {_e(pr.get('client_name') or '—')}
    {(' · ' + _e(pr.get('location'))) if pr.get('location') else ''}
  </div>
  <div class="meta" style="margin-top:1.5mm">
    生成时间 {_now_str()}（北京时间） · 生成人 {_e(actor.get('display_name') or actor.get('username'))}
  </div>
</div>

<h2>一、项目概况</h2>
<table>
<tr><td class="k">客户</td><td class="v">{_e(pr.get('client_name') or '—')}</td>
    <td class="k">行业</td><td class="v">{_e(pr.get('industry') or pr.get('client_industry') or '—')}</td></tr>
<tr><td class="k">职能方向</td><td class="v">{_e(pr.get('function_name') or '—')}</td>
    <td class="k">工作地点</td><td class="v">{_e(pr.get('location') or '—')}</td></tr>
<tr><td class="k">薪资区间</td><td class="v">{_sal_range(pr)}</td>
    <td class="k">招聘人数</td><td class="v">{_e(pr.get('headcount') or '—')}</td></tr>
<tr><td class="k">优先级</td><td class="v">{_e(pr.get('priority') or '—')}</td>
    <td class="k">负责人</td><td class="v">{_e(pr.get('owner_name') or '—')}</td></tr>
<tr><td class="k">立项日期</td><td class="v">{_d(pr.get('opened_at'))}</td>
    <td class="k">状态</td><td class="v">{_e(pr.get('status') or '—')}</td></tr>
</table>"""]

    if pr.get("requirement"):
        body.append(f"""
<h3>岗位要求</h3>
<div class="note" style="border-left-color:#1A1D21">{_e(pr['requirement'])}</div>""")

    # --- 漏斗 ---
    total = max(1, sum(fmap.get(s, 0) for s in STAGE_ORDER))
    funnel_rows = []
    for s in STAGE_ORDER:
        n = fmap.get(s, 0)
        pct = n / total * 100
        funnel_rows.append(f"""<tr>
<td class="lbl">{_e(STAGE_LABELS[s])}</td>
<td class="bw"><div class="bar"><i style="width:{max(pct, 0.8):.1f}%"></i></div></td>
<td class="n">{n}</td></tr>""")

    rejected = fmap.get("rejected", 0)
    body.append(f"""
<h2>二、推进漏斗</h2>
<table class="funnel">{''.join(funnel_rows)}</table>
<div class="meta">
合计在库候选人 {len(cands)} 人
{(' · 已淘汰 ' + str(rejected) + ' 人') if rejected else ''}
</div>""")

    # --- 候选人明细 ---
    body.append('<h2 class="pb">三、候选人明细</h2>')

    if not cands:
        body.append("""
<div class="note">该项目暂无候选人记录。请从人才库中筛选合适人选加入项目后重新生成报告。</div>""")
    else:
        for idx, c in enumerate(cands, 1):
            pm = prov_map.get(c["person_id"], {})

            def cite(field, label):
                return fb.cite(label, pm.get(field))

            rows = []
            rows.append(f"""<tr>
<td class="k">现公司</td>
<td class="v">{_e(c.get('company_name') or '—')}{cite('current_company', '现公司')}</td>
<td class="k">现职位</td>
<td class="v">{_e(c.get('current_title') or '—')}{cite('current_title', '现职位')}</td></tr>""")

            rows.append(f"""<tr>
<td class="k">汇报对象</td>
<td class="v">{_e(c.get('reports_to_name') or '—')}{cite('reports_to_name', '汇报对象')}</td>
<td class="k">团队规模</td>
<td class="v">{_e(c.get('team_size') if c.get('team_size') is not None else '—')}{cite('team_size', '团队规模')}</td></tr>""")

            rows.append(f"""<tr>
<td class="k">现薪</td>
<td class="v">{_money(c.get('salary_current'))}{cite('salary_current', '现薪')}</td>
<td class="k">期望</td>
<td class="v">{_money(c.get('salary_expected'))}</td></tr>""")

            # 低置信度字段提示
            lows = [B_LABEL for f, B_LABEL in
                    (("reports_to_name", "汇报对象"), ("team_size", "团队规模"),
                     ("salary_current", "现薪"), ("current_title", "现职位"))
                    if pm.get(f) and pm[f]["confidence"] < 0.5]

            warn_html = ""
            if lows:
                warn_html = (f'<div class="warn"><b>需核实：</b>'
                             f'{"、".join(lows)} 的置信度低于 0.5，'
                             f'建议在沟通中二次确认后再对外引用。</div>')

            body.append(f"""
<h3>{idx}. {_e(c['name'])}
  <span class="meta" style="font-weight:400">
    {_e(STAGE_LABELS.get(c['stage'], c['stage']))}
    {(' · 停留 ' + str((core.now_utc() - c['stage_updated_at']).days) + ' 天') if c.get('stage_updated_at') else ''}
  </span>
</h3>
<table>
<tr><td class="k">基本信息</td>
<td class="v" colspan="3">
{_e(c.get('gender') or '—')} · {_e(c.get('city') or '—')} ·
{_e(c.get('education_level') or '—')}{(' · ' + _e(c['school'])) if c.get('school') else ''}
{(' · ' + _e(c['major'])) if c.get('major') else ''}
{(' · ' + str(int(float(c['years_exp']))) + ' 年经验') if c.get('years_exp') else ''}
</td></tr>
{''.join(rows)}
<tr><td class="k">求职状态</td><td class="v" colspan="3">{_e(c.get('job_status') or '—')}</td></tr>
</table>{warn_html}""")

    # --- 来源表 ---
    body.append(_footnote_table(fb))

    html_str = _html_doc(f"人才推荐报告-{pr['name']}", "".join(body))

    # --- 渲染 ---
    pdf = _render_pdf(html_str)

    meta = {
        "type": "project",
        "project_id": project_id,
        "project_name": pr["name"],
        "candidates": len(cands),
        "footnotes": len(fb.items),
        "size": len(pdf),
    }
    return pdf, meta


# ---------------- 人才报告 ----------------
def build_client_report(conn, actor, company_id):
    """客户深度报告：基本情况 + 行业定位 + 组织架构 + 合作面

    跟人才报告的差别：这里没有「字段溯源」那一套（公司信息多为公开/内部录入，
    不是从简历里抽的），所以脚注用在「数据来源说明」上——每个数字标清
    是系统内统计还是人工录入，方便复核。
    """
    co = q(conn, """
        SELECT c.*, p.name AS parent_name
        FROM companies c LEFT JOIN companies p ON p.id = c.parent_id
        WHERE c.id=%s
    """, (company_id,), one=True)
    if not co:
        raise ValueError("客户不存在")

    subs = q(conn, """SELECT id, name, short_name, industry, scale
                      FROM companies WHERE parent_id=%s ORDER BY id""",
             (company_id,))

    org = q(conn, """SELECT id, name, parent_id, parent_uncertain,
                            function_tags, level
                     FROM org_units WHERE company_id=%s
                     ORDER BY sort_order, id""", (company_id,))

    projects = q(conn, """
        SELECT pr.*, 
               (SELECT count(*) FROM project_candidates pc
                WHERE pc.project_id=pr.id) AS n_cand,
               (SELECT count(*) FROM project_candidates pc
                WHERE pc.project_id=pr.id
                  AND pc.stage NOT IN ('split_done','rejected')) AS n_active
        FROM projects pr WHERE pr.client_company_id=%s
        ORDER BY CASE pr.status WHEN 'open' THEN 0 ELSE 1 END,
                 CASE pr.priority WHEN 'A' THEN 0 WHEN 'B' THEN 1 ELSE 2 END,
                 pr.id DESC
    """, (company_id,))

    contacts = q(conn, """SELECT name, title, dept FROM client_contacts
                          WHERE company_id=%s ORDER BY id""", (company_id,))

    contracts = q(conn, """SELECT code, title, fee_rate, signed_at, expires_at
                           FROM client_contracts WHERE company_id=%s
                           ORDER BY signed_at DESC NULLS LAST""", (company_id,))

    n_talent = q(conn, """SELECT count(*) AS n FROM persons
                          WHERE current_company_id=%s AND deleted_at IS NULL
                            AND merged_into IS NULL""",
                 (company_id,), one=True)["n"]
    talent_dept = q(conn, """
        SELECT COALESCE(current_dept,'未标注') AS label, count(*) AS n
        FROM persons
        WHERE current_company_id=%s AND deleted_at IS NULL AND merged_into IS NULL
        GROUP BY 1 ORDER BY n DESC LIMIT 8
    """, (company_id,))
    talent_city = q(conn, """
        SELECT COALESCE(city,'未知') AS label, count(*) AS n
        FROM persons
        WHERE current_company_id=%s AND deleted_at IS NULL AND merged_into IS NULL
        GROUP BY 1 ORDER BY n DESC LIMIT 8
    """, (company_id,))

    peers = []
    if co.get("industry"):
        # 排除自己、母公司、子公司：它们是同一集团，不是同业竞争者
        peers = q(conn, """SELECT id, name, short_name FROM companies
                           WHERE industry=%s AND id<>%s
                             AND id IS DISTINCT FROM %s
                             AND parent_id IS DISTINCT FROM %s
                             AND id NOT IN (SELECT id FROM companies WHERE parent_id=%s)
                           ORDER BY id LIMIT 10""",
                  (co["industry"], company_id, co.get("parent_id"),
                   company_id, company_id))

    fb = FootnoteBook()
    _sec = [0]
    _CN = "一二三四五六七八九十"

    def sec(title):
        _sec[0] += 1
        n = _sec[0]
        cn = _CN[n - 1] if n <= len(_CN) else str(n)
        return f"<h2>{cn}、{title}</h2>"

    body = [f"""
<div class="cover">
  <div class="tag">客户深度报告</div>
  <h1>{_e(co['name'])}</h1>
  <div class="sub">
    {_e(co.get('short_name') or '')}
    {(' · ' + _e(co['industry'])) if co.get('industry') else ''}
    {(' · ' + _e(co['scale'])) if co.get('scale') else ''}
  </div>
  <div class="meta" style="margin-top:1.5mm">
    生成时间 {_now_str()}（北京时间） · 生成人 {_e(actor.get('display_name') or actor.get('username'))}
  </div>
</div>

{sec('基本情况')}
<table>
<tr><td class="k">公司全称</td><td class="v">{_e(co['name'])}</td>
    <td class="k">简称</td><td class="v">{_e(co.get('short_name') or '—')}</td></tr>
<tr><td class="k">股票代码</td><td class="v mono">{_e(co.get('stock_code') or '—')}</td>
    <td class="k">行业</td><td class="v">{_e(co.get('industry') or '—')}</td></tr>
<tr><td class="k">人员规模</td><td class="v">{_e(co.get('scale') or '—')}</td>
    <td class="k">营收规模</td><td class="v">{_e(co.get('revenue') or '—')}</td></tr>
<tr><td class="k">母公司</td><td class="v">{_e(co.get('parent_name') or '—')}</td>
    <td class="k">子公司</td><td class="v">{str(len(subs)) + ' 家' if subs else '—'}</td></tr>
<tr><td class="k">官网</td><td class="v" colspan="3">{_e(co.get('website') or '—')}</td></tr>
</table>"""]

    if co.get("note"):
        body.append(f'<div class="note">{_e(co["note"])}</div>')

    # ---- 行业定位 ----
    pos = []
    if co.get("industry"):
        line = f"归属于 <b>{_e(co['industry'])}</b> 行业"
        if co.get("scale"):
            line += f"，人员规模 {_e(co['scale'])}"
        if co.get("revenue"):
            line += f"，营收规模 {_e(co['revenue'])}"
        line += "。"
        if co.get("stock_code"):
            line += (f"该公司已挂牌（{_e(co['stock_code'])}），"
                     "公开披露信息可用于交叉验证组织与财务数据。")
        pos.append(f"<p>{line}</p>")
    else:
        pos.append('<p class="meta">尚未标注行业，无法生成行业定位分析。</p>')

    if peers:
        names = "、".join(_e(p.get("short_name") or p["name"]) for p in peers)
        pos.append(f"<p><b>同业客户：</b>{names}（共 {len(peers)} 家）</p>")

    if subs:
        names = "、".join(_e(s.get("short_name") or s["name"]) for s in subs)
        pos.append(f"<p><b>集团结构：</b>旗下 {len(subs)} 家子公司 —— {names}</p>")

    body.append(f"""
{sec('行业定位')}
<div class="note" style="border-left-color:#1F5FD0">{''.join(pos)}</div>""")

    # ---- 组织架构 ----
    if org:
        # 按树展开：父在前、子紧随，用缩进表示层级。
        # 直接按 id 平铺会把子部门排到无关部门下面，读起来是错的。
        by_id = {u["id"]: u for u in org}
        children = {}
        roots = []
        for u in org:
            pid = u["parent_id"]
            if pid and pid in by_id:
                children.setdefault(pid, []).append(u)
            else:
                roots.append(u)

        ordered = []

        def walk(u, depth):
            ordered.append((u, depth))
            for ch in children.get(u["id"], []):
                walk(ch, depth + 1)

        for r in roots:
            walk(r, 0)

        # 防御：父级成环或跨公司引用导致有节点没被走到，补在末尾
        seen = {u["id"] for u, _ in ordered}
        for u in org:
            if u["id"] not in seen:
                ordered.append((u, 0))

        rows = []
        for u, depth in ordered:
            parent = by_id.get(u["parent_id"])
            tags = "、".join(u.get("function_tags") or []) or "—"
            status = ('<span style="color:#A8630A">待确认</span>'
                      if u.get("parent_uncertain") else "明确")
            mark = "└ " if depth else ""
            rows.append(f"""<tr>
<td style="padding-left:{depth * 5}mm">{mark}<b>{_e(u['name'])}</b></td>
<td>{_e(parent['name']) if parent else '—'}</td>
<td class="num">{u.get('level') or '—'}</td>
<td>{_e(tags)}</td>
<td>{status}</td></tr>""")
        body.append(f"""
{sec('组织架构')}
<div class="meta" style="margin-bottom:1.5mm">
共 {len(org)} 个部门单元。标注「待确认」的是推断出的汇报关系，需人工核实。
</div>
<table>
<thead><tr><th>部门</th><th>上级部门</th><th class="num">层级</th>
<th>职能标签</th><th>关系状态</th></tr></thead>
<tbody>{''.join(rows)}</tbody>
</table>""")
    else:
        body.append(f"""
{sec('组织架构')}
<div class="note">该客户尚未录入组织架构。录入后可判断岗位归属与决策链长度，
对确定推荐路径和沟通层级有直接帮助。</div>""")

    # ---- 合作项目 ----
    if projects:
        rows = "".join(f"""<tr>
<td>{_e(pr['name'])}<br><span class="meta">{_e(pr.get('code') or '')}</span></td>
<td>{_e(pr.get('function_name') or '—')}</td>
<td>{_e(pr.get('location') or '—')}</td>
<td class="num">{_money(pr.get('salary_min'))}–{_money(pr.get('salary_max'))}</td>
<td class="num">{pr.get('n_active') or 0}</td>
<td class="num">{pr.get('n_cand') or 0}</td>
<td>{_e({'open':'在招','paused':'暂停','filled':'已满','closed':'结束'}.get(pr['status'], pr['status']))}</td>
</tr>""" for pr in projects)
        body.append(f"""
{sec('合作项目')}
<table>
<thead><tr><th>项目</th><th>职能</th><th>地点</th><th class="num">薪资区间</th>
<th class="num">推进中</th><th class="num">候选人</th><th>状态</th></tr></thead>
<tbody>{rows}</tbody>
</table>""")

    # ---- 联系人 ----
    if contacts:
        rows = "".join(f"""<tr>
<td>{_e(c['name'])}</td><td>{_e(c.get('title') or '—')}</td>
<td>{_e(c.get('dept') or '—')}</td></tr>""" for c in contacts)
        body.append(f"""
{sec('联系人')}
<table>
<thead><tr><th>姓名</th><th>职位</th><th>部门</th></tr></thead>
<tbody>{rows}</tbody>
</table>
<div class="meta" style="margin-top:1.5mm">
联系方式按权限控制，纸质报告不展示手机与邮箱，请到系统内查看。</div>""")

    # ---- 合同 ----
    if contracts:
        rows = "".join(f"""<tr>
<td>{_e(k['title'])}</td><td>{_e(k.get('code') or '—')}</td>
<td>{_e(k.get('fee_rate') or '—')}</td>
<td class="num">{_d(k.get('signed_at'))}</td>
<td class="num">{_d(k.get('expires_at'))}</td></tr>""" for k in contracts)
        body.append(f"""
{sec('合同')}
<table>
<thead><tr><th>合同名称</th><th>编号</th><th>费率</th>
<th class="num">签订日期</th><th class="num">到期日期</th></tr></thead>
<tbody>{rows}</tbody>
</table>""")

    # ---- 人才分布 ----
    if n_talent:
        parts = []
        if talent_dept:
            parts.append("<p><b>按部门：</b>" + "、".join(
                f"{_e(d['label'])}（{d['n']}）" for d in talent_dept) + "</p>")
        if talent_city:
            parts.append("<p><b>按城市：</b>" + "、".join(
                f"{_e(c['label'])}（{c['n']}）" for c in talent_city) + "</p>")
        body.append(f"""
{sec('人才分布')}
<div class="meta" style="margin-bottom:1.5mm">
系统内现任职于该公司的人才共 {n_talent} 人。</div>
<div class="note">{''.join(parts)}</div>""")

    body.append(_footnote_table(fb))

    html_str = _html_doc(f"客户深度报告-{co.get('short_name') or co['name']}", "".join(body))
    pdf = _render_pdf(html_str)

    meta = {
        "type": "client",
        "company_id": company_id,
        "company_name": co["name"],
        "footnotes": len(fb.items),
        "size": len(pdf),
    }
    return pdf, meta


def build_person_report(conn, actor, person_id):
    """单个人才的深度报告：履历 + 关键字段溯源 + 项目匹配"""
    from bizv2 import get_person, get_experiences, get_provenance, STAGE_LABELS
    p = get_person(conn, actor, person_id)
    if not p:
        raise ValueError("人才不存在")

    exps = get_experiences(conn, person_id)
    prov = get_provenance(conn, "person", person_id)

    company = None
    if p.get("current_company_id"):
        company = q(conn, "SELECT * FROM companies WHERE id=%s",
                    (p["current_company_id"],), one=True)

    events = q(conn, """
        SELECT ev.*, u.display_name AS by_name
        FROM person_events ev LEFT JOIN users u ON u.id = ev.created_by
        WHERE ev.person_id=%s ORDER BY ev.created_at DESC LIMIT 20
    """, (person_id,))

    my_projects = q(conn, """
        SELECT pc.stage, pc.stage_updated_at, pr.code, pr.name,
               c.name AS client_name
        FROM project_candidates pc
        JOIN projects pr ON pr.id = pc.project_id
        LEFT JOIN companies c ON c.id = pr.client_company_id
        WHERE pc.person_id=%s ORDER BY pc.stage_updated_at DESC
    """, (person_id,))

    fb = FootnoteBook()

    # 章节号按实际出现的顺序自增，避免可选章节缺失导致跳号
    _sec = [0]
    _CN = "一二三四五六七八九十"

    def sec(title, cls=""):
        _sec[0] += 1
        n = _sec[0]
        cn = _CN[n - 1] if n <= len(_CN) else str(n)
        c = f' class="{cls}"' if cls else ""
        return f'<h2{c}>{cn}、{title}</h2>'

    body = [f"""
<div class="cover">
  <div class="tag">候选人评估报告</div>
  <h1>{_e(p['name'])}</h1>
  <div class="sub">
    {_e(p.get('current_title') or '—')}
    {(' · ' + _e(company['name'])) if company else ''}
    {(' · ' + _e(p.get('city'))) if p.get('city') else ''}
  </div>
  <div class="meta" style="margin-top:1.5mm">
    生成时间 {_now_str()}（北京时间） · 生成人 {_e(actor.get('display_name') or actor.get('username'))}
  </div>
</div>

{sec('基本信息')}
<table>
<tr><td class="k">姓名</td><td class="v">{_e(p['name'])}</td>
    <td class="k">性别</td><td class="v">{_e(p.get('gender') or '—')}</td></tr>
<tr><td class="k">所在城市</td><td class="v">{_e(p.get('city') or '—')}</td>
    <td class="k">工作年限</td>
    <td class="v">{str(int(float(p['years_exp']))) + ' 年' if p.get('years_exp') else '—'}</td></tr>
<tr><td class="k">学历</td><td class="v">{_e(p.get('education_level') or '—')}</td>
    <td class="k">院校</td><td class="v">{_e(p.get('school') or '—')}</td></tr>
<tr><td class="k">专业</td><td class="v">{_e(p.get('major') or '—')}</td>
    <td class="k">求职状态</td><td class="v">{_e(p.get('job_status') or '—')}</td></tr>
</table>

{sec('当前任职')}
<table>
<tr><td class="k">现公司</td>
    <td class="v">{_e(company['name']) if company else '—'}{fb.cite('现公司', prov.get('current_company'))}</td>
    <td class="k">现职位</td>
    <td class="v">{_e(p.get('current_title') or '—')}{fb.cite('现职位', prov.get('current_title'))}</td></tr>
<tr><td class="k">职级</td><td class="v">{_e(p.get('current_level') or '—')}</td>
    <td class="k">部门</td><td class="v">{_e(p.get('current_dept') or '—')}</td></tr>
<tr><td class="k">汇报对象</td>
    <td class="v">{_e(p.get('reports_to_name') or '—')}{fb.cite('汇报对象', prov.get('reports_to_name'))}</td>
    <td class="k">团队规模</td>
    <td class="v">{_e(p.get('team_size') if p.get('team_size') is not None else '—')}{fb.cite('团队规模', prov.get('team_size'))}</td></tr>
<tr><td class="k">现薪</td>
    <td class="v">{_money(p.get('salary_current'))}{fb.cite('现薪', prov.get('salary_current'))}</td>
    <td class="k">期望薪资</td><td class="v">{_money(p.get('salary_expected'))}</td></tr>
</table>"""]

    # 低置信度告警
    low_fields = [(PROV_LABEL.get(f, f), v) for f, v in prov.items()
                  if v["confidence"] < 0.5 and not v["verified"]]
    if low_fields:
        items = "、".join(f"{lbl}（{v['confidence']:.2f}）" for lbl, v in low_fields)
        body.append(f"""
<div class="warn"><b>需要核实的字段：</b>{_e(items)}。
这些字段置信度低于 0.5，多为模型抽取或间接信息。
在向客户正式推荐前，建议通过电话或面谈确认。</div>""")

    # 工作经历
    if exps:
        rows = []
        for e in exps:
            period = f"{_e(e.get('start_ym') or '?')} — {_e(e.get('end_ym') or ('至今' if e.get('is_current') else '?'))}"
            rows.append(f"""<tr>
<td style="width:30%"><b>{_e(e.get('company_name') or '—')}</b><br>
<span class="meta">{period}</span></td>
<td style="width:30%">{_e(e.get('title') or '—')}
{('<br><span class="meta">' + _e(e['dept']) + '</span>') if e.get('dept') else ''}</td>
<td>{_e(e.get('description') or '')}
{('<br><span class="meta">汇报：' + _e(e['reports_to']) + '</span>') if e.get('reports_to') else ''}
{('<br><span class="meta">团队：' + str(e['team_size']) + ' 人</span>') if e.get('team_size') else ''}
</td></tr>""")
        body.append(f"""
{sec('工作履历')}
<table>
<thead><tr><th>公司 / 时间</th><th>职位</th><th>职责说明</th></tr></thead>
<tbody>{''.join(rows)}</tbody>
</table>""")
    else:
        body.append(f"""
{sec('工作履历')}
<div class="note">该候选人暂无结构化的工作经历记录。若已上传简历原件，可在系统人才详情页触发重新解析。</div>""")

    # 求职意向
    if p.get("intent") or p.get("salary_expected_note"):
        body.append(f"""
{sec('求职意向')}
<div class="note" style="border-left-color:#1F5FD0">
{_e(p.get('intent') or '')}
{('<br>' + _e(p['salary_expected_note'])) if p.get('salary_expected_note') else ''}
</div>""")

    # 项目进展
    if my_projects:
        rows = "".join(f"""<tr>
<td>{_e(m['name'])}</td><td>{_e(m.get('client_name') or '—')}</td>
<td>{_e(STAGE_LABELS.get(m['stage'], m['stage']))}</td>
<td class="num">{_d(m.get('stage_updated_at'))}</td></tr>""" for m in my_projects)
        body.append(f"""
{sec('项目进展')}
<table>
<thead><tr><th>项目</th><th>客户</th><th>当前阶段</th><th class="num">阶段更新时间</th></tr></thead>
<tbody>{rows}</tbody>
</table>""")

    # 沟通记录
    if events:
        rows = "".join(f"""<tr>
<td class="num" style="width:18mm">{_d(ev['created_at'], '%m-%d')}</td>
<td style="width:22mm">{_e(ev.get('by_name') or '—')}</td>
<td>{_e(ev.get('content') or '')}
{('<span class="meta"> #' + _e(ev['quick_tag']) + '</span>') if ev.get('quick_tag') else ''}</td>
</tr>""" for ev in events)
        body.append(f"""
{sec('沟通记录')}
<table>
<thead><tr><th class="num">日期</th><th>记录人</th><th>内容</th></tr></thead>
<tbody>{rows}</tbody>
</table>""")

    body.append(_footnote_table(fb))

    html_str = _html_doc(f"候选人评估报告-{p['name']}", "".join(body))
    pdf = _render_pdf(html_str)

    meta = {
        "type": "person",
        "person_id": person_id,
        "person_name": p["name"],
        "footnotes": len(fb.items),
        "size": len(pdf),
    }
    return pdf, meta


PROV_LABEL = {
    "current_title": "现职位",
    "current_company": "现公司",
    "reports_to_name": "汇报对象",
    "team_size": "团队规模",
    "salary_current": "现薪",
}

# ---------------- 渲染 ----------------
def _render_pdf(html_str):
    """HTML → PDF。WeasyPrint 在渲染时才报错，异常直接抛给调用方。"""
    from weasyprint import HTML
    buf = io.BytesIO()
    HTML(string=html_str, base_url="/").write_pdf(buf)
    return buf.getvalue()
