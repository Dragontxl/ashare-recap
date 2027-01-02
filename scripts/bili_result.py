# -*- coding: utf-8 -*-
"""上传 B站结果 JSON → R2 combine/<date>/bili_upload.json（管理页展示 B站链接用）。

用法：python scripts/bili_result.py --date 20261231 --file /tmp/bili/result.json
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from common import cfg, normalize_date, now_iso, setup_stdio


def main() -> int:
    setup_stdio()
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    ap.add_argument("--file", required=True)
    args = ap.parse_args()
    date = normalize_date(args.date)
    p = Path(args.file)
    if not p.exists():
        print(f"[bili] 结果文件不存在，跳过: {p}", flush=True)
        return 0
    try:
        result = json.loads(p.read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        print(f"[bili] 结果文件解析失败，跳过: {e}", flush=True)
        return 0
    result["date"] = date
    result.setdefault("recordedAt", now_iso())
    import boto3
    acct = cfg("R2_ACCOUNT_ID")
    if not acct:
        raise SystemExit("R2_ACCOUNT_ID 未配置")
    s3 = boto3.client(
        "s3",
        endpoint_url=f"https://{acct}.r2.cloudflarestorage.com",
        aws_access_key_id=cfg("R2_ACCESS_KEY_ID"),
        aws_secret_access_key=cfg("R2_SECRET_ACCESS_KEY"),
        region_name="auto",
    )
    key = f"combine/{date}/bili_upload.json"
    s3.put_object(
        Bucket=cfg("R2_BUCKET_NAME", "ashare"),
        Key=key,
        Body=json.dumps(result, ensure_ascii=False, indent=2).encode("utf-8"),
        ContentType="application/json",
    )
    print(f"[bili] 结果已写入 R2: {key}（ok={result.get('ok')} bvid={result.get('bvid') or '-'}）", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
