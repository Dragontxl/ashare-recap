import React from 'react';
import type { ZjData } from '../types';

export type SentimentFocus = { mode: 'intro' };

interface Props {
  data: ZjData;
  focus: SentimentFocus;
  progress?: number;
}

function clamp(v: number, a: number, b: number): number {
  return Math.max(a, Math.min(b, v));
}

const TONE_COLOR: Record<string, string> = {
  bad: '#dc2626',
  good: '#16a34a',
  warn: '#f59e0b',
  neutral: '#78716c',
};

export const SentimentView: React.FC<Props> = ({ data, focus, progress = 1 }) => {
  const sen = data.sentiment;
  const reveal = (t: number) => clamp((progress - (t ?? 0)) / 0.06, 0, 1);
  const metrics = sen.metrics || [];
  const rv = (i: number): number => {
    const m = metrics[i];
    if (m && m.reveal !== undefined) return m.reveal;
    return 0.08 + i * 0.09;
  };
  const summaryT = sen.summaryReveal ?? 0.9;
  const summaryOp = reveal(summaryT);

  return (
    <div className="zj-view zj-sentiment">
      <div className="zj-header">
        <div className="zj-header-left">
          <h2>📊 市场整体情绪判断</h2>
          <span className="zj-date-badge">📅 {data.dateText}</span>
        </div>
        <div className="zj-header-right">
          <span className="refresh-indicator active" />
          <span className="update-time">收盘复盘 · 情绪面</span>
        </div>
      </div>

      {/* 头条：冰点下杀 */}
      <div className="zj-headline" style={{ opacity: reveal(0.03) }}>
        <span className="zj-headline-dot" />
        <span className="zj-headline-text">{sen.headline || '冰点下杀、恐慌情绪放量发泄'}</span>
      </div>

      {/* 核心数据表（居中紧凑） */}
      <div className="zj-metric-table">
        <div className="zj-metric-cols">
          <span className="zj-metric-c-label">指标</span>
          <span className="zj-metric-c-today">今日</span>
          <span className="zj-metric-c-yd">昨日</span>
          <span className="zj-metric-c-delta">变化</span>
          <span className="zj-metric-c-eval">评价</span>
        </div>
        <div className="zj-metric-list">
          {metrics.map((m, i) => {
            const op = reveal(rv(i));
            return (
              <div
                key={m.key || i}
                className="zj-metric-row"
                style={{
                  opacity: op,
                  transform: `translateX(${(1 - op) * -14}px)`,
                }}
              >
                <span className="zj-metric-label">{m.label}</span>
                <span className="zj-metric-today" style={{ color: TONE_COLOR[m.tone] }}>
                  {m.today}
                </span>
                <span className="zj-metric-yd">{m.yesterday}</span>
                <span className="zj-metric-delta" style={{ color: TONE_COLOR[m.tone] }}>
                  {m.delta}
                </span>
                <span className="zj-metric-eval">{m.eval}</span>
              </div>
            );
          })}
        </div>
      </div>

      {/* 情绪综合判断 */}
      <div
        className="zj-summary"
        style={{
          opacity: summaryOp,
          transform: `translateY(${(1 - summaryOp) * 14}px)`,
        }}
      >
        <div className="zj-summary-tag">情绪综合判断</div>
        <div className="zj-summary-text">{sen.summary}</div>
      </div>
    </div>
  );
};
