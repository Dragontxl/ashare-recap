import React from 'react';
import { Composition } from 'remotion';
import { RecapVideo } from './RecapVideo';
import type { VideoProps, ZjData } from './types';

const EMPTY_VIEWS: ZjData = {
  date: '',
  dateText: '',
  title: '',
  sentiment: {
    headline: '',
    metrics: [],
    summary: '',
  },
  index: {
    name: '上证指数',
    code: 'sh000001',
    open: 0,
    high: 0,
    low: 0,
    close: 0,
    prevClose: 0,
    change: 0,
    changePct: 0,
    bodyLen: 0,
    upperLen: 0,
    shape: '',
    support: '',
    resistance: '',
    chartIntraday: '',
    chartKline: '',
  },
  outlook: {
    structure: '',
    directions: [],
    risks: [],
    support: '',
    resistance: '',
  },
};

const DEFAULT_PROPS: VideoProps = {
  date: '20261225',
  title: 'A股复盘总结与展望',
  durationInFrames: 1,
  fps: 30,
  width: 1920,
  height: 1080,
  scale: 1.2,
  softwareTop: 104,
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
