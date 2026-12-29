import React from 'react';
import { ElIcon, ICON } from './Icons';
import { SentimentView, type SentimentFocus } from './SentimentView';
import { IntradayView, type IntradayFocus } from './IntradayView';
import { KlineView, type KlineFocus } from './KlineView';
import { OutlookView, type OutlookFocus } from './OutlookView';
import type { Focus, ViewName, ZjData } from '../types';

const TABS: { label: string; icon: readonly string[]; view: ViewName }[] = [
  { label: '市场情绪', icon: ICON.Grid, view: 'sentiment' },
  { label: '上证分时', icon: ICON.TrendCharts, view: 'intraday' },
  { label: '上证日K', icon: ICON.Histogram, view: 'kline' },
  { label: '后市观察', icon: ICON.OfficeBuilding, view: 'outlook' },
];

export interface ViewLayer {
  view: ViewName;
  opacity: number;
  focus: Focus;
  progress: number;
}

function sentimentFocus(f: Focus): SentimentFocus {
  return { mode: 'intro' };
}
function intradayFocus(f: Focus): IntradayFocus {
  return { mode: 'full' };
}
function klineFocus(f: Focus): KlineFocus {
  return { mode: 'full' };
}
function outlookFocus(f: Focus): OutlookFocus {
  if (f.mode === 'risks') return { mode: 'risks' };
  return { mode: 'structure' };
}

export function SoftwareShell({
  views,
  layers,
  activeView,
}: {
  views: ZjData;
  layers: ViewLayer[];
  activeView: ViewName;
}): React.JSX.Element {
  const activeTab = TABS.findIndex((t) => t.view === activeView);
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
              <div className="el-tabs__content" style={{ position: 'relative' }}>
                {layers.map((l, i) => (
                  <div
                    key={l.view + i}
                    className="el-tab-pane"
                    role="tabpanel"
                    style={{
                      position: layers.length > 1 ? 'absolute' : 'static',
                      inset: 0,
                      opacity: l.opacity,
                      pointerEvents: 'none',
                    }}
                  >
                    {l.view === 'sentiment' && (
                      <SentimentView data={views} focus={sentimentFocus(l.focus)} progress={l.progress} />
                    )}
                    {l.view === 'intraday' && (
                      <IntradayView data={views} focus={intradayFocus(l.focus)} progress={l.progress} />
                    )}
                    {l.view === 'kline' && (
                      <KlineView data={views} focus={klineFocus(l.focus)} progress={l.progress} />
                    )}
                    {l.view === 'outlook' && (
                      <OutlookView data={views} focus={outlookFocus(l.focus)} progress={l.progress} />
                    )}
                  </div>
                ))}
              </div>
            </div>
          </main>
        </div>
      </div>
    </div>
  );
}
