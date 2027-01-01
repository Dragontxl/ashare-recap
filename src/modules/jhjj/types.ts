export type Cue = {
  text: string;
  raw: string;
  startFrame: number;
  endFrame: number;
  /** 该字幕对应的 jjlive 高亮目标：'stats:<竞价统计key>' 或 'stock:<股票代码>' */
  targets?: string[];
};

/** 内容视图：jingjia = 文档系统→竞价分析；jjlive = 竞价封单（三列） */
export type ViewName = 'jingjia' | 'jjlive';

/** jjlive 内部表格：panel(列1 实时) / day2(列2 昨日封单) / daban(列3 竞价解析) */
export type TableName = 'panel' | 'day2' | 'daban';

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
  /** 该段展示的视图 */
  view: ViewName;
  /** jjlive 视图下的目标表格 */
  table: TableName | null;
  /** jjlive 视图下的滚动锚点股票代码（决定该段滚动到哪一行）；高亮由 cue.targets 驱动 */
  rowCode: string | null;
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

/** jjlive 单个表格的滚动几何 */
export type TableLayout = {
  clientHeight: number;
  scrollHeight: number;
  maxScroll: number;
  /** rowCode -> 该行在滚动容器内的 top（px） */
  rowTops: Record<string, number>;
};

/** 单个内容视图的滚动几何 */
export type ViewLayout = {
  clientHeight: number;
  scrollHeight: number;
  maxScroll: number;
  /** jingjia 文档：data-line -> top */
  anchorTops: Record<string, number>;
  /** jjlive：table -> 几何 */
  tables: Record<string, TableLayout>;
};

export type LayoutInfo = {
  /** 每段的滚动目标（在本段所属视图/表格的滚动容器坐标系内） */
  targets: number[];
  jingjia: ViewLayout;
  jjlive: ViewLayout;
};

/** jjlive 数据行（CSV 每行，字段名与源软件一致） */
export type JjliveStock = { code: string; name: string; [key: string]: string | number };

/** 列1 实时竞价面板（auction/{D}.json 可缺省 → available=false 显示空态） */
export type JjlivePanel = {
  available: boolean;
  date: string;
  phase: string;
  note: string;
  sealTotal: string;
  amountTotal: string;
  limitUpCount: string;
  rows: JjliveStock[];
};

export type JjliveDay2 = {
  date: string;
  title: string;
  yi_zi_count: string;
  fengdan_amount: string;
  stocks: JjliveStock[];
};

export type JjliveDaban = {
  title: string;
  stats: Record<string, string>;
  limitUpStocks: JjliveStock[];
  limitDownStocks: JjliveStock[];
};

export type JjliveData = {
  date: string;
  panel: JjlivePanel;
  day2: JjliveDay2;
  daban: JjliveDaban;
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
  jjlive: JjliveData;
  segments: Segment[];
  transitions: Transition[];
  layout: LayoutInfo;
  lead: number;
  tail: number;
  /** 仅全片最后一个模块为 true：结束后显示「复盘完毕」 */
  showEnding?: boolean;
};
