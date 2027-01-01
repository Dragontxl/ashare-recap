# -*- coding: utf-8 -*-
"""文字版成稿：书面语、与成片内容基本相同 + 数据附表 + 免责声明。

用法:
    python scripts/build_article.py --date 20261225

产出:
    data/<date>/article.md / article.txt / article.html
    及 public/data/<date>/article.md（发布用，与视频同源）

文字版规则（与方案 6.5 一致）：
  - 书面语：去掉口语词（各位好/大家好/这里是/哈/呢/吧/然后/其实/这个）；
  - 事实与成片一致（取自 facts.json canonical）；
  - 附数据表（指数/收盘/竞价/龙虎榜/支撑压力）与免责声明；
  - 无投资建议/预测措辞（A1 校验）。
"""
from __future__ import annotations

import argparse
import html
import re

from common import (
    MODULES,
    MODULE_CN,
    data_dir,
    date_cn,
    normalize_date,
    now_iso,
    public_dir,
    read_json,
    setup_stdio,
    write_json,
)

COLLOQUIAL = ("各位好", "大家好", "这里是", "哈喽", "然后", "其实", "这个", "的话",
              "就是说", "基本上", "是不是", "呢", "吧", "哈", "挺", "那")

DISCLAIMER = (
    "以上内容仅为对当日公开市场信息与行情的客观复盘整理，不构成任何投资建议。"
    "市场有风险，投资需谨慎。"
)


def to_written(text: str) -> str:
    """narration → 书面语段。"""
    s = (text or "").strip()
    for w in COLLOQUIAL:
        s = s.replace(w, "")
    # 去除「X月X日的A股复盘」开头口语
    s = re.sub(r"^[。，、\s]+", "", s)
    if not s.endswith(("。", "！", "？", "；")):
        s += "。"
    return s


def _fmt(v, nd=2):
    try:
        return f"{float(v):.{nd}f}"
    except (TypeError, ValueError):
        return str(v)


def seg_text(sec) -> str:
    if isinstance(sec, dict):
        v = sec.get("narration") or sec.get("text") or ""
        return v if isinstance(v, str) else ""
    return ""


def build(date: str) -> dict:
    date = normalize_date(date)
    facts = read_json(data_dir(date) / "facts.json")
    if not facts:
        raise SystemExit("facts.json 缺失")
    sh = (facts.get("index") or {}).get("sh") or {}
    close = facts.get("close") or {}
    auc = facts.get("auction") or {}
    lhb = facts.get("lhb") or {}
    lv = facts.get("levels") or {}
    chg = sh.get("change") or 0
    chgword = "上涨" if chg >= 0 else "下跌"

    md: list[str] = []
    md.append(f"# {date_cn(date)} A 股复盘")
    md.append("")
    md.append(
        f"> 上证指数收于 {_fmt(sh.get('close'))} 点，{chgword}{_fmt(abs(chg))} 点（{abs(sh.get('changePct'))}%）；"
        f"盘中最高 {_fmt(sh.get('high'))} 点、最低 {_fmt(sh.get('low'))} 点；"
        f"全市场上涨 {close.get('up')} 家，涨停 {close.get('limitUp')} 家、跌停 {close.get('limitDown')} 家，"
        f"炸板率 {close.get('brokenRate')}%，成交额 {close.get('amountText')}。"
    )
    md.append("")

    # 开场卡 → 总览段
    cards = (read_json(data_dir(date) / "combined" / "cards.json") or {}).get("cards", [])
    if cards:
        md.append("## 今日总览")
        md.append("")
        md.append(to_written(cards[0]["narration"]))
        md.append("")

    # 五章
    for m in MODULES:
        sp = read_json(module_path(m, date))
        if not sp:
            continue
        md.append(f"## {MODULE_CN.get(m, m)}")
        md.append("")
        # 桥段前导（过渡卡已全部去掉，保留兼容逻辑）
        bridge_key = f"card_{MODULES.index(m):02d}"
        for c in cards:
            if c["cardKey"] == bridge_key and m != "pqjy":
                md.append(f"### {c['title']}")
                md.append("")
                md.append(to_written(c["narration"]))
                md.append("")
        opening = sp.get("opening")
        if isinstance(opening, dict) and opening.get("text"):
            md.append("### " + (opening.get("title") or "总览"))
            md.append("")
            md.append(to_written(opening["text"]))
            md.append("")
        for sec in sp.get("sections") or []:
            if not isinstance(sec, dict):
                continue
            title = sec.get("title", "")
            nar = seg_text(sec)
            if not nar:
                continue
            md.append(f"### {title}")
            md.append("")
            md.append(to_written(nar))
            md.append("")
        closing = sp.get("closing")
        if isinstance(closing, str) and closing.strip():
            md.append("### 收尾")
            md.append("")
            md.append(to_written(closing))
            md.append("")

    # 数据附表
    md.append("## 数据附表")
    md.append("")
    md.append("| 项目 | 数值 |")
    md.append("|---|---|")
    md.append(f"| 上证开盘 | {_fmt(sh.get('open'))} 点 |")
    md.append(f"| 上证最高 | {_fmt(sh.get('high'))} 点 |")
    md.append(f"| 上证最低 | {_fmt(sh.get('low'))} 点 |")
    md.append(f"| 上证收盘 | {_fmt(sh.get('close'))} 点 |")
    md.append(f"| 涨跌幅 | {abs(sh.get('changePct'))}% |")
    md.append(f"| 上涨/下跌 | {close.get('up')} / — 家 |")
    md.append(f"| 涨停/跌停 | {close.get('limitUp')} / {close.get('limitDown')} 家 |")
    md.append(f"| 炸板率 | {close.get('brokenRate')}% |")
    md.append(f"| 成交额 | {close.get('amountText')} |")
    md.append(f"| 竞价涨停/跌停 | {auc.get('limitUpCount')} / {auc.get('limitDownCount')} 家 |")
    md.append(f"| 支撑 | {lv.get('supportText') or lv.get('support')} |")
    md.append(f"| 压力 | {lv.get('resistanceText') or lv.get('resistance')} |")
    nb = (lhb.get("topNetBuy") or [])
    ns = (lhb.get("topNetSell") or [])
    if nb:
        md.append(f"| 龙虎榜净买入居前 | {nb[0]['name']} |")
    if ns:
        md.append(f"| 龙虎榜净卖出居前 | {ns[0]['name']} |")
    md.append("")

    md.append("---")
    md.append("")
    md.append("## 免责声明")
    md.append("")
    md.append(DISCLAIMER)
    md.append("")

    md_text = "\n".join(md)
    txt_text = re.sub(r"\n{3,}", "\n\n", re.sub(r"[#>*`|]", "", md_text))

    def _md_to_html(x: str) -> str:
        if x.startswith("### "):
            return f"<h3>{html.escape(x.lstrip('# '))}</h3>"
        if x.startswith("## "):
            return f"<h2>{html.escape(x.lstrip('# '))}</h2>"
        if x.startswith("# "):
            return f"<h1>{html.escape(x.lstrip('# '))}</h1>"
        if x.startswith("> "):
            return f"<blockquote>{html.escape(x.lstrip('> '))}</blockquote>"
        if x and not x.startswith(("#", "|", ">", "-", "---")):
            return f"<p>{html.escape(x)}</p>"
        return x

    html_body = "\n".join(_md_to_html(x) for x in md_text.splitlines())
    html_text = (
        "<!DOCTYPE html><html lang=\"zh-CN\"><head><meta charset=\"utf-8\">"
        f"<title>{date_cn(date)} A股复盘</title></head><body style=\"max-width:820px;margin:2rem auto;"
        "font-family:system-ui,-apple-system,'Segoe UI',sans-serif;line-height:1.8;padding:0 1rem\">"
        + "".join(html_body) + "</body></html>"
    )

    d = data_dir(date)
    write_json_utf8(d / "article.md", md_text)
    write_json_utf8(d / "article.txt", txt_text)
    write_json_utf8(d / "article.html", html_text)
    # 发布副本（md/html/txt 三格式，Q13：管理页可读/下载）
    pub = public_dir(date)
    write_json_utf8(pub / "article.md", md_text)
    write_json_utf8(pub / "article.txt", txt_text)
    write_json_utf8(pub / "article.html", html_text)

    result = {"date": date, "generatedAt": now_iso(), "chars": len(md_text)}
    write_json(d / "article_report.json", result)
    return result


def module_path(m: str, date: str):
    from common import module_data_dir
    return module_data_dir(m, date) / "script.json"


def write_json_utf8(path, text: str) -> None:
    from pathlib import Path
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def main() -> int:
    setup_stdio()
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    args = ap.parse_args()
    date = normalize_date(args.date)
    r = build(date)
    print(f"[article] {date} 完成：{r['chars']} 字符（md/txt/html）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
