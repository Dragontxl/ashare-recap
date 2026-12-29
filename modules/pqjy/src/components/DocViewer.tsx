import React, { useLayoutEffect, useMemo, useRef } from 'react';
import type { HighlightRange } from '../types';

export interface LayoutReady {
  clientHeight: number;
  scrollHeight: number;
  maxScroll: number;
  anchorTops: Record<string, number>;
  targets: number[];
}

export interface DocViewerProps {
  docHtml: string;
  scrollTop: number;
  onLayoutReady: (layout: LayoutReady) => void;
  /** 每个解说段落的锚点行号（1-based），用于运行时测量目标 scrollTop */
  anchorLines: (number | null)[];
  dateText: string;
  /** 当前解说段在文档中的高亮行区间（1-based 闭区间） */
  highlight?: HighlightRange | null;
}

/** 复刻 zh-CN 下 Chrome 原生 date input 的日历图标 */
function CalendarIcon(): React.JSX.Element {
  return (
    <svg className="rv-date-cal" viewBox="0 0 24 24" aria-hidden="true">
      <rect
        x="2.6"
        y="4.6"
        width="18.8"
        height="15.8"
        rx="2.4"
        fill="none"
        stroke="#fff"
        strokeWidth="1.6"
      />
      <line x1="2.6" y1="9.6" x2="21.4" y2="9.6" stroke="#fff" strokeWidth="1.6" />
      <line x1="7.6" y1="1.8" x2="7.6" y2="5.4" stroke="#fff" strokeWidth="1.6" />
      <line x1="16.4" y1="1.8" x2="16.4" y2="5.4" stroke="#fff" strokeWidth="1.6" />
    </svg>
  );
}

export function DocViewer({
  docHtml,
  scrollTop,
  onLayoutReady,
  anchorLines,
  dateText,
  highlight,
}: DocViewerProps): React.JSX.Element {
  const mainRef = useRef<HTMLDivElement | null>(null);

  // 首帧测量真实 DOM 布局（与目标软件同一套 CSS/字体），再上报
  useLayoutEffect(() => {
    const el = mainRef.current;
    if (!el) return;
    el.scrollTop = 0;
    // 容器位于 transform: scale(1.2) 祖先下：getBoundingClientRect() 为缩放后坐标，
    // 而 scrollHeight/clientHeight/scrollTop 为未缩放值。这里归一化回 1600×700 坐标系。
    const rectH = el.getBoundingClientRect().height;
    const clientH = el.clientHeight;
    const k = rectH > 0 && clientH > 0 ? rectH / clientH : 1;
    const inv = 1 / k;
    const elTop = el.getBoundingClientRect().top;
    const anchorTops: Record<string, number> = {};
    for (const br of el.querySelectorAll<HTMLElement>('[data-line]')) {
      const line = br.getAttribute('data-line');
      if (!line) continue;
      anchorTops[line] = (br.getBoundingClientRect().top - elTop) * inv + el.scrollTop;
    }
    const clientHeight = el.clientHeight;
    const scrollHeight = el.scrollHeight;
    const maxScroll = Math.max(0, scrollHeight - clientHeight);
    const targets: number[] = [];
    let prev = 0;
    for (let i = 0; i < anchorLines.length; i++) {
      const line = anchorLines[i];
      if (i === 0) {
        targets.push(0);
        prev = 0;
      } else if (line == null) {
        // 收尾等无锚点段落：保持上一段位置
        targets.push(prev);
      } else {
        const top = anchorTops[String(line)];
        if (top == null) {
          targets.push(prev);
        } else {
          prev = Math.max(0, Math.min(top - 90, maxScroll));
          targets.push(prev);
        }
      }
    }
    onLayoutReady({ clientHeight, scrollHeight, maxScroll, anchorTops, targets });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useLayoutEffect(() => {
    const el = mainRef.current;
    if (!el) return;
    if (Math.abs(el.scrollTop - scrollTop) > 0.01) {
      el.scrollTop = scrollTop;
    }
  });

  // 高亮当前解说段对应的段落块：给 [data-line] 落在 [start,end] 的元素加 rv-highlight 类
  useLayoutEffect(() => {
    const el = mainRef.current;
    if (!el) return;
    const range = highlight;
    for (const node of el.querySelectorAll<HTMLElement>('[data-line]')) {
      const line = Number(node.getAttribute('data-line'));
      if (!Number.isFinite(line)) continue;
      const active = range != null && line >= range.start && line <= range.end;
      node.classList.toggle('rv-highlight', active);
    }
  }, [highlight]);

  const doc = useMemo(() => ({ __html: docHtml }), [docHtml]);

  return (
    <div className="doc-viewer-container" data-v-doc>
      <div className="doc-viewer-header" data-v-doc>
        <div className="header-right" data-v-doc>
          <div className="sub-tabs" data-v-doc>
            <button className="sub-tab-btn active" data-v-doc>
              {' 📋 盘前纪要 '}
            </button>
            <button className="sub-tab-btn" data-v-doc>
              {' 📊 竞价分析 '}
            </button>
            <button className="sub-tab-btn" data-v-doc>
              {' 📄 复盘文件 '}
            </button>
            <button className="sub-tab-btn" data-v-doc>
              {' 📂 打开本地文件 '}
            </button>
          </div>
          <div className="search-box" data-v-doc>
            <input
              type="text"
              className="search-input-header"
              placeholder="输入内容按回车搜索"
              readOnly
            />
          </div>
          <div className="date-picker-box" data-v-doc>
            <button className="date-nav-btn" data-v-doc>
              ▲
            </button>
            <div className="date-input rv-date-custom" data-v-doc>
              <span>{dateText}</span>
              <CalendarIcon />
            </div>
            <button className="date-nav-btn" data-v-doc>
              ▼
            </button>
            <button className="download-btn" data-v-doc>
              {' 📥 载入盘前纪要 '}
            </button>
          </div>
          <button className="save-btn" data-v-doc>
            {' 💾 保存盘前纪要 '}
          </button>
        </div>
      </div>

      <div ref={mainRef} className="doc-viewer-main panqian-main" data-v-doc>
        <div className="doc-container" data-v-doc>
          <div className="doc-content" data-v-doc dangerouslySetInnerHTML={doc} />
        </div>
      </div>

      <div className="doc-viewer-footer" data-v-doc>
        <div className="tips" data-v-doc>
          <span className="tip" data-v-doc>
            {'💡 点击股票名称：查看分时图/K线图'}
          </span>
          <span className="tip" data-v-doc>
            {'⌨️ Ctrl+点击：联动同花顺'}
          </span>
          <span className="tip" data-v-doc>
            {'🔀 双击股票名称右下角的小三角形：联动数据文件'}
          </span>
        </div>
      </div>
    </div>
  );
}
