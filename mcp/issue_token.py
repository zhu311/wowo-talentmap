#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""人才地图 MCP · Token 签发/吊销（在人才地图 VPS 上以 root 运行）

token 绑定到真实 users 账号，工具按该账号角色权限决定是否返回联系方式/薪资。
数据库存 SHA-256 哈希用于鉴权；另存 core.encrypt 加密的明文副本，
供该账号登录设置页「我的 MCP Token」查看/复制/重新生成（仅本人可见）。
命令行签发仍会打印一次 token 原文。

用法：
  python3 issue_token.py --user admin --name laptop --out .secrets/admin.token
  python3 issue_token.py --list
  python3 issue_token.py --revoke 2
"""
import argparse
import hashlib
import os
import secrets
import subprocess
import sys

DB = os.environ.get("TM_MCP_DB", "talent_map_v2")


def _q(sql):
    r = subprocess.run(
        ["sudo", "-u", "postgres", "psql", "-d", DB, "-X", "-q", "-At",
         "-v", "ON_ERROR_STOP=1", "-c", sql],
        capture_output=True, text=True)
    if r.returncode != 0:
        sys.stderr.write(r.stderr)
        sys.exit(r.returncode)
    return r.stdout.strip()


def _lit(s):
    return "'" + str(s).replace("'", "''") + "'"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--user", help="绑定到 users.username")
    ap.add_argument("--name", default="default", help="token 备注名（如 laptop/office）")
    ap.add_argument("--out", help="把 token 原文写入该文件（0600，已存在则覆盖）")
    ap.add_argument("--list", action="store_true", help="列出所有 token（不显示原文）")
    ap.add_argument("--revoke", type=int, metavar="ID", help="吊销指定 token id")
    args = ap.parse_args()

    if args.list:
        print(_q("""SELECT t.id || E'\\t' || t.name || E'\\t' || u.username
                           || E'\\t' || CASE WHEN u.can_mcp THEN 'mcp:on' ELSE 'mcp:off' END
                           || E'\\t' || to_char(t.created_at, 'YYYY-MM-DD HH24:MI')
                           || E'\\t' || COALESCE(to_char(t.last_used_at, 'YYYY-MM-DD HH24:MI'), '-')
                           || E'\\t' || CASE WHEN t.revoked_at IS NULL THEN 'active' ELSE 'revoked' END
                    FROM mcp_tokens t JOIN users u ON u.id=t.user_id
                    ORDER BY t.id"""))
        return

    if args.revoke:
        _q(f"UPDATE mcp_tokens SET revoked_at=now() WHERE id={int(args.revoke)}")
        print(f"revoked token id={int(args.revoke)}")
        return

    if not args.user:
        ap.error("--user 必填（或使用 --list / --revoke）")

    row = _q("SELECT id || E'\\t' || username || E'\\t' || "
             "CASE WHEN can_mcp THEN '1' ELSE '0' END "
             "FROM users WHERE username = "
             + _lit(args.user) + " AND is_active = TRUE")
    if not row:
        sys.stderr.write(f"用户不存在或已停用: {args.user}\n")
        sys.exit(1)
    parts = row.split("\t")
    uid = int(parts[0])
    if len(parts) < 3 or parts[2] != "1":
        sys.stderr.write(
            f"账号 {args.user} 未开启 MCP 权限（默认仅 admin 开启）；"
            "请先在设置页「账号」里打开该账号的 MCP 权限再签发 token。\n")
        sys.exit(1)

    token = "tmcp_" + secrets.token_urlsafe(32)
    h = hashlib.sha256(token.encode("utf-8")).hexdigest()
    # 加密副本供设置页「我的 MCP Token」显示（v2 应用用同一把 secret.key 解密）
    enc = None
    try:
        _app = os.environ.get("TM_APP_DIR") or os.path.dirname(
            os.path.dirname(os.path.abspath(__file__)))
        sys.path.insert(0, _app)
        import core as _core
        enc = _core.encrypt(token)
    except Exception as e:
        sys.stderr.write(f"警告：无法写入可显示副本（设置页将看不到此 token 原文）：{e}\n")
    enc_sql = "NULL" if enc is None else _lit(enc)
    tid = _q("INSERT INTO mcp_tokens (name, token_hash, token_enc, user_id) VALUES ("
             + _lit(args.name) + ", " + _lit(h) + ", " + enc_sql
             + f", {uid}) RETURNING id").strip()

    if args.out:
        os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(token + "\n")
        os.chmod(args.out, 0o600)

    print(f"token_id={tid} user={args.user} name={args.name}")
    print(token)


if __name__ == "__main__":
    main()
