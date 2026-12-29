import React from 'react';
import type { Focus, Panmian } from '../types';

const W = 1560;
const H = 600;
const AXIS_TOP = 150;
const AXIS_H = 260;
const PAD_X = 70;
const INNER_W = W - PAD_X * 2;
const AXIS_Y = AXIS_TOP + AXIS_H;
const MIN_OPEN = toMin('09:30');
const MAX_CLOSE = toMin('15:00');

function toMin(t: string): number {
  const [h, m] = t.split(':').map(Number);
  return h * 60 + m;
}
function clamp(v: number, a: number, b: number): number {
  return Math.max(a, Math.min(b, v));
}
function ease(t: number): number {
  return t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2;
}

type Pt = { t: number; p: number };

/** 从 overview + 六段波段构建日内折线点（7 个端点）。 */
function buildLine(pan: Panmian): Pt[] {
  const ov = pan.indexTech.overview;
  const open = parseFloat(ov['开盘价'] || '0');
  const pts: Pt[] = [{ t: MIN_OPEN, p: open }];
  for (const w of pan.indexTech.waves) {
    const endT = (w.time.split('-')[1] || '').trim();
    const endP = parseFloat((w.range.split('→')[1] || '0').trim());
    if (endT && !isNaN(endP)) pts.push({ t: toMin(endT), p: endP });
  }
  return pts;
}

export function TimeAxisView({
  pan,
  focus,
  progress,
}: {
  pan: Panmian;
  focus: Focus;
  progress: number;
}): React.JSX.Element {
  const waves = pan.indexTech.waves;
  const ov = pan.indexTech.overview;
  const line = buildLine(pan);

  // 全屏域：09:30—15:00
  const fullX0 = MIN_OPEN;
  const fullX1 = MAX_CLOSE;

  // 缩放窗口：focus.zoom 指定波段序（如 wave4 → 第4段），否则整屏
  const zoomIdx = focus.zoom ? parseInt(focus.zoom.replace(/\D+/g, ''), 10) - 1 : -1;
  const zoomWave = zoomIdx >= 0 && zoomIdx < waves.length ? waves[zoomIdx] : undefined;
  const zoomWindow = zoomWave
    ? { x0: toMin((zoomWave.time.split('-')[0] || '09:30').trim()), x1: toMin((zoomWave.time.split('-')[1] || '15:00').trim()) }
    : null;

  // 缩放推进：0.15→0.60 内插值
  const zt = zoomWindow ? clamp((progress - 0.15) / 0.45, 0, 1) : 0;
  const ze = ease(zt);
  const dimmed = zoomWindow ? ze : 0;

  const x0 = zoomWindow ? fullX0 + (zoomWindow.x0 - fullX0) * ze : fullX0;
  const x1 = zoomWindow ? fullX1 - (fullX1 - zoomWindow.x1) * ze : fullX1;
  const t0 = zoomWindow ? (zoomWindow.x0 - fullX0) / (fullX1 - fullX0) : 0;
  const t1 = zoomWindow ? (zoomWindow.x1 - fullX0) / (fullX1 - fullX0) : 1;

  const X = (t: number): number => PAD_X + ((t - x0) / (x1 - x0)) * INNER_W;

  // Y 域：全屏按整条线 min/max，缩放按窗口段 min/max
  const allP = line.map((p) => p.p);
  const gMin = Math.min(...allP);
  const gMax = Math.max(...allP);
  const winPts = zoomWindow ? line.filter((p) => p.t >= zoomWindow.x0 && p.t <= zoomWindow.x1) : line;
  const wMin = winPts.length ? Math.min(...winPts.map((p) => p.p)) : gMin;
  const wMax = winPts.length ? Math.max(...winPts.map((p) => p.p)) : gMax;
  const yMin = gMin - (gMax - gMin) * 0.25 + (gMin - wMin) * ze;
  const yMax = gMax + (gMax - gMin) * 0.25 - (wMax - gMax) * ze;
  const Y = (p: number): number => AXIS_TOP + AXIS_H - ((p - yMin) / (yMax - yMin)) * AXIS_H;

  // 折线路径
  const pts = line.map((p) => `${X(p.t).toFixed(1)},${Y(p.p).toFixed(1)}`).join(' ');
  const path = `M ${pts.replace(/ /g, ' L ')}`;

  const ticks = ['09:30', '10:30', '11:30', '13:00', '14:00', '15:00'];
  const newsOn = focus.mode === 'news';
  const closeOn = focus.mode === 'close';
  const newsShow = clamp((progress - 0.2) / 0.3, 0, 1);

  return (
    <div className="pmfp-view" style={{ width: W, height: H }}>
      {/* 标题栏 */}
      <div className="pmfp-view-head">
        <span className="pmfp-view-title">盯盘时间轴 · 上证指数 09:30—15:00</span>
        <div className="pmfp-zoomctl">
          <span className="pmfp-zoombtn">−</span>
          <span className="pmfp-zoomval">
            {zoomWindow ? `${Math.round((100 + 150 * ze))}%` : '100%'}
          </span>
          <span className="pmfp-zoombtn">＋</span>
          <span className="pmfp-zoomlabel">
            {zoomWindow ? `缩放 ${zoomWave?.no} 波段` : '整屏'}
          </span>
        </div>
      </div>

      <svg width={W} height={H} style={{ position: 'absolute', left: 0, top: 0 }}>
        <defs>
          <linearGradient id="pmfp-price-fill" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="#f97316" stopOpacity="0.30" />
            <stop offset="100%" stopColor="#f97316" stopOpacity="0.02" />
          </linearGradient>
        </defs>

        {/* 价格面积 + 折线 */}
        <polygon points={`${PAD_X},${AXIS_Y} ${pts} ${X(MAX_CLOSE).toFixed(1)},${AXIS_Y}`} fill="url(#pmfp-price-fill)" opacity={1 - dimmed * 0.85} />
        <polyline points={pts} fill="none" stroke="#fb923c" strokeWidth={3} strokeLinejoin="round" strokeLinecap="round" opacity={1 - dimmed * 0.85} />

        {/* 网格 + 时间刻度 */}
        {ticks.map((t) => {
          const xx = X(toMin(t));
          return (
            <g key={t}>
              <line x1={xx} y1={AXIS_TOP - 18} x2={xx} y2={AXIS_Y + 16} stroke="rgba(255,255,255,0.06)" strokeWidth={1} />
              <text x={xx} y={AXIS_Y + 38} textAnchor="middle" fill="rgba(255,255,255,0.55)" fontSize={15} fontFamily="Microsoft YaHei">
                {t}
              </text>
            </g>
          );
        })}
        <line x1={PAD_X} y1={AXIS_Y} x2={W - PAD_X} y2={AXIS_Y} stroke="rgba(255,255,255,0.18)" strokeWidth={1.5} />

        {/* 六段波段色带 + 标签 */}
        {waves.map((w) => {
          const [s, e] = w.time.split('-');
          const xs = X(toMin(s.trim()));
          const xe = X(toMin(e.trim()));
          const active = zoomWindow ? (zoomWindow.x0 <= toMin(s.trim()) && toMin(e.trim()) <= zoomWindow.x1) : true;
          const dirColor =
            w.direction.includes('冲高') || w.direction.includes('反抽') ? '#ef4444'
            : w.direction.includes('回落') || w.direction.includes('下杀') || w.direction.includes('下探') ? '#22c55e'
            : '#eab308';
          return (
            <g key={w.no} opacity={active ? 1 : 0.18}>
              <rect x={xs} y={AXIS_Y + 50} width={Math.max(2, xe - xs)} height={34} fill={dirColor} opacity={0.18} rx={4} />
              <text x={(xs + xe) / 2} y={AXIS_Y + 73} textAnchor="middle" fill={dirColor} fontSize={16} fontWeight={700} fontFamily="Microsoft YaHei">
                {w.no}
              </text>
              <text x={(xs + xe) / 2} y={AXIS_Y + 102} textAnchor="middle" fill="rgba(255,255,255,0.8)" fontSize={14} fontFamily="Microsoft YaHei">
                {w.direction}
              </text>
            </g>
          );
        })}

        {/* 关键点位（缩放时高亮） */}
        {!newsOn &&
          pan.indexTech.points.map((p) => {
            const lv = parseFloat(p.level.replace(/[^\d.]/g, ''));
            if (isNaN(lv)) return null;
            const yy = Y(lv);
            return (
              <g key={p.pos}>
                <line x1={PAD_X} y1={yy} x2={W - PAD_X} y2={yy} stroke="rgba(250,204,21,0.35)" strokeWidth={1} strokeDasharray="6 6" />
                <text x={PAD_X + 8} y={yy - 6} fill="#fde047" fontSize={14} fontFamily="Microsoft YaHei">
                  {p.pos} {p.level}
                </text>
              </g>
            );
          })}

        {/* 新闻气泡 */}
        {pan.news.map((n) => {
          const xx = X(toMin(n.time));
          const visible = newsOn ? newsShow : 0.9;
          return (
            <g key={n.time} opacity={visible} transform={newsOn ? `translate(0, ${(-8 * newsShow).toFixed(1)})` : undefined}>
              <circle cx={xx} cy={AXIS_TOP - 18} r={newsOn ? 7 : 5} fill={newsOn ? '#fb923c' : 'rgba(251,146,60,0.7)'} />
              <rect x={xx - 78} y={AXIS_TOP - 74} width={156} height={40} rx={8} fill="rgba(30,20,12,0.92)" stroke="rgba(251,146,60,0.5)" strokeWidth={1} />
              <text x={xx} y={AXIS_TOP - 52} textAnchor="middle" fill="#fdba74" fontSize={13} fontWeight={700} fontFamily="Microsoft YaHei">
                {n.time}
              </text>
              <text x={xx} y={AXIS_TOP - 44} textAnchor="middle" fill="#fff" fontSize={11} fontFamily="Microsoft YaHei">
                {n.title.slice(0, 10)}
              </text>
            </g>
          );
        })}

        {/* 收盘定格 */}
        {closeOn && (() => {
          const last = line[line.length - 1];
          const xx = X(last.t);
          const yy = Y(last.p);
          return (
            <g>
              <circle cx={xx} cy={yy} r={9} fill="#fff" stroke="#fb923c" strokeWidth={3} />
              <text x={xx + 14} y={yy + 4} fill="#fff" fontSize={16} fontWeight={700} fontFamily="Microsoft YaHei">
                {last.p.toFixed(2)}
              </text>
            </g>
          );
        })()}
      </svg>

      {/* 收盘风险卡 */}
      {closeOn && (
        <div className="pmfp-riskbar" style={{ opacity: clamp((progress - 0.35) / 0.35, 0, 1) }}>
          {pan.overview.stats
            .filter((s) => ['跌停家数', '炸板率', '涨跌比'].includes(s.label))
            .map((s) => (
              <div key={s.label} className="pmfp-riskchip">
                <span className="pmfp-risklabel">{s.label}</span>
                <span className="pmfp-riskval">{s.today}</span>
              </div>
            ))}
        </div>
      )}

      {/* 缩放窗口边框（放大镜高亮） */}
      {zoomWindow && ze > 0.02 && (
        <div
          style={{
            position: 'absolute',
            left: X(zoomWindow.x0) - 6,
            top: AXIS_TOP - 30,
            width: X(zoomWindow.x1) - X(zoomWindow.x0) + 12,
            height: AXIS_H + 80,
            border: '2px solid rgba(250,204,21,0.85)',
            borderRadius: 10,
            opacity: ze,
            pointerEvents: 'none',
            boxShadow: '0 0 24px rgba(250,204,21,0.25)',
          }}
        />
      )}
    </div>
  );
}
