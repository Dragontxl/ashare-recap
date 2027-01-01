import React, { useEffect, useMemo, useState } from 'react';
import {
  Audio,
  Sequence,
  continueRender,
  delayRender,
  staticFile,
  useCurrentFrame,
  useVideoConfig,
} from 'remotion';
import type { Focus, Segment, VideoProps, ViewName } from './types';
import { SoftwareShell, type ViewLayer } from './components/SoftwareShell';
import { AiAssistantFloat } from './components/AiAssistantFloat';
import { TitleBar } from './components/TitleBar';
import { Subtitles } from './components/Subtitles';
import './styles/element-plus.css';
import './styles/software.css';
import './styles/panmian.css';
import './styles/monitor.css';
import './styles/review.css';
import './styles/jinji.css';

function easeInOutCubic(t: number): number {
  return t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2;
}
function clamp(v: number, a: number, b: number): number {
  return Math.max(a, Math.min(b, v));
}

/** 当前“可见解说段”索引：按 voiceStart 取最新已开始段。 */
function activeIndex(frame: number, segments: Segment[]): number {
  let idx = 0;
  for (let i = 0; i < segments.length; i++) {
    if (frame >= segments[i].voiceStart) idx = i;
  }
  return idx;
}

/** 段内交互进度 0—1（相对该段语音窗口）。 */
function segProgress(frame: number, seg: Segment): number {
  return clamp((frame - seg.voiceStart) / Math.max(1, seg.audioFrames), 0, 1);
}

export function RecapVideo({
  date,
  title,
  panmian,
  views,
  segments,
  transitions,
  lead,
  scale,
  softwareTop,
  durationInFrames: propDuration,
  showEnding = true,
}: VideoProps): React.JSX.Element {
  const frame = useCurrentFrame();
  const cfg = useVideoConfig();
  const { width, height } = cfg;
  const durationInFrames = propDuration ?? cfg.durationInFrames;

  // 静态数据渲染，无需运行时测量；delayRender 确保首帧绘制完整。
  const [renderHandle] = useState(() => delayRender('apply-first-frame'));
  useEffect(() => {
    continueRender(renderHandle);
  }, [renderHandle]);

  const cur = activeIndex(frame, segments);
  const seg = segments[cur];

  // 交叉淡入：转场窗口内从旧视图切到新视图
  const tr = transitions.find((t) => t.fromIndex === cur && frame >= t.scrollStart && frame < t.nextStart);
  let layers: ViewLayer[];
  let activeView: ViewName = seg.view;
  if (tr) {
    const p = easeInOutCubic((frame - tr.scrollStart) / Math.max(1, tr.scrollEnd - tr.scrollStart));
    const next = segments[tr.toIndex];
    activeView = next.view;
    layers = [
      { view: next.view, opacity: p, focus: next.focus, progress: segProgress(frame, next) },
      { view: seg.view, opacity: 1 - p, focus: seg.focus, progress: segProgress(frame, seg) },
    ];
  } else {
    layers = [{ view: seg.view, opacity: 1, focus: seg.focus, progress: segProgress(frame, seg) }];
  }

  const dateText = date.replace(/(\d{4})(\d{2})(\d{2})/, '$1/$2/$3');
  const slotH = 700 * scale;

  return (
    <div
      style={{
        position: 'absolute',
        inset: 0,
        width,
        height,
        background: 'radial-gradient(1200px 700px at 50% 32%, #2a1208 0%, #160b06 58%, #0b0503 100%)',
        overflow: 'hidden',
      }}
    >
      <TitleBar
        title={title}
        dateText={dateText}
        segments={segments}
        transitions={transitions}
        durationInFrames={durationInFrames}
      />

      {/* 软件界面 1600×700 等比放大，居中占满宽度 */}
      <div
        style={{
          position: 'absolute',
          left: 0,
          top: softwareTop,
          width: 1920,
          height: slotH,
          filter: 'drop-shadow(0 14px 34px rgba(0,0,0,0.5))',
        }}
      >
        <div
          style={{
            width: 1600,
            height: 700,
            transform: `scale(${scale})`,
            transformOrigin: 'top left',
            position: 'relative',
          }}
        >
          <SoftwareShell views={views} layers={layers} activeView={activeView} />
          <AiAssistantFloat />
        </div>
      </div>

      <Subtitles segments={segments} transitions={transitions} durationInFrames={durationInFrames} showEnding={showEnding} />

      {segments.map((s) => (
        <Sequence key={s.index} from={s.voiceStart} layout="none">
          <Audio src={staticFile(s.audioSrc)} />
        </Sequence>
      ))}
    </div>
  );
}
