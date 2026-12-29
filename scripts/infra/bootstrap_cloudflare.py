# -*- coding: utf-8 -*-
"""Cloudflare 一次性初始化/校验：R2 桶、公开域名、管理页自定义域名。

用法:
    python scripts/infra/bootstrap_cloudflare.py [--dry-run]

说明:
  - 校验 CF token（API.txt「3.tangsong」）、zone ldragon.xyz；
  - 确保 R2 桶 ashare 存在（combine/ 前缀由 publish_r2.py 创建）；
  - 校验/创建 DNS：ashare.ldragon.xyz（R2 公开）、ashare-recap.ldragon.xyz（Worker 自定义域名）；
  - Worker 部署由 web/ 的 wrangler deploy 完成（deploy-web.yml），此处不重复部署；
  - 不打印任何 secret 值。
"""
from __future__ import annotations

import argparse
import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
API_TXT = Path(r"C:\Users\pc\Desktop\API.txt")
ZONE_ID = "a30fd8d66c6b1bbceb77d16f9e6f80cb"  # ldragon.xyz
ZONE = "ldragon.xyz"
BUCKET = "ashare"
R2_DOMAIN = "ashare.ldragon.xyz"
ADMIN_DOMAIN = "ashare-recap.ldragon.xyz"


def setup_stdio():
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8")
        except Exception:
            pass


def load_env(path: Path) -> dict:
    d = {}
    if path.exists():
        for raw in path.read_text(encoding="utf-8-sig").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            d[k.strip()] = v.strip().strip("\"'")
    return d


def find_entry(marker: str) -> str:
    if not API_TXT.exists():
        return ""
    t = API_TXT.read_text(encoding="utf-8-sig", errors="replace")
    i = t.find(marker)
    if i < 0:
        return ""
    seg = t[i:]
    import re
    m = re.search(r"\n\s*\d+\.[^\n]*", seg[1:])
    if m:
        seg = seg[: m.start() + 1]
    return seg.strip()


def cf_token() -> str:
    seg = find_entry("3.tangsong")
    import re
    m = re.search(r"([A-Za-z0-9\-_]{30,})", seg)
    return m.group(1) if m else ""


def cf_req(method: str, url: str, token: str, body: dict | None = None):
    data = json.dumps(body).encode() if body is not None else None
    r = urllib.request.Request(url, data=data, method=method)
    r.add_header("Authorization", f"Bearer {token}")
    r.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(r, timeout=60) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        txt = e.read().decode("utf-8", "replace")
        try:
            return e.code, json.loads(txt)
        except Exception:
            return e.code, {"raw": txt[:400]}


def ensure_bucket(token: str, acct_id: str, dry: bool) -> None:
    url = f"https://api.cloudflare.com/client/v4/accounts/{acct_id}/r2/buckets/{BUCKET}"
    st, body = cf_req("GET", url, token)
    if st == 200:
        print(f"[cf] R2 桶 {BUCKET}: 已存在")
        return
    if dry:
        print(f"[cf] R2 桶 {BUCKET}: 将创建（dry-run）")
        return
    st, body = cf_req("PUT", url, token)
    print(f"[cf] R2 桶 {BUCKET}: {'创建成功' if st in (200, 201) else '创建失败'} HTTP {st}")


def ensure_dns(token: str, name: str, content: str, proxied: bool, dry: bool) -> None:
    url = f"https://api.cloudflare.com/client/v4/zones/{ZONE_ID}/dns_records"
    st, body = cf_req("GET", f"{url}?name={name}&type=CNAME", token)
    records = ((body or {}).get("result") or [])
    if records:
        print(f"[cf] DNS {name} → {records[0].get('content')}: 已存在")
        return
    if dry:
        print(f"[cf] DNS {name} → {content}（proxied={proxied}）: 将创建（dry-run）")
        return
    st, body = cf_req("POST", url, token, {
        "type": "CNAME", "name": name, "content": content, "proxied": proxied, "ttl": 1,
    })
    ok = (body or {}).get("success")
    print(f"[cf] DNS {name} → {content}: {'创建成功' if ok else '创建失败'} HTTP {st}")


def main() -> int:
    setup_stdio()
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    token = cf_token()
    if not token:
        raise SystemExit("未从 API.txt「3.tangsong」提取到 CF token")
    env = load_env(ROOT / ".env")
    acct_id = env.get("R2_ACCOUNT_ID", "")

    # 校验 token / 账号
    st, body = cf_req("GET", "https://api.cloudflare.com/client/v4/user/tokens/verify", token)
    if st != 200 or not (body or {}).get("success"):
        raise SystemExit(f"[cf] token 校验失败 HTTP {st}")
    print("[cf] CF token 校验通过")
    if not acct_id:
        print("[cf] 警告：未配置 R2_ACCOUNT_ID（.env），无法校验桶")

    if acct_id:
        ensure_bucket(token, acct_id, args.dry_run)

    # R2 公开域名（ashare.ldragon.xyz 指向 R2 公共桶）
    ensure_dns(token, R2_DOMAIN, f"{BUCKET}.r2.dev", True, args.dry_run)
    # Worker 自定义域名（部署后 wrangler 自动绑定；此处仅确保 DNS 记录占位）
    print(f"[cf] 管理页 {ADMIN_DOMAIN}：由 web/ wrangler deploy 创建 custom domain（deploy-web.yml），此处不重复")

    print("[cf] 完成")
    print("[cf] 下一步：python scripts/infra/bootstrap_github.py --push 推送仓库，"
          "再由 GitHub Actions deploy-web.yml 部署 Worker（含自定义域名绑定）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
