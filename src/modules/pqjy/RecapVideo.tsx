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
import type { HighlightRange, LayoutInfo, VideoProps } from './types';
import { SoftwareShell } from './components/SoftwareShell';
import { AiAssistantFloat } from './components/AiAssistantFloat';
import { TitleBar } from './components/TitleBar';
import { Subtitles } from './components/Subtitles';
import { ScrollHint } from './components/ScrollHint';
import './styles/element-plus.css';
import './styles/software.css';

function easeInOutCubic(t: number): number {
  return t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2;
}

export function RecapVideo({
  date,
  title,
  docHtml,
  segments,
  transitions,
  layout: layoutFromProps,
  lead,
  scale,
  softwareTop,
  durationInFrames: propDuration,
  showEnding = true,
}: VideoProps): React.JSX.Element {
  const frame = useCurrentFrame();
  const cfg = useVideoConfig();
  const { fps, width, height } = cfg;
  const durationInFrames = propDuration ?? cfg.durationInFrames;

  const [handle] = useState(() => delayRender('measure-software-layout'));
  const [layout, setLayout] = useState<LayoutInfo | null>(null);
  const measured = layout ?? layoutFromProps;

  useEffect(() => {
    if (measured) {
      continueRender(handle);
    }
  }, [measured, handle]);

  const targets = useMemo(() => {
    if (!measured) return [0];
    return measured.targets;
  }, [measured]);

  // 当前帧的滚动位置
  let scrollTop = 0;
  const activeTr = transitions.find((t) => frame >= t.holdStart && frame < t.nextStart);
  if (activeTr) {
    const fromT = targets[activeTr.fromIndex] ?? 0;
    const toT = targets[activeTr.toIndex] ?? 0;
    if (frame < activeTr.scrollStart) {
      scrollTop = fromT;
    } else if (frame < activeTr.scrollEnd) {
      const p = easeInOutCubic(
        (frame - activeTr.scrollStart) / Math.max(1, activeTr.scrollEnd - activeTr.scrollStart)
      );
      scrollTop = fromT + (toT - fromT) * p;
    } else {
      scrollTop = toT;
    }
  } else {
    // 非转场窗口：跟随当前语音段（lead 阶段停在文档顶部）
    let idx = -1;
    for (let i = 0; i < segments.length; i++) {
      if (frame >= segments[i].voiceStart) idx = i;
    }
    scrollTop = targets[idx >= 0 ? idx : 0] ?? 0;
  }

  // 转场提示
  let hint: React.JSX.Element | null = null;
  if (activeTr && measured) {
    let phase: 'hold' | 'scroll' | 'settle' = 'hold';
    let localFrame = frame - activeTr.holdStart;
    let progress = 0;
    if (frame >= activeTr.scrollStart && frame < activeTr.scrollEnd) {
      phase = 'scroll';
      localFrame = frame - activeTr.scrollStart;
      progress = easeInOutCubic(
        (frame - activeTr.scrollStart) / Math.max(1, activeTr.scrollEnd - activeTr.scrollStart)
      );
    } else if (frame >= activeTr.scrollEnd) {
      phase = 'settle';
      localFrame = frame - activeTr.scrollEnd;
      progress = 1;
    }
    hint = (
      <ScrollHint
        frame={frame}
        localFrame={localFrame}
        phase={phase}
        progress={progress}
        clientHeight={measured.clientHeight}
        scrollHeight={measured.scrollHeight}
        maxScroll={measured.maxScroll}
        scrollTop={scrollTop}
      />
    );
  }

  // 当前帧对应解说段的高亮行区间：仅在该段语音播放期间点亮对应段落块
  let highlight: HighlightRange | null = null;
  for (const seg of segments) {
    if (
      seg.hlStart != null &&
      seg.hlEnd != null &&
      frame >= seg.voiceStart &&
      frame < seg.voiceStart + seg.durationFrames
    ) {
      highlight = { start: seg.hlStart, end: seg.hlEnd };
      break;
    }
  }

  const slotTop = softwareTop;
  const slotH = 700 * scale;
  const dateText = date.replace(/(\d{4})(\d{2})(\d{2})/, '$1/$2/$3');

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
          top: slotTop,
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
          <SoftwareShell
            docHtml={docHtml}
            scrollTop={scrollTop}
            onLayoutReady={(l) => setLayout(l)}
            anchorLines={segments.map((s) => s.line)}
            dateText={dateText}
            highlight={highlight}
          />
          <AiAssistantFloat />
          {hint}
        </div>
      </div>

      <Subtitles segments={segments} transitions={transitions} durationInFrames={durationInFrames} showEnding={showEnding} />

      {/* 各段配音精确对齐 */}
      {segments.map((seg) => (
        <Sequence key={seg.index} from={seg.voiceStart} layout="none">
          <Audio src={staticFile(seg.audioSrc)} />
        </Sequence>
      ))}
    </div>
  );
}
