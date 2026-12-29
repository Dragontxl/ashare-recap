import React from 'react';
import { Img, staticFile } from 'remotion';
import type { ZjData } from '../types';

export type IntradayFocus = { mode: 'full' };

interface Props {
  data: ZjData;
  focus: IntradayFocus;
  progress?: number;
}

function clamp(v: number, a: number, b: number): number {
  return Math.max(a, Math.min(b, v));
}
function fmt(n: number | undefined, nd = 2): string {
  if (n === undefined || n === null || Number.isNaN(n)) return '—';
  return n.toFixed(nd);
}

export const IntradayView: React.FC<Props> = ({ data, focus, progress = 1 }) => {
  const idx = data.index;
  const reveals = idx.intradayReveals ?? [0.05, 0.5];
  const chartOp = clamp((progress - reveals[0]) / 0.08, 0, 1);
  const statsOp = clamp((progress - reveals[1]) / 0.08, 0, 1);
  // 分时线从左到右揭示
  const clipRight = (1 - chartOp) * 100;

  const stats: { label: string; value: string; color?: string }[] = [
    { label: '开盘', value: fmt(idx.open) },
    { label: '最高', value: fmt(idx.high), color: '#dc2626' },
    { label: '最低', value: fmt(idx.low), color: '#16a34a' },
    { label: '收盘', value: fmt(idx.close) },
    {
      label: '涨跌幅',
      value: `${idx.changePct >= 0 ? '+' : ''}${fmt(idx.changePct)}%`,
      color: idx.changePct >= 0 ? '#dc2626' : '#16a34a',
    },
    {
      label: '涨跌点',
      value: `${idx.change >= 0 ? '+' : ''}${fmt(idx.change)}`,
      color: idx.change >= 0 ? '#dc2626' : '#16a34a',
    },
  ];

  return (
    <div className="zj-view zj-chartview">
      <div className="zj-header">
        <div className="zj-header-left">
          <h2>📈 {idx.name} · 分时走势</h2>
          <span className="zj-date-badge">📅 {data.dateText}</span>
        </div>
        <div className="zj-header-right">
          <span className="refresh-indicator active" />
          <span className="update-time">盘中表现 · 真实行情</span>
        </div>
      </div>

      <div className="zj-chart-body">
        <div className="zj-chart-main">
          <div
            className="zj-chart-card"
            style={{
              opacity: chartOp,
              transform: `scale(${0.94 + 0.06 * chartOp})`,
            }}
          >
            <div
              className="zj-chart-clip"
              style={{ clipPath: `inset(0 ${clipRight}% 0 0)` }}
            >
              <Img src={staticFile(idx.chartIntraday)} className="zj-chart-img" />
            </div>
          </div>
        </div>

        <div
          className="zj-stat-panel"
          style={{
            opacity: statsOp,
            transform: `translateY(${(1 - statsOp) * 14}px)`,
          }}
        >
          <div className="zj-stat-title">关键点位</div>
          {stats.map((s) => (
            <div key={s.label} className="zj-stat-row">
              <span className="zj-stat-label">{s.label}</span>
              <span className="zj-stat-value" style={{ color: s.color }}>
                {s.value}
              </span>
            </div>
          ))}
          <div className="zj-stat-note">
            昨收 {fmt(idx.prevClose)} · 全天下跌 {fmt(idx.change)} 点
          </div>
        </div>
      </div>
    </div>
  );
};
