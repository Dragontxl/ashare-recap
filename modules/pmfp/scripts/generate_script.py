# -*- coding: utf-8 -*-
"""为盘面复盘生成 9 段口语化解说词（开场 + 7 板块 + 收尾），含视图 focus 与硬约束校验。

段定义（固定）：开场 + 总体数据/指数/消息/共振/板块/连板/个股 + 收尾。
每段 source 从 盘中表现(panzh.txt) / 收盘分析(shpan.txt) 对应章节抽取，
narration 只能使用该 source 的数字与事实（check_numbers 逐字校验）。

用法: python scripts/generate_script.py --date 20261225 [--force]
"""
from __future__ import annotations

import argparse
import json
import re

from common import agnes_chat, cfg, data_dir, extract_json_object, normalize_date, setup_stdio, write_json

ADVICE_WORDS = [
    "建议买入", "建议卖出", "建议关注", "建议加仓", "建议减仓", "建议持有", "建议配置",
    "推荐", "回避", "半仓", "满仓", "空仓", "加仓", "减仓", "止盈", "止损", "建仓",
    "抄底", "梭哈", "目标价", "买入", "卖出", "仓位",
    "值得关注", "可以关注", "值得买入", "值得持有",
]
# 不允许报点位的指数（只能方向词）
FORBIDDEN_INDEX = ["深证成指", "创业板指", "科创50", "北证50", "道指", "纳指", "标普500", "恒生", "日经225", "KOSPI"]
# 前瞻性/预测词：只描述当天已发生的事，不给行情方向
FORECAST_WORDS = [
    "继续下探", "继续上行", "继续走低", "或将", "大概率", "明日", "次日", "下周",
    "预计", "预计将", "有望", "或将延续",
]
# 语气词（全片禁用，用户要求去掉所有语气词）：确定性兜底清洗 + 校验。
TONE_WORDS = set("哈呢哦吧啊嘛哟咯耶哇呐咧嘞喽呀喔唉哎嗯唔呃呗啦诶")
TONE_PROTECT = (
    "哈药股份", "哈三联", "哈尔斯", "哈投股份", "哈森股份", "哈焊华通",
    "哈空调", "哈铁科技", "广哈通信", "哈尔滨", "哈工大", "哈啰",
    "酒吧", "网吧", "水吧", "茶吧", "吧台", "吧嗒", "呢绒", "呢子", "毛呢", "呢喃",
    "咯血", "咯吱", "咧嘴", "啦啦队", "哗啦", "哇啦",
)
_TONE_RE = re.compile("[" + "".join(sorted(TONE_WORDS)) + "]+")
_TONE_PROTECT_RE = re.compile("|".join(re.escape(w) for w in sorted(TONE_PROTECT, key=len, reverse=True)))
_TONE_PH_RE = re.compile(r"\x00(\d+)\x00")


def strip_tone_words(text: str) -> str:
    """确定性删除语气词，并清理删除后产生的悬空/重复标点（保护专名）。"""
    if not isinstance(text, str) or not text:
        return text or ""
    saved: list[str] = []

    def _prot(m):
        saved.append(m.group(0))
        return f"\x00{len(saved) - 1}\x00"

    masked = _TONE_PROTECT_RE.sub(_prot, text)
    out = _TONE_RE.sub("", masked)
    if out == masked:
        return text
    out = re.sub(r"([，、；：])\1+", r"\1", out)
    out = re.sub(r"([。！？])\1+", r"\1", out)
    out = re.sub(r"[，、；：]+(?=[。；！？])", "", out)
    out = re.sub(r"(^|(?<=[。！？；：\n]))[，、；：]+", "", out)
    out = re.sub(r"[，、；：]+$", "", out)
    return _TONE_PH_RE.sub(lambda m: saved[int(m.group(1))], out)


def find_tone_words(text: str) -> list[str]:
    if not isinstance(text, str) or not text:
        return []
    saved: list[str] = []

    def _prot(m):
        saved.append(m.group(0))
        return f"\x00{len(saved) - 1}\x00"

    masked = _TONE_PROTECT_RE.sub(_prot, text)
    return [ch for ch in masked if ch in TONE_WORDS]

# 每段：kind/title/view/focus/无涨跌段的百分比上限 + 内容提示（对齐解说与视图）
SECTIONS_DEF = [
    {"kind": "opening", "title": "今日盘面概览", "view": "timeaxis",
     "focus": {"mode": "full"}, "src": [("s", 1), ("s", 2)], "max_pct": 2,
     "hint": "只讲盘面定性：上证指数点位与涨跌幅、涨跌比、跌停家数、炸板率、恐慌情绪。"},
    {"kind": "overall", "title": "总体数据复盘", "view": "yidong",
     "focus": {"mode": "stats"}, "src": [("s", 1)], "max_pct": 1,
     "hint": "讲核心数据表：上涨家数、涨跌比、涨停、跌停、炸板率、连板家数、成交额（含昨日对比与评价）。"},
    {"kind": "index", "title": "指数复盘", "view": "timeaxis",
     "focus": {"mode": "zoom", "zoom": "wave4"}, "src": [("p", 1), ("s", 2)],
     "hint": "讲上证指数日内：开盘/最高/最低/收盘、冲高回落形态、反包、压力位与支撑位；不要讲个股。"},
    {"kind": "news", "title": "消息逻辑复盘", "view": "timeaxis",
     "focus": {"mode": "news"}, "src": [("p", 4)],
     "hint": "讲盘中新闻/消息催化：按时间顺序说新闻标题与影响（政策、产业消息、资金动向），不要讲个股涨停跌停细节。"},
    {"kind": "resonance", "title": "共振复盘", "view": "yidong",
     "focus": {"mode": "legend", "legend": "concept"}, "src": [("p", 2)],
     "hint": "讲板块联动共振：共振上涨板块（稀土、电池、大金融等）与共振杀跌板块（机器人、芯片、AI应用、地产等）的对比；不要讲日内波段时间点。"},
    {"kind": "sector", "title": "板块复盘", "view": "jinji",
     "focus": {"mode": "sector"}, "src": [("s", 3)], "max_pct": 0,
     "hint": "讲热点板块梯队：板块排名、涨停数、连板高度、持续性评级；可提代表个股名字，但不念个股涨跌幅。"},
    {"kind": "ladder", "title": "连板复盘", "view": "jinji",
     "focus": {"mode": "ladder"}, "src": [("s", 4)], "max_pct": 0,
     "hint": "讲连板结构：最高板、各高度家数、断层、赚钱效应评级；不念个股涨跌幅。"},
    {"kind": "movers", "title": "个股复盘", "view": "yidong",
     "focus": {"mode": "sort", "sort": "board"}, "src": [("p", 3)], "max_pct": 0,
     "hint": "讲异动个股：连板/跌停/20cm/炸板个股及所属方向，可提名字与方向词，不念个股涨跌幅百分比。"},
    {"kind": "closing", "title": "收尾", "view": "timeaxis",
     "focus": {"mode": "close"}, "src": [("s", 5), ("p", 5)],
     "hint": "只讲风险提示：跌停家数、炸板率、涨跌比、放量杀跌、高位退潮；不给方向、不给操作建议。"},
]
CN_NUM = "一二三四五六七八九十"


def split_blocks(text: str) -> list[tuple[int, str]]:
    """按"一、二、…"章节标题切块，返回 [(章节序号, 正文)]。"""
    lines = text.splitlines()
    out: list[tuple[int, str]] = []
    cur_idx = 0
    buf: list[str] = []
    for ln in lines:
        s = re.sub(r"^#+\s*", "", ln).strip()
        m = re.match(r"^([一二三四五六七八九十]+)、", s)
        if m and len(s) < 30:
            if buf:
                out.append((cur_idx, "\n".join(buf).strip()))
            cur_idx = CN_NUM.index(m.group(1)) + 1
            buf = [s]
        else:
            buf.append(ln)
    if buf:
        out.append((cur_idx, "\n".join(buf).strip()))
    return out


def build_sources(date: str) -> list[dict[str, str]]:
    """返回与 SECTIONS_DEF 对齐的每段素材文本（排除 shpan 六、明日展望）。"""
    d = data_dir(date)
    pan = split_blocks((d / "panzh.txt").read_text(encoding="utf-8"))
    sha = split_blocks((d / "shpan.txt").read_text(encoding="utf-8"))
    bank = {"p": pan, "s": sha}
    sources: list[dict[str, str]] = []
    for sdef in SECTIONS_DEF:
        parts = [bank[tag][idx - 1][1] for tag, idx in sdef["src"] if (tag, idx - 1) in bank or True]
        sources.append({"text": "\n\n".join(parts), "view": sdef["view"], "focus": sdef["focus"]})
    return sources


def check_numbers(narration: str, source: str, global_source: str) -> tuple[list[str], list[str]]:
    """数字可溯源：不在本段素材但在全篇原文中出现 -> 警告；全篇都没有 -> 不可溯源。"""
    fatal: list[str] = []
    warn: list[str] = []
    for n in sorted(set(re.findall(r"\d+(?:\.\d+)?", narration))):
        if n in source:
            continue
        if n in global_source:
            warn.append(n)
        else:
            fatal.append(n)
    return fatal, warn


# 市场层面指标（炸板率/涨停占比等），不是个股涨跌幅，允许在任意段口播
MARKET_PCT = re.compile(
    r"(?:炸板率|涨停占比|跌停占比|涨幅|跌幅)[^0-9]{0,4}\d+(?:\.\d+)?%"
    r"|\d+(?:\.\d+)?%[^0-9]{0,4}(?:炸板率|涨停占比|跌停占比)"
)


def check_percent(text: str) -> list[str]:
    """个股涨跌幅百分比（市场层面指标已剔除）。"""
    return re.findall(r"\d+(?:\.\d+)?%", MARKET_PCT.sub(" ", text))


def check_index_points(text: str) -> list[str]:
    """检测「违规报点位」：仅当禁用指数名旁出现绝对点位值（报/收报/收于/现报/收在/报收/涨至/跌至 + 数字，
    或 数字+点）。方向词/涨跌幅百分比不算点位（百分比由 max_pct 单独约束）。
    例：'科创50大涨超2%' 合法；'科创50报1080.23点' / '科创50收于1080' 违规。"""
    out: list[str] = []
    for ix in FORBIDDEN_INDEX:
        for m in re.finditer(re.escape(ix), text):
            tail = text[m.end(): m.end() + 40]
            if re.search(r"(?:报|收报|收于|现报|收在|报收|涨至|跌至)\s*\d[\d.,]*", tail) \
               or re.search(r"\d[\d.,]*\s*点", tail):
                out.append(ix)
                break
    return out


def check_advice(text: str) -> list[str]:
    return [w for w in ADVICE_WORDS if w in text]


def check_forecast(text: str) -> list[str]:
    """前瞻性/预测表述（只描述当天已发生的事）。"""
    return [w for w in FORECAST_WORDS if w in text]


def check_no_tone(texts: list[str]) -> list[str]:
    """全片禁止任何语气词（用户要求去掉所有语气词）。"""
    errs = []
    for i, t in enumerate(texts):
        c = find_tone_words(t)
        if c:
            errs.append(f"段{i}含语气词 {'/'.join(c)}")
    return errs


def char_len(s: str) -> int:
    return len(re.sub(r"\s+", "", s))


def main() -> int:
    setup_stdio()
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()
    date = normalize_date(args.date)
    d = data_dir(date)
    script_path = d / "script.json"
    if script_path.exists() and not args.force:
        print(f"[script] 已存在 {script_path}（--force 重生成）")
        return 0

    sources = build_sources(date)
    global_source = (
        (d / "panzh.txt").read_text(encoding="utf-8")
        + "\n"
        + (d / "shpan.txt").read_text(encoding="utf-8")
    )
    for i, s in enumerate(SECTIONS_DEF):
        print(f"[script] 段{i} {s['title']} view={s['view']} focus={s['focus']} 素材 {len(sources[i]['text'])} 字", flush=True)

    user = (
        "为一份A股盘面复盘短视频写解说词，共9段：开场 + 7个复盘板块 + 收尾。\n"
        "每段只能使用该段【素材】里出现的数字与事实，数字要照抄原文，不要换算、不要新增。\n"
        "全篇口语化，像跟老股民朋友聊天，不要新闻腔、不要公文化。\n\n"
        + "\n\n".join(
            f"=== 段{i}【{s['title']}】=== 内容提示：{s.get('hint', '')}\n素材：\n{sources[i]['text']}"
            for i, s in enumerate(SECTIONS_DEF)
        )
        + "\n\n硬性要求：\n"
        "- 每段 narration 必须 60—120 个汉字。字数不够就从素材里挑细节补足（时间点/点位/家数/板块名），"
        "不要凑空话；宁可写到 110 字，不要写 50 字。每段至少 3 个完整短句。\n"
        "- 短句（≤25字一句），少用书面连接词（然而/因此/同时/此外/综上），"
        "少用公文化词（提振/边际/筑底/映射/承压/偏好/利好/预期/托底/情绪面修复），"
        "可用\"咱们/你注意/先看看/说白了/其实/不过\"。\n"
        "- 禁止\"其一…其二…\"\"首先…其次…\"列点，禁止\"这显示出/这表明\"。\n"
        "- 指数：只有\"上证指数\"能报具体点位；其它指数（深证成指/创业板指/科创50/道指/纳指/标普500/日经225/KOSPI）"
        "一律不报点位，只用方向词（大涨/上涨/微涨/持平/微跌/下跌/大跌）。\n"
        "- 板块复盘、连板复盘、个股复盘三段不念任何个股涨跌幅百分比（百分比只出现在画面表格里，"
        "市场层面如炸板率/涨停占比可念）；其它段最多念 1 个百分比（开场段最多 2 个）。\n"
        "- 不给投资建议：不出现买入/卖出/推荐/回避/仓位/加仓/减仓/止盈/止损/建仓/抄底/目标价/值得关注/可以关注。\n"
        "- 只讲当天已经发生的事：禁止预测或展望，不要用\"继续下探/继续上行/或将/大概率/惯性/明日/次日/下周/有望/预计\"这类词；"
        "收尾只做定性描述与风险提示，不给方向、不给操作。\n"
        "- 语气词：全片禁止使用任何语气词（哈/呢/哦/吧/啊/嘛/呀/啦/哟/咯/哇/嗯/呃/呗/哎/唉/喔等），每段一律直接收尾，不加语气词。\n"
        "- 只输出一个 JSON 对象，不要 Markdown 代码块，结构："
        "{\"opening\":\"...\",\"sections\":[{\"narration\":\"...\"}, ...共7个],\"closing\":\"...\"}。"
    )
    system = (
        "你是A股盘面复盘短视频的文稿策划。严格按用户给的素材与规则写解说词，"
        "不虚构数字、不给投资建议、不写书面新闻腔。"
    )

    def validate(nar: list[str]) -> list[str]:
        errs: list[str] = []
        for i, s in enumerate(SECTIONS_DEF):
            t = nar[i]
            src = sources[i]["text"]
            n = char_len(t)
            if not 60 <= n <= 120:
                errs.append(f"段{i}（{s['title']}）{n} 字，应 60—120")
            fatal, warn = check_numbers(t, src, global_source)
            if fatal:
                errs.append(f"段{i}（{s['title']}）数字不可溯源 {fatal}")
            elif warn:
                print(f"[script]   段{i}（{s['title']}）数字仅在别章出现（仍可溯源原文）{warn}", flush=True)
            adv = check_advice(t)
            if adv:
                errs.append(f"段{i}（{s['title']}）投资建议词 {adv}")
            fc = check_forecast(t)
            if fc:
                errs.append(f"段{i}（{s['title']}）前瞻性/预测表述 {fc}（只描述当天已发生的事）")
            ix = check_index_points(t)
            if ix:
                errs.append(f"段{i}（{s['title']}）违规报点位指数 {ix}")
            max_pct = s.get("max_pct", 1)
            pcts = check_percent(t)
            if len(pcts) > max_pct:
                errs.append(f"段{i}（{s['title']}）念了 {len(pcts)} 个百分比 {pcts}，上限 {max_pct}")
        errs += check_no_tone(nar)
        return errs

    def to_draft(nar: list[str]) -> dict:
        return {
            "opening": nar[0],
            "sections": [{"narration": nar[i]} for i in range(1, 8)],
            "closing": nar[8],
        }

    nar: list[str] = [""] * 9
    errors: list[str] = []
    for attempt in range(1, int(cfg("AGNES_SCRIPT_ATTEMPTS", "6")) + 1):
        prompt = user
        if errors:
            prompt = (
                user
                + "\n\n【上一版草稿（JSON）】\n"
                + json.dumps(to_draft(nar), ensure_ascii=False)
                + "\n\n【未通过的问题】\n- "
                + "\n- ".join(errors)
                + "\n\n请只修正上面列出的问题，其它段落尽量保持原样，重新输出完整 JSON。"
            )
        print(f"[script] 第 {attempt} 次调用 Agnes", flush=True)
        content, _ = agnes_chat(
            [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
            json_mode=True, max_tokens=3200,
        )
        try:
            obj = extract_json_object(content)
            opening = str(obj.get("opening", "")).strip()
            secs = obj.get("sections", [])
            closing = str(obj.get("closing", "")).strip()
            if len(secs) < 7:
                raise ValueError(f"sections 数量 {len(secs)} < 7")
            nar[0] = opening
            nar[8] = closing
            for i in range(7):
                item = secs[i]
                if isinstance(item, dict):
                    nar[i + 1] = str(item.get("narration", "")).strip()
                elif isinstance(item, str):
                    nar[i + 1] = item.strip()
                else:
                    nar[i + 1] = ""
        except Exception as e:  # noqa: BLE001
            print(f"[script] 解析失败：{e}", flush=True)
            errors = [f"解析失败：{e}"]
            continue

        # 确定性去语气词（用户要求全片去掉所有语气词）：提示词已禁用，这里兜底清洗。
        for i in range(9):
            nar[i] = strip_tone_words(nar[i])
        errors = validate(nar)
        if not errors:
            print(f"[script] 第 {attempt} 次输出校验通过（CLEAN）")
            break
        print(f"[script] 第 {attempt} 次校验未通过（{len(errors)} 项）")
        for e in errors[:12]:
            print(f"   - {e}", flush=True)

    if errors:
        raise SystemExit("[script] 校验未通过：\n" + "\n".join(errors))

    sections_out = []
    for i in range(1, 8):
        s = SECTIONS_DEF[i]
        sections_out.append({
            "kind": s["kind"],
            "title": s["title"],
            "view": s["view"],
            "focus": s["focus"],
            "narration": nar[i],
            "source_key": s["title"],
        })
    script = {
        "opening": {
            "text": nar[0],
            "view": SECTIONS_DEF[0]["view"],
            "focus": SECTIONS_DEF[0]["focus"],
            "part": "",
            "chapter": "今日盘面概览",
            "title": "今日盘面概览",
        },
        "sections": sections_out,
        "closing": nar[8],
        "closingView": SECTIONS_DEF[8]["view"],
        "closingFocus": SECTIONS_DEF[8]["focus"],
        "date": date,
        "llm": {"model": cfg("AGNES_MODEL", "agnes-3.0-flash")},
        "tone": {"words": sorted(TONE_WORDS), "allowed": 0, "max": 0},
    }
    write_json(script_path, script)
    print(f"[script] 完成：{script_path}")
    for i, s in enumerate(SECTIONS_DEF):
        print(f"   段{i} [{s['title']}] view={s['view']} focus={s['focus']} 字数={char_len(nar[i])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())