# -*- coding: utf-8 -*-
"""调试用：给已有 prep 资产的 card_00 补 metrics（确定性，无 LLM）。

背景：20261229 的 prep 资产在 opening_metrics 落地前生成，cards.json /
video_props.json 里的 card_00 缺 metrics。此脚本从 facts.json 计算 metrics，
就地写入 data/<date>/combined/cards.json 与 public/data/<date>/video_props.json，
使调试渲染能立即看到新的数字卡片开场，无需重跑 LLM/TTS 管线。

生产路径（build_bridge_script.py）已直接生成 metrics，此脚本仅用于调试复用旧 prep。

用法:
    python scripts/patch_opening_metrics.py --date 20261229
"""
from __future__ import annotations

import argparse

from build_bridge_script import opening_metrics
from common import data_dir, normalize_date, now_iso, public_dir, read_json, setup_stdio, write_json


def patch_video_props(date: str, metrics: dict) -> int:
    props_path = public_dir(date) / "video_props.json"
    props = read_json(props_path)
    if not props:
        print(f"[patch] 无 {props_path}，跳过")
        return 0
    n = 0
    for seg in props.get("segments", []):
        if seg.get("cardKey") == "card_00":
            seg["metrics"] = metrics
            n += 1
    for c in props.get("cards", []):
        if c.get("cardKey") == "card_00":
            c["metrics"] = metrics
            n += 1
    write_json(props_path, props)
    print(f"[patch] video_props.json card_00 metrics 注入（{n} 处）")
    return 0


def patch_cards_json(date: str, metrics: dict) -> int:
    path = data_dir(date) / "combined" / "cards.json"
    cards = read_json(path)
    if not cards:
        print(f"[patch] 无 {path}，跳过")
        return 0
    n = 0
    for c in cards.get("cards", []):
        if c.get("cardKey") == "card_00":
            c["metrics"] = metrics
            n += 1
    cards["generatedAt"] = now_iso()
    write_json(path, cards)
    print(f"[patch] cards.json card_00 metrics 注入（{n} 处）")
    return 0


def main() -> int:
    setup_stdio()
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    args = ap.parse_args()
    date = normalize_date(args.date)
    facts = read_json(data_dir(date) / "facts.json")
    if not facts:
        print(f"[patch] 缺 facts.json（{data_dir(date)}），无法计算 metrics")
        return 1
    metrics = opening_metrics(facts)
    print(f"[patch] metrics: {metrics}")
    patch_cards_json(date, metrics)
    patch_video_props(date, metrics)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
