import { createContext, useContext } from 'react';

/**
 * 全局播放进度上下文。
 *
 * 模块 Subtitles/TitleBar 位于各模块 <Sequence> 内，useCurrentFrame() 返回的是
 * 模块相对帧，durationInFrames prop 是模块时长——导致底部进度条/顶部时间显示
 * 模块内进度而非整体进度。顶层 RecapVideo 用本 Provider 提供模块的全局起始帧
 * 与整片时长，让模块组件可计算 globalFrame = globalStartFrame + localFrame，
 * progress = globalFrame / globalDurationInFrames，从而反映整体时长与进度。
 */
export interface GlobalProgress {
  /** 模块在整片中的起始帧（Sequence.from） */
  globalStartFrame: number;
  /** 整片总时长（帧） */
  globalDurationInFrames: number;
}

export const ProgressContext = createContext<GlobalProgress>({
  globalStartFrame: 0,
  // 0 = 未在 Provider 内（如模块独立预览），消费方应回退到模块自身 durationInFrames
  globalDurationInFrames: 0,
});

export function useGlobalProgress(): GlobalProgress {
  return useContext(ProgressContext);
}
