# -*- coding: utf-8 -*-
"""GitHub 仓库与 Actions 一次性初始化（REST API，幂等，可重复执行）。

用法:
    python scripts/infra/bootstrap_github.py [--repo ashare-recap] [--push]

说明:
  - 建公开仓库 Dragontxl/ashare-recap（description 留空，按用户要求不写 about）；
  - 写入 Actions secrets（libsodium sealed box + PyNaCl）；
  - --push 时本地 git init → add（**不纳入 README**）→ commit → push main
    （PAT 用临时 http.extraHeader，不写进 .git/config，不落盘日志）；
  - 凭证来源：combine/.env（AGNES_/TTS_/R2_/DOC_/STOCK_LIST_）+ API.txt（1.txl / 3.tangsong / 13.R2）。
  - 不打印任何 secret 值。
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import re
import subprocess
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent  # combine/
API_TXT = Path(r"C:\Users\pc\Desktop\API.txt")
OWNER = "Dragontxl"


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


def find_api_entry(marker: str) -> str:
    """从 API.txt 提取以 marker 开头到下一空行/编号条目的文本。"""
    if not API_TXT.exists():
        return ""
    t = API_TXT.read_text(encoding="utf-8-sig", errors="replace")
    i = t.find(marker)
    if i < 0:
        return ""
    seg = t[i:]
    # 截到下一个「n.」条目
    m = re.search(r"\n\s*\d+\.[^\n]*", seg[1:])
    if m:
        seg = seg[: m.start() + 1]
    return seg.strip()


def extract_kv(seg: str) -> dict:
    d = {}
    for m in re.finditer(r'"([A-Za-z_][A-Za-z0-9_]*)":\s*"([^"]+)"', seg):
        d[m.group(1)] = m.group(2)
    for m in re.finditer(r"([A-Za-z_][A-Za-z0-9_]*)\s*[:=]\s*([^\s\"']+)", seg):
        k, v = m.group(1), m.group(2).strip()
        if k not in d:
            d[k] = v
    return d


def github_pat() -> str:
    seg = find_api_entry("1.txl")
    m = re.search(r"gh[pous]_[A-Za-z0-9]+|github_pat_[A-Za-z0-9_]+|[A-Za-z0-9]{40}", seg)
    if m:
        return m.group(0)
    m2 = re.search(r"(?:token|PAT)\s*[:=]\s*([^\s]+)", seg, re.I)
    return m2.group(1) if m2 else ""


def cf_token() -> str:
    seg = find_api_entry("3.tangsong")
    return re.sub(r"\s", "", re.sub(r".*?([A-Za-z0-9\-_]{30,})", r"\1", seg, count=1, flags=re.S)) if seg else ""


def req(method: str, url: str, pat: str, body: dict | None = None, timeout: int = 60):
    data = json.dumps(body).encode() if body is not None else None
    r = urllib.request.Request(url, data=data, method=method)
    r.add_header("Authorization", f"Bearer {pat}")
    r.add_header("Accept", "application/vnd.github+json")
    r.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(r, timeout=timeout) as resp:
            txt = resp.read().decode("utf-8", "replace")
            return resp.status, (json.loads(txt) if txt else {})
    except urllib.error.HTTPError as e:
        txt = e.read().decode("utf-8", "replace")
        try:
            return e.code, json.loads(txt)
        except Exception:
            return e.code, {"raw": txt[:400]}


def get_or_create_repo(pat: str, name: str):
    url = f"https://api.github.com/repos/{OWNER}/{name}"
    st, body = req("GET", url, pat)
    if st == 200:
        print(f"[gh] 仓库已存在: {body.get('full_name')} (private={body.get('private')})")
        return body
    # 新建：description 留空、无 wiki、main 分支
    st, body = req("POST", "https://api.github.com/user/repos", pat, {
        "name": name, "description": "", "private": False,
        "has_issues": True, "has_wiki": False, "default_branch": "main",
    })
    if st in (201, 200):
        print(f"[gh] 已创建仓库: {body.get('full_name')}")
        return body
    raise SystemExit(f"[gh] 创建仓库失败 HTTP {st}: {body}")


def seal_box(pub_key_b64: str, value: str) -> str:
    try:
        from nacl import bindings
    except Exception:
        raise SystemExit("PyNaCl 未安装（pip install pynacl）")
    pk = base64.b64decode(pub_key_b64)
    sealed = bindings.crypto_box_seal(value.encode("utf-8"), pk)
    return base64.b64encode(sealed).decode()


def write_secrets(pat: str, name: str, secrets: dict) -> None:
    st, body = req("GET", f"https://api.github.com/repos/{OWNER}/{name}/actions/secrets/public-key", pat)
    if st != 200:
        raise SystemExit(f"[gh] 获取 public-key 失败 HTTP {st}: {body}")
    key_id, key = body["key_id"], body["key"]
    for k, v in secrets.items():
        if not v:
            print(f"[gh] secret {k}: 跳过（空值）")
            continue
        enc = seal_box(key, v)
        st, body2 = req("PUT", f"https://api.github.com/repos/{OWNER}/{name}/actions/secrets/{k}", pat,
                        {"encrypted_value": enc, "key_id": key_id})
        if st in (201, 204):
            print(f"[gh] secret {k}: OK")
        else:
            print(f"[gh] secret {k}: HTTP {st} {body2}")


def run(cmd: list[str], cwd: Path) -> None:
    print(f"  $ {' '.join(cmd)}")
    r = subprocess.run(cmd, cwd=str(cwd))
    if r.returncode != 0:
        raise SystemExit(f"命令失败 rc={r.returncode}: {' '.join(cmd)}")


def git_push(pat: str, name: str) -> None:
    if not (ROOT / ".git").exists():
        run(["git", "init"], ROOT)
        run(["git", "checkout", "-B", "main"], ROOT)
    # 清空暂存，重新 add（确保不推送 README）
    subprocess.run(["git", "reset", "-q"], cwd=str(ROOT), capture_output=True)
    run(["git", "add", "-A"], ROOT)
    # 不推送 README（按用户要求）
    if (ROOT / "README.md").exists():
        subprocess.run(["git", "rm", "--cached", "-f", "README.md"], cwd=str(ROOT), capture_output=True)
    # 检查是否还有待提交变更
    st = subprocess.run(["git", "status", "--porcelain"], cwd=str(ROOT), capture_output=True, text=True)
    if st.stdout.strip():
        run(["git", "commit", "-m", "combine: A股五模块合并复盘（脚本/工程/工作流/管理页）"], ROOT)
    else:
        print("[gh] 无变更，跳过提交")
    # 远端（先删旧 origin 若存在）
    chk = subprocess.run(["git", "remote", "get-url", "origin"], cwd=str(ROOT), capture_output=True, text=True)
    if chk.returncode == 0:
        run(["git", "remote", "remove", "origin"], ROOT)
    run(["git", "remote", "add", "origin", f"https://github.com/{OWNER}/{name}.git"], ROOT)
    # 用临时 extraHeader 认证（不写 config）
    env = os.environ.copy()
    env["GIT_HTTP_EXTRAHEADER"] = f"Authorization: Bearer {pat}"
    print("  $ git push -u origin main")
    r = subprocess.run(["git", "push", "-u", "origin", "main"], cwd=str(ROOT), env=env)
    if r.returncode != 0:
        raise SystemExit("[gh] push 失败（检查 PAT 的 repo/workflow 权限）")


def collect_secrets() -> dict:
    env = load_env(ROOT / ".env")
    secrets: dict[str, str] = {}
    for k in ("AGNES_API_KEY", "AGNES_BACKUP_API_KEY", "AGNES_BASE_URL", "AGNES_MODEL", "AGNES_RETRY_WAIT", "AGNES_MAX_ATTEMPTS",
              "TTS_VOICE", "TTS_SPEED", "TTS_PITCH", "TTS_API_URL", "TTS_API_KEY",
              "DOC_BASE_URL", "STOCK_LIST_URL",
              "R2_ACCOUNT_ID", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY", "R2_BUCKET_NAME", "R2_PUBLIC_URL"):
        if env.get(k):
            secrets[k] = env[k]
    # 凭证（GITHUB_PAT 以 GITHUB_ 开头被 GitHub 保留，存为 REPO_PAT）
    secrets["REPO_PAT"] = github_pat()
    cf = cf_token()
    secrets["CLOUDFLARE_API_TOKEN"] = cf
    # CF 账号（wrangler deploy 需要 CLOUDFLARE_ACCOUNT_ID；R2_ACCOUNT_ID 即 CF 账号 ID）
    if env.get("R2_ACCOUNT_ID"):
        secrets["CLOUDFLARE_ACCOUNT_ID"] = env["R2_ACCOUNT_ID"]
    # PLATFORM_TOKEN 默认 admin123（用户确认）；若 .env 有自定义则用
    secrets["PLATFORM_TOKEN"] = env.get("PLATFORM_TOKEN") or "admin123"
    return {k: v for k, v in secrets.items() if v}


def main() -> int:
    setup_stdio()
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", default="ashare-recap")
    ap.add_argument("--push", action="store_true")
    args = ap.parse_args()
    pat = github_pat()
    if not pat:
        raise SystemExit("未从 API.txt「1.txl」提取到 GitHub PAT")
    repo = get_or_create_repo(pat, args.repo)
    secrets = collect_secrets()
    print(f"[gh] 待写入 {len(secrets)} 个 secret（名称：{', '.join(sorted(secrets))}）")
    write_secrets(pat, args.repo, secrets)
    if args.push:
        git_push(pat, args.repo)
        print(f"[gh] 已推送 https://github.com/{OWNER}/{args.repo}")
    print("[gh] 完成")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
