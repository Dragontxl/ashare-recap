import React from 'react';
import { Audio, Sequence, staticFile, useCurrentFrame } from 'remotion';
import type { Segment } from '../types';
import { OpeningScene } from './OpeningScene';

type CardProps = {
  card: Segment; // voiceStart 已重基到本地
  durationInFrames: number;
  cardFade: number;
  dateText: string;
};

function clamp(v: number, a: number, b: number): number {
  return Math.max(a, Math.min(b, v));
}

/** 开场卡 / 桥段卡：全屏章节卡 + 底部字幕 + 配音。 */
export function ChapterCard({ card, durationInFrames, cardFade, dateText }: CardProps): React.JSX.Element {
  const frame = useCurrentFrame();
  const fade = Math.max(1, cardFade);
  const opacityIn = clamp(frame / fade, 0, 1);
  const opacityOut = clamp((durationInFrames - frame) / fade, 0, 1);
  const opacity = Math.min(opacityIn, opacityOut);

  const local = frame - card.voiceStart;
  const cue = card.cues.find((c) => local >= c.startFrame && local < c.endFrame);
  const subText = cue ? cue.text : card.narration;
  const accent = card.kind !== 'opening';
  const opening = card.kind === 'opening' && !!card.metrics;

  return (
    <div
      style={{
        position: 'absolute',
        inset: 0,
        width: 1920,
        height: 1080,
        background:
          'radial-gradient(1200px 700px at 50% 32%, #2a1208 0%, #160b06 58%, #0b0503 100%)',
        overflow: 'hidden',
        opacity,
      }}
    >
      {opening ? (
        <OpeningScene metrics={card.metrics!} dateText={dateText} />
      ) : (
        /* 中央标题区（桥段卡 / 无 metrics 的开场兜底） */
        <div
          style={{
            position: 'absolute',
            left: 0,
            top: 280,
            width: 1920,
            display: 'flex',
            flexDirection: 'column',
            alignItems: 'center',
            gap: 22,
          }}
        >
          <div
            style={{
              fontFamily: '"Microsoft YaHei", Arial, sans-serif',
              fontSize: 30,
              fontWeight: 600,
              letterSpacing: 8,
              color: 'rgba(255,255,255,0.55)',
            }}
          >
            {card.chapter}
          </div>
          <div
            style={{
              width: 120,
              height: 3,
              borderRadius: 2,
              background: 'linear-gradient(90deg, transparent, #fb923c, transparent)',
            }}
          />
          <div
            style={{
              fontFamily: '"Microsoft YaHei", Arial, sans-serif',
              fontSize: 64,
              fontWeight: 800,
              letterSpacing: 4,
              color: accent ? '#fb923c' : '#ffffff',
              textShadow: '0 6px 28px rgba(0,0,0,0.6)',
              textAlign: 'center',
              maxWidth: 1600,
            }}
          >
            {card.title}
          </div>
          <div
            style={{
              fontFamily: '"Microsoft YaHei", Arial, sans-serif',
              fontSize: 26,
              fontWeight: 500,
              letterSpacing: 2,
              color: 'rgba(255,255,255,0.78)',
              marginTop: 6,
            }}
          >
            {dateText}
          </div>
        </div>
      )}

      {/* 底部字幕 */}
      <div
        style={{
          position: 'absolute',
          left: 0,
          top: 944,
          width: 1920,
          height: 136,
          background: 'linear-gradient(180deg, #150c07 0%, #0c0604 100%)',
          borderTop: '2px solid rgba(249,115,22,0.55)',
          boxShadow: '0 -8px 28px rgba(0,0,0,0.5)',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          padding: '0 60px',
        }}
      >
        <div
          style={{
            fontFamily: '"Microsoft YaHei", Arial, sans-serif',
            fontSize: 30,
            fontWeight: 700,
            lineHeight: 1.4,
            color: accent ? '#fb923c' : '#ffffff',
            textShadow: '0 2px 10px rgba(0,0,0,0.6)',
            textAlign: 'center',
            maxWidth: 1680,
          }}
        >
          {subText}
        </div>
      </div>

      <Sequence from={card.voiceStart} layout="none">
        <Audio src={staticFile(card.audioSrc)} />
      </Sequence>
    </div>
  );
}
