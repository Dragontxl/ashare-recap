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
  jjlive: {
    date: '',
    panel: {
      available: false,
      date: '',
      phase: '',
      note: '数据正在生成',
      sealTotal: '--',
      amountTotal: '--',
      limitUpCount: '--',
      rows: [],
    },
    day2: { date: '', title: '昨日竞价封单', yi_zi_count: '--', fengdan_amount: '--', stocks: [] },
    daban: { title: '竞价解析', stats: {}, limitUpStocks: [], limitDownStocks: [] },
  },
  segments: [],
  transitions: [],
  layout: {
    targets: [0],
    jingjia: { clientHeight: 1, scrollHeight: 1, maxScroll: 0, anchorTops: {}, tables: {} },
    jjlive: { clientHeight: 1, scrollHeight: 1, maxScroll: 0, anchorTops: {}, tables: {} },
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
