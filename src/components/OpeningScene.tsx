import React from 'react';
import { Easing, interpolate, useCurrentFrame } from 'remotion';
import type { OpeningMetrics } from '../types';

const FONT = '"Microsoft YaHei", "PingFang SC", "Noto Sans CJK SC", Arial, sans-serif';
const UP = '#f87171';
const DOWN = '#4ade80';
const ACCENT = '#fb923c';
const WHITE = 'rgba(255,255,255,0.95)';
const MUTED = 'rgba(255,255,255,0.56)';
const CARD_BG = 'rgba(255,255,255,0.05)';
const CARD_BORDER = 'rgba(251,146,60,0.30)';

function enter(frame: number, delay: number, dur = 26): number {
  return Easing.out(Easing.cubic)(
    interpolate(frame, [delay, delay + dur], [0, 1], {
      extrapolateLeft: 'clamp',
      extrapolateRight: 'clamp',
    })
  );
}

function count(frame: number, delay: number, to: number, dur = 52): number {
  return interpolate(frame, [delay, delay + dur], [0, to], {
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
    easing: Easing.out(Easing.cubic),
  });
}

function BarIcon(): React.JSX.Element {
  const heights = [30, 52, 40, 64];
  return (
    <svg width="46" height="46" viewBox="0 0 46 46" aria-hidden>
      <defs>
        <linearGradient id="obar" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#fdba74" />
          <stop offset="1" stopColor="#ea580c" />
        </linearGradient>
      </defs>
      {heights.map((h, i) => (
        <rect
          key={i}
          x={2 + i * 11}
          y={44 - h}
          width="8"
          height={h}
          rx="2"
          fill="url(#obar)"
        />
      ))}
    </svg>
  );
}

function Card({
  children,
  delay,
  wide,
  style,
}: {
  children: React.ReactNode;
  delay: number;
  wide?: boolean;
  style?: React.CSSProperties;
}): React.JSX.Element {
  const frame = useCurrentFrame();
  const p = enter(frame, delay);
  const width = wide ? 1690 : 400;
  const height = wide ? 150 : 232;
  return (
    <div
      style={{
        position: 'relative',
        width,
        height,
        borderRadius: 18,
        background: CARD_BG,
        border: `1px solid ${CARD_BORDER}`,
        boxShadow: '0 18px 42px rgba(0,0,0,0.35), inset 0 1px 0 rgba(255,255,255,0.07)',
        padding: wide ? '18px 30px' : '24px 26px',
        display: 'flex',
        flexDirection: 'column',
        opacity: p,
        transform: `translateY(${(1 - p) * 26}px)`,
        ...style,
      }}
    >
      {children}
    </div>
  );
}

function Label({ children }: { children: React.ReactNode }): React.JSX.Element {
  return (
    <div style={{ fontFamily: FONT, fontSize: 24, fontWeight: 600, letterSpacing: 1, color: MUTED }}>
      {children}
    </div>
  );
}

function IndexCard({ m, delay }: { m: OpeningMetrics; delay: number }): React.JSX.Element {
  const frame = useCurrentFrame();
  const close = m.index?.close ?? 0;
  const chg = m.index?.change ?? 0;
  const pct = m.index?.changePct ?? 0;
  const up = chg >= 0;
  const c = count(frame, delay, close);
  const pc = count(frame, delay, Math.abs(pct));
  return (
    <Card delay={delay}>
      <Label>上证指数</Label>
      <div style={{ marginTop: 12, display: 'flex', alignItems: 'baseline', gap: 12 }}>
        <span style={{ fontFamily: FONT, fontSize: 64, fontWeight: 800, color: WHITE, lineHeight: 1, fontVariantNumeric: 'tabular-nums' }}>
          {c.toFixed(2)}
        </span>
        <span style={{ fontFamily: FONT, fontSize: 22, color: MUTED }}>点</span>
      </div>
      <div style={{ marginTop: 16, fontFamily: FONT, fontSize: 27, fontWeight: 700, color: up ? UP : DOWN }}>
        {up ? '+' : ''}
        {chg.toFixed(2)}（{up ? '+' : ''}
        {pc.toFixed(2)}%）
      </div>
      <div style={{ marginTop: 8, fontFamily: FONT, fontSize: 20, color: MUTED }}>
        高 {m.index?.high ?? '-'} · 低 {m.index?.low ?? '-'}
      </div>
    </Card>
  );
}

function AmountCard({ m, delay }: { m: OpeningMetrics; delay: number }): React.JSX.Element {
  const frame = useCurrentFrame();
  const yi = m.amount?.yi ?? 0;
  const c = count(frame, delay, yi);
  return (
    <Card delay={delay}>
      <Label>两市成交</Label>
      <div style={{ marginTop: 12, display: 'flex', alignItems: 'baseline', gap: 10 }}>
        <span style={{ fontFamily: FONT, fontSize: 64, fontWeight: 800, color: WHITE, lineHeight: 1, fontVariantNumeric: 'tabular-nums' }}>
          {(c / 10000).toFixed(2)}
        </span>
        <span style={{ fontFamily: FONT, fontSize: 26, fontWeight: 600, color: ACCENT }}>万亿</span>
      </div>
      <div style={{ marginTop: 16, fontFamily: FONT, fontSize: 26, fontWeight: 600, color: 'rgba(251,191,36,0.9)' }}>
        {m.amount?.deltaText ? `较昨 ${m.amount.deltaText}` : ''}
      </div>
      <div style={{ marginTop: 8, fontFamily: FONT, fontSize: 20, color: MUTED }}>沪深京三市</div>
    </Card>
  );
}

function BreadthCard({ m, delay }: { m: OpeningMetrics; delay: number }): React.JSX.Element {
  const frame = useCurrentFrame();
  const lu = m.breadth?.limitUp ?? 0;
  const ld = m.breadth?.limitDown ?? 0;
  const c1 = count(frame, delay, lu);
  const c2 = count(frame, delay, ld);
  return (
    <Card delay={delay}>
      <Label>涨停 / 跌停</Label>
      <div style={{ marginTop: 12, display: 'flex', alignItems: 'baseline', gap: 14 }}>
        <span style={{ fontFamily: FONT, fontSize: 62, fontWeight: 800, color: UP, lineHeight: 1, fontVariantNumeric: 'tabular-nums' }}>
          {Math.round(c1)}
        </span>
        <span style={{ fontFamily: FONT, fontSize: 20, color: MUTED }}>家</span>
        <span style={{ fontFamily: FONT, fontSize: 34, color: 'rgba(255,255,255,0.35)' }}>/</span>
        <span style={{ fontFamily: FONT, fontSize: 62, fontWeight: 800, color: DOWN, lineHeight: 1, fontVariantNumeric: 'tabular-nums' }}>
          {Math.round(c2)}
        </span>
        <span style={{ fontFamily: FONT, fontSize: 20, color: MUTED }}>家</span>
      </div>
      <div style={{ marginTop: 16, fontFamily: FONT, fontSize: 24, fontWeight: 600, color: MUTED }}>
        炸板率 {m.breadth?.brokenRate ?? '-'}% · 连板 {m.breadth?.lianban ?? '-'} 家
      </div>
    </Card>
  );
}

function UpCard({ m, delay }: { m: OpeningMetrics; delay: number }): React.JSX.Element {
  const frame = useCurrentFrame();
  const up = m.breadth?.up ?? 0;
  const delta = m.breadth?.upDelta ?? 0;
  const ratio = m.breadth?.ratio ?? 0;
  const c = count(frame, delay, up);
  return (
    <Card delay={delay}>
      <Label>上涨家数</Label>
      <div style={{ marginTop: 12, display: 'flex', alignItems: 'baseline', gap: 10 }}>
        <span style={{ fontFamily: FONT, fontSize: 64, fontWeight: 800, color: WHITE, lineHeight: 1, fontVariantNumeric: 'tabular-nums' }}>
          {Math.round(c).toLocaleString()}
        </span>
        <span style={{ fontFamily: FONT, fontSize: 22, color: MUTED }}>家</span>
      </div>
      <div style={{ marginTop: 16, fontFamily: FONT, fontSize: 24, fontWeight: 600, color: 'rgba(248,113,113,0.95)' }}>
        {delta >= 0 ? '+' : ''}
        {delta} 家较昨
      </div>
      <div style={{ marginTop: 8, fontFamily: FONT, fontSize: 20, color: MUTED }}>
        涨跌比 {ratio ? Number(ratio).toFixed(2) : '-'}
      </div>
    </Card>
  );
}

function SentimentGauge({ m, delay }: { m: OpeningMetrics; delay: number }): React.JSX.Element {
  const frame = useCurrentFrame();
  const strength = Math.max(0, Math.min(100, m.sentiment?.strength ?? 0));
  const p = count(frame, delay, strength);
  return (
    <Card delay={delay} wide style={{ marginTop: 30 }}>
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
        <Label>市场情绪 · 多头强度</Label>
        <span style={{ fontFamily: FONT, fontSize: 30, fontWeight: 800, color: ACCENT, fontVariantNumeric: 'tabular-nums' }}>
          {Math.round(p)}%
        </span>
      </div>
      <div
        style={{
          position: 'relative',
          marginTop: 14,
          height: 16,
          borderRadius: 8,
          background: 'rgba(255,255,255,0.10)',
          overflow: 'visible',
        }}
      >
        <div
          style={{
            position: 'absolute',
            inset: 0,
            borderRadius: 8,
            width: `${p}%`,
            background: 'linear-gradient(90deg, #10b981, #f59e0b, #ef4444)',
          }}
        />
        <div
          style={{
            position: 'absolute',
            top: -7,
            left: `calc(${p}% - 8px)`,
            width: 30,
            height: 30,
            borderRadius: 15,
            background: '#fff',
            border: '4px solid #ea580c',
            boxShadow: '0 4px 14px rgba(0,0,0,0.5)',
          }}
        />
      </div>
      <div style={{ marginTop: 12, fontFamily: FONT, fontSize: 22, color: MUTED }}>
        {m.sentiment?.text || ''}
      </div>
    </Card>
  );
}

export function OpeningScene({
  metrics,
  dateText,
}: {
  metrics: OpeningMetrics;
  dateText: string;
}): React.JSX.Element {
  const frame = useCurrentFrame();
  const p = enter(frame, 0);
  const chg = metrics.index?.change ?? 0;
  const up = chg >= 0;
  const headline = `上证${up ? '收涨' : '收跌'}${Math.abs(metrics.index?.changePct ?? 0).toFixed(2)}% · 两市成交${metrics.amount?.text ?? '-'} · 涨停${metrics.breadth?.limitUp ?? '-'}家`;

  return (
    <div
      style={{
        position: 'absolute',
        inset: 0,
        display: 'flex',
        flexDirection: 'column',
        alignItems: 'center',
        paddingTop: 92,
      }}
    >
      <div style={{ textAlign: 'center', opacity: p, transform: `translateY(${(1 - p) * 18}px)` }}>
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', gap: 18 }}>
          <BarIcon />
          <div style={{ fontFamily: FONT, fontSize: 74, fontWeight: 800, letterSpacing: 8, color: WHITE, textShadow: '0 8px 30px rgba(0,0,0,0.6)' }}>
            A股复盘
          </div>
        </div>
        <div style={{ marginTop: 20, fontFamily: FONT, fontSize: 30, fontWeight: 600, color: MUTED, letterSpacing: 2 }}>
          {dateText}
        </div>
        <div style={{ marginTop: 10, fontFamily: FONT, fontSize: 26, fontWeight: 600, color: '#fbbf24' }}>
          {headline}
        </div>
      </div>

      <div style={{ display: 'flex', gap: 28, marginTop: 52 }}>
        <IndexCard m={metrics} delay={12} />
        <AmountCard m={metrics} delay={24} />
        <BreadthCard m={metrics} delay={36} />
        <UpCard m={metrics} delay={48} />
      </div>

      <SentimentGauge m={metrics} delay={60} />
    </div>
  );
}
