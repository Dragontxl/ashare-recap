import React from 'react';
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

export interface SubtitlesProps {
  segments: Segment[];
  transitions: Transition[];
  durationInFrames: number;
  /** 是否在全部段落结束后显示「复盘完毕」（仅全片最后一个模块传 true） */
  showEnding?: boolean;
}

export function Subtitles({
  segments,
  transitions,
  durationInFrames,
  showEnding = true,
}: SubtitlesProps): React.JSX.Element {
  const frame = useCurrentFrame();
  const { globalStartFrame, globalDurationInFrames } = useGlobalProgress();

  let segIdx = -1;
  let local = 0;
  for (let i = 0; i < segments.length; i++) {
    const s = segments[i];
    if (frame >= s.voiceStart && frame < s.voiceStart + s.durationFrames) {
      segIdx = i;
      local = frame - s.voiceStart;
      break;
    }
  }
  const tr = transitions.find((t) => frame >= t.holdStart && frame < t.nextStart);

  let mainText = '';
  let subText = '';
  let accent = false;
  const firstVoice = segments[0]?.voiceStart ?? 0;
  if (segIdx >= 0) {
    const seg = segments[segIdx];
    const cue = seg.cues.find((c) => local >= c.startFrame && local < c.endFrame);
    mainText = cue ? cue.text : seg.narration;
    subText = seg.part ? `${seg.part} · ${seg.title}` : seg.title;
  } else if (tr) {
    const to = segments[tr.toIndex];
    mainText = `接下来 · ${to.title}`;
    subText = to.part || to.chapter;
    accent = true;
  } else if (frame < firstVoice) {
    mainText = '今日盘前要点速览';
    subText = segments[0]?.part || '';
    accent = true;
  } else if (showEnding) {
    mainText = '— 复盘完毕 —';
    subText = '感谢观看';
    accent = true;
  }

  // 整体进度：用全局起始帧 + 整片时长，而非模块内相对帧/模块时长
  const gTotal = globalDurationInFrames || durationInFrames;
  const gFrame = globalStartFrame + frame;
  const progress = Math.max(0, Math.min(1, gFrame / Math.max(1, gTotal)));
  const now = fmt(gTotal, gFrame);
  const total = fmt(gTotal, gTotal);

  return (
    <div
      style={{
        position: 'absolute',
        left: 0,
        top: 944,
        width: 1920,
        height: 136,
        background: 'linear-gradient(180deg, #150c07 0%, #0c0604 100%)',
        borderTop: '2px solid rgba(249,115,22,0.55)',
        boxShadow: '0 -8px 28px rgba(0,0,0,0.5)',
        display: 'flex',
        flexDirection: 'column',
        alignItems: 'center',
        justifyContent: 'center',
        paddingBottom: 6,
      }}
    >
      <div
        style={{
          fontFamily: '"Microsoft YaHei", Arial, sans-serif',
          fontSize: 13,
          fontWeight: 600,
          letterSpacing: 1.5,
          color: 'rgba(255,255,255,0.62)',
          marginBottom: 8,
        }}
      >
        {subText}
      </div>
      <div
        style={{
          fontFamily: '"Microsoft YaHei", Arial, sans-serif',
          fontSize: 30,
          fontWeight: 700,
          lineHeight: 1.4,
          color: accent ? '#fb923c' : '#ffffff',
          textShadow: '0 2px 10px rgba(0,0,0,0.6)',
          textAlign: 'center',
          maxWidth: 1680,
          padding: '0 40px',
          minHeight: 42,
        }}
      >
        {mainText}
      </div>

      {/* 底部进度条 + 计数 */}
      <div
        style={{
          display: 'flex',
          alignItems: 'center',
          gap: 18,
          marginTop: 14,
          width: 1180,
        }}
      >
        <span
          style={{
            fontFamily: '"Microsoft YaHei", Arial, sans-serif',
            fontSize: 13,
            color: 'rgba(255,255,255,0.75)',
            whiteSpace: 'nowrap',
          }}
        >
          {now}
        </span>
        <div
          style={{
            flex: 1,
            height: 6,
            borderRadius: 3,
            background: 'rgba(255,255,255,0.14)',
            overflow: 'hidden',
          }}
        >
          <div
            style={{
              width: `${progress * 100}%`,
              height: '100%',
              borderRadius: 3,
              background: 'linear-gradient(90deg, #fb923c 0%, #ea580c 100%)',
            }}
          />
        </div>
        <span
          style={{
            fontFamily: '"Microsoft YaHei", Arial, sans-serif',
            fontSize: 13,
            color: 'rgba(255,255,255,0.75)',
            whiteSpace: 'nowrap',
          }}
        >
          {total}
        </span>
      </div>
    </div>
  );
}
