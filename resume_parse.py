"""人才地图 v2 · 简历文件解析

支持 Word(.docx/.doc) / PDF / Excel(.xlsx/.xls) / 纯文本(.txt/.md) → 纯文本，
供 ai.parse_resume() 走大模型抽取。

设计原则：
  · 本模块**只负责取文本**，不做字段抽取（抽取交给 ai.PARSE_PROMPT）
  · 取不出文本就如实报错，不返回空串冒充成功
  · .docx/.xlsx 用 Python 库；.doc/.xls 用命令行工具兜底；PDF 优先 pypdf，失败退 pdftotext
"""
import io
import os
import re
import shutil
import subprocess
import tempfile

MAX_BYTES = 12 * 1024 * 1024        # 单文件 12MB 上限
MAX_CHARS = 60000                   # 单份简历取前 6 万字符（足够，且防超长烧 token）

SUPPORTED = {".docx", ".doc", ".pdf", ".xlsx", ".xls", ".txt", ".md"}


class ParseError(Exception):
    pass


def _clean(text):
    """压掉多余空白，但保留换行结构（简历排版靠换行）"""
    if not text:
        return ""
    text = text.replace("\x00", " ").replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t\u3000]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _docx(data):
    try:
        import docx
    except ImportError:
        raise ParseError("服务器缺少 python-docx，无法解析 .docx")
    try:
        d = docx.Document(io.BytesIO(data))
    except Exception as e:
        raise ParseError(f".docx 解析失败：{e}")

    parts = []
    # 正文段落
    for p in d.paragraphs:
        t = p.text.strip()
        if t:
            parts.append(t)
    # 表格（很多简历用表格排版，不取会丢一半内容）
    for tb in d.tables:
        for row in tb.rows:
            cells = [c.text.strip() for c in row.cells]
            # 去掉相邻重复单元格（合并单元格会重复返回同一文本）
            dedup, prev = [], None
            for c in cells:
                if c and c != prev:
                    dedup.append(c)
                prev = c
            if dedup:
                parts.append(" | ".join(dedup))
    return "\n".join(parts)


def _doc(data):
    """老式 .doc 二进制：antiword 优先，libreoffice 兜底"""
    with tempfile.NamedTemporaryFile(suffix=".doc", delete=False) as f:
        f.write(data)
        path = f.name
    try:
        if shutil.which("antiword"):
            r = subprocess.run(["antiword", "-w", "0", path],
                               capture_output=True, timeout=60)
            if r.returncode == 0 and r.stdout.strip():
                return r.stdout.decode("utf-8", "replace")
        for exe in ("libreoffice", "soffice"):
            if shutil.which(exe):
                outdir = tempfile.mkdtemp()
                subprocess.run([exe, "--headless", "--convert-to", "txt",
                                "--outdir", outdir, path],
                               capture_output=True, timeout=120)
                for fn in os.listdir(outdir):
                    if fn.endswith(".txt"):
                        with open(os.path.join(outdir, fn), "rb") as g:
                            return g.read().decode("utf-8", "replace")
        raise ParseError("服务器无法解析 .doc，请另存为 .docx 后重试")
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass


def _pdf(data):
    # 优先 pypdf（可处理加密外的多数文档）
    try:
        import pypdf
        try:
            r = pypdf.PdfReader(io.BytesIO(data))
            if r.is_encrypted:
                try:
                    r.decrypt("")
                except Exception:
                    raise ParseError("PDF 已加密，无法读取")
            pages = []
            for pg in r.pages:
                t = pg.extract_text() or ""
                if t.strip():
                    pages.append(t)
            txt = "\n".join(pages)
            if txt.strip():
                return txt
        except ParseError:
            raise
        except Exception:
            pass        # pypdf 失败则退 pdftotext
    except ImportError:
        pass

    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as f:
        f.write(data)
        path = f.name
    try:
        if shutil.which("pdftotext"):
            r = subprocess.run(["pdftotext", "-enc", "UTF-8", "-layout",
                                path, "-"],
                               capture_output=True, timeout=90)
            if r.returncode == 0:
                return r.stdout.decode("utf-8", "replace")
        raise ParseError("PDF 无法提取文本，可能是扫描件（需先 OCR）")
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass


def _xlsx_rows(data):
    """把 xlsx 读成二维表，返回 [[cell,...], ...]，空行已剔除"""
    try:
        import openpyxl
    except ImportError:
        raise ParseError("服务器缺少 openpyxl，无法解析 .xlsx")
    try:
        wb = openpyxl.load_workbook(io.BytesIO(data), data_only=True,
                                    read_only=True)
    except Exception as e:
        raise ParseError(f".xlsx 解析失败：{e}")

    sheets = []
    for ws in wb.worksheets:
        rows = []
        for row in ws.iter_rows(values_only=True):
            vals = [str(c).strip() if c is not None else "" for c in row]
            # 去掉尾部空单元格
            while vals and not vals[-1]:
                vals.pop()
            if any(vals):
                rows.append(vals)
        if rows:
            sheets.append({"title": ws.title, "rows": rows})
    wb.close()
    return sheets


def _looks_like_header(row):
    """判断一行是否像表头：含常见字段名且不含明显数据特征"""
    hits = 0
    for c in row:
        c = c.strip()
        for kw in ("姓名", "名字", "性别", "手机", "电话", "邮箱", "公司",
                   "职位", "学历", "院校", "学校", "专业", "城市", "年限",
                   "薪资", "期望", "备注", "name", "phone", "email"):
            if kw in c:
                hits += 1
                break
    return hits >= max(2, len([c for c in row if c]) // 2)


def _row_to_text(header, row):
    """把一行数据按表头拼成人可读文本，供模型抽取"""
    parts = []
    for i, val in enumerate(row):
        if not val:
            continue
        key = header[i] if header and i < len(header) and header[i] else ""
        parts.append(f"{key}：{val}" if key else val)
    return "\n".join(parts)


def extract_rows(filename, data):
    """Excel 专用：返回 [{text, row_no, sheet}, ...]

    一行一个人。若有表头，用表头拼「字段：值」；否则按位置平铺。
    """
    ext = os.path.splitext(filename or "")[1].lower()
    if ext == ".xlsx":
        sheets = _xlsx_rows(data)
    elif ext == ".xls":
        sheets = _xls_sheets(data)
    else:
        raise ParseError("extract_rows 仅支持 Excel")

    out = []
    for sh in sheets:
        rows = sh["rows"]
        if not rows:
            continue
        header = None
        start = 0
        if _looks_like_header(rows[0]):
            header = [c.strip() for c in rows[0]]
            start = 1
        for i in range(start, len(rows)):
            row = rows[i]
            if not any(c.strip() for c in row):
                continue
            txt = _row_to_text(header, row)
            if len(txt.strip()) < 3:
                continue
            out.append({
                "text": txt,
                "row_no": i + 1,
                "sheet": sh["title"],
                "cells": row,
                "header": header,
            })
    return out


def _xls_sheets(data):
    """老式 .xls 转 csv 后再拆行"""
    csv_text = _xls(data)
    # 简单 CSV 切分（不处理引号内的逗号，够用；.xls 少见且多为简单表）
    import csv as _csv
    rows = []
    for r in _csv.reader(io.StringIO(csv_text)):
        vals = [c.strip() for c in r]
        while vals and not vals[-1]:
            vals.pop()
        if any(vals):
            rows.append(vals)
    return [{"title": "Sheet1", "rows": rows}]


def _xlsx(data):
    try:
        import openpyxl
    except ImportError:
        raise ParseError("服务器缺少 openpyxl，无法解析 .xlsx")
    try:
        wb = openpyxl.load_workbook(io.BytesIO(data), data_only=True,
                                    read_only=True)
    except Exception as e:
        raise ParseError(f".xlsx 解析失败：{e}")

    out = []
    for ws in wb.worksheets:
        rows = []
        for row in ws.iter_rows(values_only=True):
            vals = [str(c).strip() for c in row if c is not None and str(c).strip()]
            if vals:
                rows.append(" | ".join(vals))
        if rows:
            out.append(f"【工作表：{ws.title}】\n" + "\n".join(rows))
    wb.close()
    return "\n\n".join(out)


def _xls(data):
    with tempfile.NamedTemporaryFile(suffix=".xls", delete=False) as f:
        f.write(data)
        path = f.name
    try:
        for exe in ("libreoffice", "soffice"):
            if shutil.which(exe):
                outdir = tempfile.mkdtemp()
                subprocess.run([exe, "--headless", "--convert-to", "csv",
                                "--outdir", outdir, path],
                               capture_output=True, timeout=120)
                for fn in os.listdir(outdir):
                    if fn.endswith(".csv"):
                        with open(os.path.join(outdir, fn), "rb") as g:
                            return g.read().decode("utf-8", "replace")
        raise ParseError("服务器无法解析 .xls，请另存为 .xlsx 后重试")
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass


def extract(filename, data):
    """按扩展名取文本。返回 (text, meta)；失败抛 ParseError。"""
    if not data:
        raise ParseError("文件为空")
    if len(data) > MAX_BYTES:
        raise ParseError(f"文件超过 {MAX_BYTES // 1024 // 1024}MB 上限")

    ext = os.path.splitext(filename or "")[1].lower()
    if ext not in SUPPORTED:
        raise ParseError(f"不支持的格式 {ext or '(无扩展名)'}，"
                         f"支持：{' '.join(sorted(SUPPORTED))}")

    if ext == ".docx":
        raw = _docx(data)
    elif ext == ".doc":
        raw = _doc(data)
    elif ext == ".pdf":
        raw = _pdf(data)
    elif ext == ".xlsx":
        raw = _xlsx(data)
    elif ext == ".xls":
        raw = _xls(data)
    else:  # .txt / .md
        raw = data.decode("utf-8", "replace")

    text = _clean(raw)
    if len(text) < 20:
        raise ParseError(f"只取到 {len(text)} 个字符，可能是扫描件或空文件")

    truncated = len(text) > MAX_CHARS
    if truncated:
        text = text[:MAX_CHARS]

    return text, {
        "filename": filename,
        "ext": ext,
        "chars": len(text),
        "truncated": truncated,
        "bytes": len(data),
    }
