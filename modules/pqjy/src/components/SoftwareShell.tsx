import React from 'react';
import { ElIcon, ICON } from './Icons';
import { DocViewer } from './DocViewer';
import type { HighlightRange } from '../types';

const TABS: { label: string; icon: readonly string[]; active: boolean }[] = [
  { label: '竞价封单', icon: ICON.Timer, active: false },
  { label: '盯盘时间轴', icon: ICON.TrendCharts, active: false },
  { label: '异动股票', icon: ICON.Warning, active: false },
  { label: '涨停晋级', icon: ICON.Trophy, active: false },
  { label: '文档系统', icon: ICON.Document, active: true },
  { label: '常用分享', icon: ICON.Share, active: false },
];

export interface SoftwareShellProps {
  docHtml: string;
  scrollTop: number;
  onLayoutReady: (layout: {
    clientHeight: number;
    scrollHeight: number;
    maxScroll: number;
    anchorTops: Record<string, number>;
    targets: number[];
  }) => void;
  anchorLines: (number | null)[];
  dateText: string;
  /** 当前解说段在文档中的高亮行区间（1-based 闭区间） */
  highlight?: HighlightRange | null;
}

export function SoftwareShell({
  docHtml,
  scrollTop,
  onLayoutReady,
  anchorLines,
  dateText,
  highlight,
}: SoftwareShellProps): React.JSX.Element {
  return (
    <div className="pqjy-software" data-v-app>
      <div className="app-container" data-v-app>
        <div className="layout el-container" data-v-app>
          <main className="main-content el-main" data-v-app>
            <div className="main-tabs el-tabs el-tabs--top el-tabs--border-card" data-v-app>
              <div className="el-tabs__header is-top">
                <div className="el-tabs__nav-wrap is-top">
                  <div className="el-tabs__nav-scroll">
                    <div className="el-tabs__nav is-top" role="tablist">
                      {TABS.map((tab, i) => (
                        <div
                          key={tab.label}
                          id={`tab-${i}`}
                          className={`el-tabs__item is-top${tab.active ? ' is-active' : ''}`}
                          role="tab"
                          aria-selected={tab.active ? 'true' : 'false'}
                          tabIndex={-1}
                        >
                          <span className="tab-label" data-v-app>
                            <ElIcon paths={tab.icon} />
                            {tab.label}
                          </span>
                        </div>
                      ))}
                    </div>
                  </div>
                </div>
              </div>
              <div className="el-tabs__content">
                <div
                  id="pane-docviewer"
                  className="el-tab-pane"
                  role="tabpanel"
                  aria-hidden="false"
                >
                  <DocViewer
                    docHtml={docHtml}
                    scrollTop={scrollTop}
                    onLayoutReady={onLayoutReady}
                    anchorLines={anchorLines}
                    dateText={dateText}
                    highlight={highlight}
                  />
                </div>
              </div>
            </div>
          </main>
        </div>
      </div>
    </div>
  );
}
