import React from 'react';
import type { LhbData } from '../types';

/* ============================================================
   游资席位（seat）：活跃席位 / 协同作战 / 资金共振 三节堆叠。
   - 节标题 + 卡片网格；三节按 focus.mode 高亮（seats/coop/resonance）
   - 卡片揭示时机由 build_timeline 注入 seat.reveal / coop.reveal / resonance.reveal
   ============================================================ */

export type SeatFocus = { mode: 'seats' } | { mode: 'coop' } | { mode: 'resonance' };

interface LhbSeatViewProps {
  data: LhbData;
  focus: SeatFocus;
  progress?: number;
}

function clamp(v: number, a: number, b: number): number {
  return Math.max(a, Math.min(b, v));
}

export const LhbSeatView: React.FC<LhbSeatViewProps> = ({ data, focus, progress = 1 }) => {
  const reveal = (t: number) => clamp((progress - t) / 0.05, 0, 1);

  // 三节在段5一并揭示：当前「活跃」节 = 正在揭示的节（按各节首个卡片 reveal 判断）
  const seat0 = data.seats.length ? data.seats[0].reveal ?? 0.05 : 0.05;
  const coop0 = data.coop.length ? data.coop[0].reveal ?? 0.5 : 0.5;
  const res0 = data.resonance.length ? data.resonance[0].reveal ?? 0.8 : 0.8;
  const active: SeatFocus['mode'] =
    progress >= res0 ? 'resonance' : progress >= coop0 ? 'coop' : 'seats';

  return (
    <div className="lhb-view lhb-seat">
      <div className="lhb-header">
        <div className="lhb-header-left">
          <h2>🎯 游资席位</h2>
          <span className="lhb-date-badge">📅 {data.dateText || '2026-12-25'}</span>
        </div>
        <div className="lhb-toggle">
          <span className={'lhb-toggle-btn' + (active === 'seats' ? ' active' : '')}>活跃席位</span>
          <span className={'lhb-toggle-btn' + (active === 'coop' ? ' active' : '')}>协同作战</span>
          <span className={'lhb-toggle-btn' + (active === 'resonance' ? ' active' : '')}>资金共振</span>
        </div>
      </div>

      <div className="lhb-body lhb-seat-body">
        {/* 活跃席位 */}
        <div className="lhb-section">
          <div className={'lhb-section-title' + (active === 'seats' ? ' active' : '')}>
            <span className="lhb-section-bar" />
            活跃席位
            <span className="lhb-section-count">{data.seats.length} 家</span>
          </div>
          <div className="lhb-card-grid">
            {data.seats.map((s, i) => {
              const op = reveal(s.reveal ?? i * 0.08 + 0.04);
              return (
                <div
                  key={s.name}
                  className="lhb-seat-card"
                  style={{
                    opacity: op,
                    transform: `translateY(${(1 - op) * 12}px) scale(${0.97 + 0.03 * op})`,
                  }}
                >
                  <div className="lhb-seat-card-title">
                    <span className="lhb-seat-badge">席位</span>
                    <span className="lhb-seat-name">{s.short}</span>
                  </div>
                  <div className="lhb-seat-buys">
                    {s.buys.map((b, bi) => (
                      <div key={b.stock + bi} className="lhb-seat-buy">
                        <span className="lhb-seat-stock">{b.stock}</span>
                        <span className="lhb-seat-net">{b.net}</span>
                      </div>
                    ))}
                  </div>
                </div>
              );
            })}
          </div>
        </div>

        {/* 协同作战 */}
        <div className="lhb-section">
          <div className={'lhb-section-title' + (active === 'coop' ? ' active' : '')}>
            <span className="lhb-section-bar" />
            协同作战
            <span className="lhb-section-count">{data.coop.length} 组</span>
          </div>
          <div className="lhb-card-grid">
            {data.coop.map((c, i) => {
              const op = reveal(c.reveal ?? i * 0.1 + 0.04);
              return (
                <div
                  key={c.target}
                  className="lhb-coop-card"
                  style={{
                    opacity: op,
                    transform: `translateY(${(1 - op) * 12}px) scale(${0.97 + 0.03 * op})`,
                  }}
                >
                  <div className="lhb-coop-target">
                    <span className="lhb-coop-flag">协同</span>
                    {c.target}
                  </div>
                  <div className="lhb-coop-seats">
                    {c.seats.map((seat, si) => (
                      <span key={seat + si} className="lhb-coop-chip">
                        {seat}
                      </span>
                    ))}
                  </div>
                  <div className="lhb-coop-note">{c.note}</div>
                </div>
              );
            })}
          </div>
        </div>

        {/* 资金共振 */}
        <div className="lhb-section">
          <div className={'lhb-section-title' + (active === 'resonance' ? ' active' : '')}>
            <span className="lhb-section-bar" />
            资金共振方向
            <span className="lhb-section-count">{data.resonance.length} 方向</span>
          </div>
          <div className="lhb-card-grid">
            {data.resonance.map((r, i) => {
              const op = reveal(r.reveal ?? i * 0.12 + 0.04);
              return (
                <div
                  key={r.direction}
                  className="lhb-coop-card lhb-resonance-card"
                  style={{
                    opacity: op,
                    transform: `translateY(${(1 - op) * 12}px) scale(${0.97 + 0.03 * op})`,
                  }}
                >
                  <div className="lhb-coop-target">
                    <span className="lhb-coop-flag res">共振</span>
                    {r.direction}
                  </div>
                  <div className="lhb-coop-seats">
                    {r.stocks.map((st, si) => (
                      <span key={st + si} className="lhb-coop-chip res">
                        {st}
                      </span>
                    ))}
                  </div>
                  <div className="lhb-coop-note">{r.note}</div>
                </div>
              );
            })}
          </div>
        </div>
      </div>
    </div>
  );
};