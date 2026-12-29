import React from 'react';
import { Composition } from 'remotion';
import { RecapVideo } from './RecapVideo';
import type { Panmian, VideoProps, Views } from './types';

const EMPTY_PANMIAN: Panmian = {
  date: '',
  overview: { stats: [] },
  indexTech: { kline: {}, points: [], waves: [], overview: {} },
  news: [],
  resonance: { strong: [], weak: [] },
  sectors: [],
  ladder: [],
  movers: { lianban: [], dieting: [], zhaban: [] },
  cm20: [],
  risk: [],
  summary: { chain: '', key: [] },
};

const EMPTY_VIEWS: Views = {
  date: '',
  dateText: '',
  monitor: {
    title: '',
    dateText: '',
    updateTime: '--:--:--',
    prevClose: 0,
    viewport: { minX: 33600, maxX: 48900, minY: -1, maxY: 1 },
    indicators: {},
    market: { points: [] },
    events: {},
    legend: [],
    plates: [],
    eventTypes: [],
    waves: [],
    interactions: [],
    index: { waves: [], keyPoints: [], shape: { label: '', desc: '' } },
    resonance: { strong: [], weak: [] },
    logic: { chain: [], chainSplit: 0.62 },
    boards: [],
  },
  review: { dateText: '', limitUp: [], broken: [], down: [], hot: [], plateStats: [], reasonText: '' },
  jinji: {
    dataDate: '',
    lastUpdate: '',
    stages: [],
    ladder: { summary: { items: [] }, rows: [], stocks: [] },
  },
  news: [],
};

const DEFAULT_PROPS: VideoProps = {
  date: '20261225',
  title: 'A股盘面复盘',
  durationInFrames: 1,
  fps: 30,
  width: 1920,
  height: 1080,
  scale: 1.2,
  softwareTop: 104,
  panmian: EMPTY_PANMIAN,
  views: EMPTY_VIEWS,
  segments: [],
  transitions: [],
  lead: 30,
  tail: 45,
};

export const RemotionRoot: React.FC = () => {
  return (
    <>
      <Composition
        id="RecapVideo"
        component={RecapVideo}
        durationInFrames={DEFAULT_PROPS.durationInFrames}
        fps={DEFAULT_PROPS.fps}
        width={DEFAULT_PROPS.width}
        height={DEFAULT_PROPS.height}
        defaultProps={DEFAULT_PROPS}
        calculateMetadata={({ props }) => {
          return {
            durationInFrames: props?.durationInFrames ?? 1,
            fps: props?.fps ?? 30,
            width: props?.width ?? 1920,
            height: props?.height ?? 1080,
          };
        }}
      />
    </>
  );
};
