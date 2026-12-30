# -*- coding: utf-8 -*-
"""开场卡 + 4 个章节过渡桥段的确定性解说生成。

用法:
    python scripts/build_bridge_script.py --date 20261225 [--llm]

输出:
    data/<date>/combined/cards.json   [card_00..card_04]（narration/chips/chapter/title）

视角约束：全部卡片为收盘后复盘视角；禁止投资建议/预测措辞。
"""
from __future__ import annotations

import argparse
import json

from common import (
    data_dir,
    date_cn,
    extract_json_object,
    agnes_chat,
    normalize_date,
    now_iso,
    read_json,
    setup_stdio,
    write_json,
)

FORBIDDEN = (
    "明日", "有望", "或将", "建议", "可博弈", "可关注", "需回避", "可介入",
    "逢低", "低吸", "止损", "布局", "配置", "建仓", "加仓", "减仓",
    "操作建议", "策略建议", "建议买入", "建议卖出",
)

_REPLACE = {
    "可博弈": "跟踪", "可关注": "跟踪", "需回避": "回避", "可介入": "跟踪",
    "逢低": "回调中", "低吸": "承接", "止损": "风险控制", "布局": "跟踪",
    "配置": "关注", "建仓": "买入", "加仓": "加码", "减仓": "减码",
    "明日": "次日", "有望": "可能", "或将": "可能", "建议买入": "买入",
    "建议卖出": "卖出", "操作建议": "参考", "策略建议": "参考", "建议": "参考",
}


def scrub(text: str) -> str:
    for k, v in _REPLACE.items():
        text = text.replace(k, v)
    for w in FORBIDDEN:
        text = text.replace(w, "")
    return text


def _fmt(v, nd=2):
    try:
        return f"{float(v):.{nd}f}"
    except (TypeError, ValueError):
        return str(v)


def opening_metrics(facts: dict) -> dict:
    """开场卡结构化指标（确定性，无 LLM）：从 facts 抽关键数字供数字卡片渲染。

    多头强度由涨跌家数比 ratio=up/down 派生：strength = ratio/(1+ratio)*100。
    """
    sh = (facts.get("index") or {}).get("sh") or {}
    close = facts.get("close") or {}
    auc = facts.get("auction") or {}
    ratio = 0.0
    try:
        ratio = float(close.get("ratio") or 0)
    except (TypeError, ValueError):
        ratio = 0.0
    strength = round(ratio / (1 + ratio) * 100) if ratio > 0 else None
    return {
        "index": {
            "close": sh.get("close"), "change": sh.get("change"),
            "changePct": sh.get("changePct"), "high": sh.get("high"), "low": sh.get("low"),
            "shape": sh.get("shape"),
        },
        "amount": {"text": close.get("amountText"), "deltaText": close.get("amountDeltaText"),
                   "yi": close.get("amountYi")},
        "breadth": {"up": close.get("up"), "upDelta": close.get("upDelta"),
                    "ratio": close.get("ratio"), "limitUp": close.get("limitUp"),
                    "limitDown": close.get("limitDown"), "brokenRate": close.get("brokenRate"),
                    "lianban": close.get("lianban")},
        "sentiment": {"text": close.get("sentiment"), "strength": strength},
        "auction": {"limitUpCount": auc.get("limitUpCount"),
                    "limitDownCount": auc.get("limitDownCount"),
                    "upCount": auc.get("upCount")},
    }


def _a_cats_for(links: dict, module: str) -> list[str]:
    out = []
    for c in links.get("catalysts") or []:
        if c.get("grade") == "A" and (c.get("evidence") or {}).get(module):
            nm = c.get("name", "")
            if nm and nm not in out:
                out.append(nm)
    return out


def build_cards(date: str, facts: dict, links: dict) -> list[dict]:
    sh = (facts.get("index") or {}).get("sh") or {}
    close = facts.get("close") or {}
    lv = facts.get("levels") or {}
    auc = facts.get("auction") or {}
    lhb = facts.get("lhb") or {}
    out = facts.get("outlook") or {}
    sectors = facts.get("sectors") or []

    chg = sh.get("change") or 0
    chgword = "上涨" if chg >= 0 else "下跌"
    pct = sh.get("changePct") or 0

    def chips(*items):
        return [{"label": k, "tone": t} for k, t in items]

    # card_00 开场
    card_00 = {
        "cardKey": "card_00", "kind": "opening", "chapter": "开场", "title": "今日总览",
        "narration": scrub(
            f"各位好，这里是{date_cn(date)}的A股复盘。今天市场弱势整理，上证指数收于{_fmt(sh.get('close'))}点，"
            f"{chgword}{_fmt(abs(chg))}点，跌幅{abs(pct)}%，盘中最高{_fmt(sh.get('high'))}点、最低{_fmt(sh.get('low'))}点。"
            f"全市场上涨{close.get('up')}家，涨停{close.get('limitUp')}家、跌停{close.get('limitDown')}家，"
            f"炸板率{close.get('brokenRate')}%，两市成交额{close.get('amountText')}。"
            f"{close.get('sentiment') or '市场情绪偏弱'}。"
            f"下面按盘前纪要、集合竞价、盘面、龙虎榜、总结展望五个部分，对今天做一个完整复盘。"
        ),
        "chips": chips((f"上证 {abs(pct)}%", "bad"), (f"涨停{close.get('limitUp')} / 跌停{close.get('limitDown')}", "bad"),
                       (f"成交{close.get('amountText')}", "warn")),
        "metrics": opening_metrics(facts),
    }

    # card_01 过渡①→② 盘前纪要→集合竞价
    a_jh = _a_cats_for(links, "jhjj")
    jh_echo = ("；".join(a_jh[:3]) + "。" ) if a_jh else ""
    card_01 = {
        "cardKey": "card_01", "kind": "bridge", "chapter": "过渡 ①→②", "title": "从盘前纪要到集合竞价",
        "narration": scrub(
            f"先看盘前纪要，{_a_cats_for(links, 'pqjy')[:3] or '盘前消息面相对平静'}。"
            f"到了集合竞价，市场情绪偏弱：竞价涨停{auc.get('limitUpCount')}家、跌停{auc.get('limitDownCount')}家，"
            f"上涨{auc.get('upCount')}家，主要股指竞价{_fmt(auc.get('openPctAll'))}%。{jh_echo}"
        ),
        "chips": chips((f"竞价涨停{auc.get('limitUpCount')} / 跌停{auc.get('limitDownCount')}", "bad"),
                       (f"竞价上涨{auc.get('upCount')}家", "warn")),
    }

    # card_02 过渡②→③ 集合竞价→盘面
    top_sectors = "、".join(f"{s.get('name')}（涨停{s.get('limitUpCount')}家）" for s in sectors[:3]) or "—"
    card_02 = {
        "cardKey": "card_02", "kind": "bridge", "chapter": "过渡 ②→③", "title": "从集合竞价到盘面",
        "narration": scrub(
            f"竞价定调后，全天盘面{close.get('sentiment') or '震荡整理'}。"
            f"上证指数盘中最高{_fmt(sh.get('high'))}点、最低{_fmt(sh.get('low'))}点，收于{_fmt(sh.get('close'))}点。"
            f"板块方面，{top_sectors}。"
        ),
        "chips": chips((f"上证收{_fmt(sh.get('close'))}（{abs(pct)}%）", "bad"),
                       (f"涨停{close.get('limitUp')} / 跌停{close.get('limitDown')}", "bad")),
    }

    # card_03 过渡③→④ 盘面→龙虎榜
    nb = (lhb.get("topNetBuy") or [])
    ns = (lhb.get("topNetSell") or [])
    ob = (lhb.get("orgBuy") or [])
    os_ = (lhb.get("orgSell") or [])
    res_dirs = "、".join(r.get("direction", "") for r in (lhb.get("resonance") or [])[:2]) or "—"
    card_03 = {
        "cardKey": "card_03", "kind": "bridge", "chapter": "过渡 ③→④", "title": "从盘面到龙虎榜",
        "narration": scrub(
            f"盘面之后看资金席位。龙虎榜净买入居前{nb[0]['name'] if nb else '—'}，"
            f"净卖出居前{ns[0]['name'] if ns else '—'}；"
            f"机构净买入{ob[0]['name'] if ob else '—'}，机构净卖出{os_[0]['name'] if os_ else '—'}。"
            f"资金共振方向聚焦{res_dirs}。"
        ),
        "chips": chips((f"净买{nb[0]['name'] if nb else '—'}", "good"),
                       (f"净卖{ns[0]['name'] if ns else '—'}", "bad")),
    }

    # card_04 过渡④→⑤ 龙虎榜→总结展望
    dirs = "、".join(d.get("name", "") for d in (out.get("directions") or [])[:2]) or "—"
    risks = (out.get("risks") or [])
    risk_txt = (risks[0].get("title", "") if risks else "") or "—"
    card_04 = {
        "cardKey": "card_04", "kind": "bridge", "chapter": "过渡 ④→⑤", "title": "从龙虎榜到总结展望",
        "narration": scrub(
            f"资金行为背后是结构切换。后市资金聚焦{dirs}方向；"
            f"上证支撑关注{lv.get('supportText') or lv.get('support')}，压力关注{lv.get('resistanceText') or lv.get('resistance')}。"
            f"风险方面，{risk_txt}。"
        ),
        "chips": chips((f"支撑{lv.get('supportText') or lv.get('support')}", "warn"),
                       (f"压力{lv.get('resistanceText') or lv.get('resistance')}", "warn")),
    }

    return [card_00, card_01, card_02, card_03, card_04]


def _llm_polish(cards: list[dict], facts: dict) -> list[dict]:
    sys_msg = (
        "你是A股复盘文字编辑。把过渡卡解说润色为收盘后客观复盘口径，"
        "保留所有数字/股票名/板块名；删除口语词；禁止词：" + "、".join(FORBIDDEN) + "。"
        "只输出严格JSON {\"cards\":[{\"cardKey\":\"...\",\"narration\":\"...\"}]}。"
    )
    try:
        content, _ = agnes_chat([
            {"role": "system", "content": sys_msg},
            {"role": "user", "content": json.dumps(
                [{"cardKey": c["cardKey"], "title": c["title"], "narration": c["narration"]} for c in cards],
                ensure_ascii=False)},
        ], max_tokens=2000, temperature=0.25, json_mode=True)
        obj = extract_json_object(content)
        polished = {c["cardKey"]: scrub(c["narration"]) for c in obj.get("cards", [])}
        for c in cards:
            if c["cardKey"] in polished and len(polished[c["cardKey"]]) > 40:
                c["narration"] = polished[c["cardKey"]]
    except Exception as e:  # noqa: BLE001
        print(f"[bridge] LLM 润色失败（保留确定性草稿）: {str(e)[:120]}", flush=True)
    return cards


def main() -> int:
    setup_stdio()
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    ap.add_argument("--llm", action="store_true")
    args = ap.parse_args()
    date = normalize_date(args.date)
    facts = read_json(data_dir(date) / "facts.json")
    if not facts:
        raise SystemExit("facts.json 缺失")
    links = read_json(data_dir(date) / "links.json") or {"catalysts": []}

    cards = build_cards(date, facts, links)
    if args.llm:
        cards = _llm_polish(cards, facts)
    combined = data_dir(date) / "combined"
    combined.mkdir(parents=True, exist_ok=True)
    write_json(combined / "cards.json", {
        "date": date, "generatedAt": now_iso(), "cards": cards,
    })
    for c in cards:
        print(f"[bridge] {c['cardKey']} {c['title']} {len(c['narration'])}字")
    print(f"[bridge] {date} 完成：{len(cards)} 张卡")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
