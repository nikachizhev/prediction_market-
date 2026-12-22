import { useMemo, useState } from 'react';
import type { CalibrationBucket } from '../api';
import { CALIBRATION_BOX, calibrationLabel, calibrationPoints, calibrationTip } from '../profile';
import { tg } from '../telegram';

const CAL = { w: 358, h: 232, tipW: 164, tipH: 40 };

export function Calibration({ buckets, publicProfile = false }: {
  buckets: CalibrationBucket[];
  publicProfile?: boolean;
}) {
  const [active, setActive] = useState<number | null>(null);
  const points = useMemo(() => calibrationPoints(buckets), [buckets]);
  const { left, right, top, bottom } = CALIBRATION_BOX;
  const mid = (top + bottom) / 2;
  const line = 'M' + points.map((p) => `${p.x} ${p.y}`).join(' L');
  const point = active !== null ? points[active] : null;
  const tip = point && calibrationTip(point);
  const tipX = point ? Math.min(Math.max(point.x - CAL.tipW / 2, 0), CAL.w - CAL.tipW) : 0;
  const tipY = point ? (point.y - 52 < 0 ? point.y + 14 : point.y - 52) : 0;

  const show = (i: number) => {
    if (i === active) return;
    setActive(i);
    tg.HapticFeedback.selection();
  };

  return (
    <section aria-label="Калибровка" className="card profile-calibration">
      <h2 className="profile-section-title">
        {publicProfile ? 'Точность прогнозов' : 'Насколько точны твои вероятности'}
      </h2>
      <p className="sub small profile-text">
        {publicProfile
          ? 'Выше пунктира — выбранные исходы сбывались чаще, чем ожидал рынок. Ниже — реже. Учтены только публичные рынки с известным итогом.'
          : 'Чем ближе точки к пунктиру, тем честнее твои оценки. Выше пунктира — ты недооцениваешь, ниже — переоцениваешь.'}
      </p>
      <svg
        width={CAL.w}
        height={CAL.h}
        viewBox={`0 0 ${CAL.w} ${CAL.h}`}
        role="img"
        aria-label={calibrationLabel(points)}
        className="profile-chart"
      >
        {[(mid + bottom) / 2, mid, (top + mid) / 2].map((y) => (
          <line key={y} x1={left} y1={y} x2={right} y2={y} stroke="var(--line)" strokeWidth="1" />
        ))}
        <line x1={left} y1={bottom} x2={right} y2={bottom} stroke="var(--sub)" strokeWidth="1" />
        <text x="28" y={bottom + 4} textAnchor="end" fontSize="11" fill="var(--sub)">0%</text>
        <text x="28" y={mid + 4} textAnchor="end" fontSize="11" fill="var(--sub)">50%</text>
        <text x="28" y={top + 4} textAnchor="end" fontSize="11" fill="var(--sub)">100%</text>
        <text x={left} y="206" textAnchor="middle" fontSize="11" fill="var(--sub)">0%</text>
        <text x={(left + right) / 2} y="206" textAnchor="middle" fontSize="11" fill="var(--sub)">50%</text>
        <text x={right} y="206" textAnchor="end" fontSize="11" fill="var(--sub)">100%</text>
        <text x={(left + right) / 2} y="226" textAnchor="middle" fontSize="11" fill="var(--sub)">
          вероятность при покупке → как часто сбывалось
        </text>
        <line x1={left} y1={bottom} x2={right} y2={top} stroke="var(--sub)" strokeWidth="1" strokeDasharray="4 4" />
        {points.length > 1 && (
          <path d={line} fill="none" stroke="var(--yes)" strokeWidth="2" strokeLinejoin="round" strokeOpacity="0.5" />
        )}
        {points.map((p, i) => (
          <g key={p.price}>
            <circle cx={p.x} cy={p.y} r="5" fill="var(--yes)" stroke="var(--card)" strokeWidth="2" />
            <circle
              cx={p.x}
              cy={p.y}
              r="16"
              fill="transparent"
              className="profile-calibration-hit"
              onPointerEnter={() => show(i)}
              onPointerDown={() => show(i)}
              onPointerLeave={() => setActive(null)}
            />
          </g>
        ))}
        {point && tip && (
          <g pointerEvents="none">
            <rect x={tipX} y={tipY} width={CAL.tipW} height={CAL.tipH} rx="8" fill="var(--ink)" />
            <text x={tipX + 10} y={tipY + 16} fontSize="12" fontWeight="700" fill="var(--card)">
              {publicProfile ? 'Вероятность ~' + point.price + '%' : tip[0]}
            </text>
            <text x={tipX + 10} y={tipY + 31} fontSize="11" fill="var(--card)">
              {tip[1]}
            </text>
          </g>
        )}
      </svg>
    </section>
  );
}
