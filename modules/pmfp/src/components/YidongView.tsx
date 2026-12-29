import React from 'react';
import type { Focus, Panmian } from '../types';

const W = 1560;
const H = 600;
const LEFT_W = 520;

function clamp(v: number, a: number, b: number): number {
  return Math.max(a, Math.min(b, v));
}
function ease(t: number): number {
  return t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2;
}
function boardNum(s: string): number {
  const m = s.match(/\d+/);
  return m ? parseInt(m[0], 10) : 0;
}
function pctColor(change: string): string {
  if (change.startsWith('-')) return '#22c55e';
  if (change.startsWith('+')) return '#ef4444';
  return 'rgba(255,255,255,0.7)';
}

type Row = { name: string; theme: string; tag: '连板' | '跌停' | '炸板'; board: number; time: string; feature: string };

function buildRows(pan: Panmian): Row[] {
  const rows: Row[] = [];
  for (const s of pan.movers.lianban) {
    rows.push({ name: s.name, theme: s.theme, tag: '连板', board: boardNum(s.board), time: '', feature: s.feature || s.board });
  }
  for (const s of pan.movers.dieting) {
    rows.push({ name: s.name, theme: s.theme, tag: '跌停', board: 0, time: s.time, feature: s.feature });
  }
  for (const s of pan.movers.zhaban) {
    rows.push({ name: s.name, theme: s.theme, tag: '炸板', board: 0, time: s.time, feature: '' });
  }
  return rows;
}

const TAG_COLOR: Record<Row['tag'], string> = { 连板: '#ef4444', 跌停: '#22c55e', 炸板: '#eab308' };

export function YidongView({
  pan,
  focus,
  progress,
}: {
  pan: Panmian;
  focus: Focus;
  progress: number;
}): React.JSX.Element {
  const stats = pan.overview.stats;
  const rows = buildRows(pan);
  const mode = focus.mode;
  const sortOn = mode === 'sort';
  const legendOn = mode === 'legend';
  const statsOn = mode === 'stats';

  // 排序推进
  const sortT = sortOn ? clamp((progress - 0.2) / 0.4, 0, 1) : 0;
  const sortE = ease(sortT);
  const legendT = legendOn ? clamp((progress - 0.2) / 0.35, 0, 1) : 0;

  // 共振概念（图例筛选依据）
  const strongThemes = pan.resonance.strong.map((s) => s.name);
  const weakThemes = pan.resonance.weak.map((s) => s.name);
  const concept = new Set([...strongThemes, ...weakThemes]);
  const inConcept = (theme: string): boolean => [...concept].some((c) => theme.includes(c) || c.includes(theme));

  // 排序后列表：连板按板数降序在前，其余按时间
  const sorted = sortE > 0
    ? [...rows].sort((a, b) => {
        if (a.tag === '连板' && b.tag === '连板') return b.board - a.board;
        if (a.tag !== b.tag) return a.tag === '连板' ? -1 : b.tag === '连板' ? 1 : 0;
        return (a.time || '').localeCompare(b.time || '');
      })
    : rows;

  // 图例筛选：高亮匹配共振概念的行，其它淡出
  const legendMask = legendOn && legendT > 0 ? legendT : 0;

  const statsCols = [
    { key: 'label', label: '指标' },
    { key: 'today', label: '今日' },
    { key: 'yesterday', label: '昨日' },
    { key: 'change', label: '变化' },
    { key: 'eval', label: '评价' },
  ];

  return (
    <div className="pmfp-view" style={{ width: W, height: H }}>
      <div className="pmfp-view-head">
        <span className="pmfp-view-title">异动股票 · 统计面板 + 异动个股</span>
        <div className="pmfp-toolbar">
          {sortOn && (
            <div className="pmfp-sortbar" style={{ opacity: clamp(sortT * 2, 0, 1) }}>
              {['板数', '涨跌幅', '成交额', '换手'].map((k) => (
                <span key={k} className={`pmfp-sortbtn${focus.sort === 'board' && k === '板数' ? ' active' : ''}`}>
                  {k}
                  {focus.sort === 'board' && k === '板数' ? ' ↓' : ''}
                </span>
              ))}
            </div>
          )}
          {legendOn && (
            <div className="pmfp-sortbar" style={{ opacity: clamp(legendT * 2, 0, 1) }}>
              {['全部', '连板', '跌停', '炸板', '20cm', '概念'].map((k) => (
                <span key={k} className={`pmfp-sortbtn${focus.legend === 'concept' && k === '概念' ? ' active' : ''}`}>
                  {k}
                </span>
              ))}
            </div>
          )}
        </div>
      </div>

      {/* 左：统计面板 */}
      <div
        className="pmfp-stats"
        style={{
          left: 24,
          top: 84,
          width: LEFT_W - 40,
          transform: `scale(${1 + (statsOn ? 0.04 * ease(clamp((progress - 0.15) / 0.3, 0, 1)) : 0)})`,
          transformOrigin: 'top left',
          boxShadow: statsOn ? '0 0 0 2px rgba(251,146,60,0.6), 0 10px 30px rgba(0,0,0,0.4)' : undefined,
        }}
      >
        <div className="pmfp-panel-title">市场整体情绪 · 今日 vs 昨日</div>
        <table className="pmfp-table">
          <thead>
            <tr>
              {statsCols.map((c) => (
                <th key={c.key}>{c.label}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {stats.map((s, i) => (
              <tr key={s.label} style={statsOn ? { opacity: clamp(progress * 3 - i * 0.08, 0, 1) } : undefined}>
                <td>{s.label}</td>
                <td style={{ fontWeight: 700, color: s.label === '涨跌比' ? '#fb923c' : '#fff' }}>{s.today}</td>
                <td style={{ color: 'rgba(255,255,255,0.6)' }}>{s.yesterday}</td>
                <td style={{ color: pctColor(s.change) }}>{s.change}</td>
                <td style={{ color: 'rgba(255,255,255,0.78)', fontSize: 12 }}>{s.eval}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {/* 右：异动个股表 */}
      <div className="pmfp-movers" style={{ left: LEFT_W + 8, top: 84, width: W - LEFT_W - 32 }}>
        <div className="pmfp-panel-title">
          异动个股
          {legendOn && (
            <span className="pmfp-hint" style={{ opacity: legendT }}>
              图例筛选：{focus.legend === 'concept' ? '概念共振' : focus.legend}
            </span>
          )}
          {sortOn && (
            <span className="pmfp-hint" style={{ opacity: sortT }}>
              按 {focus.sort === 'board' ? '板数' : focus.sort} 排序
            </span>
          )}
        </div>
        <table className="pmfp-table">
          <thead>
            <tr>
              <th>股票</th>
              <th>题材</th>
              <th>状态</th>
              <th>板数/时间</th>
              <th>特征</th>
            </tr>
          </thead>
          <tbody>
            {sorted.map((r, i) => {
              const match = inConcept(r.theme);
              const dim = legendMask > 0 && !match ? 0.18 : 1;
              const shift = sortE > 0 ? (i - i) * 0 : 0;
              return (
                <tr
                  key={r.name + r.tag}
                  style={{
                    opacity: dim,
                    transform: `translateX(${shift}px)`,
                    background: match && legendMask > 0 ? 'rgba(251,146,60,0.12)' : undefined,
                  }}
                >
                  <td style={{ fontWeight: 700 }}>{r.name}</td>
                  <td style={{ color: 'rgba(255,255,255,0.72)' }}>{r.theme}</td>
                  <td>
                    <span className="pmfp-tag" style={{ background: TAG_COLOR[r.tag] }}>
                      {r.tag}
                    </span>
                  </td>
                  <td style={{ color: r.tag === '连板' ? '#f87171' : 'rgba(255,255,255,0.7)' }}>{r.tag === '连板' ? r.board + '板' : r.time}</td>
                  <td style={{ color: 'rgba(255,255,255,0.6)', fontSize: 12 }}>{r.feature || '—'}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}
