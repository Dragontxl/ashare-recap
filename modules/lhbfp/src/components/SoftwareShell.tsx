import React from 'react';
import { ElIcon, ICON } from './Icons';
import { LhbOverviewView, type OverviewFocus } from './LhbOverviewView';
import { LhbRankView, type RankFocus } from './LhbRankView';
import { LhbOrgView, type OrgFocus } from './LhbOrgView';
import { LhbSeatView, type SeatFocus } from './LhbSeatView';
import { LhbTrendView, type TrendFocus } from './LhbTrendView';
import type { Focus, LhbData, ViewName } from '../types';

/** 五个龙虎榜复盘视图标签（顺序即解说推进顺序）。 */
const TABS: { label: string; icon: readonly string[]; view: ViewName }[] = [
  { label: '龙虎榜总览', icon: ICON.Grid, view: 'overview' },
  { label: '净买卖排行', icon: ICON.Money, view: 'rank' },
  { label: '机构动向', icon: ICON.OfficeBuilding, view: 'org' },
  { label: '游资席位', icon: ICON.User, view: 'seat' },
  { label: '三日趋势', icon: ICON.Histogram, view: 'trend' },
];

export interface ViewLayer {
  view: ViewName;
  opacity: number;
  focus: Focus;
  progress: number;
}

function overviewFocus(f: Focus): OverviewFocus {
  if (f.mode === 'cards') return { mode: 'cards' };
  return { mode: 'intro' };
}
function rankFocus(f: Focus): RankFocus {
  if (f.mode === 'sell') return { mode: 'sell' };
  return { mode: 'buy' };
}
function orgFocus(f: Focus): OrgFocus {
  if (f.mode === 'sell') return { mode: 'sell' };
  return { mode: 'buy' };
}
function seatFocus(f: Focus): SeatFocus {
  if (f.mode === 'coop') return { mode: 'coop' };
  if (f.mode === 'resonance') return { mode: 'resonance' };
  return { mode: 'seats' };
}
function trendFocus(f: Focus): TrendFocus {
  if (f.mode === 'reasons') return { mode: 'reasons' };
  return { mode: 'trend' };
}

export function SoftwareShell({
  views,
  layers,
  activeView,
}: {
  views: LhbData;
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
                    {l.view === 'overview' && (
                      <LhbOverviewView
                        data={views}
                        focus={overviewFocus(l.focus)}
                        progress={l.progress}
                      />
                    )}
                    {l.view === 'rank' && (
                      <LhbRankView data={views} focus={rankFocus(l.focus)} progress={l.progress} />
                    )}
                    {l.view === 'org' && (
                      <LhbOrgView data={views} focus={orgFocus(l.focus)} progress={l.progress} />
                    )}
                    {l.view === 'seat' && (
                      <LhbSeatView data={views} focus={seatFocus(l.focus)} progress={l.progress} />
                    )}
                    {l.view === 'trend' && (
                      <LhbTrendView data={views} focus={trendFocus(l.focus)} progress={l.progress} />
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