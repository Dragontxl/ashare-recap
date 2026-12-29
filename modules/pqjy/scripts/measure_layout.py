# -*- coding: utf-8 -*-
"""在真实浏览器（系统 Chrome + Playwright）里测量复刻界面的布局。

产出：
  public/data/<date>/doc.html        与真实后端一致的盘前纪要 HTML（含 data-line 锚点）
  public/data/<date>/probe.html      独立可打开的界面探针（引用 src/styles 下同款 CSS）
  data/<date>/layout_report.json     几何测量报告（滚动条几何、锚点 top、滚动目标）
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from common import (
    DATA_DIR,
    ROOT,
    StockLinker,
    build_panqian_html,
    data_dir,
    normalize_date,
    public_dir,
    setup_stdio,
    write_json,
)

REF_METRICS = Path(r"C:\Users\pc\AppData\Local\Temp\opencode\ref_metrics.json")
CHROME = os.environ.get("CHROME_BIN") or r"C:\Program Files\Google\Chrome\Application\chrome.exe"

PROBE_TPL = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<title>probe</title>
<link rel="stylesheet" href="../../../src/styles/element-plus.css">
<link rel="stylesheet" href="../../../src/styles/software.css">
<style>
  html,body{margin:0;padding:0;background:#f5f5f5}
</style>
</head>
<body>
<div class="pqjy-software" data-v-app>
<div class="app-container" data-v-app>
<div class="layout el-container" data-v-app>
<main class="main-content el-main" data-v-app>
<div class="main-tabs el-tabs el-tabs--top el-tabs--border-card" data-v-app>
<div class="el-tabs__header is-top"><div class="el-tabs__nav-wrap is-top"><div class="el-tabs__nav-scroll"><div class="el-tabs__nav is-top" role="tablist">{tabs}</div></div></div></div>
<div class="el-tabs__content">
<div id="pane-docviewer" class="el-tab-pane" role="tabpanel" aria-hidden="false">
<div class="doc-viewer-container" data-v-doc>
<div class="doc-viewer-header" data-v-doc>
<div class="header-right" data-v-doc>
<div class="sub-tabs" data-v-doc>
<button class="sub-tab-btn active" data-v-doc>&#128203; 盘前纪要</button>
<button class="sub-tab-btn" data-v-doc>&#128202; 竞价分析</button>
<button class="sub-tab-btn" data-v-doc>&#128196; 复盘文件</button>
<button class="sub-tab-btn" data-v-doc>&#128194; 打开本地文件</button>
</div>
<div class="search-box" data-v-doc>
<input type="text" class="search-input-header" placeholder="输入内容按回车搜索">
</div>
<div class="date-picker-box" data-v-doc>
<button class="date-nav-btn" data-v-doc>&#9650;</button>
<div class="date-input rv-date-custom" data-v-doc><span>__DATE_TEXT__</span><svg class="rv-date-cal" viewBox="0 0 24 24"><rect x="2.6" y="4.6" width="18.8" height="15.8" rx="2.4" fill="none" stroke="#fff" stroke-width="1.6"></rect><line x1="2.6" y1="9.6" x2="21.4" y2="9.6" stroke="#fff" stroke-width="1.6"></line><line x1="7.6" y1="1.8" x2="7.6" y2="5.4" stroke="#fff" stroke-width="1.6"></line><line x1="16.4" y1="1.8" x2="16.4" y2="5.4" stroke="#fff" stroke-width="1.6"></line></svg></div>
<button class="date-nav-btn" data-v-doc">&#9660;</button>
<button class="download-btn" data-v-doc>&#128230; 载入盘前纪要</button>
</div>
<button class="save-btn" data-v-doc>&#128190; 保存盘前纪要</button>
</div>
</div>
<div class="doc-viewer-main panqian-main" data-v-doc>
<div class="doc-container" data-v-doc>
<div class="doc-content" data-v-doc>__DOC_HTML__</div>
</div>
</div>
<div class="doc-viewer-footer" data-v-doc>
<div class="tips" data-v-doc>
<span class="tip" data-v-doc>&#128161; 点击股票名称：查看分时图/K线图</span>
<span class="tip" data-v-doc>&#9000;&#65039; Ctrl+点击：联动同花顺</span>
<span class="tip" data-v-doc>&#128256; 双击股票名称右下角的小三角形：联动数据文件</span>
</div>
</div>
</div>
</div>
</div>
</div>
</div>
</main>
</div>
</div>
</div>
<div class="ds-float" data-v-ai style="top:16px;left:1164px;transform:none">
<textarea data-v-ai rows="1" placeholder="输入问题，回车发送，Shift+Enter换行... (以'功夫：'开头可查询软件信息，以'笔记：'开头检索本机笔记)"></textarea>
<div class="ds-btn-wrap" data-v-ai><button class="ds-login-btn" data-v-ai>默认AI <span class="ds-arrow" data-v-ai>&#9660;</span></button></div>
<div class="ds-gear-wrap" data-v-ai><button class="ds-gear-btn" data-v-ai><i class="el-icon" style="font-size:16px"><svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1024 1024"><path fill="currentColor" d="__SETTING_PATH__"></path></svg></i></button></div>
</div>
</div>
</body>
</html>
"""

MEASURE_JS = r"""
() => {
  const out = {};
  const main = document.querySelector('.panqian-main');
  const mr = main.getBoundingClientRect();
  out.scrollHeight = main.scrollHeight;
  out.clientHeight = main.clientHeight;
  out.clientWidth = main.clientWidth;
  out.maxScroll = main.scrollHeight - main.clientHeight;
  const anchorTops = {};
  for (const el of document.querySelectorAll('.doc-content [data-line]')) {
    const line = el.getAttribute('data-line');
    anchorTops[line] = +(el.getBoundingClientRect().top - mr.top + main.scrollTop).toFixed(2);
  }
  out.anchorTops = anchorTops;
  const sel = ['.main-tabs','.el-tabs__header','.el-tabs__item','.el-tabs__item.is-active',
    '.el-tabs__content','.doc-viewer-container','.doc-viewer-header','.sub-tabs',
    '.sub-tab-btn.active','.search-input-header','.date-input','.date-nav-btn','.download-btn',
    '.save-btn','.panqian-main','.doc-container','.doc-content','.doc-viewer-footer','.tip',
    '.ds-float','.ds-float textarea','.ds-login-btn','.ds-gear-btn'];
  out.selects = {};
  for (const s of sel) {
    const el = document.querySelector(s);
    if (!el) { out.selects[s] = null; continue; }
    const r = el.getBoundingClientRect();
    out.selects[s] = {x:+r.x.toFixed(2), y:+r.y.toFixed(2), w:+r.width.toFixed(2), h:+r.height.toFixed(2)};
  }
  return out;
}
"""

MAIN_TABS_HTML = """
<div class="el-tabs__item is-top" id="tab-jjlive" role="tab" aria-selected="false" tabindex="-1"><span class="tab-label" data-v-app><i class="el-icon" style="font-size:14px"><svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1024 1024"><path fill="currentColor" d="M512 896a320 320 0 1 0 0-640 320 320 0 0 0 0 640m0 64a384 384 0 1 1 0-768 384 384 0 0 1 0 768"></path><path fill="currentColor" d="M512 320a32 32 0 0 1 32 32l-.512 224a32 32 0 1 1-64 0L480 352a32 32 0 0 1 32-32"></path><path fill="currentColor" d="M448 576a64 64 0 1 0 128 0 64 64 0 1 0-128 0m96-448v128h-64V128h-96a32 32 0 0 1 0-64h256a32 32 0 1 1 0 64z"></path></svg></i>竞价封单</span></div>
<div class="el-tabs__item is-top" id="tab-monitor" role="tab" aria-selected="false" tabindex="-1"><span class="tab-label" data-v-app><i class="el-icon" style="font-size:14px"><svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1024 1024"><path fill="currentColor" d="M128 896V128h768v768zm291.712-327.296 128 102.4 180.16-201.792-47.744-42.624-139.84 156.608-128-102.4-180.16 201.792 47.744 42.624zM816 352a48 48 0 1 0-96 0 48 48 0 0 0 96 0"></path></svg></i>盯盘时间轴</span></div>
<div class="el-tabs__item is-top" id="tab-review" role="tab" aria-selected="false" tabindex="-1"><span class="tab-label" data-v-app><i class="el-icon" style="font-size:14px"><svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1024 1024"><path fill="currentColor" d="M512 64a448 448 0 1 1 0 896 448 448 0 0 1 0-896m0 832a384 384 0 0 0 0-768 384 384 0 0 0 0 768m48-176a48 48 0 1 1-96 0 48 48 0 0 1 96 0m-48-464a32 32 0 0 1 32 32v288a32 32 0 0 1-64 0V288a32 32 0 0 1 32-32"></path></svg></i>异动股票</span></div>
<div class="el-tabs__item is-top" id="tab-jinji" role="tab" aria-selected="false" tabindex="-1"><span class="tab-label" data-v-app><i class="el-icon" style="font-size:14px"><svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1024 1024"><path fill="currentColor" d="M480 896V702.08A256.26 256.26 0 0 1 264.064 512h-32.64a96 96 0 0 1-91.968-68.416L93.632 290.88a76.8 76.8 0 0 1 73.6-98.88H256V96a32 32 0 0 1 32-32h448a32 32 0 0 1 32 32v96h88.768a76.8 76.8 0 0 1 73.6 98.88L884.48 443.52A96 96 0 0 1 792.576 512h-32.64A256.26 256.26 0 0 1 544 702.08V896h128a32 32 0 1 1 0 64H352a32 32 0 1 1 0-64zm224-448V128H320v320a192 192 0 1 0 384 0m64 0h24.576a32 32 0 0 0 30.656-22.784l45.824-152.768A12.8 12.8 0 0 0 856.768 256H768zm-512 0V256h-88.768a12.8 12.8 0 0 0-12.288 16.448l45.824 152.768A32 32 0 0 0 231.424 448z"></path></svg></i>涨停晋级</span></div>
<div class="el-tabs__item is-top is-active" id="tab-docviewer" role="tab" aria-selected="true" tabindex="-1"><span class="tab-label" data-v-app><i class="el-icon" style="font-size:14px"><svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1024 1024"><path fill="currentColor" d="M832 384H576V128H192v768h640zm-26.496-64L640 154.496V320zM160 64h480l256 256v608a32 32 0 0 1-32 32H160a32 32 0 0 1-32-32V96a32 32 0 0 1 32-32m160 448h384v64H320zm0-192h160v64H320zm0 384h384v64H320z"></path></svg></i>文档系统</span></div>
<div class="el-tabs__item is-top" id="tab-activeshare" role="tab" aria-selected="false" tabindex="-1"><span class="tab-label" data-v-app><i class="el-icon" style="font-size:14px"><svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1024 1024"><path fill="currentColor" d="m679.872 348.8-301.76 188.608a127.8 127.8 0 0 1 5.12 52.16l279.936 104.96a128 128 0 1 1-22.464 59.904l-279.872-104.96a128 128 0 1 1-16.64-166.272l301.696-188.608a128 128 0 1 1 33.92 54.272z"></path></svg></i>常用分享</span></div>
"""

SETTING_PATH = "M600.704 64a32 32 0 0 1 30.464 22.208l35.2 109.376c14.784 7.232 28.928 15.36 42.432 24.512l112.384-24.192a32 32 0 0 1 34.432 15.36L944.32 364.8a32 32 0 0 1-4.032 37.504l-77.12 85.12a357 357 0 0 1 0 49.024l77.12 85.248a32 32 0 0 1 4.032 37.504l-88.704 153.6a32 32 0 0 1-34.432 15.296L708.8 803.904c-13.44 9.088-27.648 17.28-42.368 24.512l-35.264 109.376A32 32 0 0 1 600.704 960H423.296a32 32 0 0 1-30.464-22.208L357.696 828.48a352 352 0 0 1-42.56-24.64l-112.32 24.256a32 32 0 0 1-34.432-15.36L79.68 659.2a32 32 0 0 1 4.032-37.504l77.12-85.248a357 357 0 0 1 0-48.896l-77.12-85.248A32 32 0 0 1 79.68 364.8l88.704-153.6a32 32 0 0 1 34.432-15.296l112.32 24.256c13.568-9.152 27.776-17.408 42.56-24.64l35.2-109.312A32 32 0 0 1 423.232 64H600.64zm-23.424 64H446.72l-36.352 113.088-24.512 11.968a294 294 0 0 0-34.816 20.096l-22.656 15.36-116.224-25.088-65.28 113.152 79.68 88.192-1.92 27.136a293 293 0 0 0 0 40.192l1.92 27.136-79.808 88.192 65.344 113.152 116.224-25.024 22.656 15.296a294 294 0 0 0 34.816 20.096l24.512 11.968L446.72 896h130.688l36.48-113.152 24.448-11.904a288 288 0 0 0 34.752-20.096l22.592-15.296 116.288 25.024 65.28-113.152-79.744-88.192 1.92-27.136a293 293 0 0 0 0-40.256l-1.92-27.136 79.808-88.128-65.344-113.152-116.288 24.96-22.592-15.232a288 288 0 0 0-34.752-20.096l-24.448-11.904L577.344 128zM512 320a192 192 0 1 1 0 384 192 192 0 0 1 0-384m0 64a128 128 0 1 0 0 256 128 128 0 0 0 0-256"


def build_doc_html(date: str) -> str:
    d = data_dir(date)
    text = (d / "panqian.txt").read_text(encoding="utf-8")
    linker = StockLinker(DATA_DIR / "A_stock_list.csv")
    html, _ = build_panqian_html(text, linker)
    (public_dir(date) / "doc.html").write_text(html, encoding="utf-8")
    return html


def write_probe(date: str, doc_html: str, date_text: str) -> Path:
    html = (
        PROBE_TPL.replace("__DOC_HTML__", doc_html)
        .replace("__DATE_TEXT__", date_text)
        .replace("__SETTING_PATH__", SETTING_PATH)
        .replace("{tabs}", MAIN_TABS_HTML)
    )
    p = public_dir(date) / "probe.html"
    p.write_text(html, encoding="utf-8")
    return p


def measure(probe: Path) -> dict:
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=CHROME, headless=True)
        page = browser.new_page(viewport={"width": 1600, "height": 700}, device_scale_factor=1)
        page.goto(probe.resolve().as_uri(), wait_until="load")
        page.wait_for_selector(".doc-content [data-line]", state="attached")
        page.wait_for_timeout(200)
        data = page.evaluate(MEASURE_JS)
        browser.close()
    return data


def compare_with_ref(data: dict) -> dict:
    """与真实 Vue 界面基准（ref_metrics.json）比对关键几何。"""
    if not REF_METRICS.exists():
        return {"available": False}
    ref = json.loads(REF_METRICS.read_text(encoding="utf-8"))
    ref_anchor = ref.get("anchors") or {}
    ref_anchor = {str(k): float(v["top"]) for k, v in ref_anchor.items() if isinstance(v, dict)}
    anchors = data.get("anchorTops") or {}
    diffs = []
    for line, top in anchors.items():
        if line in ref_anchor:
            diffs.append({"line": int(line), "probe": round(top, 2), "ref": ref_anchor[line],
                          "delta": round(top - ref_anchor[line], 2)})
    return {"available": True, "anchor_deltas": diffs,
            "max_abs_delta": max((abs(d["delta"]) for d in diffs), default=0.0),
            "ref_scroll": ref.get("scroll"), "probe_scroll": {
                "scrollHeight": data.get("scrollHeight"),
                "clientHeight": data.get("clientHeight"),
                "clientWidth": data.get("clientWidth")}}


def main() -> int:
    setup_stdio()
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    ap.add_argument("--no-browser", action="store_true")
    args = ap.parse_args()
    date = normalize_date(args.date)

    doc_html = build_doc_html(date)
    date_text = f"{date[0:4]}/{date[4:6]}/{date[6:8]}"
    probe = write_probe(date, doc_html, date_text)
    print(f"[layout] 探针已生成 {probe}")

    if args.no_browser:
        return 0

    data = measure(probe)
    cmp = compare_with_ref(data)
    anchors = {str(k): round(float(v), 2) for k, v in data["anchorTops"].items()}
    report = {
        "date": date,
        "clientHeight": data["clientHeight"],
        "clientWidth": data["clientWidth"],
        "scrollHeight": data["scrollHeight"],
        "maxScroll": round(float(data["maxScroll"]), 2),
        "anchorTops": anchors,
        "comparison": cmp,
        "selects": data.get("selects"),
    }
    write_json(data_dir(date) / "layout_report.json", report)
    print(f"[layout] scrollHeight={data['scrollHeight']} clientHeight={data['clientHeight']} "
          f"clientWidth={data['clientWidth']} maxScroll={report['maxScroll']}")
    if cmp.get("available"):
        print(f"[layout] 与真实界面基准的最大锚点偏差：{cmp['max_abs_delta']}px")
        for d in cmp["anchor_deltas"][:10]:
            print("   line", d["line"], "probe", d["probe"], "ref", d["ref"], "Δ", d["delta"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
