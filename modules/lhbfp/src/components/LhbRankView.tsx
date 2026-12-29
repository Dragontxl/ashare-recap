import React from 'react';
import type { LhbData } from '../types';
import { LhbRankTable } from './LhbRankTable';

/* ============================================================
   净买卖排行（rank）：净买入前十 / 净卖出前十（focus.buy / focus.sell）。
   - 顶栏：标题 + 日期 + 净买入/净卖出切换（按 focus 高亮）
   - 主体：通用榜单表（横向条形 + 行揭示）
   ============================================================ */

export type RankFocus = { mode: 'buy' } | { mode: 'sell' };

interface LhbRankViewProps {
  data: LhbData;
  focus: RankFocus;
  progress?: number;
}

export const LhbRankView: React.FC<LhbRankViewProps> = ({ data, focus, progress = 1 }) => {
  const isSell = focus.mode === 'sell';
  return (
    <div className="lhb-view lhb-rank">
      <div className="lhb-header">
        <div className="lhb-header-left">
          <h2>💱 净买卖排行</h2>
          <span className="lhb-date-badge">📅 {data.dateText || '2026-12-25'}</span>
        </div>
        <div className="lhb-toggle">
          <span className={'lhb-toggle-btn' + (isSell ? '' : ' active')}>净买入</span>
          <span className={'lhb-toggle-btn' + (isSell ? ' active' : '')}>净卖出</span>
        </div>
      </div>
      <div className="lhb-body">
        <LhbRankTable
          rows={isSell ? data.netSell : data.netBuy}
          accent={isSell ? 'sell' : 'buy'}
          label={isSell ? '净卖出前十' : '净买入前十'}
          progress={progress}
        />
      </div>
    </div>
  );
};