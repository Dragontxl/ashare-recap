import React from 'react';
import type { JinjiData } from '../types';

/* ============================================================
   涨停晋级（JinjiTab.vue）1:1 静态复刻。
   - header：📊 晋级数据监控 + 📅 date-badge + ◀/date/▶ + update-time + export
   - 三列表：晋级 / 晋级率 / 股票池（code+name+change，状态着色）
   - focus.mode==='ladder'（连板复盘段）：4 个阶段行逐行着色 + 被点名个股
     （晋级成功 / 晋级未成反遭跌停）逐个高亮 + 「连板速览」浮层卡按 cue 揭示。
   晋级率无源数据 → '--'；状态全部 '成'（连板晋级成功）；change 显示所属板涨跌色。
   ============================================================ */

export type JinjiFocus = { mode: 'sector' } | { mode: 'ladder' };

interface JinjiViewProps {
  data: JinjiData;
  focus: JinjiFocus;
  /** 段内交互进度 0-1（解说词 cue 对齐揭示用） */
  progress?: number;
}

function getStatusClass(status: string): string {
  if (status === '成') return 'status-success';
  if (status === '炸') return 'status-zha';
  return 'status-fail';
}

function clamp(v: number, a: number, b: number): number {
  return Math.max(a, Math.min(b, v));
}

export const JinjiView: React.FC<JinjiViewProps> = ({ data, focus, progress = 1 }) => {
  const isLadder = focus.mode === 'ladder';
  // 揭示节奏：由 build_timeline.py 按解说词 cue 注入（解说到哪、哪就高亮，已出现的保留）。
  const reveal = (t: number) => clamp((progress - t) / 0.05, 0, 1);

  const ladder = data.ladder;
  const rowReveal = new Map<string, number>();
  const stockReveal = new Map<string, number>();
  const stockKind = new Map<string, string>();
  if (ladder) {
    (ladder.rows || []).forEach((r) => rowReveal.set(r.stage, r.reveal ?? 1));
    (ladder.stocks || []).forEach((s) => {
      stockReveal.set(s.name, s.reveal ?? 1);
      stockKind.set(s.name, s.kind);
    });
  }

  return (
    <div className="jinji-view">
      {/* header */}
      <div className="header">
        <div className="header-left">
          <h2>📊 晋级数据监控</h2>
          <span className="date-badge" id="dataDate">
            📅 {data.dataDate || '2026-12-25'}
          </span>
        </div>
        <div className="controls">
          <div className="date-selector">
            <button className="date-nav-btn" disabled>◀</button>
            <div className="rv-date-display" style={{ width: 130 }}>
              {data.dataDate || '2026-12-25'}
            </div>
            <button className="date-nav-btn" disabled>▶</button>
          </div>
          <span className="update-time">
            <span className="refresh-indicator active" title="刷新中" />
            {data.lastUpdate || '更新: 15:00:00'}
          </span>
          <button className="export-btn" disabled={!data.stages.length}>
            一键导出
          </button>
        </div>
      </div>

      {/* 三列表 */}
      <div className="table-container">
        <table className="main-table">
          <thead>
            <tr>
              <th style={{ width: 120 }}>晋级</th>
              <th style={{ width: 140 }}>晋级率</th>
              <th>股票池</th>
            </tr>
          </thead>
          <tbody>
            {data.stages.map((st, i) => {
              // 连板复盘段：该阶段行逐行着色（解说到对应板数时高亮）
              const rv = isLadder ? rowReveal.get(st.stage) : undefined;
              const rowOp = rv !== undefined ? reveal(rv) : 0;
              return (
                <tr
                  key={i}
                  style={
                    rowOp > 0
                      ? {
                          background: `linear-gradient(90deg, rgba(245,158,11,${0.20 * rowOp}), rgba(245,158,11,${0.06 * rowOp}))`,
                          boxShadow: `inset 4px 0 0 0 rgba(245,158,11,${0.85 * rowOp})`,
                        }
                      : undefined
                  }
                >
                  <td>
                    <span className="stage-name">{st.stage}</span>
                  </td>
                  <td>
                    <span
                      className={'rate-value' + (st.rateValue >= 50 ? ' rate-success' : '')}
                      style={
                        rowOp > 0
                          ? {
                              boxShadow: `0 0 0 2px rgba(245,158,11,${0.9 * rowOp}), 0 0 10px rgba(245,158,11,${0.45 * rowOp})`,
                              fontWeight: 800,
                              transform: 'scale(1.08)',
                            }
                          : undefined
                      }
                    >
                      {st.rateText || '--'}
                    </span>
                  </td>
                  <td>
                    <div className="stock-pool">
                      {st.stocks.map((s, si) => {
                        const sc = getStatusClass(s.status);
                        const cc =
                          s.changeColor === 'red'
                            ? 'change-red'
                            : s.changeColor === 'green'
                              ? 'change-green'
                              : '';
                        // 连板复盘段：被点名个股（晋级成功 / 晋级未成反遭跌停）逐个高亮
                        const sv = isLadder ? stockReveal.get(s.name) : undefined;
                        const sOp = sv !== undefined ? reveal(sv) : 0;
                        const kind = stockKind.get(s.name);
                        const hl =
                          sOp > 0
                            ? kind === 'failDown'
                              ? {
                                  background: `rgba(255,153,0,${0.14 * sOp})`,
                                  boxShadow: `0 0 0 1.5px rgba(255,153,0,${0.9 * sOp}), 0 0 12px rgba(255,153,0,${0.35 * sOp})`,
                                  borderRadius: 6,
                                }
                              : {
                                  background: `rgba(230,57,70,${0.10 * sOp})`,
                                  boxShadow: `0 0 0 1.5px rgba(230,57,70,${0.85 * sOp}), 0 0 10px rgba(230,57,70,${0.30 * sOp})`,
                                  borderRadius: 6,
                                }
                            : undefined;
                        return (
                          <div className="stock-item" key={si} style={hl}>
                            <span className={'stock-code ' + sc}>{s.code}</span>
                            <span className={'stock-name ' + sc}>{s.name}</span>
                            <span className={'stock-change ' + cc}>{s.change}</span>
                          </div>
                        );
                      })}
                    </div>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      {/* 连板速览浮层卡（连板复盘段）：连板家数/连板高度/首板封板率/晋级失败跌停，逐项揭示。
          因这三项在晋级标签表格中无对应单元格，叠于表格右上方（该处仅少量未点名个股）补足说明。 */}
      {isLadder && ladder?.summary?.items?.length > 0 ? (
        <div
          style={{
            position: 'absolute',
            top: 64,
            right: 16,
            width: 236,
            zIndex: 95,
            background: 'rgba(255,255,255,0.97)',
            border: '1px solid #e2e8f0',
            borderRadius: 10,
            boxShadow: '0 6px 20px rgba(0,0,0,0.18)',
            padding: '10px 12px 8px',
            pointerEvents: 'none',
          }}
        >
          <div
            style={{
              fontSize: 13,
              fontWeight: 800,
              color: '#b45309',
              marginBottom: 6,
              display: 'flex',
              alignItems: 'center',
              gap: 6,
            }}
          >
            <span style={{ fontSize: 14 }}>📈</span> 连板速览
          </div>
          {ladder.summary.items.map((it) => {
            const op = reveal(it.reveal ?? 1);
            if (op <= 0) return null;
            // 播报到该项时高亮（琥珀色；晋级失败跌停用橙色），已揭示的保留
            const hl = it.key === 'failDown'
              ? `rgba(255,153,0,${0.16 * op})`
              : `rgba(245,158,11,${0.16 * op})`;
            const edge = it.key === 'failDown'
              ? `rgba(255,153,0,${0.9 * op})`
              : `rgba(245,158,11,${0.9 * op})`;
            return (
              <div
                key={it.key}
                style={{
                  display: 'flex',
                  alignItems: 'baseline',
                  justifyContent: 'space-between',
                  gap: 8,
                  padding: '4px 6px',
                  marginTop: 2,
                  borderTop: '1px solid #f1f5f9',
                  borderRadius: 5,
                  background: hl,
                  boxShadow: `inset 3px 0 0 ${edge}`,
                  opacity: op,
                }}
              >
                <span style={{ fontSize: 12, color: '#64748b' }}>{it.label}</span>
                <span style={{ textAlign: 'right' }}>
                  <span style={{ fontSize: 15, fontWeight: 800, color: '#1e293b' }}>
                    {it.value}
                  </span>
                  {it.note ? (
                    <span style={{ fontSize: 11, color: '#94a3b8', marginLeft: 5 }}>
                      {it.note}
                    </span>
                  ) : null}
                </span>
              </div>
            );
          })}
        </div>
      ) : null}
    </div>
  );
};
