export type Cue = {
  text: string;
  raw: string;
  startFrame: number;
  endFrame: number;
};

export type Segment = {
  index: number;
  kind: string;
  chapter: string;
  title: string;
  part: string;
  narration: string;
  line: number | null;
  anchor: string;
  /** 高亮行区间（1-based 闭区间）；null 表示该段不高亮 */
  hlStart: number | null;
  hlEnd: number | null;
  audioFile: string;
  audioSrc: string;
  voiceStart: number;
  audioFrames: number;
  durationFrames: number;
  cues: Cue[];
};

/** 当前解说段落的高亮行区间（1-based 闭区间）；null 表示当前无高亮 */
export type HighlightRange = { start: number; end: number };

export type Transition = {
  fromIndex: number;
  toIndex: number;
  holdStart: number;
  scrollStart: number;
  scrollEnd: number;
  settleEnd: number;
  nextStart: number;
};

export type LayoutInfo = {
  clientHeight: number;
  scrollHeight: number;
  maxScroll: number;
  anchorTops: Record<string, number>;
  targets: number[];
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
  docHtml: string;
  segments: Segment[];
  transitions: Transition[];
  layout: LayoutInfo;
  lead: number;
  tail: number;
  /** 仅全片最后一个模块为 true：结束后显示「复盘完毕」 */
  showEnding?: boolean;
};
