import React from 'react';
import type { ForensicBurdenPoint, UnfilledFunnelStep } from '../types/api';

export const DeploymentDonut: React.FC<{
  slices: { label: string; value: number; color: string }[];
  totalLabel?: string;
}> = ({ slices, totalLabel = 'Deployed' }) => {
  const total = slices.reduce((a, b) => a + b.value, 0) || 1;
  const radius = 52;
  const circumference = 2 * Math.PI * radius;
  let offset = 0;

  const summaryText = slices.map((s) => `${s.label}: ${s.value}`).join(', ');

  return (
    <div className="flex flex-col sm:flex-row items-center gap-5">
      <div className="relative w-36 h-36 shrink-0">
        <svg
          viewBox="0 0 140 140"
          className="w-full h-full -rotate-90"
          role="img"
          aria-label={`${totalLabel} distribution (${total} total): ${summaryText}`}
        >
          <circle cx="70" cy="70" r={radius} fill="none" stroke="var(--chart-track)" strokeWidth="18" />
          {slices.map((s) => {
            const pct = s.value / total;
            const dash = pct * circumference;
            const el = (
              <circle
                key={s.label}
                cx="70"
                cy="70"
                r={radius}
                fill="none"
                stroke={s.color}
                strokeWidth="18"
                strokeDasharray={`${dash} ${circumference - dash}`}
                strokeDashoffset={-offset}
              />
            );
            offset += dash;
            return el;
          })}
        </svg>
        <div className="absolute inset-0 flex flex-col items-center justify-center">
          <span className="text-xl font-bold text-navy-900 tabular-nums">{total}</span>
          <span className="text-xs uppercase tracking-wide text-slate-600">{totalLabel}</span>
        </div>
      </div>
      <div className="grid grid-cols-2 gap-x-5 gap-y-2 text-xs flex-1 w-full">
        {slices.map((s) => (
          <div key={s.label} className="flex items-center justify-between gap-2">
            <span className="flex items-center gap-1.5 text-slate-600 truncate">
              <span className="w-2.5 h-2.5 rounded-sm shrink-0" style={{ background: s.color }} />
              {s.label}
            </span>
            <span className="font-semibold text-navy-900 tabular-nums">{s.value}</span>
          </div>
        ))}
      </div>
    </div>
  );
};

export const UnfilledFunnelChart: React.FC<{ steps: UnfilledFunnelStep[] }> = ({ steps }) => {
  const max = Math.max(...steps.map((s) => s.count), 1);
  return (
    <div className="space-y-2">
      {steps.map((step, idx) => {
        const pct = Math.max(4, (step.count / max) * 100);
        const isLast = idx === steps.length - 1;
        return (
          <div key={step.stage} className="text-xs">
            <div className="flex items-center justify-between mb-0.5">
              <span className="font-medium text-slate-700">{step.stage}</span>
              <span className="tabular-nums flex items-center gap-2">
                {step.drop > 0 && (
                  <span className="text-xs font-semibold text-rose-700">−{step.drop}</span>
                )}
                <span className={`font-bold ${isLast && step.count === 0 ? 'text-rose-700' : 'text-navy-900'}`}>
                  {step.count}
                </span>
              </span>
            </div>
            <div className="h-2.5 bg-slate-100 rounded overflow-hidden">
              <div
                className={`h-full rounded transition-all ${
                  step.count === 0
                    ? 'bg-rose-500'
                    : step.drop >= 7
                      ? 'bg-amber-500'
                      : 'bg-navy-700'
                }`}
                style={{ width: `${step.count === 0 ? 100 : pct}%`, opacity: step.count === 0 ? 0.25 : 1 }}
              />
            </div>
          </div>
        );
      })}
    </div>
  );
};

export const BurdenScatterChart: React.FC<{ points: ForensicBurdenPoint[] }> = ({ points }) => {
  const w = 520;
  const h = 230;
  const pad = 42;
  const maxVal = Math.max(35, ...points.map((p) => Math.max(p.su_added, p.su_removed)));

  const sx = (v: number) => pad + (v / maxVal) * (w - pad * 2);
  const sy = (v: number) => h - pad - (v / maxVal) * (h - pad * 2);

  return (
    <svg
      viewBox={`0 0 ${w} ${h}`}
      className="w-full h-auto bg-slate-50 rounded-lg border border-slate-200"
      role="img"
      aria-label={`Directional override burden scatter chart with ${points.length} personnel points`}
    >
      {/* Diagonal equality line */}
      <line
        x1={pad}
        y1={h - pad}
        x2={w - pad}
        y2={pad}
        stroke="var(--chart-grid)"
        strokeDasharray="4 4"
        strokeWidth="1"
      />
      <text x={w - pad - 4} y={pad + 12} textAnchor="end" fontSize="11" fill="var(--chart-axis)">
        Neutral Δ = 0
      </text>

      {/* Axes */}
      <line x1={pad} y1={h - pad} x2={w - pad} y2={h - pad} stroke="var(--chart-axis)" strokeWidth="1" />
      <line x1={pad} y1={pad} x2={pad} y2={h - pad} stroke="var(--chart-axis)" strokeWidth="1" />

      <text x={w / 2} y={h - 10} textAnchor="middle" fontSize="11" fill="var(--chart-label)" fontWeight="600">
        SU Removed by Overrides (Relieved ←)
      </text>
      <text
        x={14}
        y={h / 2}
        textAnchor="middle"
        fontSize="11"
        fill="var(--chart-label)"
        fontWeight="600"
        transform={`rotate(-90 14 ${h / 2})`}
      >
        SU Added by Overrides (Absorbed ↑)
      </text>

      {/* Points */}
      {points.map((p) => {
        const cx = sx(p.su_removed);
        const cy = sy(p.su_added);
        const fill = p.flagged
          ? p.net_burden < 0
            ? 'var(--status-danger)'
            : 'var(--status-warning)'
          : 'var(--chart-neutral)';
        return (
          <g key={p.personnel_id}>
            <circle cx={cx} cy={cy} r={p.flagged ? 7 : 5} fill={fill} fillOpacity={0.85} stroke="var(--bg-surface)" strokeWidth="1.5">
              <title>
                {p.label} ({p.station_name}) — Added: {p.su_added} SU, Removed: {p.su_removed} SU, z={p.z_score}
              </title>
            </circle>
            {(p.flagged || p.override_count >= 3) && (
              <text
                x={cx + (cx > w * 0.65 ? -10 : 10)}
                y={cy + 3}
                textAnchor={cx > w * 0.65 ? 'end' : 'start'}
                fontSize="11"
                fontWeight="700"
                fill={fill}
              >
                {p.label} ({p.net_burden > 0 ? `+${p.net_burden}` : p.net_burden})
              </text>
            )}
          </g>
        );
      })}
    </svg>
  );
};

export const GiniIndicator: React.FC<{ value: number; alert?: number }> = ({ value, alert = 0.15 }) => {
  const pct = Math.min(100, (value / 0.35) * 100);
  const ok = value <= alert;
  return (
    <div className="flex items-center gap-2 text-xs">
      <div className="w-24 h-2 bg-slate-200 rounded-full overflow-hidden relative">
        <div
          className={`h-full rounded-full ${ok ? 'bg-emerald-500' : 'bg-amber-500'}`}
          style={{ width: `${pct}%` }}
        />
        <div
          className="absolute top-0 bottom-0 w-0.5 bg-navy-900"
          style={{ left: `${(alert / 0.35) * 100}%` }}
          title={`Target ≤ ${alert}`}
        />
      </div>
      <span className={`font-bold tabular-nums ${ok ? 'text-emerald-700' : 'text-amber-700'}`}>
        {value.toFixed(2)}
      </span>
    </div>
  );
};
