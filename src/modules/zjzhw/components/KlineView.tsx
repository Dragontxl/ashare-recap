import React from 'react';
import { Img, staticFile } from 'remotion';
import type { ZjData } from '../types';

export type KlineFocus = { mode: 'full' };

interface Props {
  data: ZjData;
  focus: KlineFocus;
  progress?: number;
}

function clamp(v: number, a: number, b: number): number {
  return Math.max(a, Math.min(b, v));
}
function fmt(n: number | undefined, nd = 2): string {
  if (n === undefined || n === null || Number.isNaN(n)) return '—';
  return n.toFixed(nd);
}

export const KlineView: React.FC<Props> = ({ data, focus, progress = 1 }) => {
  const idx = data.index;
  const reveals = idx.klineReveals ?? [0.05, 0.5];
  const chartOp = clamp((progress - reveals[0]) / 0.08, 0, 1);
  const shapeOp = clamp((progress - reveals[1]) / 0.08, 0, 1);

  const rows: { label: string; value: string; color?: string }[] = [
    { label: '收盘', value: fmt(idx.close) },
    {
      label: '涨跌幅',
      value: `${idx.changePct >= 0 ? '+' : ''}${fmt(idx.changePct)}%`,
      color: idx.changePct >= 0 ? '#dc2626' : '#16a34a',
    },
    { label: '实体', value: `${fmt(idx.bodyLen)} 点` },
    { label: '上影', value: `${fmt(idx.upperLen)} 点` },
    { label: '支撑', value: idx.support, color: '#16a34a' },
    { label: '压力', value: idx.resistance, color: '#dc2626' },
  ];

  return (
    <div className="zj-view zj-chartview">
      <div className="zj-header">
        <div className="zj-header-left">
          <h2>🕯 {idx.name} · 日K线</h2>
          <span className="zj-date-badge">📅 {data.dateText}</span>
        </div>
        <div className="zj-header-right">
          <span className="refresh-indicator active" />
          <span className="update-time">近15日 · 技术形态</span>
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
            <Img src={staticFile(idx.chartKline)} className="zj-chart-img" />
          </div>
        </div>

        <div
          className="zj-stat-panel"
          style={{
            opacity: shapeOp,
            transform: `translateY(${(1 - shapeOp) * 14}px)`,
          }}
        >
          <div className="zj-stat-title">技术形态</div>
          <div className="zj-shape-text">{idx.shape}</div>
          <div className="zj-stat-rows">
            {rows.map((s) => (
              <div key={s.label} className="zj-stat-row">
                <span className="zj-stat-label">{s.label}</span>
                <span className="zj-stat-value" style={{ color: s.color }}>
                  {s.value}
                </span>
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
};
