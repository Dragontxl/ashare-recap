import React from 'react';
import { Composition } from 'remotion';
import { RecapVideo } from './RecapVideo';
import type { LhbData, VideoProps } from './types';

const EMPTY_VIEWS: LhbData = {
  date: '',
  dateText: '',
  title: '',
  overview: {
    sentiment: '',
    structure: '',
    battlefield: '',
    leaders: [],
    exits: [],
  },
  netBuy: [],
  netSell: [],
  orgBuy: [],
  orgSell: [],
  seats: [],
  coop: [],
  resonance: [],
  trend: [],
  reasons: [],
};

const DEFAULT_PROPS: VideoProps = {
  date: '20261225',
  title: 'A股龙虎榜复盘',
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
