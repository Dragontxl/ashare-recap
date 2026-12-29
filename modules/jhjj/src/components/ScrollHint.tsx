import React from 'react';

/**
 * 段间转场提示：鼠标指针 + 滚轮提示徽标 + 右侧模拟滚动条缩略条。
 * 均绘制在软件界面坐标系（1600×700）内，随界面一起缩放。
 */

export interface ScrollHintProps {
  frame: number;
  /** 转场窗口内相对帧（0 = holdStart） */
  localFrame: number;
  phase: 'hold' | 'scroll' | 'settle';
  /** 滚动进度 0..1（hold/settle 阶段保持 0/1） */
  progress: number;
  clientHeight: number;
  scrollHeight: number;
  maxScroll: number;
  scrollTop: number;
}

function easeInOutCubic(t: number): number {
  return t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2;
}

export function ScrollHint({
  frame,
  localFrame,
  phase,
  progress,
  clientHeight,
  scrollHeight,
  maxScroll,
  scrollTop,
}: ScrollHintProps): React.JSX.Element | null {
  // 淡入/淡出（各 6 帧）
  const fadeIn = Math.min(1, localFrame / 6);
  const settleLen = 6;
  const fadeOut = phase === 'settle' ? Math.max(0, 1 - (localFrame - 6) / settleLen) : 1;
  const opacity = fadeIn * fadeOut;
  if (opacity <= 0.02) return null;

  // 指针轻微下移 + 滚动过程摆动
  const drift = phase === 'scroll' ? 8 : 0;
  const bob = phase === 'scroll' ? Math.sin(frame * 0.35) * 3 : 0;
  const scale = 0.85 + 0.15 * easeInOutCubic(Math.min(1, fadeIn));

  // 滚轮箭头循环：向下 6 帧、停顿 4 帧
  const wheelTick = frame % 10;
  const wheelOffset = wheelTick < 6 ? wheelTick : 0;
  const wheelOpacity = wheelTick < 6 ? 1 : 0.25;

  const trackTop = 135;
  const trackH = 495;
  const thumbH = Math.max(28, (clientHeight / Math.max(1, scrollHeight)) * trackH);
  const usable = Math.max(0, trackH - thumbH);
  const ratio = maxScroll > 0 ? scrollTop / maxScroll : 0;
  const thumbTop = trackTop + ratio * usable;
  const thumbOpacity = phase === 'scroll' ? 0.55 : 0.32;

  const label = phase === 'scroll' ? '继续滚动' : '准备滚动';

  return (
    <div style={{ position: 'absolute', inset: 0, pointerEvents: 'none' }}>
      {/* 模拟滚动条缩略条 */}
      <div
        style={{
          position: 'absolute',
          left: 1567,
          top: thumbTop,
          width: 6,
          height: thumbH,
          borderRadius: 3,
          background: 'rgba(120, 113, 108, 0.9)',
          opacity: thumbOpacity,
          transition: 'opacity 0.15s',
        }}
      />

      {/* 提示徽标 */}
      <div
        style={{
          position: 'absolute',
          left: 1286,
          top: 322,
          display: 'flex',
          alignItems: 'center',
          gap: 8,
          padding: '7px 12px',
          background: 'rgba(255, 247, 237, 0.96)',
          border: '1px solid #ea580c',
          borderRadius: 8,
          boxShadow: '0 4px 14px rgba(0,0,0,0.22)',
          opacity,
          transform: `scale(${scale}) translateY(${-4 * (1 - fadeIn)}px)`,
          transformOrigin: 'right center',
        }}
      >
        {/* 鼠标图标 */}
        <svg width="16" height="22" viewBox="0 0 16 22" aria-hidden="true">
          <rect
            x="1"
            y="1"
            width="14"
            height="20"
            rx="7"
            fill="#fff"
            stroke="#ea580c"
            strokeWidth="1.4"
          />
          <line x1="8" y1="3" x2="8" y2="9" stroke="#ea580c" strokeWidth="1.4" />
          <path
            d={`M8 ${9 + wheelOffset * 0.6} L8 ${9 + wheelOffset * 0.6}`}
            stroke="#ea580c"
            strokeWidth="0"
            fill="none"
          />
          <path
            d={`M${8 - 2} ${9 + wheelOffset * 0.5} L${8 + 2} ${9 + wheelOffset * 0.5} L8 ${
              9 + wheelOffset * 0.5 + 3
            } Z`}
            fill="#ea580c"
            opacity={wheelOpacity}
          />
        </svg>
        <span
          style={{
            fontSize: 13,
            fontWeight: 600,
            color: '#c2410c',
            whiteSpace: 'nowrap',
          }}
        >
          {label}
        </span>
      </div>

      {/* 鼠标指针 */}
      <div
        style={{
          position: 'absolute',
          left: 1476,
          top: 396 + drift + bob,
          opacity,
          transform: `scale(${scale})`,
          transformOrigin: 'top left',
        }}
      >
        <svg width="34" height="34" viewBox="0 0 34 34" aria-hidden="true">
          <path
            d="M7 3 L27 16.4 L17.4 17.6 L22.6 28.6 L18.4 30.2 L13.6 19.6 L7 26 Z"
            fill="#1f1f1f"
            stroke="#ffffff"
            strokeWidth="1.6"
            strokeLinejoin="round"
          />
        </svg>
      </div>
    </div>
  );
}
