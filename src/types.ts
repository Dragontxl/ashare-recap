export type Cue = {
  text: string;
  raw: string;
  startFrame: number;
  endFrame: number;
};

export type Segment = {
  index: number;
  kind: string;
  module?: string;
  cardKey?: string;
  localIndex?: number;
  chapter: string;
  title: string;
  part?: string;
  narration: string;
  view?: string;
  focus?: Record<string, string | undefined>;
  audioFile?: string;
  audioSrc: string;
  voiceStart: number;
  audioFrames: number;
  durationFrames: number;
  cues: Cue[];
  // pqjy / jhjj 文档滚动字段
  line?: number | null;
  anchor?: string;
  hlStart?: number | null;
  hlEnd?: number | null;
  table?: string;
  rowCode?: string | null;
  revealAt?: number;
};

export type Transition = {
  fromIndex: number;
  toIndex: number;
  holdStart: number;
  scrollStart: number;
  scrollEnd: number;
  settleEnd: number;
  nextStart: number;
  module?: string;
};

export type Chapter = {
  id: string;
  no: number;
  name: string;
  startFrame: number;
  endFrame: number;
  voiceStart: number;
};

export type StageMeta = {
  module: string;
  startFrame: number;
  endFrame: number;
  lead: number;
  len: number;
};

export type CardStageMeta = {
  cardKey: string;
  startFrame: number;
  endFrame: number;
  voiceStart: number;
  len: number;
};

/** 各模块数据容器（按模块键） */
export type Views = {
  pqjy?: {
    docHtml: string;
    layout: Record<string, unknown>;
    [key: string]: unknown;
  };
  jhjj?: {
    docHtml: string;
    jjlive: Record<string, unknown>;
    layout: Record<string, unknown>;
    [key: string]: unknown;
  };
  pmfp?: {
    panmian: Record<string, unknown>;
    views: Record<string, unknown>;
    [key: string]: unknown;
  };
  lhbfp?: {
    views: Record<string, unknown>;
    [key: string]: unknown;
  };
  zjzhw?: {
    views: Record<string, unknown>;
    [key: string]: unknown;
  };
};

export type VideoProps = {
  date: string;
  title: string;
  durationInFrames: number;
  fps: number;
  width: number;
  height: number;
  scale: number;
  softwareTop: number;
  chapters: Chapter[];
  segments: Segment[];
  transitions: Transition[];
  views: Views;
  units: { unit: number; frames: [number, number]; content: string }[];
  stages: StageMeta[];
  cards: CardStageMeta[];
  lead: number;
  tail: number;
  cardLead: number;
  cardTail: number;
  cardFade: number;
};
