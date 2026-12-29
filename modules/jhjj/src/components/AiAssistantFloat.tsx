import React from 'react';
import { ElIcon, ICON } from './Icons';

const PLACEHOLDER =
  "输入问题，回车发送，Shift+Enter换行... (以'功夫：'开头可查询软件信息，以'笔记：'开头检索本机笔记)";

/** 右上角 AI 助手长条（默认未登录状态，停靠右上角 top:16 / left:1164） */
export function AiAssistantFloat(): React.JSX.Element {
  return (
    <div
      className="ds-float"
      data-v-ai
      style={{ top: 16, left: 1164, transform: 'none' }}
    >
      <textarea
        data-v-ai
        placeholder={PLACEHOLDER}
        readOnly
        rows={1}
        style={{ flex: '1 1 0%', width: 'auto' }}
      />
      <div className="ds-btn-wrap" data-v-ai>
        <button className="ds-login-btn" data-v-ai>
          默认AI{' '}
          <span className="ds-arrow" data-v-ai>
            ▼
          </span>
        </button>
      </div>
      <div className="ds-gear-wrap" data-v-ai>
        <button className="ds-gear-btn" data-v-ai>
          <ElIcon paths={ICON.Setting} fontSize={16} />
        </button>
      </div>
    </div>
  );
}
