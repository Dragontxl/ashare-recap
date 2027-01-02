# -*- coding: utf-8 -*-
"""B站上传前置准备：从 R2 下载视频/Cookie/文字稿，生成标题、封面（视频第5秒帧）、LLM 简介。

用法（CI / 本地调试）：
    python scripts/bili_prep.py --date 20261231 --out-dir /tmp/bili \
        [--title "2026年12月31日A股详细复盘"] [--video-key combine/20261231/a_share_recap.mp4] \
        [--cookies-key one_minute_recap/.bili_cookies.json]

产物（--out-dir 下）：
    video.mp4 / cover.png（视频第5秒帧）/ .bili_cookies.json / desc.txt / meta.json
GITHUB_OUTPUT（若设置）：title / video_path / cover_path / cookies_path / desc_file
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
from pathlib import Path

from common import (
    cfg,
    extract_json_object,
    agnes_chat,
    normalize_date,
    setup_stdio,
)

DEFAULT_COOKIES_KEY = "one_minute_recap/.bili_cookies.json"
DEFAULT_TAGS = "股市,A股,复盘"
DISCLAIMER = "以上内容仅为公开市场信息复盘整理，不构成投资建议。市场有风险，投资需谨慎。"


def title_from_date(date: str) -> str:
    d = normalize_date(date)
    return f"{int(d[0:4])}年{int(d[4:6])}月{int(d[6:8])}日A股详细复盘"


def _client():
    import boto3
    acct = cfg("R2_ACCOUNT_ID")
    if not acct:
        raise SystemExit("R2_ACCOUNT_ID 未配置")
    return boto3.client(
        "s3",
        endpoint_url=f"https://{acct}.r2.cloudflarestorage.com",
        aws_access_key_id=cfg("R2_ACCESS_KEY_ID"),
        aws_secret_access_key=cfg("R2_SECRET_ACCESS_KEY"),
        region_name="auto",
    ), cfg("R2_BUCKET_NAME", "ashare")


def _download(key: str, dest: Path) -> bool:
    s3, bucket = _client()
    dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        s3.download_file(bucket, key, str(dest))
        return True
    except Exception as e:  # noqa: BLE001
        msg = str(e)
        if "NoSuchKey" in msg or "404" in msg or "Not Found" in msg:
            return False
        raise


def _get_text(key: str) -> str:
    s3, bucket = _client()
    try:
        obj = s3.get_object(Bucket=bucket, Key=key)
        return obj["Body"].read().decode("utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        return ""


def _plain_article(md: str) -> str:
    lines = []
    for raw in (md or "").splitlines():
        line = raw.strip()
        if not line or line.startswith(("#", ">", "|", "---", "```")):
            continue
        line = re.sub(r"[*_`]", "", line)
        lines.append(line)
    return "\n".join(lines)


def llm_summary(title: str, article_md: str) -> str:
    plain = _plain_article(article_md)
    if not plain:
        return f"{title}。" + DISCLAIMER
    try:
        import rewrite as rw
        forbidden = "、".join(rw.FORBIDDEN)
        sys = (
            "你是A股复盘视频的文字编辑。根据提供的当日复盘文字稿，写一段适合B站视频简介的总结"
            "（约120-200字，1-2段，纯文本，不要标题/分点/表情）：客观概括当日指数与成交、涨跌停与情绪、"
            "主要板块与个股表现、后市展望仅限文中已有内容；"
            f"禁止投资建议/预测措辞（禁用词：{forbidden}）；"
            "只输出严格 JSON：{\"desc\":\"...\"}。"
        )
        user = f"日期标题：{title}\n复盘文字稿：\n{plain[:5000]}"
        content, _ = agnes_chat(
            [{"role": "system", "content": sys}, {"role": "user", "content": user}],
            max_tokens=900, temperature=0.3, json_mode=True, verbose=False,
        )
        obj = extract_json_object(content)
        desc = str(obj.get("desc") or "").strip()
        desc = rw.scrub(desc)
        if len(desc) >= 40:
            if DISCLAIMER not in desc:
                desc = desc.rstrip() + "\n\n" + DISCLAIMER
            return desc
        print(f"[bili] LLM 简介过短（{len(desc)}字），使用兜底简介", flush=True)
    except Exception as e:  # noqa: BLE001
        print(f"[bili] LLM 简介生成失败，使用兜底简介: {str(e)[:200]}", flush=True)
    fallback = plain[:180].replace("\n", " ").strip()
    return f"{title}。{fallback}……\n\n{DISCLAIMER}"


COVER_AT_SEC = 5


def extract_cover_frame(video: Path, cover: Path, at_sec: float = COVER_AT_SEC) -> None:
    """提取视频第 at_sec 秒的帧作为封面（视频首页为黑屏，取第5秒画面）。"""
    cover.parent.mkdir(parents=True, exist_ok=True)
    res = subprocess.run(
        ["ffmpeg", "-y", "-ss", f"{at_sec}", "-i", str(video), "-frames:v", "1", str(cover)],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    if res.returncode != 0 or not cover.exists():
        raise SystemExit(f"封面（视频第{at_sec}秒帧）提取失败: {res.stderr[-400:]}")


def _write_github_output(pairs: dict[str, str]) -> None:
    gh = os.environ.get("GITHUB_OUTPUT")
    if not gh:
        return
    with open(gh, "a", encoding="utf-8") as f:
        for k, v in pairs.items():
            f.write(f"{k}={v}\n")


def main() -> int:
    setup_stdio()
    ap = argparse.ArgumentParser(description="B站上传前置准备")
    ap.add_argument("--date", required=True)
    ap.add_argument("--title", default="")
    ap.add_argument("--video-key", default="")
    ap.add_argument("--cookies-key", default=DEFAULT_COOKIES_KEY)
    ap.add_argument("--out-dir", default="")
    ap.add_argument("--desc", default="", help="手动指定简介（跳过 LLM 总结）")
    args = ap.parse_args()

    date = normalize_date(args.date)
    out_dir = Path(args.out_dir) if args.out_dir else Path("bili_work") / date
    out_dir.mkdir(parents=True, exist_ok=True)
    title = args.title.strip() or title_from_date(date)
    video_key = args.video_key.strip() or f"combine/{date}/a_share_recap.mp4"

    video_path = out_dir / "video.mp4"
    if not _download(video_key, video_path):
        raise SystemExit(f"R2 缺少视频: {video_key}")
    print(f"[bili] 视频已下载: {video_path} ({video_path.stat().st_size}B)", flush=True)

    cookies_path = out_dir / ".bili_cookies.json"
    if not _download(args.cookies_key, cookies_path):
        raise SystemExit(f"R2 缺少 B站 Cookie: {args.cookies_key}（请参考 one_minute_recap 导出并上传）")
    print(f"[bili] Cookie 已下载: {cookies_path}", flush=True)

    cover_path = out_dir / "cover.png"
    extract_cover_frame(video_path, cover_path)
    print(f"[bili] 封面（视频第{COVER_AT_SEC}秒帧）: {cover_path} ({cover_path.stat().st_size}B)", flush=True)

    if args.desc.strip():
        desc = args.desc.strip()
        if DISCLAIMER not in desc:
            desc = desc.rstrip() + "\n\n" + DISCLAIMER
    else:
        article_md = _get_text(f"combine/{date}/article.md")
        if not article_md:
            article_md = _get_text(f"combine/{date}/article.txt")
        desc = llm_summary(title, article_md)
    desc_path = out_dir / "desc.txt"
    desc_path.write_text(desc, encoding="utf-8")
    print(f"[bili] 标题: {title}\n[bili] 简介（{len(desc)}字）:\n{desc}", flush=True)

    meta = {
        "date": date,
        "title": title,
        "video_key": video_key,
        "video_path": str(video_path.resolve()),
        "cover_path": str(cover_path.resolve()),
        "cookies_path": str(cookies_path.resolve()),
        "desc_file": str(desc_path.resolve()),
        "desc": desc,
        "tags": DEFAULT_TAGS,
    }
    (out_dir / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    _write_github_output({
        "title": title,
        "video_path": meta["video_path"],
        "cover_path": meta["cover_path"],
        "cookies_path": meta["cookies_path"],
        "desc_file": meta["desc_file"],
    })
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
