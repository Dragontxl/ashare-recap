import React from 'react';
import type { LhbData } from '../types';

/* ============================================================
   龙虎榜总览（overview）：整体概况三卡 + 资金追捧/出逃个股 chips。
   - 三卡（市场情绪/资金结构/主要战场）随解说逐项淡入上浮 + 轻微放大
   - 两组 chips（龙头追捧 / 资金出逃）逐个错峰弹入
   揭示时机由 build_timeline.py 按解说词 cue 注入 views.overview.reveals。
   ============================================================ */

export type OverviewFocus = { mode: 'intro' } | { mode: 'cards' };

interface LhbOverviewViewProps {
  data: LhbData;
  focus: OverviewFocus;
  /** 段内交互进度 0-1（解说词 cue 对齐揭示用） */
  progress?: number;
}

function clamp(v: number, a: number, b: number): number {
  return Math.max(a, Math.min(b, v));
}

const CARDS = [
  { key: 'sentiment', icon: '🌡️', label: '市场情绪', color: '#ea580c' },
  { key: 'structure', icon: '💰', label: '资金结构', color: '#b45309' },
  { key: 'battlefield', icon: '⚔️', label: '主要战场', color: '#dc2626' },
] as const;

export const LhbOverviewView: React.FC<LhbOverviewViewProps> = ({ data, focus, progress = 1 }) => {
  const ov = data.overview;
  const isCards = focus.mode === 'cards';
  const reveal = (t: number) => clamp((progress - t) / 0.06, 0, 1);

  // 揭示锚点：由 build_timeline 注入；缺省按顺序均分（intro 段全展开）
  const base = ov.reveal ?? 0.08;
  const rv = (i: number): number => {
    const arr = ov.reveals;
    if (arr && arr[i] !== undefined) return arr[i];
    return base + i * 0.05;
  };

  const texts: Record<string, string> = {
    sentiment: ov.sentiment,
    structure: ov.structure,
    battlefield: ov.battlefield,
  };

  return (
    <div className="lhb-view lhb-overview">
      {/* header */}
      <div className="lhb-header">
        <div className="lhb-header-left">
          <h2>📈 龙虎榜复盘</h2>
          <span className="lhb-date-badge">📅 {data.dateText || '2026-12-25'}</span>
        </div>
        <div className="lhb-header-right">
          <span className="refresh-indicator active" title="刷新中" />
          <span className="update-time">{data.title || '龙虎榜数据分析'}</span>
        </div>
      </div>

      {/* 三卡：整体概况 */}
      <div className="lhb-cards">
        {CARDS.map((c, i) => {
          const op = isCards ? reveal(rv(i)) : reveal(rv(i));
          return (
            <div
              key={c.key}
              className="lhb-card"
              style={{
                opacity: op,
                transform: `translateY(${(1 - op) * 16}px) scale(${0.95 + 0.05 * op})`,
                borderLeftColor: c.color,
              }}
            >
              <div className="lhb-card-head">
                <span className="lhb-card-icon">{c.icon}</span>
                <span className="lhb-card-label" style={{ color: c.color }}>
                  {c.label}
                </span>
              </div>
              <div className="lhb-card-text">{texts[c.key]}</div>
            </div>
          );
        })}
      </div>

      {/* 两组 chips：资金追捧 / 资金出逃 */}
      <div className="lhb-chip-row">
        <div
          className="lhb-chip-panel"
          style={{
            opacity: reveal(rv(3)),
            transform: `translateY(${(1 - reveal(rv(3))) * 12}px)`,
          }}
        >
          <div className="lhb-chip-title up">🔴 资金追捧龙头</div>
          <div className="lhb-chips">
            {ov.leaders.map((n, i) => (
              <span
                key={n}
                className="lhb-chip up"
                style={{
                  opacity: reveal(rv(3) + 0.04 + i * 0.03),
                  transform: `scale(${0.8 + 0.2 * reveal(rv(3) + 0.04 + i * 0.03)})`,
                }}
              >
                {n}
              </span>
            ))}
          </div>
        </div>

        <div
          className="lhb-chip-panel"
          style={{
            opacity: reveal(rv(4)),
            transform: `translateY(${(1 - reveal(rv(4))) * 12}px)`,
          }}
        >
          <div className="lhb-chip-title down">🟢 资金剧烈出逃</div>
          <div className="lhb-chips">
            {ov.exits.map((n, i) => (
              <span
                key={n}
                className="lhb-chip down"
                style={{
                  opacity: reveal(rv(4) + 0.04 + i * 0.03),
                  transform: `scale(${0.8 + 0.2 * reveal(rv(4) + 0.04 + i * 0.03)})`,
                }}
              >
                {n}
              </span>
            ))}
          </div>
        </div>
      </div>

      {/* AI 免责声明（常驻小字，不口播） */}
      <div className="lhb-disclaimer">
        本报告由 AI 模型基于公开龙虎榜数据自动生成，仅供学习与参考，不构成投资建议。
      </div>
    </div>
  );
};