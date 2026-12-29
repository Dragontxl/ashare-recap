# -*- coding: utf-8 -*-
"""自绘上证指数 分时线 + 日K线 图表 PNG（暖色暗底，A股涨红跌绿）。

数据源：data/<date>/market/index_sh000001_{trends,kline}.json（fetch_market.py，新浪真实行情）。
输出：public/data/<date>/charts/intraday.png、kline.png。

用法: python scripts/make_charts.py --date 20261225
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from matplotlib import font_manager  # noqa: E402

from common import data_dir, normalize_date, public_dir, read_json, setup_stdio  # noqa: E402

# 暖色暗底 + 橙金高亮 + A股涨红跌绿
DARK = "#1a0d07"
CARD = "#241209"
TEXT = "#fdf0e3"
MUTED = "#c9a68a"
GRID = "#4a2a17"
ACCENT = "#fb923c"
UP = "#ef4444"    # 涨
DOWN = "#22c55e"  # 跌


def setup_font() -> None:
    cands = ["Microsoft YaHei", "SimHei", "DengXian", "Noto Sans CJK SC"]
    avail = {f.name for f in font_manager.fontManager.ttflist}
    for c in cands:
        if c in avail:
            plt.rcParams["font.family"] = c
            break
    plt.rcParams["axes.unicode_minus"] = False


def style_ax(ax) -> None:
    ax.set_facecolor(CARD)
    ax.grid(True, color=GRID, lw=0.6, alpha=0.6)
    ax.set_axisbelow(True)
    for sp in ax.spines.values():
        sp.set_color(GRID)
    ax.tick_params(colors=MUTED, labelsize=10)


def parse_levels(text: str) -> list[float]:
    """从「3555 / 3520-3530」提取全部点位数字 → [3555.0, 3520.0, 3530.0]。"""
    if not text:
        return []
    return [float(x) for x in re.findall(r"\d+(?:\.\d+)?", text) if float(x) > 0]


def draw_sr(ax, text: str, color: str, prefix: str, x_label: float) -> None:
    """画支撑/压力虚线并标注数字（右侧留白区，避免压住K线）。"""
    nums = parse_levels(text)
    if not nums:
        return
    for n in nums:
        ax.axhline(n, color=color, ls="--", lw=1.7, alpha=0.92, zorder=4)
        ax.text(x_label, n, f"{prefix} {n:.0f}", color=color, fontsize=13,
                fontweight="bold", va="center", ha="left", zorder=6,
                bbox=dict(boxstyle="round,pad=0.25", fc=DARK, ec=color, lw=0.8, alpha=0.95))
    if "-" in text and len(nums) >= 2:
        ax.axhspan(min(nums), max(nums), color=color, alpha=0.07, zorder=1)


def plot_intraday(trends: list[dict], meta: dict, out: Path) -> None:
    times = [p["time"] for p in trends]
    prices = [p["price"] for p in trends]
    prev = meta.get("prev_close")
    xs = np.arange(len(prices))
    down = prices[-1] < prev
    color = DOWN if down else UP

    fig, ax = plt.subplots(figsize=(10.2, 5.4))
    fig.patch.set_facecolor(DARK)
    style_ax(ax)
    ax.fill_between(xs, prices, prev, color=color, alpha=0.10)
    ax.plot(xs, prices, color=color, lw=2.4)
    ax.axhline(prev, color=MUTED, ls="--", lw=1.3)
    ax.text(1, prev, f"昨收 {prev:.2f}", color=MUTED, fontsize=12, va="bottom")

    hi_i = int(np.argmax(prices)); lo_i = int(np.argmin(prices))
    ax.scatter([hi_i], [prices[hi_i]], color=UP, s=50, zorder=5)
    ax.annotate(f"最高 {prices[hi_i]:.2f} {times[hi_i]}", (hi_i, prices[hi_i]),
                xytext=(-150, 20), textcoords="offset points", color=UP,
                fontsize=12, fontweight="bold",
                arrowprops=dict(arrowstyle="->", color=UP, lw=1.3))
    ax.scatter([lo_i], [prices[lo_i]], color=ACCENT, s=50, zorder=5)
    ax.annotate(f"最低 {prices[lo_i]:.2f} {times[lo_i]}", (lo_i, prices[lo_i]),
                xytext=(-120, -48), textcoords="offset points", color=ACCENT,
                fontsize=12, fontweight="bold",
                arrowprops=dict(arrowstyle="->", color=ACCENT, lw=1.3))
    ax.scatter([len(prices) - 1], [prices[-1]], color=TEXT, s=48, zorder=5)
    chg = (prices[-1] / prev - 1) * 100 if prev else 0
    ax.annotate(f"收盘 {prices[-1]:.2f} {chg:+.2f}%", (len(prices) - 1, prices[-1]),
                xytext=(-20, -48), textcoords="offset points", color=TEXT,
                fontsize=12, fontweight="bold",
                arrowprops=dict(arrowstyle="->", color=TEXT, lw=1.3))

    ticks = [i for i, t in enumerate(times) if t in ("09:31", "10:30", "11:30", "13:00", "14:00", "15:00")]
    if ticks:
        ax.set_xticks(ticks)
        ax.set_xticklabels([times[i] for i in ticks])
    ax.set_xlim(0, len(prices) - 1)
    ax.set_ylabel("指数点位", color=MUTED, fontsize=13)
    ax.tick_params(colors=MUTED, labelsize=12)
    ax.set_title(f"上证指数 · {meta.get('trade_date','')[4:6]}月{meta.get('trade_date','')[6:8]}日分时走势",
                 color=TEXT, fontsize=17, fontweight="bold", pad=14)
    ax.text(0.5, -0.14, "数据来源：新浪财经 · 单位：点", transform=ax.transAxes,
            ha="center", color="#8a6a52", fontsize=11)
    fig.tight_layout(rect=(0, 0.04, 1, 1))
    fig.savefig(out, dpi=140, facecolor=DARK, bbox_inches="tight")
    plt.close(fig)
    print(f"[charts] 分时 → {out}")


def plot_kline(rows: list[dict], meta: dict, out: Path, n: int = 15,
               sr: dict | None = None) -> None:
    rows = rows[-n:]
    sr = sr or {}
    fig, (ax, ax2) = plt.subplots(2, 1, figsize=(10.2, 6.4), sharex=True,
                                  gridspec_kw={"height_ratios": [3, 1]})
    fig.patch.set_facecolor(DARK)
    for a in (ax, ax2):
        style_ax(a)
    xs = np.arange(len(rows))
    for i, r in enumerate(rows):
        c = UP if r["close"] >= r["open"] else DOWN
        ax.plot([i, i], [r["low"], r["high"]], color=c, lw=1.5, zorder=2)
        y0, y1 = min(r["open"], r["close"]), max(r["open"], r["close"])
        ax.add_patch(plt.Rectangle((i - 0.32, y0), 0.64, max(y1 - y0, 0.4),
                                   facecolor=c, edgecolor=c, lw=1, zorder=3))
        ax2.bar(i, r["volume"] / 1e8, color=c, alpha=0.7, width=0.64)
    last = rows[-1]; li = len(rows) - 1
    chg = meta.get("change_pct", 0)
    ax.annotate(f"{last['date'][5:]} 收{last['close']:.2f} {chg:+.2f}%",
                xy=(li, last["low"]), xytext=(li - 5.5, last["close"] + 12),
                color=ACCENT, fontsize=12, fontweight="bold",
                arrowprops=dict(arrowstyle="->", color=ACCENT, lw=1.3))

    # 支撑/压力虚线 + 数字标注（右侧留白区）
    n_candles = len(rows)
    x_label = n_candles - 0.4 + 0.18
    draw_sr(ax, sr.get("support", ""), DOWN, "支撑", x_label)
    draw_sr(ax, sr.get("resistance", ""), UP, "压力", x_label)

    # 纵轴范围纳入支撑/压力，避免虚线超出视图
    lows = [r["low"] for r in rows]; highs = [r["high"] for r in rows]
    all_levels = parse_levels(sr.get("support", "")) + parse_levels(sr.get("resistance", ""))
    lo_b = min(lows + all_levels) if all_levels else min(lows)
    hi_b = max(highs + all_levels) if all_levels else max(highs)
    ax.set_ylim(lo_b - 14, hi_b + 14)
    ax.set_xlim(-0.6, n_candles - 0.4 + 2.4)

    ax.set_title(f"上证指数 · 近{len(rows)}日日K线", color=TEXT, fontsize=17,
                 fontweight="bold", pad=14)
    ax.set_ylabel("点位", color=MUTED, fontsize=12)
    ax.tick_params(colors=MUTED, labelsize=12)
    ax2.set_ylabel("成交量", color=MUTED, fontsize=11)
    ax2.tick_params(colors=MUTED, labelsize=11)
    ax2.set_xticks(xs[::3])
    ax2.set_xticklabels([r["date"][5:] for r in rows][::3], rotation=40, ha="right")
    fig.text(0.5, 0.012, "数据来源：新浪财经 · 前复权 · 单位：点", ha="center",
             color="#8a6a52", fontsize=11)
    fig.tight_layout(rect=(0, 0.04, 1, 1))
    fig.savefig(out, dpi=140, facecolor=DARK, bbox_inches="tight")
    plt.close(fig)
    print(f"[charts] 日K → {out}")


def main() -> int:
    setup_stdio()
    setup_font()
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    args = ap.parse_args()
    date = normalize_date(args.date)
    d = data_dir(date)
    charts = public_dir(date) / "charts"
    charts.mkdir(parents=True, exist_ok=True)

    meta = read_json(d / "market" / "market_meta.json")
    kline = (read_json(d / "market" / "sh000001_kline.json") or {}).get("kline") or []
    trends = (read_json(d / "market" / "sh000001_trends.json") or {}).get("trends") or []
    views = read_json(d / "views.json") if (d / "views.json").exists() else {}
    idx = views.get("index") or {}

    if not trends:
        raise SystemExit("[charts] 缺少分时数据，请先运行 fetch_market.py")
    plot_intraday(trends, meta, charts / "intraday.png")
    if len(kline) < 5:
        raise SystemExit("[charts] 缺少日K数据，请先运行 fetch_market.py")
    sr = {
        "support": idx.get("support") or "3555 / 3520-3530",
        "resistance": idx.get("resistance") or "3585-3600",
    }
    plot_kline(kline, meta, charts / "kline.png", sr=sr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
