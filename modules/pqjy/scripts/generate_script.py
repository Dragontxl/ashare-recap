# -*- coding: utf-8 -*-
"""Use Agnes 3.0 Flash + the same-day review docx to select panqian sections and write narration.

Usage: python scripts/generate_script.py --date 20261225 [--force]

Inputs : data/<date>/panqian.txt, data/<date>/review.txt, data/<date>/meta.json
Output : data/<date>/script.json
"""
from __future__ import annotations

import argparse
import re
import sys
import time

from common import (
    agnes_chat,
    cfg,
    data_dir,
    extract_json_object,
    normalize_date,
    read_json,
    setup_stdio,
    write_json,
)

ADVICE_WORDS = [
    "建议买入", "建议卖出", "建议关注", "建议加仓", "建议减仓", "建议持有", "建议配置",
    "推荐", "回避", "半仓", "满仓", "空仓", "加仓", "减仓", "止盈", "止损", "建仓",
    "抄底", "梭哈", "目标价", "买入", "卖出",
]
REVIEW_REF_WORDS = ["实盘对比", "实盘", "收盘", "复盘", "B中", "B的", "判读", "当日", "盘中", "对照"]
MANDATORY_DEFS = [
    {"key": "us_stock", "label": "美股", "keywords": ["美股"]},
    {"key": "jp_kr", "label": "日韩股市", "keywords": ["日韩"]},
]

SYSTEM_PROMPT = """你是A股盘前纪要复盘短视频的文稿策划。你会收到两份材料：
A.【盘前纪要原文】：视频画面中滚动展示的文档，也是解说词的唯一事实来源。
B.【当日复盘文件】：包含当日真实收盘数据、盘中表现和“实盘对比”，只用于判断A中哪些盘前内容与当日盘面最相关（把判断依据写进 why_selected），不得作为解说词的事实来源。

严格遵守以下规则：
1. opening.text 基于A中“一、大势与宏观”的“上一交易日（…”段概括核心意思，不要求逐字照念：必须保留“上一交易日（12月24日）”开头的日期与成交额、涨跌停家数、炸板率、连板高度、缩量修复阶段等关键信息；三大指数具体点位与涨跌幅等次要精确数字可概括为“三大指数收盘上涨/涨跌互现”等，不得逐点罗列；只概括该段本身，不要把当日（12月25日）MLF、监管稳市等其它段落内容写进 opening；不得编造任何数字或与原文无关的内容，不得引用B。
2. 指数表述规则（贯穿 opening 与所有 sections 的 narration）：只有“上证指数”允许报具体点位（如“上证指数收报3583.72点”），而且不是必须，按语义需要才报；其它任何指数（深证成指、创业板指、道指、纳指、标普500、恒生、日经225、KOSPI 等）**一律不报具体点位**；描述涨跌一律优先使用方向词“大涨/上涨/微涨/持平/微跌/下跌/大跌”，只有需要特别强调某个涨幅时才读涨幅百分比（例如“金龙指数大涨2.03%”）。
2b. 美股/日韩（国际市场）段：默认只报方向词（上涨/微涨/大涨/持平/下跌/微跌/大跌/高开高走/高开低走/高开震荡/低开高走/低开低走/低开震荡），不逐点念具体指数点位或涨跌幅百分比；仅当某个数据需要特别强调时才读（且最多保留 1 个，如“中国金龙指数大涨2.03%”）。
3. sections 必须恰好 4 到 5 段，顺序固定为：
   （1）先给 2 到 3 个与当日盘面强相关的 A股主题（例如芯片/算力、宏观流动性/政策、大消费、能源交通、黄金原油、昨日调整方向等），每个主题对应A中的一个原文段落；
   （2）最后两段固定为“美股”和“日韩股市”，必须来自A中“四、国际市场与商品”里的美股段落和日韩股市段落，不可省略、不可合并、不可用B的内容替换。
4. 每段字段要求：
   - part：A中对应的一级标题（如“四、国际市场与商品”），去掉“## ”；
   - title：不超过10个字的小标题，不含标点；
   - anchor：从该段核心原文行开头截取的连续 10—20 个字，必须与A原文逐字一致（不改字、不改标点、不加省略号）；
   - narration：60—110 个汉字的口语化解说（风格必须符合规则6），只能使用A原文该主题内的信息；遵守规则2的指数表述要求；不得引用B中的收盘数字或实盘结果；不得编造任何数字、涨跌幅、因果；不得出现“建议买入/建议卖出/建议关注/建议加仓/建议减仓/推荐/回避/半仓/满仓/空仓/加仓/减仓/止盈/止损/建仓/抄底/买入/卖出/目标价”等投资建议或仓位措辞，需要表达倾向时用“可以留意、观察、关注”等中性表述；
   - why_selected：一句话说明与B中哪条收盘数据或“实盘对比”相关（只写在这里，不要写进 narration）。
5. closing：一句收束，25—45 个字，只能基于A原文，不含投资建议；风格必须口语化（见规则6）。
6. 口语化要求（贯穿 opening、所有 narration 与 closing）：像跟股民朋友聊天那样说，不要写成研究报告或新闻稿。
   - 多用短句，一句尽量不超过 25 字，少用长定语与“的”字堆叠；
   - 少用或不用书面连接词（然而、因此、同时、此外、与此同时、从而、进而、综上、鉴于），可用“不过、而且、你看、其实、说白了、另外、那、再说”等口语连接；
   - 少用或不用公文化词汇（推升、提振、边际、筑底、映射、承压、压制、偏好、利好、预期、共性、支撑、情绪），尽量换成大白话；
   - 可加“咱们、你注意、先看看、说说、说白了”等口语引导；语气词不要每段都加，全片建议只用 2—4 个，优先用在开场与收尾（用“哈”最自然，如“先看着哈”），其余段落直接收尾、不加语气词；尽量不用“呢”“哦”（显得书面、突兀）；
   - 禁止“其一…其二…”“首先…其次…”“一方面…另一方面…”列点排比，禁止“是…的”判断句堆叠，禁止“这显示出/这表明”。
7. 只输出一个 JSON 对象，不要 Markdown 代码块，不要任何解释。结构：
{"opening":{"text":"…"},"sections":[{"part":"…","title":"…","anchor":"…","narration":"…","why_selected":"…"}],"closing":"…"}"""


# ---------------------------------------------------------------------------
# Panqian structure analysis
# ---------------------------------------------------------------------------

def strip_md_bold(s: str) -> str:
    return re.sub(r"\*\*", "", s).strip()


def analyze_panqian(text: str) -> dict:
    lines = text.replace("\r\n", "\n").split("\n")
    # 兼容两种格式：
    #   markdown: "## 四、国际市场与商品" / "**3. 美股**"
    #   纯文本:   "四、国际市场与商品"      / "3. 美股：隔夜美股三大指数…"
    h1_re = re.compile(r"^\s*(?:#{1,3}\s+)?([一二三四五六七八九十]+、.+?)\s*$")
    # 小节标题：数字开头；标题到冒号/句末为止；冒号后的同行内容是正文。
    sub_re = re.compile(
        r"^\s*(?:\*\*)?\s*(\d+)[\.、]\s*(.+?)\s*(?:\*\*)?\s*(?:[：:]\s*(.*))?$"
    )

    h1 = ""  # current ## heading without ##
    h1_line = 0
    subs: list[dict] = []
    cur_sub: dict | None = None
    for idx, raw in enumerate(lines, start=1):
        line = raw.strip()
        m1 = h1_re.match(raw)
        if m1:
            h1 = m1.group(1).strip()
            h1_line = idx
            cur_sub = None
            continue
        m2 = sub_re.match(raw)
        if m2:
            heading = m2.group(2).strip()
            inline = (m2.group(3) or "").strip()
            cur_sub = {
                "line": idx,
                "heading": heading,
                "part": h1,
                "part_line": h1_line,
                "lines": [],
            }
            if inline:
                cur_sub["lines"].append((idx, inline))
            subs.append(cur_sub)
            continue
        if not line:
            continue
        if cur_sub is not None:
            cur_sub["lines"].append((idx, line))
        # other bold lines (e.g. **正面信息**) end the current numbered sub-section
        if re.match(r"^\*\*.+\*\*$", line) and not sub_re.match(raw):
            cur_sub = None

    # opening paragraph: first line starting with 上一交易日
    opening = None
    for idx, raw in enumerate(lines, start=1):
        s = raw.strip()
        if s.startswith("上一交易日"):
            opening = {"line": idx, "text": s}
            break
    if opening is None:
        raise RuntimeError("未在盘前纪要中找到以“上一交易日”开头的段落")

    mandatory = []
    for d in MANDATORY_DEFS:
        found = None
        for sub in subs:
            heading_clean = strip_md_bold(sub["heading"])
            for kw in d["keywords"]:
                if kw in heading_clean:
                    # content lines = non-bold plain paragraphs under this sub-heading
                    content = [
                        (ln, t)
                        for ln, t in sub["lines"]
                        if not (t.startswith("**") and t.endswith("**"))
                        and not t.startswith("|")
                    ]
                    if not content:
                        continue
                    found = {
                        "key": d["key"],
                        "label": d["label"],
                        "heading": heading_clean,
                        "heading_line": sub["line"],
                        "part": sub["part"],
                        "part_line": sub["part_line"],
                        "content_line": content[0][0],
                        "content_text": content[0][1],
                        "all_text": "\n".join([sub["heading"]] + [t for _, t in sub["lines"]]),
                        "lines": [ln for ln, _ in sub["lines"]] + [sub["line"]],
                    }
                    break
            if found:
                break
        if not found:
            raise RuntimeError(f"未在盘前纪要中找到必讲段落：{d['label']}")
        mandatory.append(found)
    return {"lines": lines, "opening": opening, "mandatory": mandatory, "subs": subs}


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

def count_cn_chars(s: str) -> int:
    return len(re.sub(r"\s+", "", s))


def paragraph_block(lines: list[str], line_no: int) -> tuple[int, int]:
    """返回 line_no 所在段落块的 [start, end]（1-based 闭区间）。

    盘前纪要逐行成段（空行分隔），高亮即作用于该段落块；
    例如美股段 131-132 两行相邻无空行，属同一段落块。
    """
    idx = line_no - 1
    start = idx
    while start > 0 and lines[start - 1].strip():
        start -= 1
    end = idx
    while end < len(lines) - 1 and lines[end + 1].strip():
        end += 1
    return start + 1, end + 1


def hl_range(lines: list[str], line_no: int | None) -> tuple[int | None, int | None]:
    """段落高亮区间：无锚点行（收尾等）返回 (None, None)。"""
    if not line_no:
        return None, None
    s, e = paragraph_block(lines, line_no)
    return s, e


def digits_in(s: str) -> list[str]:
    return re.findall(r"\d+(?:\.\d+)?", s.replace(",", "").replace("，", ""))


def check_numbers(text: str, source: str) -> list[str]:
    src = source.replace(",", "")
    missing = []
    for tok in digits_in(text):
        if tok not in src:
            missing.append(tok)
    return missing


def check_advice(text: str) -> list[str]:
    return [w for w in ADVICE_WORDS if w in text]


def check_percent(text: str) -> list[str]:
    """返回文本中出现的涨跌幅百分比片段（如 2.03%、0.86%）。"""
    return re.findall(r"[-\d.]+%", text)


# 开场必须保留的关键信息词（至少命中其一，防止概括成空话）
OPENING_CORE_WORDS = ["万亿元", "亿元", "涨停", "跌停", "炸板", "连板", "缩量", "修复"]


def validate_opening(llm_opening: str, source_text: str) -> list[str]:
    """概括版开场校验：不要求逐字照念，但要保留核心信息与可溯源数字。

    数字只能来自“上一交易日（…”段本身（source_text），避免混入当日（12月25日）
    的MLF/监管稳市等其它段落内容。
    """
    errs: list[str] = []
    if not llm_opening.startswith("上一交易日（"):
        errs.append(
            "opening.text 必须以“上一交易日（…）”开头（沿用原文日期表述），不要改写开头。"
        )
    n = count_cn_chars(llm_opening)
    if not (25 <= n <= 175):
        errs.append(
            f"opening.text 概括后 {n} 字，需控制在 25—175 字："
            "保留成交额、涨跌停家数、炸板率、连板高度、缩量修复阶段等关键信息，"
            "三大指数点位/涨跌幅等次要精确数字可概括为“三大指数收盘上涨/涨跌互现”，不要逐点罗列。"
        )
    if not any(w in llm_opening for w in OPENING_CORE_WORDS):
        errs.append(
            "opening.text 需保留至少一项关键信息（成交额万亿元/亿元、涨停、跌停、炸板、连板、缩量、修复）。"
        )
    # 括号内是日期，允许自然书写；其余数字必须能在“上一交易日”段本身溯源
    body = re.sub(r"^上一交易日（[^）]*）", "", llm_opening)
    miss = check_numbers(body, source_text)
    if miss:
        errs.append(
            f"opening.text 出现“上一交易日”段没有的数字 {miss}，只能概括该段内容；"
            "不要把当日（12月25日）MLF、监管稳市等其它段落内容写进 opening。"
        )
    adv = check_advice(llm_opening)
    if adv:
        errs.append(f"opening.text 含投资建议/仓位措辞 {adv}，请改为中性表述。")
    bad = check_index_points(llm_opening)
    if bad:
        errs.append(
            f"opening.text 违反指数表述规则，下列分句报出了非上证指数的具体点位：{bad}。"
            "只有“上证指数”可报具体点位（且不是必须），其它指数只报涨跌方向"
            "（大涨/上涨/微涨/持平/微跌/下跌/大跌），涨幅数据仅在需要特别强调时才读。"
        )
    return errs


# 指数表述规则：仅“上证指数”可报具体点位，其它指数一律只报涨跌方向
SH_INDEX_NAMES = ["上证指数", "上证综指", "上证", "沪指"]
NON_SH_INDEX_NAMES = [
    "深证成指", "深成指", "深证", "创业板指", "创业板", "科创50", "北证50",
    "沪深300", "道指", "道琼斯", "纳指", "纳斯达克", "标普500", "标普",
    "恒生", "日经", "韩国", "KOSPI", "KOSDAQ", "DAX", "富时",
]
POINT_NUM_RE = re.compile(r"\d+(?:\.\d+)?\s*点")
# 分句切分：不含“.”与“,”，避免把小数拆开
CLAUSE_SPLIT_RE = re.compile(r"[，。；、！？?!;…%\n]")


def _is_point_like(tok: str) -> bool:
    """指数点位通常 ≥1000，可与涨幅百分比（<100）区分。"""
    try:
        return float(tok) >= 1000
    except ValueError:
        return False


def check_index_points(text: str) -> list[str]:
    """返回违反“只有上证可报具体点位”的分句。"""
    bad: list[str] = []
    for cl in CLAUSE_SPLIT_RE.split(text):
        cl = cl.strip()
        if not cl or not any(_is_point_like(t) for t in digits_in(cl)):
            continue
        if any(n in cl for n in NON_SH_INDEX_NAMES):
            bad.append(cl)
        elif POINT_NUM_RE.search(cl) and not any(w in cl for w in SH_INDEX_NAMES):
            bad.append(cl)
    return bad


def validate_output(obj: dict, panqian: str, review: str, info: dict) -> dict:
    """Return {'errors': [...], 'warnings': [...], 'data': cleaned}."""
    errors: list[str] = []
    warnings: list[str] = []
    opening_text = info["opening"]["text"]
    mandatory = info["mandatory"]

    if not isinstance(obj, dict):
        return {"errors": ["输出不是 JSON 对象"], "warnings": [], "data": None}

    op = obj.get("opening")
    llm_opening = ""
    if isinstance(op, dict):
        llm_opening = str(op.get("text", "")).strip()
    elif isinstance(op, str):
        llm_opening = op.strip()
    opening_valid = True
    if not llm_opening:
        opening_valid = False
        errors.append(
            "缺少 opening.text：请基于A中“上一交易日（…”段概括核心意思"
            "（保留日期与成交额、涨跌停、炸板率、连板高度、缩量修复等关键信息）。"
        )
    else:
        for e in validate_opening(llm_opening, opening_text):
            opening_valid = False
            errors.append(e)

    sections = obj.get("sections")
    if not isinstance(sections, list):
        sections = []
    cleaned_sections: list[dict] = []
    topic_count = 0
    seen_mandatory: dict[str, dict] = {}

    for i, sec in enumerate(sections):
        if not isinstance(sec, dict):
            errors.append(f"sections[{i}] 不是对象")
            continue
        part = strip_md_bold(str(sec.get("part", ""))).strip()
        title = strip_md_bold(str(sec.get("title", ""))).strip()
        anchor = str(sec.get("anchor", "")).strip().strip("“”\"'")
        narration = str(sec.get("narration", "")).strip()
        why = str(sec.get("why_selected", "")).strip()

        # locate anchor
        line_no = None
        for ln, raw in enumerate(info["lines"], start=1):
            if anchor and anchor in raw:
                line_no = ln
                break
        anchor_ok = bool(anchor) and anchor in panqian and line_no is not None
        if not anchor_ok:
            errors.append(
                f"sections[{i}]（{title or part}）的 anchor 未能在A原文逐字找到：{anchor[:30]!r}；"
                "请从该段核心原文行开头截取连续 10—20 个字，逐字复制。"
            )
        elif not (10 <= len(anchor) <= 26):
            warnings.append(f"sections[{i}] anchor 长度 {len(anchor)} 不在 10—20 字建议范围")

        # mandatory?
        mandatory_key = None
        for m in mandatory:
            norm_line = info["lines"][line_no - 1].strip() if line_no else ""
            if anchor_ok and (anchor in m["content_text"] or anchor in m["all_text"] or norm_line in m["all_text"]):
                mandatory_key = m["key"]
                break

        if mandatory_key:
            if mandatory_key in seen_mandatory:
                errors.append(f"必讲段落“{mandatory[must_key_index(mandatory, mandatory_key)]['label']}”重复出现，只保留一段。")
            else:
                m = mandatory[must_key_index(mandatory, mandatory_key)]
                sec_out = {
                    "kind": "mandatory",
                    "mandatory_key": mandatory_key,
                    "label": m["label"],
                    "part": m["part"],
                    "title": title or m["label"],
                    "anchor": anchor,
                    "line": line_no,
                    "narration": narration,
                    "why_selected": why,
                }
                seen_mandatory[mandatory_key] = sec_out
        else:
            topic_count += 1
            sec_out = {
                "kind": "topic",
                "part": part,
                "title": title,
                "anchor": anchor,
                "line": line_no,
                "narration": narration,
                "why_selected": why,
            }
            if anchor_ok and line_no == info["opening"]["line"]:
                errors.append(f"sections[{i}] 选到了开场“上一交易日”段落，请改选其他主题。")
            if anchor_ok and line_no <= 3:
                errors.append(f"sections[{i}] 的 anchor 落在文档标题行，请改选正文段落。")
            cleaned_sections.append(sec_out)

        # narration checks
        n_len = count_cn_chars(narration)
        if n_len < 50 or n_len > 122:
            errors.append(
                f"sections[{i}]（{title or part}）narration 长度 {n_len} 字，不符合 60—110 字要求，请重写到范围内。"
            )
        elif n_len < 60 or n_len > 110:
            warnings.append(f"sections[{i}] narration 长度 {n_len} 字，略超出 60—110 字目标")
        if not narration:
            errors.append(f"sections[{i}] 缺少 narration")
        adv = check_advice(narration)
        if adv:
            errors.append(
                f"sections[{i}]（{title or part}）narration 含有投资建议/仓位措辞 {adv}，请改成中性表述（可以留意/观察/关注）。"
            )
        bad_idx = check_index_points(narration)
        if bad_idx:
            errors.append(
                f"sections[{i}]（{title or part}）narration 违反指数表述规则，下列分句报出非上证指数点位：{bad_idx}。"
                "只有“上证指数”可报具体点位（且不是必须），其它指数只报涨跌方向"
                "（大涨/上涨/微涨/持平/微跌/下跌/大跌），涨幅数据仅在需要特别强调时才读。"
            )
        missing_nums = check_numbers(narration, panqian)
        if missing_nums:
            errors.append(
                f"sections[{i}]（{title or part}）narration 出现A原文没有的数字 {missing_nums}，只能使用A原文出现过的数字。"
            )
        if mandatory_key:
            pct = check_percent(narration)
            if len(pct) > 1:
                errors.append(
                    f"sections[{i}]（{title or part}）美股/日韩段念了 {len(pct)} 个涨跌幅百分比 {pct}，"
                    "默认只报方向词（上涨/微涨/大涨/持平/下跌/微跌/大跌/高开高走/高开低走/高开震荡/低开高走/低开低走/低开震荡），"
                    "最多保留 1 个需要强调的数据。"
                )
        if why and not any(w in why for w in REVIEW_REF_WORDS):
            warnings.append(f"sections[{i}] why_selected 未明显引用当日复盘（B）")
        if not why:
            errors.append(f"sections[{i}] 缺少 why_selected（需说明与B中哪条收盘/实盘对比相关）")

    # mandatory presence
    for m in mandatory:
        if m["key"] not in seen_mandatory:
            errors.append(
                f"缺少必讲段落“{m['label']}”：必须加入A中“{m['part']}”的{m['label']}段落，"
                f"anchor 取自该段原文（如：{m['content_text'][:18]!r}…）。"
            )
    if topic_count < 2:
        errors.append(f"除美股、日韩股市外，A股相关主题只有 {topic_count} 个，需要 2—3 个。")
    if topic_count > 3:
        errors.append(f"除美股、日韩股市外，A股相关主题有 {topic_count} 个，最多 3 个。")

    closing = str(obj.get("closing", "")).strip()
    c_len = count_cn_chars(closing)
    if not closing:
        errors.append("缺少 closing 收尾句")
    elif c_len < 18 or c_len > 70:
        errors.append(f"closing 长度 {c_len} 字，不符合 25—45 字要求。")
    adv_c = check_advice(closing)
    if adv_c:
        errors.append(f"closing 含投资建议/仓位措辞 {adv_c}，请改为中性收束。")
    miss_c = check_numbers(closing, panqian)
    if miss_c:
        errors.append(f"closing 出现A原文没有的数字 {miss_c}。")
    bad_c = check_index_points(closing)
    if bad_c:
        errors.append(f"closing 违反指数表述规则，报出非上证指数点位：{bad_c}，请改为涨跌方向表述。")

    # order: topic sections first, then mandatory in defined order
    ordered = list(cleaned_sections)
    for m in mandatory:
        if m["key"] in seen_mandatory:
            ordered.append(seen_mandatory[m["key"]])
    # 按文档行序排列，保证滚动单向（自上而下），避免来回跳跃；
    # 无锚点段（收尾）排最后
    ordered.sort(
        key=lambda s: (s.get("line") if s.get("line") is not None else 10**9, s["index"] if "index" in s else 0)
    )
    # 每段高亮 = 锚点行所在段落块（空行分隔）；收尾/无锚点不高亮
    for sec in ordered:
        s, e = hl_range(info["lines"], sec.get("line"))
        sec["hlStart"] = s
        sec["hlEnd"] = e
    o_line = info["opening"]["line"]
    o_start, o_end = hl_range(info["lines"], o_line)
    data = {
        "opening": {
            "kind": "opening",
            "part": "一、大势与宏观",
            "title": "上一交易日情况",
            "text": llm_opening,
            "source_text": opening_text,
            "anchor": opening_text[:22],
            "line": o_line,
            "hlStart": o_start,
            "hlEnd": o_end,
        },
        "sections": ordered,
        "closing": closing,
        "checks": {
            "opening_valid": opening_valid,
            "topic_count": topic_count,
            "mandatory_keys": [m["key"] for m in mandatory if m["key"] in seen_mandatory],
        },
    }
    return {"errors": errors, "warnings": warnings, "data": data}


def must_key_index(mandatory: list[dict], key: str) -> int:
    for i, m in enumerate(mandatory):
        if m["key"] == key:
            return i
    return 0


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> int:
    setup_stdio()
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    ap.add_argument("--force", action="store_true", help="regenerate even if script.json exists")
    ap.add_argument("--max-attempts", type=int, default=int(cfg("AGNES_SCRIPT_ATTEMPTS", "4")))
    args = ap.parse_args()
    date = normalize_date(args.date)
    d = data_dir(date)
    script_path = d / "script.json"
    if script_path.exists() and not args.force:
        old = read_json(script_path)
        print(f"[script] 已存在 {script_path}（{len(old.get('sections', []))} 段），使用 --force 可重新生成")
        return 0

    panqian = (d / "panqian.txt").read_text(encoding="utf-8")
    review = (d / "review.txt").read_text(encoding="utf-8").replace("\r\n", "\n")
    meta = read_json(d / "meta.json")
    info = analyze_panqian(panqian)
    print(
        f"[script] 开场行={info['opening']['line']}；必讲段落："
        + "、".join(f"{m['label']}(行{m['content_line']})" for m in info["mandatory"]),
        flush=True,
    )

    user_content = (
        "【盘前纪要原文开始】\n"
        + panqian
        + "\n【盘前纪要原文结束】\n\n"
        + "【当日复盘文件开始】\n"
        + review
        + "\n【当日复盘文件结束】\n\n"
        + "请严格按系统规则输出 JSON：sections 共 4—5 段 = 2—3 个 A股相关主题 + 美股 + 日韩股市；"
        + "opening.text 概括“上一交易日（…”整段核心意思（保留日期与成交额/涨跌停/炸板率/连板高度/缩量修复，"
        + "三大指数次要点位可概括）；narration 每段 60—110 字、只用A原文信息、不含投资建议；全篇按规则6 口语化，像跟朋友聊天，不要报告/新闻腔。"
    )
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user_content},
    ]

    started = time.time()
    last_errors: list[str] = []
    final: dict | None = None
    usage_total = {"prompt_tokens": 0, "completion_tokens": 0}
    attempts_used = 0
    all_warnings: list[str] = []
    for attempt in range(1, args.max_attempts + 1):
        attempts_used = attempt
        print(f"[script] 第 {attempt}/{args.max_attempts} 次调用 Agnes…", flush=True)
        content, usage = agnes_chat(messages, max_tokens=3200, temperature=0.15)
        usage_total["prompt_tokens"] += int(usage.get("prompt_tokens") or 0)
        usage_total["completion_tokens"] += int(usage.get("completion_tokens") or 0)
        try:
            obj = extract_json_object(content)
        except Exception as e:  # noqa: BLE001
            last_errors = [f"模型输出不是合法 JSON：{e}"]
            print("[script] 校验未通过：", last_errors, flush=True)
            messages.append({"role": "assistant", "content": content})
            messages.append({
                "role": "user",
                "content": "你的输出不是合法 JSON。请只输出一个合法 JSON 对象，不要 Markdown 代码块或额外文字。",
            })
            continue
        report = validate_output(obj, panqian, review, info)
        all_warnings = report["warnings"]
        if not report["errors"]:
            final = report["data"]
            break
        last_errors = report["errors"]
        print(f"[script] 第 {attempt} 次输出校验未通过（{len(last_errors)} 项）：", flush=True)
        for e in last_errors:
            print("   -", e, flush=True)
        if attempt >= args.max_attempts:
            break
        messages.append({"role": "assistant", "content": content})
        feedback = (
            "上面的 JSON 未通过校验，问题如下：\n"
            + "\n".join(f"{i + 1}. {e}" for i, e in enumerate(last_errors))
            + "\n\n请逐条修正后，重新输出完整的 JSON 对象（不要解释、不要 Markdown 代码块），"
            "保持 sections 为 2—3 个 A股相关主题 + 美股 + 日韩股市，共 4—5 段。"
        )
        messages.append({"role": "user", "content": feedback})

    if final is None:
        print("[script] 失败：多次重试后仍未通过校验：", file=sys.stderr)
        for e in last_errors:
            print("   -", e, file=sys.stderr)
        return 2

    # Attach line numbers / anchors for mandatory sections as authoritative values.
    for sec in final["sections"]:
        if sec["kind"] == "mandatory":
            for m in info["mandatory"]:
                if m["key"] == sec["mandatory_key"]:
                    sec["part"] = m["part"]
                    sec["line"] = sec["line"] or m["content_line"]
                    sec["block_lines"] = sorted(set(m["lines"]))
                    sec["label"] = m["label"]

    final["date"] = date
    final["title"] = meta.get("title") or (meta.get("doc_title", "") + "复盘")
    final["llm"] = {
        "model": cfg("AGNES_MODEL", "agnes-3.0-flash"),
        "base_url": cfg("AGNES_BASE_URL", "https://api.agnes-ai.cn/v1"),
        "attempts": attempts_used,
        "elapsed_sec": round(time.time() - started, 2),
        "usage": usage_total,
        "warnings": all_warnings,
    }
    final["validation"] = {
        "passed": True,
        "opening_valid": True,
        "anchors": [
            {"line": s["line"], "anchor": s["anchor"], "exact": s["anchor"] in panqian}
            for s in final["sections"]
        ],
        "mandatory": [m["label"] for m in info["mandatory"]],
        "topic_count": sum(1 for s in final["sections"] if s["kind"] == "topic"),
    }
    write_json(script_path, final)
    print(f"[script] 校验通过并写入 {script_path}")
    print(f"[script] 开场概括：{final['opening']['text'][:40]}…")
    for i, s in enumerate(final["sections"], 1):
        print(
            f"[script]   段落{i} [{s['kind']}] {s['title']} | 行{s['line']} | anchor={s['anchor'][:24]} | {len(s['narration'])}字\n"
            f"           {s['narration']}\n           why: {s['why_selected']}"
        )
    print(f"[script] 收尾：{final['closing']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
