#!/usr/bin/env python3
"""一键初始化数据库：建表 + 导入基础字典。

为什么需要这个脚本：
    sql/002_seed_dicts.sql 是 pg_dump 导出的格式，字典数据用
    `COPY ... FROM stdin` 内联在文件里。psql 能直接吃，但用程序读文件
    再整段 execute 会语法错误（COPY 的数据块不是 SQL 语句）。
    这里把文件切成「普通语句」和「COPY 块」两部分分别处理。

用法：
    # 目标库必须已存在（用 createdb 或 psql 建）
    TM_DB_DSN='dbname=wowo_talentmap user=wowo password=... host=127.0.0.1' \
        python3 tools/init_db.py

    # 或者显式指定
    python3 tools/init_db.py --dsn 'dbname=... user=...' --sql-dir sql

幂等性：脚本只负责「空库初始化」。如果库里已经有表，会要求加 --force
才继续，避免误把生产库的数据冲掉。
"""
import argparse
import io
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import psycopg2


def split_sql(text):
    """把 pg_dump 文件拆成 (普通语句列表, [(copy_stmt, data_lines)])。"""
    statements = []
    copy_blocks = []
    lines = text.splitlines()
    buf = []
    i = 0
    while i < len(lines):
        line = lines[i]
        stripped = line.strip()

        if stripped.startswith("COPY ") and "FROM stdin;" in stripped:
            # 先把已累积的普通语句收尾
            if buf:
                statements.append("\n".join(buf))
                buf = []
            stmt = stripped
            data = []
            i += 1
            while i < len(lines) and lines[i].strip() != "\\.":
                data.append(lines[i])
                i += 1
            copy_blocks.append((stmt, data))
            i += 1
            continue

        # psql 的元命令（\connect 之类）不是 SQL，跳过
        if stripped.startswith("\\"):
            i += 1
            continue
        # 纯注释行跳过
        if stripped.startswith("--"):
            i += 1
            continue

        buf.append(line)
        i += 1

    if buf:
        statements.append("\n".join(buf))

    # 过滤掉只剩空白的
    statements = [s for s in statements if s.strip()]
    return statements, copy_blocks


def count_existing_tables(conn):
    cur = conn.cursor()
    cur.execute("SELECT count(*) FROM pg_tables WHERE schemaname='public'")
    n = cur.fetchone()[0]
    cur.close()
    return n


def apply_file(conn, path):
    text = open(path, encoding="utf-8").read()
    statements, copy_blocks = split_sql(text)

    cur = conn.cursor()
    # 普通语句：整段执行（文件里已按分号分隔好，psycopg2 能一次跑完）
    if statements:
        cur.execute("\n".join(statements))
    # COPY 块：逐个走 copy_expert
    for stmt, data in copy_blocks:
        cur.copy_expert(stmt, io.StringIO("\n".join(data) + "\n"))
    # pg_dump 的头部有 SELECT set_config('search_path','',false)，
    # 它会把当前会话的 search_path 清空。不还原的话，后续任何不带
    # schema 前缀的查询都会报 relation does not exist。
    cur.execute("SET search_path = public")
    conn.commit()
    cur.close()
    return len(statements), len(copy_blocks)


def main():
    ap = argparse.ArgumentParser(description="初始化 wowo 人才地图数据库")
    ap.add_argument("--dsn", default=os.environ.get("TM_DB_DSN"),
                    help="数据库连接串，默认读 TM_DB_DSN")
    ap.add_argument("--sql-dir", default=None, help="sql 文件所在目录")
    ap.add_argument("--force", action="store_true",
                    help="库里已有表时仍然执行（会覆盖同名对象）")
    args = ap.parse_args()

    if not args.dsn:
        print("缺少数据库连接串。用 --dsn 传，或设 TM_DB_DSN 环境变量。",
              file=sys.stderr)
        return 2

    base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    sql_dir = args.sql_dir or os.path.join(base, "sql")
    schema = os.path.join(sql_dir, "001_schema.sql")
    seed = os.path.join(sql_dir, "002_seed_dicts.sql")
    for p in (schema, seed):
        if not os.path.exists(p):
            print(f"找不到 {p}", file=sys.stderr)
            return 2

    conn = psycopg2.connect(args.dsn)
    conn.autocommit = False
    try:
        n = count_existing_tables(conn)
        if n > 0 and not args.force:
            print(f"目标库已有 {n} 张表，看起来不是空库。\n"
                  f"确认要覆盖请加 --force（注意：会覆盖同名表结构与字典数据）。",
                  file=sys.stderr)
            return 1

        print(f"导入 {os.path.basename(schema)} ...")
        a, b = apply_file(conn, schema)
        print(f"  完成：{a} 条语句 / {b} 个 COPY 块")

        print(f"导入 {os.path.basename(seed)} ...")
        a, b = apply_file(conn, seed)
        print(f"  完成：{a} 条语句 / {b} 个 COPY 块")

        cur = conn.cursor()
        cur.execute("SELECT count(*) FROM pg_tables WHERE schemaname='public'")
        tables = cur.fetchone()[0]
        cur.execute("SELECT count(*) FROM dict_items")
        items = cur.fetchone()[0]
        cur.execute("SELECT count(*) FROM dict_types")
        types = cur.fetchone()[0]
        cur.close()
        print(f"\n初始化完成：{tables} 张表，{types} 类字典 / {items} 条字典项")
        print("下一步：TM_ADMIN_PWD='强密码' python3 seed_admin.py")
        return 0
    except Exception as e:
        conn.rollback()
        print(f"导入失败：{type(e).__name__}: {e}", file=sys.stderr)
        return 1
    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main())
