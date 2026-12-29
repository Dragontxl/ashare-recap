import React from 'react';
import { Composition } from 'remotion';
import { RecapVideo } from './RecapVideo';
import type { VideoProps } from './types';

const DEFAULT_PROPS: VideoProps = {
  date: '20261225',
  title: 'A股复盘',
  durationInFrames: 1,
  fps: 30,
  width: 1920,
  height: 1080,
  scale: 1.2,
  softwareTop: 104,
  chapters: [],
  segments: [],
  transitions: [],
  views: {},
  units: [],
  stages: [],
  cards: [],
  lead: 30,
  tail: 24,
  cardLead: 24,
  cardTail: 24,
  cardFade: 12,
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
