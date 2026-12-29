# -*- coding: utf-8 -*-
"""文字版闸门（A1–A4）。

用法:
    python scripts/article_check.py --date 20261225

A1 无投资建议/预测词（禁用词）；
A2 关键事实（指数/收盘/支撑压力/龙虎榜第一名）出现；
A3 结构完整（五章 + 数据附表 + 免责声明）；
A4 书面化（无口语词：各位好/大家好/哈/呢/吧/然后/其实/这个）。

任一 fail → 非 0 退出。输出 data/<date>/article_report.json。
"""
from __future__ import annotations

import argparse
import re

from common import MODULES, MODULE_CN, data_dir, normalize_date, now_iso, read_json, setup_stdio, write_json

FORBIDDEN = (
    "明日", "有望", "或将", "建议", "可博弈", "可关注", "需回避", "可介入",
    "逢低", "低吸", "止损", "布局", "配置", "建仓", "加仓", "减仓",
    "操作建议", "策略建议", "建议买入", "建议卖出",
)
COLLOQUIAL = ("各位好", "大家好", "这里是", "哈喽", "然后", "其实", "这个",
              "的话", "就是说", "基本上", "是不是", "呢", "吧", "哈", "挺", "那")


def check(date: str) -> dict:
    date = normalize_date(date)
    p = data_dir(date) / "article.md"
    if not p.exists():
        raise SystemExit("article.md 缺失，请先运行 build_article.py")
    article = p.read_text(encoding="utf-8-sig")
    facts = read_json(data_dir(date) / "facts.json") or {}
    checks: list[dict] = []

    def add(code, name, ok, detail):
        checks.append({"code": code, "name": name, "ok": bool(ok), "detail": detail})

    # A1 禁用词（免责声明中的「不构成任何投资建议」为合法表述，先剔除再查）
    probe = article.replace("不构成任何投资建议", "").replace("投资建议", "")
    hit = [w for w in FORBIDDEN if w in probe]
    add("A1", "无投资建议/预测词", not hit, f"命中 {hit or '无'}")

    # A2 关键事实
    sh = (facts.get("index") or {}).get("sh") or {}
    close = facts.get("close") or {}
    lv = facts.get("levels") or {}
    lhb = facts.get("lhb") or {}
    miss = []
    if sh.get("close") and f"{sh['close']:.2f}" not in article:
        miss.append("指数收盘")
    if close.get("limitUp") is not None and str(close["limitUp"]) not in article:
        miss.append("涨停")
    if close.get("limitDown") is not None and str(close["limitDown"]) not in article:
        miss.append("跌停")
    if lv.get("supportText") and lv["supportText"][:4] not in article:
        miss.append("支撑")
    nb = (lhb.get("topNetBuy") or [])
    if nb and nb[0].get("name") and nb[0]["name"] not in article:
        miss.append("龙虎榜净买第一")
    add("A2", "关键事实出现", not miss, f"缺失 {miss or '无'}")

    # A3 结构完整
    missing_struct = []
    for m in MODULES:
        if MODULE_CN[m] not in article:
            missing_struct.append(MODULE_CN[m])
    if "数据附表" not in article:
        missing_struct.append("数据附表")
    if "免责声明" not in article or "不构成任何投资建议" not in article:
        missing_struct.append("免责声明")
    add("A3", "结构完整（五章+附表+免责声明）", not missing_struct,
        f"缺失 {missing_struct or '无'}")

    # A4 书面化
    coll = [w for w in COLLOQUIAL if w in article]
    add("A4", "书面化（无口语词）", not coll, f"命中 {coll or '无'}")

    ok = all(c["ok"] for c in checks)
    report = {"date": date, "generatedAt": now_iso(), "ok": ok, "checks": checks}
    write_json(data_dir(date) / "article_report.json", report)
    return report


def main() -> int:
    setup_stdio()
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    args = ap.parse_args()
    date = normalize_date(args.date)
    report = check(date)
    for c in report["checks"]:
        print(f"  [{'PASS' if c['ok'] else 'FAIL'}] {c['code']} {c['name']}: {c['detail'][:120]}")
    print(f"[article-check] {'通过' if report['ok'] else '存在阻断'} ({len(report['checks'])} 项)")
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
