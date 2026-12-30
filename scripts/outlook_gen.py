# -*- coding: utf-8 -*-
"""zjzhw「后市结构与方向」outlook 生成（LLM 主 + 确定性兜底）。

用于非 20261225 的日期：zjzhw parse.py 只产出通用骨架（source=generic），
本脚本结合 summary_today.txt「七、后市操作建议」原文与共享事实层，
用 LLM 生成同 schema 的观察性 outlook，并回填 support/resistance（canonical）。
带缓存（按 原文+factsDigest 哈希），失败回退骨架并标记 source=generic_fallback。

用法:
    python scripts/outlook_gen.py --date 20261224
"""
from __future__ import annotations

import argparse
import json
import re

from common import (
    agnes_chat,
    cfg,
    data_dir,
    extract_json_object,
    module_data_dir,
    normalize_date,
    now_iso,
    read_json,
    setup_stdio,
    sha256_text,
    write_json,
)

# 禁止词（与 zjzhw parse/build_script FORBIDDEN 一致），命中即清洗/重试
FORBIDDEN = (
    "明日", "有望", "或将", "建议", "可博弈", "可关注", "需回避", "可介入",
    "逢低", "低吸", "止损", "操作建议", "策略建议", "建议买入", "建议卖出",
    "布局", "配置", "建仓", "加仓", "减仓",
)

_REPLACE = {
    "可博弈": "跟踪", "可关注": "跟踪", "需回避": "回避", "可介入": "跟踪",
    "逢低": "回调中", "低吸": "承接", "止损": "风险控制", "布局": "跟踪",
    "配置": "关注", "建仓": "买入", "加仓": "加码", "减仓": "减码",
    "明日": "次日", "有望": "可能", "或将": "可能", "建议买入": "买入",
    "建议卖出": "卖出", "操作建议": "参考", "策略建议": "参考", "建议": "参考",
}


def sanitize(text: str) -> str:
    if not isinstance(text, str):
        return text
    for k, v in _REPLACE.items():
        text = text.replace(k, v)
    return text


def scrub(obj):
    """递归清洗所有字符串；再剔除残留禁止词片段。"""
    if isinstance(obj, dict):
        return {k: scrub(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [scrub(v) for v in obj]
    if isinstance(obj, str):
        s = sanitize(obj)
        for w in FORBIDDEN:
            if w in s:
                s = s.replace(w, "")
        return s
    return obj


def hit_forbidden(obj) -> list[str]:
    found: list[str] = []

    def walk(x):
        if isinstance(x, dict):
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
        elif isinstance(x, str):
            for w in FORBIDDEN:
                if w in x and w not in found:
                    found.append(w)

    walk(obj)
    return found


def section7(date: str) -> str:
    d = module_data_dir("zjzhw", date)
    p = d / "summary_today.txt"
    if not p.exists():
        return ""
    text = p.read_text(encoding="utf-8-sig")
    i = text.find("七、后市操作建议")
    if i < 0:
        return ""
    block = text[i:]
    j = block.find("免责声明")
    if j >= 0:
        block = block[:j]
    return block.strip()


def build_prompt(date: str, views: dict, facts: dict) -> str:
    sen = views.get("sentiment") or {}
    idx = views.get("index") or {}
    out = views.get("outlook") or {}
    metrics = sen.get("metrics") or []
    mlines = "；".join(f"{m.get('label')} {m.get('today')}（{m.get('delta')}）" for m in metrics)
    lhb = facts.get("lhb") or {}
    auc = facts.get("auction") or {}
    stk = facts.get("stocks") or {}
    named = []
    for name in list(stk.keys())[:14]:
        s = stk[name]
        named.append(f"{name}（板{s.get('board') or '—'}，{','.join(s.get('themes', [])[:2]) or '—'}）")
    cats = facts.get("catalysts") or []
    cat_txt = "；".join(str(c) for c in cats[:6]) if cats else "（无）"
    return (
        f"日期：{facts.get('dateText')}\n"
        f"市场情绪：{sen.get('headline', '')}。指标：{mlines}。\n"
        f"情绪小结：{sen.get('summary', '')}\n"
        f"上证指数：开{idx.get('open')} 高{idx.get('high')} 低{idx.get('low')} 收{idx.get('close')} "
        f"昨收{idx.get('prevClose')} 涨跌{idx.get('change')}（{idx.get('changePct')}%）；形态：{idx.get('shape', '')}；"
        f"支撑 {facts['levels'].get('support')}；压力 {facts['levels'].get('resistance')}。\n"
        f"龙虎榜：净买入前3 {[x.get('name') for x in lhb.get('topNetBuy', [])[:3]]}；"
        f"净卖出前3 {[x.get('name') for x in lhb.get('topNetSell', [])[:3]]}；"
        f"机构买前3 {[x.get('name') for x in lhb.get('orgBuy', [])[:3]]}；"
        f"机构卖前3 {[x.get('name') for x in lhb.get('orgSell', [])[:3]]}；"
        f"龙头 {lhb.get('leaders')}；出逃 {lhb.get('exits')}；共振 {[r.get('direction') for r in lhb.get('resonance', [])]}。\n"
        f"竞价：涨停{auc.get('limitUpCount')} 跌停{auc.get('limitDownCount')} 上涨{auc.get('upCount')}。\n"
        f"代表个股：{'、'.join(named)}。\n"
        f"盘前催化（若有）：{cat_txt}\n"
        f"「七、后市操作建议」原文：\n{section7(date)}\n"
        f"现有通用骨架：{json.dumps(out, ensure_ascii=False)[:900]}\n"
    )


def _valid_outlook(obj) -> bool:
    """schema 校验：strategies/directions/risks 必须为 dict 列表，items 为 dict 列表。

    LLM 在限流/异常时会返回畸形结构（如 strategies 混入字符串），
    必须在落盘前拦截，否则下游 build_script/build_timeline 会崩。
    """
    if not isinstance(obj, dict):
        return False
    for key in ("strategies", "directions", "risks"):
        v = obj.get(key)
        if v is not None and not isinstance(v, list):
            return False
    for st in obj.get("strategies") or []:
        if not isinstance(st, dict):
            return False
        items = st.get("items")
        if items is not None and not isinstance(items, list):
            return False
        for it in items or []:
            if not isinstance(it, dict):
                return False
    for d in obj.get("directions") or []:
        if not isinstance(d, dict):
            return False
    for r in obj.get("risks") or []:
        if not isinstance(r, dict):
            return False
    return True


def llm_outlook(date: str, views: dict, facts: dict, *, attempts: int = 2) -> dict:
    prompt = build_prompt(date, views, facts)
    sys_msg = (
        "你是A股复盘的文字编辑，负责把「后市操作建议」改写为客观观察性表述。"
        "只陈述结构、资金方向、风险，禁止给出任何投资建议或预测。"
        "禁止出现的词：" + "、".join(FORBIDDEN) + "。"
        "输出严格 JSON（不要 markdown 代码块）。schema："
        '{"structure":"...","directions":[{"name":"方向","stocks":["股票"],"note":"观察"}],'
        '"strategies":[{"kind":"short","title":"短线策略","tagline":"...","items":[{"label":"标签","text":"..."}],"risk":"..."},'
        '{"kind":"mid","title":"中线策略","tagline":"...","items":[{"label":"标签","text":"..."}],"risk":"..."}],'
        '"risks":[{"title":"风险","desc":"...","level":"high|mid|low"}]}'
    )
    last = ""
    for i in range(attempts):
        try:
            content, _ = agnes_chat(
                [
                    {"role": "system", "content": sys_msg},
                    {"role": "user", "content": prompt},
                ],
                max_tokens=2500,
                temperature=0.3,
                json_mode=True,
            )
            obj = extract_json_object(content)
            obj = scrub(obj)
            if not _valid_outlook(obj):
                last = f"schema 校验失败: {type(obj).__name__}"
                continue
            bad = hit_forbidden(obj)
            if bad:
                last = f"命中禁止词 {bad}"
                continue
            return obj
        except Exception as e:  # noqa: BLE001
            last = str(e)[:200]
    raise RuntimeError(f"outlook LLM 失败（{attempts} 次）: {last}")


def generic_fallback(out: dict, facts: dict) -> dict:
    out = dict(out)
    out.setdefault("structure", out.get("structure") or "")
    out.setdefault("directions", out.get("directions") or [])
    out.setdefault("strategies", out.get("strategies") or [])
    out.setdefault("risks", out.get("risks") or [])
    return out


def generate(date: str, *, use_llm: bool = True) -> dict:
    date = normalize_date(date)
    zj_path = module_data_dir("zjzhw", date) / "views.json"
    views = read_json(zj_path)
    skeleton = views.get("outlook") or {}
    if skeleton.get("source") == "curated":
        return skeleton
    facts = read_json(data_dir(date) / "facts.json")
    if not facts:
        raise RuntimeError("facts.json 缺失，请先运行 build_views.py 的 facts 阶段")

    # 缓存（按 原文+factsDigest 哈希）
    key = sha256_text(section7(date) + "|" + str(facts.get("factsDigest", "")))[:12]
    cache = data_dir(date) / "cache" / f"outlook_{key}.json"
    out = None
    if cache.exists():
        cached = read_json(cache)
        if cached and cached.get("date") == date and _valid_outlook(cached):
            out = cached

    if out is None:
        result = None
        if use_llm:
            try:
                result = llm_outlook(date, views, facts)
                print(f"[outlook] {date} LLM 生成成功", flush=True)
            except Exception as e:  # noqa: BLE001
                print(f"[outlook] LLM 失败，回退骨架: {e}", flush=True)
                result = None
        if result is None:
            result = generic_fallback(skeleton, facts)
            result["source"] = "generic_fallback"
        result["support"] = facts["levels"].get("support", "")
        result["resistance"] = facts["levels"].get("resistance", "")
        result["source"] = result.get("source") or "llm"
        result["generatedAt"] = now_iso()
        result["date"] = date
        cache.parent.mkdir(parents=True, exist_ok=True)
        write_json(cache, result)
        out = result

    # 回写 zjzhw views.json（保持其它字段）
    views["outlook"] = out
    write_json(zj_path, views)
    # 同步 facts.json 的 outlook
    fpath = data_dir(date) / "facts.json"
    facts["outlook"] = out
    write_json(fpath, facts)
    return out


def main() -> int:
    setup_stdio()
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    ap.add_argument("--no-llm", action="store_true")
    args = ap.parse_args()
    date = normalize_date(args.date)
    out = generate(date, use_llm=not args.no_llm)
    print(f"[outlook] {date} source={out.get('source')} 方向{len(out.get('directions', []))} "
          f"策略{len(out.get('strategies', []))} 风险{len(out.get('risks', []))}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
