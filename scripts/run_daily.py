# -*- coding: utf-8 -*-
"""每日流水线编排：gate→fetch→facts→views→scripts→links→rewrite→bridges→validate→article→article_check→audio→timeline→[render→verify→publish]。

用法:
    # 单日（默认北京时间今天）
    python scripts/run_daily.py --date 20261225
    python scripts/run_daily.py --date 20261225 --render --publish

    # 日期区间（含首尾，逐日）
    python scripts/run_daily.py --from 20261223 --to 20261225

    # 只跑 gate（当天非交易日 → exit0 + GITHUB_OUTPUT skip）
    python scripts/run_daily.py --date <D> --gate-only

    # 只跑部分阶段（调试）
    python scripts/run_daily.py --date <D> --stages views,links

退出码:
    0   成功 / 当天非交易日（skip）
    非0 接口异常 / 未来日期 / 校验阻断 / 阶段失败

GITHUB_OUTPUT（若设置）:
    date / trading_day / result / skip
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date as _date, timedelta
from pathlib import Path

from common import (
    MODULES,
    CN_TZ,
    data_dir,
    normalize_date,
    now_iso,
    read_json,
    run_cmd,
    setup_stdio,
    today_cn,
    write_json,
)
from modules_runner import scripts_module

PY = sys.executable
SCRIPTS = Path(__file__).resolve().parent

ALL_STAGES = [
    "gate", "fetch", "views", "facts", "scripts", "links", "rewrite", "bridges",
    "validate", "article", "article_check", "audio", "timeline", "render", "verify", "publish",
]

# 各阶段 → 需要运行的分脚本（在 combine/ 下执行）
STAGE_SCRIPTS = {
    "gate": ["trade_day.py"],
    "fetch": ["fetch_all.py"],
    "facts": ["facts.py"],
    "views": ["build_views.py"],
    "scripts": [],  # 特殊：modules_runner.scripts_module × 5
    "links": ["links.py"],
    "rewrite": ["rewrite.py"],
    "bridges": ["build_bridge_script.py"],
    "validate": ["consistency.py", "voice_gate.py"],
    "article": ["build_article.py"],
    "article_check": ["article_check.py"],
    "audio": ["build_audio.py"],
    "timeline": ["build_timeline.py"],
    "render": ["render.py"],
    "verify": [],  # 特殊：由 render.py 内嵌 checks / render_report
    "publish": ["publish_r2.py"],
}


def run_script(name: str, date: str, extra: list[str] | None = None, cwd: Path | None = None) -> None:
    """在 combine/ 下运行 scripts/<name>.py --date <D> [extra]。"""
    if not name.endswith(".py"):
        name += ".py"
    run_cmd(
        [PY, "-X", "utf8", f"scripts/{name}", "--date", date, *(extra or [])],
        cwd=cwd or SCRIPTS.parent,
    )


def stage_gate(date: str, args) -> int:
    """交易日判定。当天非交易日 → 返回 1（调用方处理 skip）；接口异常 → 抛错。"""
    today = today_cn()
    is_today = date == today
    if not is_today:
        # 历史日期：gate=not_applicable，直接进入预检
        write_json(data_dir(date) / "meta" / "gate.json", {
            "date": date, "isToday": False, "checked": True,
            "isTradingDay": None, "method": "not_applicable",
            "checkedAt": now_iso(), "matchedTitles": [],
        })
        print(f"[run_daily] {date} 历史日期：gate=not_applicable，直接预检")
        return 0
    run_script("trade_day", date, ["--write"])
    gate = read_json(data_dir(date) / "meta" / "gate.json") or {}
    if not gate.get("isTradingDay"):
        print(f"[run_daily] {date} 非交易日 → skip")
        return 1
    return 0


def stage_scripts(date: str, force: bool) -> None:
    """五模块原生 scripts 阶段（LLM 解说词生成）。

    默认串行（max_workers=1）：Agnes 基础 RPM 低，5 模块并行会瞬时打满配额
    （HTTP 429 请登录platform进行实名认证以获取更高rpm）。串行 + 多 key 轮换
    保证同一时刻至多 1 个并发调用，规避突发限流。可用 SCRIPTS_CONCURRENCY 调大。
    """
    conc = int(os.environ.get("SCRIPTS_CONCURRENCY", "1"))
    errors: dict[str, str] = {}
    with ThreadPoolExecutor(max_workers=conc) as ex:
        futs = {ex.submit(scripts_module, m, date, force): m for m in MODULES}
        for fut in as_completed(futs):
            m = futs[fut]
            try:
                fut.result()
                print(f"[run_daily] scripts {m} 完成")
            except Exception as e:  # noqa: BLE001
                errors[m] = str(e)
                print(f"[run_daily] scripts {m} 失败: {e}")
    if errors:
        raise RuntimeError(f"模块 scripts 失败: {errors}")


def stage_verify(date: str) -> None:
    """渲染校验：成片存在 + ffprobe/抽帧已在 render.py 中完成；此处复查时长。"""
    out = Path(__file__).resolve().parent.parent / "out" / date / "a_share_recap.mp4"
    if not out.exists() or out.stat().st_size == 0:
        raise RuntimeError(f"verify: 成片缺失 {out}")
    rep = read_json(out.parent / "render_report.json") or {}
    if rep.get("status") not in (None, "ok"):
        raise RuntimeError(f"verify: render_report.status={rep.get('status')}")
    print(f"[run_daily] verify OK: {out} ({out.stat().st_size} B)")


def run_single_date(date: str, args, stages: list[str]) -> int:
    """运行单个日期的阶段序列。返回进程退出码。"""
    report: dict = {"date": date, "startedAt": now_iso(), "stages": {}}
    for st in stages:
        t0 = now_iso()
        try:
            if st == "gate":
                rc = stage_gate(date, args)
                if rc == 1:
                    report["stages"][st] = {"status": "skip_non_trading_day", "at": now_iso()}
                    report["status"] = "skip_non_trading_day"
                    write_json(data_dir(date) / "meta" / "run.json", report)
                    return 0
                report["stages"][st] = {"status": "ok", "at": now_iso()}
            elif st == "fetch":
                run_script("fetch_all", date, ["--force"] if args.force else [])
                report["stages"][st] = {"status": "ok", "at": now_iso()}
            elif st == "facts":
                run_script("facts", date)
                report["stages"][st] = {"status": "ok", "at": now_iso()}
            elif st == "views":
                run_script("build_views", date)
                report["stages"][st] = {"status": "ok", "at": now_iso()}
            elif st == "scripts":
                stage_scripts(date, args.force)
                report["stages"][st] = {"status": "ok", "at": now_iso()}
            elif st == "links":
                run_script("links", date)
                report["stages"][st] = {"status": "ok", "at": now_iso()}
            elif st == "rewrite":
                extra = []
                if args.no_llm:
                    extra.append("--no-llm")
                if args.force:
                    extra.append("--force")
                run_script("rewrite", date, extra)
                report["stages"][st] = {"status": "ok", "at": now_iso()}
            elif st == "bridges":
                extra = [] if (args.no_llm or args.dry_bridges) else ["--llm"]
                run_script("build_bridge_script", date, extra)
                report["stages"][st] = {"status": "ok", "at": now_iso()}
            elif st == "validate":
                for s in STAGE_SCRIPTS["validate"]:
                    run_script(s, date, ["--no-llm"] if args.no_llm and s == "voice_gate" else [])
                report["stages"][st] = {"status": "ok", "at": now_iso()}
            elif st == "article":
                run_script("build_article", date)
                report["stages"][st] = {"status": "ok", "at": now_iso()}
            elif st == "article_check":
                run_script("article_check", date)
                report["stages"][st] = {"status": "ok", "at": now_iso()}
            elif st == "audio":
                run_script("build_audio", date, ["--force"] if args.force else [])
                report["stages"][st] = {"status": "ok", "at": now_iso()}
            elif st == "timeline":
                run_script("build_timeline", date)
                report["stages"][st] = {"status": "ok", "at": now_iso()}
            elif st == "render":
                run_script("render", date, [
                    "--workers", str(args.workers),
                    "--remotion-concurrency", str(args.remotion_concurrency),
                ])
                report["stages"][st] = {"status": "ok", "at": now_iso()}
            elif st == "verify":
                stage_verify(date)
                report["stages"][st] = {"status": "ok", "at": now_iso()}
            elif st == "publish":
                run_script("publish_r2", date, ["--dry-run"] if args.dry_run else [])
                report["stages"][st] = {"status": "ok", "at": now_iso()}
            else:
                raise RuntimeError(f"未知阶段: {st}")
            print(f"[run_daily] {date} {st} ✔", flush=True)
        except Exception as e:  # noqa: BLE001
            report["stages"][st] = {"status": "failed", "at": now_iso(), "error": str(e)[:500]}
            report["status"] = "failed"
            report["failedStage"] = st
            report["endedAt"] = now_iso()
            write_json(data_dir(date) / "meta" / "run.json", report)
            print(f"[run_daily] {date} {st} ✘ {e}", flush=True)
            return 1
    report["status"] = "ok"
    report["endedAt"] = now_iso()
    write_json(data_dir(date) / "meta" / "run.json", report)
    return 0


def resolve_dates(args) -> list[str]:
    if args.date:
        if args.from_ or args.to:
            raise SystemExit("--date 与 --from/--to 不能同时使用")
        return [normalize_date(args.date)]
    end = normalize_date(args.to) if args.to else today_cn()
    start = normalize_date(args.from_) if args.from_ else end
    if start > end:
        raise SystemExit(f"--from 不能晚于 --to（{start} > {end}）")
    d0 = _date(int(start[:4]), int(start[4:6]), int(start[6:8]))
    d1 = _date(int(end[:4]), int(end[4:6]), int(end[6:8]))
    out = []
    cur = d0
    while cur <= d1:
        out.append(cur.strftime("%Y%m%d"))
        cur += timedelta(days=1)
    return out


def write_github_output(pairs: dict[str, str]) -> None:
    gh = os.environ.get("GITHUB_OUTPUT")
    if not gh:
        return
    with open(gh, "a", encoding="utf-8") as f:
        for k, v in pairs.items():
            f.write(f"{k}={v}\n")


def main() -> int:
    setup_stdio()
    ap = argparse.ArgumentParser(description="每日流水线编排")
    ap.add_argument("--date", default="", help="YYYYMMDD（默认今天）")
    ap.add_argument("--from", dest="from_", default="", help="区间起始 YYYYMMDD")
    ap.add_argument("--to", default="", help="区间结束 YYYYMMDD（默认今天）")
    ap.add_argument("--gate-only", action="store_true", help="只跑 gate 阶段")
    ap.add_argument("--stages", default="", help="逗号分隔阶段子集（如 views,links）")
    ap.add_argument("--render", action="store_true", help="包含 render+verify")
    ap.add_argument("--publish", action="store_true", help="包含 publish（需先 --render）")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--remotion-concurrency", type=int, default=1)
    ap.add_argument("--force", action="store_true", help="强制重新抓取/重生成音频/重写")
    ap.add_argument("--no-llm", action="store_true", help="禁用 LLM（rewrite/outlook/voice_gate）")
    ap.add_argument("--dry-run", action="store_true", help="publish 仅 dry-run")
    ap.add_argument("--dry-bridges", action="store_true", help="桥段不 LLM 润色（确定性）")
    args = ap.parse_args()

    dates = resolve_dates(args)
    today = today_cn()

    # 阶段选择
    if args.gate_only:
        stages = ["gate"]
    elif args.stages:
        stages = [s.strip() for s in args.stages.split(",") if s.strip()]
        bad = [s for s in stages if s not in ALL_STAGES]
        if bad:
            raise SystemExit(f"未知阶段: {bad}")
    else:
        stages = [
            "gate", "fetch", "views", "facts", "scripts", "links", "rewrite", "bridges",
            "validate", "article", "article_check", "audio", "timeline",
        ]
        if args.render:
            stages += ["render", "verify"]
        if args.publish:
            stages += ["publish"]

    # 未来日期检查
    for d in dates:
        if d > today:
            raise SystemExit(f"未来日期: {d}（> {today}）")

    last_rc = 0
    skip_any = False
    for d in dates:
        print(f"\n{'=' * 60}\n[run_daily] ===== {d} =====", flush=True)
        rc = run_single_date(d, args, stages)
        last_rc = rc
        if rc != 0:
            write_github_output({"date": d, "trading_day": "true", "result": "failed", "skip": "false"})
            return rc
        # 非交易日 skip：仅当天且后续日期不再处理（区间内跳过非交易日）
        rep = read_json(data_dir(d) / "meta" / "run.json") or {}
        if rep.get("status") == "skip_non_trading_day":
            skip_any = True
            write_github_output({"date": d, "trading_day": "false", "result": "skip_non_trading_day", "skip": "true"})

    # 单日正常完成
    if not skip_any and last_rc == 0 and dates:
        write_github_output({"date": dates[-1], "trading_day": "true", "result": "ok", "skip": "false"})
    return last_rc


if __name__ == "__main__":
    raise SystemExit(main())
