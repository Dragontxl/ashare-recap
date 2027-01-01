import React from 'react';
import { Sequence, useVideoConfig } from 'remotion';
import type { Segment, Transition, VideoProps } from './types';
import { ChapterCard } from './components/ChapterCard';
import { ProgressContext } from './components/ProgressContext';

// 各模块自带的 RecapVideo（负责其 SoftwareShell/TitleBar/Subtitles/配音）
import { RecapVideo as PqjyVideo } from './modules/pqjy/RecapVideo';
import { RecapVideo as JhjjVideo } from './modules/jhjj/RecapVideo';
import { RecapVideo as PmfpVideo } from './modules/pmfp/RecapVideo';
import { RecapVideo as LhbfpVideo } from './modules/lhbfp/RecapVideo';
import { RecapVideo as ZjzhwVideo } from './modules/zjzhw/RecapVideo';

function rebase<T extends { voiceStart: number }>(items: T[], offset: number): T[] {
  return items.map((it) => ({ ...it, voiceStart: it.voiceStart - offset }));
}

function rebaseTransitions(items: Transition[], offset: number): Transition[] {
  return items.map((t) => ({
    ...t,
    holdStart: t.holdStart - offset,
    scrollStart: t.scrollStart - offset,
    scrollEnd: t.scrollEnd - offset,
    settleEnd: t.settleEnd - offset,
    nextStart: t.nextStart - offset,
  }));
}

type StageProps = {
  module: string;
  title: string;
  date: string;
  startFrame: number;
  len: number;
  segments: Segment[];
  transitions: Transition[];
  views: VideoProps['views'];
  scale: number;
  softwareTop: number;
  lead: number;
  tail: number;
  /** 仅全片最后一个模块为 true：结束后显示「复盘完毕」，其余模块不显示 */
  showEnding: boolean;
};

function ModuleStage({
  module,
  title,
  date,
  startFrame,
  len,
  segments,
  transitions,
  views,
  scale,
  softwareTop,
  lead,
  tail,
  showEnding,
}: StageProps): React.JSX.Element {
  const localSegs = rebase(segments, startFrame);
  const localTrs = rebaseTransitions(transitions, startFrame);
  const common = {
    date,
    title,
    segments: localSegs as never,
    transitions: localTrs as never,
    lead,
    tail,
    scale,
    softwareTop,
    showEnding,
    durationInFrames: len,
    fps: 30,
    width: 1920,
    height: 1080,
  };
  if (module === 'pqjy') {
    const v = views.pqjy ?? { docHtml: '', layout: {} };
    return (
      <PqjyVideo
        {...common}
        docHtml={v.docHtml}
        layout={v.layout as never}
      />
    );
  }
  if (module === 'jhjj') {
    const v = views.jhjj ?? { docHtml: '', jjlive: {}, layout: {} };
    return (
      <JhjjVideo
        {...common}
        docHtml={v.docHtml}
        jjlive={v.jjlive as never}
        layout={v.layout as never}
      />
    );
  }
  if (module === 'pmfp') {
    const v = views.pmfp ?? { panmian: {}, views: {} };
    return (
      <PmfpVideo
        {...common}
        panmian={v.panmian as never}
        views={v.views as never}
      />
    );
  }
  if (module === 'lhbfp') {
    const v = views.lhbfp ?? { views: {} };
    return <LhbfpVideo {...common} views={v.views as never} />;
  }
  if (module === 'zjzhw') {
    const v = views.zjzhw ?? { views: {} };
    return <ZjzhwVideo {...common} views={v.views as never} />;
  }
  return <></>;
}

export function RecapVideo(props: VideoProps): React.JSX.Element {
  const { width, height, durationInFrames } = useVideoConfig();
  const dateText = props.date.replace(/(\d{4})(\d{2})(\d{2})/, '$1/$2/$3');

  const modulesByStage = props.stages.map((st) => ({
    ...st,
    segments: props.segments.filter((s) => s.module === st.module),
    transitions: props.transitions.filter((t) => t.module === st.module),
  }));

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
      {/* 开场卡（过渡页已全部去掉） */}
      {props.cards.map((c) => {
        const seg = props.segments.find((s) => s.cardKey === c.cardKey);
        if (!seg) return null;
        const local = { ...seg, voiceStart: seg.voiceStart - c.startFrame };
        return (
          <Sequence key={c.cardKey} from={c.startFrame} durationInFrames={c.len} name={c.cardKey}>
            <ChapterCard
              card={local}
              durationInFrames={c.len}
              cardFade={props.cardFade}
              dateText={dateText}
            />
          </Sequence>
        );
      })}

      {/* 五模块舞台（各模块自己的软件界面 + 标题栏 + 字幕 + 配音）；
          仅最后一个模块结束后显示「复盘完毕」 */}
      {modulesByStage.map((st, stageIdx) => {
        const chapter = props.chapters.find((ch) => ch.id === st.module);
        const isLastStage = stageIdx === modulesByStage.length - 1;
        return (
          <Sequence
            key={st.module}
            from={st.startFrame}
            durationInFrames={st.len}
            name={`stage-${st.module}`}
          >
            <ProgressContext.Provider
              value={{
                globalStartFrame: st.startFrame,
                globalDurationInFrames: durationInFrames,
              }}
            >
              <ModuleStage
                module={st.module}
                title={chapter?.name ?? st.module}
                date={props.date}
                startFrame={st.startFrame}
                len={st.len}
                segments={st.segments}
                transitions={st.transitions}
                views={props.views}
                scale={props.scale}
                softwareTop={props.softwareTop}
                lead={props.lead}
                tail={props.tail}
                showEnding={isLastStage}
              />
            </ProgressContext.Provider>
          </Sequence>
        );
      })}
    </div>
  );
}
