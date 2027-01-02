# -*- coding: utf-8 -*-
"""片段修改重跑的工作区存储（R2 combine-work/<date>/）。

布局：
  combine-work/<date>/prep.zip                 # public/data + data + modules/<m>/data|public/<date>
  combine-work/<date>/clips/manifest.json      # clip 计划（含 signature）
  combine-work/<date>/clips/<clipId>.mp4       # 段级渲染片段（复用单位）
  combine-work/<date>/edits/<editId>.json      # 管理页提交的编辑请求
  combine-work/<date>/edits/<editId>.report.json

用法（CI / 本地调试）：
    python scripts/work_store.py pack-prep   --date 20261231
    python scripts/work_store.py fetch-prep  --date 20261231
    python scripts/work_store.py fetch-manifest --date 20261231 --out data/20261231/old_manifest.json
    python scripts/work_store.py fetch-edit  --date 20261231 --edit-id <id> --out data/20261231/edit_request.json
    python scripts/work_store.py fetch-clips --date 20261231 --plan data/20261231/edit_plan.json
    python scripts/work_store.py publish-clips --date 20261231 --plan data/20261231/clips_plan.json
    python scripts/work_store.py put-report --date 20261231 --edit-id <id> --file data/20261231/edit_report.json
"""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
import zipfile
from pathlib import Path

from common import (
    MODULES,
    ROOT,
    data_dir,
    normalize_date,
    now_iso,
    out_dir,
    read_json,
    setup_stdio,
    write_json,
)

PREFIX = "combine-work"
PACK_PATHS = [
    "public/data/{date}",
    "data/{date}",
]
MODULE_PACK_PATHS = [
    "modules/{m}/data/{date}",
    "modules/{m}/public/data/{date}",
]


def work_prefix(date: str) -> str:
    return f"{PREFIX}/{normalize_date(date)}"


def prep_key(date: str) -> str:
    return f"{work_prefix(date)}/prep.zip"


def clips_prefix(date: str) -> str:
    return f"{work_prefix(date)}/clips/"


def manifest_key(date: str) -> str:
    return f"{work_prefix(date)}/clips/manifest.json"


def edit_key(date: str, edit_id: str) -> str:
    return f"{work_prefix(date)}/edits/{edit_id}.json"


def edit_report_key(date: str, edit_id: str) -> str:
    return f"{work_prefix(date)}/edits/{edit_id}.report.json"


def _client():
    from publish_r2 import client
    return client()


def _bucket() -> str:
    from common import cfg
    return cfg("R2_BUCKET_NAME", "ashare")


def upload_file(key: str, path: Path, content_type: str | None = None) -> None:
    s3 = _client()
    extra = {"ContentType": content_type} if content_type else None
    s3.upload_file(str(path), _bucket(), key, ExtraArgs=extra or None)
    print(f"  [work] upload {key} ({path.stat().st_size}B)", flush=True)


def download_file(key: str, dest: Path) -> bool:
    s3 = _client()
    dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        s3.download_file(_bucket(), key, str(dest))
    except Exception as e:  # noqa: BLE001
        msg = str(e)
        if "NoSuchKey" in msg or "404" in msg or "Not Found" in msg:
            return False
        raise
    print(f"  [work] download {key} ({dest.stat().st_size}B)", flush=True)
    return True


def upload_json(key: str, obj) -> None:
    s3 = _client()
    s3.put_object(Bucket=_bucket(), Key=key,
                  Body=json.dumps(obj, ensure_ascii=False, indent=2).encode("utf-8"),
                  ContentType="application/json")
    print(f"  [work] put {key}", flush=True)


def get_json(key: str, default=None):
    s3 = _client()
    try:
        obj = s3.get_object(Bucket=_bucket(), Key=key)
        return json.loads(obj["Body"].read().decode("utf-8"))
    except Exception as e:  # noqa: BLE001
        msg = str(e)
        if "NoSuchKey" in msg or "404" in msg or "Not Found" in msg:
            return default
        raise


# ---------------------------------------------------------------------------
# prep.zip
# ---------------------------------------------------------------------------

def _pack_files(date: str) -> list[tuple[Path, str]]:
    out: list[tuple[Path, str]] = []
    rels = [p.format(date=date) for p in PACK_PATHS]
    for m in MODULES:
        rels += [p.format(m=m, date=date) for p in MODULE_PACK_PATHS]
    for rel in rels:
        base = ROOT / rel
        if not base.exists():
            continue
        if base.is_file():
            out.append((base, rel.replace("\\", "/")))
            continue
        for f in sorted(base.rglob("*")):
            if not f.is_file():
                continue
            if "__pycache__" in f.parts:
                continue
            if f.name == "prep.zip":
                continue
            out.append((f, f.relative_to(ROOT).as_posix()))
    return out


def pack_prep(date: str, out_zip: Path | None = None) -> Path:
    date = normalize_date(date)
    out_zip = out_zip or (data_dir(date) / "prep.zip")
    files = _pack_files(date)
    if not files:
        raise SystemExit(f"prep 工作区为空: {date}")
    out_zip.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for path, arc in files:
            zf.write(path, arc)
    print(f"[work] prep.zip 打包 {len(files)} 个文件 → {out_zip} ({out_zip.stat().st_size}B)", flush=True)
    return out_zip


def unpack_prep(zip_path: Path, dest_root: Path | None = None) -> int:
    dest_root = dest_root or ROOT
    n = 0
    with zipfile.ZipFile(zip_path, "r") as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            arc = info.filename
            if arc.startswith("/") or ".." in Path(arc).parts:
                raise SystemExit(f"非法 zip 路径: {arc}")
            target = dest_root / arc
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info) as src, open(target, "wb") as dst:
                dst.write(src.read())
            n += 1
    print(f"[work] prep.zip 解压 {n} 个文件 → {dest_root}", flush=True)
    return n


# ---------------------------------------------------------------------------
# 高层命令
# ---------------------------------------------------------------------------

def cmd_pack_prep(args) -> int:
    date = normalize_date(args.date)
    zip_path = pack_prep(date, Path(args.out) if args.out else None)
    if not args.no_upload:
        upload_file(prep_key(date), zip_path, "application/zip")
    return 0


def cmd_fetch_prep(args) -> int:
    date = normalize_date(args.date)
    tmp = Path(tempfile.gettempdir()) / f"combine_prep_{date}.zip"
    if not download_file(prep_key(date), tmp):
        raise SystemExit(f"R2 缺少 {prep_key(date)}（该日期尚未发布过工作区）")
    try:
        unpack_prep(tmp)
    finally:
        tmp.unlink(missing_ok=True)
    return 0


def cmd_fetch_manifest(args) -> int:
    date = normalize_date(args.date)
    manifest = get_json(manifest_key(date))
    if not manifest:
        raise SystemExit(f"R2 缺少 {manifest_key(date)}（该日期没有可复用的 clip 工作区）")
    out = Path(args.out) if args.out else (data_dir(date) / "old_manifest.json")
    write_json(out, manifest)
    print(f"[work] manifest → {out}（{len(manifest.get('clips') or [])} 个 clip）", flush=True)
    return 0


def cmd_fetch_edit(args) -> int:
    date = normalize_date(args.date)
    req = get_json(edit_key(date, args.edit_id))
    if not req:
        raise SystemExit(f"R2 缺少编辑请求 {edit_key(date, args.edit_id)}")
    out = Path(args.out) if args.out else (data_dir(date) / "edit_request.json")
    write_json(out, req)
    print(f"[work] 编辑请求 → {out}", flush=True)
    return 0


def cmd_fetch_clips(args) -> int:
    date = normalize_date(args.date)
    plan = read_json(args.plan)
    if not plan:
        raise SystemExit(f"缺少 clip 计划: {args.plan}")
    dest_dir = out_dir(date) / "clips"
    dest_dir.mkdir(parents=True, exist_ok=True)
    ids = list(plan.get("reused") or [])
    if not ids:
        print("[work] 无复用 clip", flush=True)
        return 0
    s3 = _client()
    bucket = _bucket()
    got = 0
    for cid in ids:
        dest = dest_dir / f"{cid}.mp4"
        if dest.exists() and dest.stat().st_size > 1024:
            got += 1
            continue
        try:
            s3.download_file(bucket, f"{clips_prefix(date)}{cid}.mp4", str(dest))
            got += 1
        except Exception as e:  # noqa: BLE001
            msg = str(e)
            if "NoSuchKey" in msg or "404" in msg or "Not Found" in msg:
                raise SystemExit(f"复用 clip 缺失: {clips_prefix(date)}{cid}.mp4")
            raise
    print(f"[work] 复用 clip 已下载 {got}/{len(ids)} → {dest_dir}", flush=True)
    return 0


def cmd_publish_clips(args) -> int:
    date = normalize_date(args.date)
    plan = read_json(args.plan)
    if not plan:
        raise SystemExit(f"缺少 clip 计划: {args.plan}")
    clips_dir = out_dir(date) / "clips"
    missing = [c["clipId"] for c in plan.get("clips") or []
               if not (clips_dir / f"{c['clipId']}.mp4").exists()]
    if missing:
        raise SystemExit(f"clip 文件缺失，拒绝写入工作区: {missing}")
    s3 = _client()
    bucket = _bucket()
    for c in plan["clips"]:
        cid = c["clipId"]
        p = clips_dir / f"{cid}.mp4"
        s3.upload_file(str(p), bucket, f"{clips_prefix(date)}{cid}.mp4",
                       ExtraArgs={"ContentType": "video/mp4"})
    upload_json(manifest_key(date), plan)
    print(f"[work] 已发布 {len(plan['clips'])} 个 clip + manifest → {work_prefix(date)}", flush=True)
    return 0


def cmd_put_report(args) -> int:
    date = normalize_date(args.date)
    obj = read_json(args.file)
    if obj is None:
        raise SystemExit(f"报告缺失: {args.file}")
    upload_json(edit_report_key(date, args.edit_id), obj)
    return 0


def main() -> int:
    setup_stdio()
    ap = argparse.ArgumentParser(description="combine-work 工作区存储")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("pack-prep")
    p.add_argument("--date", required=True)
    p.add_argument("--out", default="")
    p.add_argument("--no-upload", action="store_true")

    p = sub.add_parser("fetch-prep")
    p.add_argument("--date", required=True)

    p = sub.add_parser("fetch-manifest")
    p.add_argument("--date", required=True)
    p.add_argument("--out", default="")

    p = sub.add_parser("fetch-edit")
    p.add_argument("--date", required=True)
    p.add_argument("--edit-id", required=True)
    p.add_argument("--out", default="")

    p = sub.add_parser("fetch-clips")
    p.add_argument("--date", required=True)
    p.add_argument("--plan", required=True)

    p = sub.add_parser("publish-clips")
    p.add_argument("--date", required=True)
    p.add_argument("--plan", required=True)

    p = sub.add_parser("put-report")
    p.add_argument("--date", required=True)
    p.add_argument("--edit-id", required=True)
    p.add_argument("--file", required=True)

    args = ap.parse_args()
    fn = {
        "pack-prep": cmd_pack_prep,
        "fetch-prep": cmd_fetch_prep,
        "fetch-manifest": cmd_fetch_manifest,
        "fetch-edit": cmd_fetch_edit,
        "fetch-clips": cmd_fetch_clips,
        "publish-clips": cmd_publish_clips,
        "put-report": cmd_put_report,
    }[args.cmd]
    return fn(args)


if __name__ == "__main__":
    raise SystemExit(main())
