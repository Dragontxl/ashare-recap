import React from 'react';
import type { LhbData } from '../types';
import { LhbRankTable } from './LhbRankTable';

/* ============================================================
   机构动向（org）：机构净买入 / 机构净卖出（focus.buy / focus.sell）。
   - 顶栏：标题 + 日期 + 净买入/净卖出切换（按 focus 高亮）
   - 主体：通用榜单表（横向条形 + 行揭示），行末「异动原因」列承载机构备注
   ============================================================ */

export type OrgFocus = { mode: 'buy' } | { mode: 'sell' };

interface LhbOrgViewProps {
  data: LhbData;
  focus: OrgFocus;
  progress?: number;
}

export const LhbOrgView: React.FC<LhbOrgViewProps> = ({ data, focus, progress = 1 }) => {
  const isSell = focus.mode === 'sell';
  return (
    <div className="lhb-view lhb-org">
      <div className="lhb-header">
        <div className="lhb-header-left">
          <h2>🏛️ 机构动向</h2>
          <span className="lhb-date-badge">📅 {data.dateText || '2026-12-25'}</span>
        </div>
        <div className="lhb-toggle">
          <span className={'lhb-toggle-btn' + (isSell ? '' : ' active')}>净买入</span>
          <span className={'lhb-toggle-btn' + (isSell ? ' active' : '')}>净卖出</span>
        </div>
      </div>
      <div className="lhb-body">
        <LhbRankTable
          rows={isSell ? data.orgSell : data.orgBuy}
          accent={isSell ? 'sell' : 'buy'}
          label={isSell ? '机构净卖出' : '机构净买入'}
          progress={progress}
        />
      </div>
    </div>
  );
};