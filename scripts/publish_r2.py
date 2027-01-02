# -*- coding: utf-8 -*-
"""上传成片 + 文字版 + 报告到 R2 公开桶（combine/ 前缀），并维护保留策略。

用法:
    python scripts/publish_r2.py --date 20261225 [--dry-run]

保留算法（方案 9.4）：
  - 常态只保留最近两个交易日（combine/<date>/ 键）；
  - 历史回补日期也上传，但本次不清理（标 deferredCleanup），下次运行自动清理；
  - index.json 与 R2 实际键一致；清理不触碰其他前缀。

纯函数 retention_plan 供单测（scripts/tests/test_retention.py）。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from common import OUT_DIR, cfg, data_dir, normalize_date, now_iso, public_dir, read_json, setup_stdio, write_json

try:
    import boto3
except Exception:  # noqa: BLE001
    boto3 = None

PREFIX = "combine"
KEEP = 2  # 最近两个交易日


def retention_plan(existing_dates: list[str], new_date: str, keep_count: int = KEEP) -> dict:
    """保留计划：返回 keep/delete 日期集合。

    - 上传日期总是保留（历史回补本次不清理）；
    - keep 取「已有日期 ∪ 上传日期」中最近的 keep_count 个交易日；
    - 其余删除（不含本次上传日期）。
    """
    all_dates = sorted(set(existing_dates) | {new_date})
    keep = set(sorted(all_dates)[-keep_count:]) | {new_date}
    delete = [d for d in all_dates if d not in keep]
    return {"keep": sorted(keep), "delete": sorted(delete)}


def client():
    if boto3 is None:
        raise SystemExit("boto3 未安装（pip install boto3）")
    acct = cfg("R2_ACCOUNT_ID")
    return boto3.client(
        "s3",
        endpoint_url=f"https://{acct}.r2.cloudflarestorage.com",
        aws_access_key_id=cfg("R2_ACCESS_KEY_ID"),
        aws_secret_access_key=cfg("R2_SECRET_ACCESS_KEY"),
        region_name="auto",
    )


def _upload(s3, bucket: str, key: str, path: Path, dry: bool, content_type: str | None = None) -> None:
    if not path.exists():
        raise SystemExit(f"待上传文件缺失: {path}")
    if dry:
        print(f"  [dry] upload {key} ({path.stat().st_size}B)")
        return
    extra = {}
    if content_type:
        extra["ContentType"] = content_type
    s3.upload_file(str(path), bucket, key, ExtraArgs=extra or None)
    print(f"  [upload] {key}")


def list_existing_dates(s3, bucket: str) -> list[str]:
    dates = set()
    paginator = s3.get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=bucket, Prefix=f"{PREFIX}/"):
        for obj in page.get("Contents", []):
            parts = obj["Key"].split("/")
            if len(parts) >= 3 and parts[0] == PREFIX and len(parts[1]) == 8 and parts[1].isdigit():
                dates.add(parts[1])
    return sorted(dates)


def delete_prefix(s3, bucket: str, prefix: str, dry: bool) -> int:
    n = 0
    paginator = s3.get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=bucket, Prefix=prefix):
        keys = [o["Key"] for o in page.get("Contents", [])]
        if not keys:
            continue
        if dry:
            print(f"  [dry] delete {len(keys)} keys under {prefix}")
            n += len(keys)
            continue
        s3.delete_objects(Bucket=bucket, Delete={"Objects": [{"Key": k} for k in keys]})
        print(f"  [delete] {prefix} ({len(keys)} keys)")
        n += len(keys)
    return n


def delete_keys(s3, bucket: str, date: str, dry: bool) -> int:
    return delete_prefix(s3, bucket, f"{PREFIX}/{date}/", dry)


def delete_work_keys(s3, bucket: str, date: str, dry: bool) -> int:
    """清理片段重跑工作区（combine-work/<date>/）。"""
    return delete_prefix(s3, bucket, f"combine-work/{date}/", dry)


def main() -> int:
    setup_stdio()
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    date = normalize_date(args.date)
    if not cfg("R2_ACCOUNT_ID"):
        raise SystemExit("R2_ACCOUNT_ID 未配置（.env）")
    dry = args.dry_run
    bucket = cfg("R2_BUCKET_NAME", "ashare")
    s3 = None if dry else client()

    # 上传目标
    out_video = OUT_DIR / date / "a_share_recap.mp4"
    pub = public_dir(date)
    article_md = pub / "article.md"
    article_html = pub / "article.html"
    article_txt = pub / "article.txt"
    video_props = pub / "video_props.json"
    timeline_rep = data_dir(date) / "timeline_report.json"
    render_rep = OUT_DIR / date / "render_report.json"
    if not out_video.exists():
        raise SystemExit(f"成片缺失: {out_video}，请先渲染")
    if not article_md.exists():
        raise SystemExit(f"文字版缺失: {article_md}，请先 build_article.py")

    base = f"{PREFIX}/{date}"
    print(f"[publish] 上传 {date} → r2://{bucket}/{base}")
    _upload(s3, bucket, f"{base}/a_share_recap.mp4", out_video, dry, "video/mp4")
    _upload(s3, bucket, f"{base}/article.md", article_md, dry, "text/markdown")
    if article_html.exists():
        _upload(s3, bucket, f"{base}/article.html", article_html, dry, "text/html")
    if article_txt.exists():
        _upload(s3, bucket, f"{base}/article.txt", article_txt, dry, "text/plain")
    _upload(s3, bucket, f"{base}/video_props.json", video_props, dry, "application/json")
    _upload(s3, bucket, f"{base}/timeline_report.json", timeline_rep, dry, "application/json")
    if render_rep.exists():
        _upload(s3, bucket, f"{base}/render_report.json", render_rep, dry, "application/json")
    # 校验报告（管理页 /api/reports/<date>/<name>）
    for name in ("consistency_report.json", "voice_gate_report.json",
                 "article_report.json", "links_report.json", "rewrite_report.json",
                 "edit_report.json"):
        p = data_dir(date) / name
        if p.exists():
            _upload(s3, bucket, f"{base}/{name}", p, dry, "application/json")

    # 保留策略
    existing = list_existing_dates(s3, bucket) if not dry else [date]
    plan = retention_plan(existing, date)
    print(f"[publish] 保留计划 keep={plan['keep']} delete={plan['delete']}")
    for d in plan["delete"]:
        if d != date:  # 本次上传日期始终保留（历史回补延迟清理）
            delete_keys(s3, bucket, d, dry)
            delete_work_keys(s3, bucket, d, dry)

    # index.json
    keep_dates = sorted(plan["keep"])
    index = {"generatedAt": now_iso(), "dates": keep_dates,
             "latest": keep_dates[-1] if keep_dates else date}
    idx_key = f"{PREFIX}/index.json"
    if dry:
        print(f"  [dry] put {idx_key} → {json.dumps(index, ensure_ascii=False)}")
    else:
        s3.put_object(Bucket=bucket, Key=idx_key,
                      Body=json.dumps(index, ensure_ascii=False).encode("utf-8"),
                      ContentType="application/json")
        print(f"  [upload] {idx_key} → {keep_dates}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
