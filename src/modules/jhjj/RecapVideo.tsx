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
import type { HighlightRange, LayoutInfo, TableName, VideoProps, ViewName } from './types';
import { SoftwareShell } from './components/SoftwareShell';
import { AiAssistantFloat } from './components/AiAssistantFloat';
import { TitleBar } from './components/TitleBar';
import { Subtitles } from './components/Subtitles';
import { ScrollHint } from './components/ScrollHint';
import './styles/element-plus.css';
import './styles/software.css';
import './styles/jjlive.css';

function easeInOutCubic(t: number): number {
  return t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2;
}

/** 当前“可见解说段”的全局索引：转场窗口内按 scrollStart 分界，其余取语音已开始的最新段 */
function visibleSegIndex(
  frame: number,
  segments: VideoProps['segments'],
  transitions: VideoProps['transitions']
): number {
  const tr = transitions.find((t) => frame >= t.holdStart && frame < t.nextStart);
  if (tr) return frame < tr.scrollStart ? tr.fromIndex : tr.toIndex;
  let idx = 0;
  for (let i = 0; i < segments.length; i++) {
    if (frame >= segments[i].voiceStart) idx = i;
  }
  return idx;
}

/**
 * 计算某个视图/表格滚动容器在 frame 处的 scrollTop。
 * 容器常驻挂载、跨视图切换保留位置；同视图段间缓动滚动，进入视图时从上次位置缓动到目标。
 */
function containerValue(
  frame: number,
  view: ViewName,
  table: TableName | null,
  segments: VideoProps['segments'],
  targets: number[],
  transitions: VideoProps['transitions']
): number {
  const cur = visibleSegIndex(frame, segments, transitions);
  let best = -1;
  let prevSame = -1;
  // 用数组位置（模块内相对）判断/索引，而非 segment.index：
  // 合并时间线会把 segment.index 重写为全局索引，直接用会错位导致画面不滚动。
  for (let i = 0; i < segments.length; i++) {
    const s = segments[i];
    if (s.view === view && (s.table ?? null) === (table ?? null) && i <= cur) {
      prevSame = best;
      best = i;
    }
  }
  if (best < 0) return 0;
  const rest = targets[best] ?? 0;
  if (best === 0) return rest;
  const tr = transitions[best - 1];
  if (!tr) return rest;
  const entryFrom = prevSame >= 0 ? targets[prevSame] ?? 0 : 0;
  if (frame < tr.scrollStart) return entryFrom;
  if (frame >= tr.scrollEnd) return rest;
  const p = easeInOutCubic(
    (frame - tr.scrollStart) / Math.max(1, tr.scrollEnd - tr.scrollStart)
  );
  return entryFrom + (rest - entryFrom) * p;
}

export function RecapVideo({
  date,
  title,
  docHtml,
  jjlive,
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
  const { width, height } = cfg;
  const durationInFrames = propDuration ?? cfg.durationInFrames;

  // 布局已由探针静态测量，无需运行时测量；但 remotion still 会在子组件
  // useLayoutEffect 应用滚动之前截屏。这里 delayRender 阻塞截图，直到父组件
  // useEffect（在子组件 useLayoutEffect 之后、paint 之后运行）释放帧，
  // 确保各滚动容器的 scrollTop 已应用到 DOM 后再截图。
  const [renderHandle] = useState(() => delayRender('apply-scroll-layout'));
  useEffect(() => {
    continueRender(renderHandle);
  }, [renderHandle]);

  const cur = visibleSegIndex(frame, segments, transitions);
  const activeView: ViewName = segments[cur]?.view ?? 'jingjia';

  const targets = layoutFromProps.targets;
  const jingjiaScrollTop = containerValue(frame, 'jingjia', null, segments, targets, transitions);
  const jjliveScrollTops: Record<string, number> = useMemo(
    () => ({
      panel: containerValue(frame, 'jjlive', 'panel', segments, targets, transitions),
      day2: containerValue(frame, 'jjlive', 'day2', segments, targets, transitions),
      daban: containerValue(frame, 'jjlive', 'daban', segments, targets, transitions),
    }),
    [frame, segments, targets, transitions]
  );

  // 转场提示
  let hint: React.JSX.Element | null = null;
  const activeTr = transitions.find((t) => frame >= t.holdStart && frame < t.nextStart);
  if (activeTr) {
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
    const jingjiaLayout = layoutFromProps.jingjia;
    const table = segments[cur]?.table ?? 'daban';
    const jjliveLayout = layoutFromProps.jjlive.tables[table] ?? layoutFromProps.jjlive.tables.daban;
    const geom =
      activeView === 'jingjia'
        ? { clientHeight: jingjiaLayout.clientHeight, scrollHeight: jingjiaLayout.scrollHeight, maxScroll: jingjiaLayout.maxScroll, scrollTop: jingjiaScrollTop }
        : {
            clientHeight: jjliveLayout?.clientHeight ?? 1,
            scrollHeight: jjliveLayout?.scrollHeight ?? 1,
            maxScroll: jjliveLayout?.maxScroll ?? 0,
            scrollTop: jjliveScrollTops[table] ?? 0,
          };
    hint = (
      <ScrollHint
        frame={frame}
        localFrame={localFrame}
        phase={phase}
        progress={progress}
        clientHeight={geom.clientHeight}
        scrollHeight={geom.scrollHeight}
        maxScroll={geom.maxScroll}
        scrollTop={geom.scrollTop}
      />
    );
  }

  // 当前解说段的高亮（仅在对应视图下生效）
  let highlight: HighlightRange | null = null;
  let highlightTargets: string[] = [];
  for (const seg of segments) {
    if (frame >= seg.voiceStart && frame < seg.voiceStart + seg.durationFrames) {
      if (seg.view === 'jingjia' && seg.hlStart != null && seg.hlEnd != null) {
        highlight = { start: seg.hlStart, end: seg.hlEnd };
      }
      if (seg.view === 'jjlive') {
        // 随解说逐个高亮：取当前字幕 cue 的目标（竞价统计行 / 个股行）
        const local = frame - seg.voiceStart;
        const cue = (seg.cues ?? []).find((c) => local >= c.startFrame && local < c.endFrame);
        highlightTargets = cue?.targets ?? [];
      }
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
            jjlive={jjlive}
            scrollTop={jingjiaScrollTop}
            jjliveScrollTops={jjliveScrollTops}
            activeView={activeView}
            onJingjiaLayoutReady={() => {}}
            onJjliveLayoutReady={() => {}}
            highlight={highlight}
            highlightTargets={highlightTargets}
            dateText={dateText}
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
