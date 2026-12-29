import React from 'react';
import { Composition } from 'remotion';
import { RecapVideo } from './RecapVideo';
import type { VideoProps } from './types';

/**
 * defaultProps 只提供 props 形状（渲染时由 --props 的 video_props.json 覆盖），
 * 同时满足 Remotion 对 Composition 泛型的推导。
 */
const DEFAULT_PROPS: VideoProps = {
  date: '20260101',
  title: '',
  durationInFrames: 1,
  fps: 30,
  width: 1920,
  height: 1080,
  scale: 1.2,
  softwareTop: 104,
  docHtml: '',
  segments: [],
  transitions: [],
  layout: {
    clientHeight: 1,
    scrollHeight: 1,
    maxScroll: 0,
    anchorTops: {},
    targets: [0],
  },
  lead: 0,
  tail: 0,
};

export const RemotionRoot: React.FC = () => {
  return (
    <Composition
      id="RecapVideo"
      component={RecapVideo}
      durationInFrames={1}
      fps={30}
      width={1920}
      height={1080}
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
  );
};