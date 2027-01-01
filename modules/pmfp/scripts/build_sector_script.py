# -*- coding: utf-8 -*-
"""数据驱动生成 seg_3「板块复盘」解说词（与 select_boards/select_board_stocks 的选中对齐）。

用法:
    python scripts/build_sector_script.py --date 20261225            # v2 确定性，生成并打印
    python scripts/build_sector_script.py --date 20261225 --tier2    # v2 叠加 LLM 编辑层（只填定性/催化/总评）
    python scripts/build_sector_script.py --date 20261225 --write    # 写回 script.json 中 kind=='sector' 的段

v2 增强（确定性，无 LLM）：
    - 昨日对比：昨日归档某板块涨停家数 → 断崖式兑现（昨多今少+跌停）/ 放量走强（今多于昨）。
    - 同类点名个股合并：同一理由的个股用顿号合并（"立航、东华能源、盈新发展连续跌停"）。
    - 市场总评：高位题材退潮（跌停>>涨停）+ 资金抱团（resonance.strong 首位）。

Tier 2（LLM 编辑层，可选）：
    - 输入：每板块「评价卡」（数据事实）+ 大盘卡，小上下文喂 Agnes。
    - LLM 只填 3 类：每板块 qual（定性词）、catalyst（催化/逻辑）、市场 overall（总评）。
    - 最终句：{板块}今天{qual}，涨停{n}家、跌停{m}家、炸板{k}家。{catalyst}（数字永远代码填）。
    - 三道保险：LLM 输出含 "n家"/预测词/投资建议/个股涨跌幅 → 该校回退 v2；无 LLM/失败 → 整段回退 v2。

硬约束：板块段不念个股涨跌幅（只用"涨停/连续跌停/四连板"等定性词）；
无预测词（明日/有望/或将）；无投资建议；SKIP_PLATES 不解说。
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

from build_views import SKIP_PLATES, plate_pool_stats
from common import DATA_DIR, agnes_chat, data_dir, extract_json_object, normalize_date, setup_stdio, write_json

_CN_NUM = {'1': '一', '2': '二', '3': '三', '4': '四', '5': '五', '6': '六', '7': '七', '8': '八', '9': '九'}

# Tier 2 校验：LLM 禁写数字家数 / 预测词 / 投资建议 / 个股涨跌幅（数字必须代码填）
NUM_PAT = re.compile(r'\d+\s*家')
PCT_PAT = re.compile(r'\d+\.?\d*\s*%')
FORECAST_WORDS = ['明日', '次日', '下周', '有望', '或将', '预计', '大概率', '或将延续', '继续下探', '继续走低', '继续上行']
ADVICE_WORDS = ['买入', '卖出', '加仓', '减仓', '建议', '推荐', '回避', '仓位', '止盈', '止损', '抄底', '梭哈', '目标价']
SYSTEM_PROMPT = (
    '你是 A 股盘面复盘文案编辑。只做「定性评价」，禁止写任何数字家数、涨跌幅、点位，'
    '禁止点名具体个股（个股由系统生成），禁止预测后市（明日/有望/或将），禁止投资建议'
    '（买入/卖出/加仓/减仓/推荐）。输出严格 JSON：'
    '{"boards":[{"plate":"","qual":"","catalyst":""}],"market":{"overall":""}}。'
    'qual=板块当日走势定性词（6-10字，如"多空对峙""断崖式兑现""逆势走强""明显退潮"），'
    'catalyst=该板块当日催化/逻辑一句（15-30字，不提个股、不带句号），'
    'overall=市场级总评一句（15-40字，不提个股、不带句号）。'
)


def load_json(path):
    return json.load(open(path, encoding='utf-8'))


def load_prev_archive(date: str):
    """最近一个早于 date 且已归档的 archive.json（昨日板块涨停家数用）。"""
    prev = None
    for p in sorted(DATA_DIR.iterdir()):
        if not p.is_dir() or len(p.name) != 8:
            continue
        if p.name >= date:
            continue
        f = p / 'archive.json'
        if f.exists():
            prev = f
    return load_json(prev) if prev else None


def prev_limitup_by_plate(prev_archive):
    """昨日每板块涨停家数 {plate: n}（规则一.5 口径一致）。"""
    if not prev_archive:
        return {}
    stats = plate_pool_stats(prev_archive['review'])
    return {p: len(b['limitUp']) for p, b in stats.items()}


def cn_height(value: str) -> str:
    digits = ''.join(ch for ch in value if ch.isdigit())
    if not digits:
        return ''
    return ''.join(_CN_NUM.get(ch, ch) for ch in digits)


def count_str(up: int, dn: int, brk: int) -> str:
    """计数句，省略 0 家项：'涨停8家、跌停8家、炸板1家'；'跌停3家'（0家不提及）。"""
    parts = []
    if up:
        parts.append(f'涨停{up}家')
    if dn:
        parts.append(f'跌停{dn}家')
    if brk:
        parts.append(f'炸板{brk}家')
    return '、'.join(parts) if parts else '无涨停跌停'


def trend_word(plate, counts, resonance):
    up, dn, brk = counts
    weak = any(w.get('name') and plate in w['name'] for w in resonance.get('weak', []))
    strong = any(s.get('name') and plate in s['name'] for s in resonance.get('strong', []))
    if weak and dn >= max(up, 3):
        return '共振杀跌'
    if strong:
        return '逆势走强'
    if up >= 6:
        return '涨停家数居前'
    if dn >= 3 and up <= 2:
        return '明显退潮'
    if up >= 2:
        return '局部走强'
    return '分化'


def stock_kind(stock, height):
    """点名个股 → (定性词, 名称)。"""
    r = set(stock['reasons'])
    name = stock['name']
    if '今日最高板' in r:
        return (f'{height}连板' if height else '今日最高板', name)
    if '一字板' in r:
        return ('一字涨停', name)
    if '天地板' in r:
        return ('天地板', name)
    if '地天板' in r:
        return ('地天板', name)
    if '连续跌停' in r:
        return ('连续跌停', name)
    if '创科连板' in r:
        return ('连续两板', name)
    if '昨日最高板' in r:
        return ('昨日最高板', name)
    return ('异动', name)


def board_summary(plate, counts, prev_up, resonance):
    """板块总起句：昨日对比（断崖/放量）优先，否则计数+定性。"""
    up, dn, brk = counts
    if prev_up is not None and up <= 2 and prev_up >= 5 and dn >= 3:
        # 0 家不提及（用户规则）：up==0 → 涨停归零，不说「只剩0家」
        today = f'今天涨停归零' if up == 0 else f'今天只剩{up}家涨停'
        return f'{plate}断崖式兑现。昨天{prev_up}家涨停，{today}，{dn}家跌停。'
    if prev_up is not None and up >= prev_up + 3 and up >= 4:
        return f'{plate}放量走强。涨停从昨天{prev_up}家升到{up}家。'
    w = trend_word(plate, counts, resonance)
    return f'{plate}今天{w}，{count_str(up, dn, brk)}。'


def market_wrap(overview, resonance):
    stats = {s['label']: s for s in overview.get('stats', [])}
    try:
        up_cnt = int(str(stats['涨停家数']['today']).strip())
        dn_cnt = int(str(stats['跌停家数']['today']).strip())
    except (KeyError, ValueError):
        up_cnt, dn_cnt = 0, 0
    parts = []
    if dn_cnt > up_cnt * 2:
        parts.append('高位题材集体退潮')
    elif up_cnt > dn_cnt:
        parts.append('做多情绪回暖')
    else:
        parts.append('多空分歧加大')
    if dn_cnt > up_cnt:
        strong = resonance.get('strong') or []
        if strong and strong[0].get('name'):
            parts.append(f"资金抱团{strong[0]['name']}")
    return '，'.join(parts) + '。' if parts else ''


def board_stock_sentence(bd, height):
    """板块内点名个股句（同类合并，数据驱动）。"""
    groups = {}
    for x in bd['selected']:
        kind, name = stock_kind(x, height)
        groups.setdefault(kind, []).append(name)
    return ''.join(f"{'、'.join(names)}{kind}。" for kind, names in groups.items())


# ---------------------------------------------------------------------------
# Tier 2：LLM 编辑层
# ---------------------------------------------------------------------------

def build_eval_cards(boards, prev_map, overview, resonance):
    """评价卡输入（小上下文）：每板块数据事实 + 大盘卡。数字全为事实，供 LLM 理解。"""
    stats = {s['label']: s for s in overview.get('stats', [])}
    lines = ['【大盘】']
    for label in ('涨停家数', '跌停家数', '炸板家数', '最高板'):
        s = stats.get(label)
        if s:
            lines.append(f"- {label}：{s.get('today', '')}")
    lines.append('')
    for bd in boards:
        if bd['plate'] in SKIP_PLATES:
            continue
        c = bd['counts']
        prev = prev_map.get(bd['plate'])
        lines.append(f"【板块】{bd['plate']}")
        lines.append(f"- 今日：涨停{c['limitUp']} 跌停{c['down']} 炸板{c['broken']}"
                     f"（规则：{'、'.join(bd['rules'])}）")
        if prev is not None:
            lines.append(f"- 昨日：涨停{prev}")
        names = [x['name'] for x in bd['selected']]
        if names:
            lines.append(f"- 点名个股：{'、'.join(names)}")
        lines.append('')
    return '\n'.join(lines).strip()


def llm_fill(boards, prev_map, overview, resonance):
    """Agnes 填 qual/catalyst/overall。返回 {plate: (qual, catalyst)} + market，或 None（回退 v2）。"""
    cards = build_eval_cards(boards, prev_map, overview, resonance)
    prompt = cards + '\n\n请按 system 要求输出 JSON。'
    try:
        content, _ = agnes_chat(
            [{'role': 'system', 'content': SYSTEM_PROMPT}, {'role': 'user', 'content': prompt}],
            json_mode=True, max_tokens=2000, temperature=0.3,
        )
        obj = extract_json_object(content)
    except Exception as e:  # noqa: BLE001
        print(f'[sector] Tier2 LLM 失败，整段回退 v2：{e}', flush=True)
        return None
    # 被点名个股名（规则二）：LLM 不得提及，个股句由代码生成
    all_names = [x['name'] for bd in boards for x in bd['selected']]
    bad_names = lambda s: any(n and n in s for n in all_names)  # noqa: E731
    filled = {}
    for item in obj.get('boards') or []:
        if not isinstance(item, dict):
            continue
        plate = str(item.get('plate', '')).strip()
        if not plate:
            continue
        qual = str(item.get('qual', '')).strip().rstrip('。')
        catalyst = str(item.get('catalyst', '')).strip().rstrip('。')
        # 校验：禁数字家数 / 涨跌幅 / 预测词 / 投资建议 / 点名个股 → 该板块回退 v2
        bad = (NUM_PAT.search(qual) or PCT_PAT.search(qual) or NUM_PAT.search(catalyst)
               or PCT_PAT.search(catalyst) or bad_names(qual) or bad_names(catalyst))
        bad = bad or any(w in qual or w in catalyst for w in FORECAST_WORDS + ADVICE_WORDS)
        if bad:
            print(f'[sector] Tier2 {plate} 校验未过，该板块回退 v2（含数字/预测/建议/个股名）', flush=True)
            continue
        filled[plate] = (qual, catalyst)
    mkt = obj.get('market')
    overall = ''
    if isinstance(mkt, dict):
        overall = str(mkt.get('overall', '')).strip().rstrip('。')
    elif isinstance(mkt, str):
        overall = mkt.strip().rstrip('。')
    if (NUM_PAT.search(overall) or PCT_PAT.search(overall) or bad_names(overall)
            or any(w in overall for w in FORECAST_WORDS + ADVICE_WORDS)):
        print('[sector] Tier2 market 校验未过，回退 v2 总评', flush=True)
        overall = ''
    return {'boards': filled, 'market': overall}


def build(views, panmian, prev_archive, tier2=False):
    boards = views['monitor']['boards']
    resonance = panmian.get('resonance', {'strong': [], 'weak': []})
    overview = panmian.get('overview', {})
    prev_map = prev_limitup_by_plate(prev_archive)
    height = ''
    for it in views['jinji']['ladder']['summary']['items']:
        if it['key'] == 'height':
            height = cn_height(it['value'])

    filled = None
    if tier2:
        filled = llm_fill(boards, prev_map, overview, resonance)
        if filled:
            print(f'[sector] Tier2 覆盖 {len(filled["boards"])} 板块'
                  + (f'，市场总评 {"有" if filled["market"] else "回退 v2"}'), flush=True)

    segs = []
    for bd in boards:
        plate = bd['plate']
        if plate in SKIP_PLATES:
            continue
        c = bd['counts']
        up, dn, brk = c['limitUp'], c['down'], c['broken']
        prev_up = prev_map.get(plate)
        # 断崖/放量：含昨日对比数字，必须代码生成（可溯源），LLM 不覆盖起句
        cliff = prev_up is not None and up <= 2 and prev_up >= 5 and dn >= 3
        surge = prev_up is not None and up >= prev_up + 3 and up >= 4
        pair = (filled or {}).get('boards', {}).get(plate) if filled else None
        if cliff or surge:
            segs.append(board_summary(plate, (up, dn, brk), prev_up, resonance))
            if pair and pair[1]:
                segs.append(pair[1] + '。')
        elif pair and pair[0]:
            # Tier 2：定性/催化由 LLM 填，数字代码填（0 家不提及）
            segs.append(f'{plate}今天{pair[0]}，{count_str(up, dn, brk)}。')
            if pair[1]:
                segs.append(pair[1] + '。')
        else:
            segs.append(board_summary(plate, (up, dn, brk), prev_up, resonance))
        segs.append(board_stock_sentence(bd, height))

    if filled and filled['market']:
        wrap = filled['market'] + '。'
    else:
        wrap = market_wrap(overview, resonance)
    return ''.join(segs) + (wrap or '')


def main() -> int:
    setup_stdio()
    ap = argparse.ArgumentParser()
    ap.add_argument('--date', required=True)
    ap.add_argument('--tier2', action='store_true', help='叠加 LLM 编辑层（失败自动回退 v2）')
    ap.add_argument('--write', action='store_true', help='写回 script.json 的 sections[3]')
    args = ap.parse_args()
    date = normalize_date(args.date)
    d = data_dir(date)
    views = load_json(d / 'views.json')
    panmian = load_json(d / 'panmian.json')
    narration = build(views, panmian, load_prev_archive(date), tier2=args.tier2)
    print(f'[sector] seg_3 解说词（{"Tier2" if args.tier2 else "v2"}，{len(narration)} 字）：\n{narration}')
    if args.write:
        sp = d / 'script.json'
        if not sp.exists():
            raise SystemExit('[sector] 缺 script.json：先跑 generate_script（或 run_daily --script）')
        script = load_json(sp)
        sections = script.get('sections', [])
        idx = next((i for i, sec in enumerate(sections) if sec.get('kind') == 'sector'), None)
        if idx is None:
            raise SystemExit('[sector] script.json 中找不到 kind=="sector" 的段')
        old = sections[idx]['narration']
        sections[idx]['narration'] = narration
        write_json(sp, script)
        print(f'[sector] 已写回 {sp} sections[{idx}]（原 {len(old)} 字 → {len(narration)} 字）')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
