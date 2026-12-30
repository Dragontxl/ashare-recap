import React, { useRef } from 'react';
import { useCurrentFrame } from 'remotion';
import type { Segment, Transition } from '../types';
import { useGlobalProgress } from '../../../components/ProgressContext';

function fmt(total: number, frame: number): string {
  const f = Math.max(0, Math.min(frame, total));
  const sec = Math.floor(f / 30);
  const mm = String(Math.floor(sec / 60)).padStart(2, '0');
  const ss = String(sec % 60).padStart(2, '0');
  return `${mm}:${ss}`;
}

function ChapterChip({ index, total, text }: { index: number; total: number; text: string }): React.JSX.Element {
  const frame = useCurrentFrame();
  const mountRef = useRef<number | undefined>(undefined);
  if (mountRef.current === undefined) mountRef.current = frame;
  const local = frame - mountRef.current;
  const t = Math.max(0, Math.min(1, local / 10));
  const ease = 1 - Math.pow(1 - t, 3);
  return (
    <div
      style={{
        display: 'flex',
        alignItems: 'center',
        gap: 10,
        padding: '9px 18px',
        background: 'linear-gradient(135deg, #f97316 0%, #ea580c 100%)',
        border: '1px solid rgba(255,255,255,0.35)',
        borderRadius: 10,
        boxShadow: '0 4px 16px rgba(0,0,0,0.35)',
        opacity: ease,
        transform: `translateX(${(1 - ease) * 16}px)`,
      }}
    >
      <span
        style={{
          fontFamily: '"Microsoft YaHei", Arial, sans-serif',
          fontSize: 13,
          fontWeight: 700,
          color: 'rgba(255,255,255,0.85)',
          letterSpacing: 1,
        }}
      >
        {String(index + 1).padStart(2, '0')} / {String(total).padStart(2, '0')}
      </span>
      <span
        style={{
          width: 1,
          height: 18,
          background: 'rgba(255,255,255,0.4)',
        }}
      />
      <span
        style={{
          fontFamily: '"Microsoft YaHei", Arial, sans-serif',
          fontSize: 15,
          fontWeight: 600,
          color: '#fff',
          whiteSpace: 'nowrap',
        }}
      >
        {text}
      </span>
    </div>
  );
}

export interface TitleBarProps {
  title: string;
  dateText: string;
  segments: Segment[];
  transitions: Transition[];
  durationInFrames: number;
}

export function TitleBar({
  title,
  dateText,
  segments,
  transitions,
  durationInFrames,
}: TitleBarProps): React.JSX.Element {
  const frame = useCurrentFrame();
  const { globalStartFrame, globalDurationInFrames } = useGlobalProgress();

  // 判断当前章节：语音段内用该段，转场窗口内显示下一段
  let chapterIndex = 0;
  let sectionTitle = segments[0]?.chapter ?? '';
  for (let i = 0; i < segments.length; i++) {
    const s = segments[i];
    if (frame >= s.voiceStart && frame < s.voiceStart + s.durationFrames) {
      chapterIndex = i;
      sectionTitle = s.chapter;
      break;
    }
  }
  const tr = transitions.find((t) => frame >= t.holdStart && frame < t.nextStart);
  if (tr) {
    chapterIndex = tr.toIndex;
    sectionTitle = segments[tr.toIndex]?.chapter ?? sectionTitle;
  }

  // 整体时间：用全局起始帧 + 整片时长，而非模块内相对帧/模块时长
  const gTotal = globalDurationInFrames || durationInFrames;
  const gFrame = globalStartFrame + frame;
  const now = fmt(gTotal, gFrame);
  const total = fmt(gTotal, gTotal);

  return (
    <div
      style={{
        position: 'absolute',
        left: 0,
        top: 0,
        width: 1920,
        height: 104,
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'space-between',
        padding: '0 44px',
        background: 'linear-gradient(90deg, #160b06 0%, #2a1208 55%, #1a0d07 100%)',
        borderBottom: '1px solid rgba(249,115,22,0.4)',
        boxShadow: '0 6px 24px rgba(0,0,0,0.45)',
      }}
    >
      <div>
        <div
          style={{
            fontFamily: '"Microsoft YaHei", Arial, sans-serif',
            fontSize: 13,
            fontWeight: 700,
            letterSpacing: 3,
            color: '#fb923c',
          }}
        >
          A股盘前纪要复盘 · {dateText}
        </div>
        <div
          style={{
            fontFamily: '"Microsoft YaHei", Arial, sans-serif',
            fontSize: 27,
            fontWeight: 700,
            color: '#fff',
            marginTop: 3,
            textShadow: '0 2px 8px rgba(0,0,0,0.4)',
          }}
        >
          {title}
        </div>
      </div>

      <div style={{ display: 'flex', alignItems: 'center', gap: 22 }}>
        <div
          style={{
            display: 'flex',
            alignItems: 'center',
            gap: 8,
            fontFamily: '"Microsoft YaHei", Arial, sans-serif',
            fontSize: 13,
            color: 'rgba(255,255,255,0.7)',
          }}
        >
          <span>{now}</span>
          <span style={{ opacity: 0.5 }}>/</span>
          <span>{total}</span>
        </div>
        <ChapterChip index={chapterIndex} total={segments.length} text={sectionTitle} />
      </div>
    </div>
  );
}
