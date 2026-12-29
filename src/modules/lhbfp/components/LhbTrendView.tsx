import React from 'react';
import type { LhbData } from '../types';

/* ============================================================
   三日趋势（trend）：三日趋势对比表（focus.trend）/ 异动原因统计（focus.reasons）。
   - trend：维度 × 三日对比表，当日列橙色高亮；行揭示随解说
   - reasons：异动原因分类横向条形（次数归一），逐项揭示
   揭示时机由 build_timeline 注入 trend[i].reveal / reasons[i].reveal。
   ============================================================ */

export type TrendFocus = { mode: 'trend' } | { mode: 'reasons' };

interface LhbTrendViewProps {
  data: LhbData;
  focus: TrendFocus;
  progress?: number;
}

function clamp(v: number, a: number, b: number): number {
  return Math.max(a, Math.min(b, v));
}

export const LhbTrendView: React.FC<LhbTrendViewProps> = ({ data, focus, progress = 1 }) => {
  const reveal = (t: number) => clamp((progress - t) / 0.05, 0, 1);
  const isReasons = focus.mode === 'reasons';

  return (
    <div className="lhb-view lhb-trend">
      <div className="lhb-header">
        <div className="lhb-header-left">
          <h2>📊 三日趋势</h2>
          <span className="lhb-date-badge">📅 {data.dateText || '2026-12-25'}</span>
        </div>
        <div className="lhb-toggle">
          <span className={'lhb-toggle-btn' + (isReasons ? '' : ' active')}>三日趋势</span>
          <span className={'lhb-toggle-btn' + (isReasons ? ' active' : '')}>异动原因</span>
        </div>
      </div>

      {!isReasons ? (
        <div className="lhb-body lhb-trend-body">
          <div className="lhb-trend-cols">
            <span style={{ width: 200 }}>维度</span>
            <span style={{ flex: 1 }}>12月23日</span>
            <span style={{ flex: 1 }}>12月24日</span>
            <span className="today" style={{ flex: 1 }}>
              12月25日（当日）
            </span>
          </div>
          {data.trend.map((r, i) => {
            const op = reveal(r.reveal ?? i * 0.08 + 0.05);
            return (
              <div
                key={r.dim + i}
                className="lhb-trend-row"
                style={{ opacity: op, transform: `translateX(${(1 - op) * -12}px)` }}
              >
                <span className="lhb-trend-dim" style={{ width: 200 }}>
                  {r.dim}
                </span>
                <span style={{ flex: 1 }}>{r.d1}</span>
                <span style={{ flex: 1 }}>{r.d2}</span>
                <span className="today" style={{ flex: 1 }}>
                  {r.d3}
                </span>
              </div>
            );
          })}
        </div>
      ) : (
        <div className="lhb-body lhb-reason-body">
          <div className="lhb-reason-head">
            <span>异动原因分类</span>
            <span className="lhb-reason-note">当日龙虎榜上榜原因统计</span>
          </div>
          {data.reasons.map((r, i) => {
            const op = reveal(r.reveal ?? i * 0.07 + 0.05);
            const maxCount = Math.max(1, ...data.reasons.map((x) => x.count));
            const w = Math.max(5, (r.count / maxCount) * 100);
            return (
              <div
                key={r.name + i}
                className="lhb-reason-row"
                style={{ opacity: op, transform: `translateY(${(1 - op) * 10}px)` }}
              >
                <span className="lhb-reason-name" style={{ width: 220 }}>
                  {r.name}
                </span>
                <span className="lhb-reason-bar-cell">
                  <span className="lhb-reason-bar" style={{ width: `${w}%` }} />
                  <span className="lhb-reason-count">{r.count}家</span>
                </span>
                <span className="lhb-reason-note-text">{r.note}</span>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
};