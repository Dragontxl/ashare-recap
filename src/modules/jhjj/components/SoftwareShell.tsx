import React from 'react';
import { ElIcon, ICON } from './Icons';
import { JingjiaDocViewer } from './JingjiaDocViewer';
import { JjliveView, type JjliveLayoutReady } from './JjliveView';
import type { HighlightRange, JjliveData, TableLayout, ViewName } from '../types';

const TABS: { label: string; icon: readonly string[] }[] = [
  { label: '竞价封单', icon: ICON.Timer },
  { label: '盯盘时间轴', icon: ICON.TrendCharts },
  { label: '异动股票', icon: ICON.Warning },
  { label: '涨停晋级', icon: ICON.Trophy },
  { label: '文档系统', icon: ICON.Document },
  { label: '常用分享', icon: ICON.Share },
];

export interface SoftwareShellProps {
  docHtml: string;
  jjlive: JjliveData;
  /** jingjia 文档滚动位置 */
  scrollTop: number;
  /** jjlive 各表格滚动位置 */
  jjliveScrollTops: Record<string, number>;
  /** 当前视图（决定主标签激活项与可见内容） */
  activeView: ViewName;
  onJingjiaLayoutReady: (l: {
    clientHeight: number;
    scrollHeight: number;
    maxScroll: number;
    anchorTops: Record<string, number>;
  }) => void;
  onJjliveLayoutReady: (l: JjliveLayoutReady) => void;
  /** 当前解说段在 jingjia 文档中的高亮行区间 */
  highlight?: HighlightRange | null;
  /** 当前字幕在 jjlive 中要高亮的数据点：'stats:<key>' 或 'stock:<code>' */
  highlightTargets: string[];
  dateText: string;
}

export function SoftwareShell({
  docHtml,
  jjlive,
  scrollTop,
  jjliveScrollTops,
  activeView,
  onJingjiaLayoutReady,
  onJjliveLayoutReady,
  highlight,
  highlightTargets,
  dateText,
}: SoftwareShellProps): React.JSX.Element {
  const activeTab = activeView === 'jjlive' ? 0 : 4;
  return (
    <div className="jhjj-software" data-v-app>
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
                          className={`el-tabs__item is-top${i === activeTab ? ' is-active' : ''}`}
                          role="tab"
                          aria-selected={i === activeTab ? 'true' : 'false'}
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
                  id="pane-jjlive"
                  className="el-tab-pane"
                  role="tabpanel"
                  aria-hidden={activeView !== 'jjlive' ? 'true' : 'false'}
                  style={{ display: activeView === 'jjlive' ? 'block' : 'none' }}
                >
                  <JjliveView
                    data={jjlive}
                    scrollTops={jjliveScrollTops}
                    highlightTargets={highlightTargets}
                    onLayoutReady={onJjliveLayoutReady}
                  />
                </div>
                <div
                  id="pane-jingjia"
                  className="el-tab-pane"
                  role="tabpanel"
                  aria-hidden={activeView !== 'jingjia' ? 'true' : 'false'}
                  style={{ display: activeView === 'jingjia' ? 'block' : 'none' }}
                >
                  <JingjiaDocViewer
                    docHtml={docHtml}
                    scrollTop={scrollTop}
                    onLayoutReady={onJingjiaLayoutReady}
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
