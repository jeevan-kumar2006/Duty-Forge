import React from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  Pin,
  Printer,
  ShieldAlert,
  ArrowRight,
  GitMerge,
} from 'lucide-react';
import type { StationBoard, BoardBucketGroup } from '../types/api';
import { useI18n } from '../i18n';
import { Badge, Button } from '../components/ui';

interface BalabalaBoardProps {
  board: StationBoard;
  onResolveDriftClick?: () => void;
  onDateChange?: (date: string) => void;
  stationSelector?: React.ReactNode;
}

const BucketList: React.FC<{
  groups: BoardBucketGroup[];
  lang: 'en' | 'kn';
  noneText: string;
  compact?: boolean;
}> = ({ groups, lang, noneText, compact }) => (
  <div className={`divide-y divide-slate-100 ${compact ? 'text-[11px]' : 'text-xs'}`}>
    {groups.map((g) => (
      <div key={g.label_en} className="py-1.5 px-2.5 flex flex-col sm:flex-row sm:items-start gap-1.5">
        <div className="sm:w-40 shrink-0 font-semibold text-navy-900">
          {lang === 'kn' ? g.label_kn : g.label_en}
          {lang === 'kn' && g.label_kn !== g.label_en && (
            <span className="block text-[10px] font-normal text-slate-400">{g.label_en}</span>
          )}
        </div>
        <div className="flex flex-wrap gap-1 flex-1">
          {g.chips.length === 0 ? (
            <span className="text-slate-400">{noneText}</span>
          ) : (
            g.chips.map((chip) => (
              <span
                key={chip.id}
                className={`inline-flex items-center gap-1 rounded px-1.5 py-0.5 font-medium tabular-nums border ${
                  chip.drift
                    ? 'bg-rose-50 border-rose-300 text-rose-800'
                    : chip.dual_charge
                      ? 'bg-amber-50 border-amber-300 text-amber-800'
                      : chip.status === 'ABSENT'
                        ? 'bg-rose-50 border-rose-200 text-rose-700'
                        : chip.status === 'W_OFF'
                          ? 'bg-sky-50 border-sky-200 text-sky-800'
                          : 'bg-slate-50 border-slate-200 text-slate-800'
                }`}
                title={chip.drift ? `Drift ${chip.drift}` : chip.detail}
              >
                {chip.pinned && <Pin className="w-2.5 h-2.5 text-brass-600" />}
                {chip.dual_charge && <GitMerge className="w-2.5 h-2.5 text-amber-600" />}
                <span>{chip.label}</span>
                {chip.partner && (
                  <span className="text-[10px] px-1 rounded bg-navy-100 text-navy-800 font-semibold">
                    + {chip.partner}
                  </span>
                )}
                {chip.detail && <span className="text-[10px] text-slate-500">({chip.detail})</span>}
                {chip.drift && (
                  <span className="text-[9px] font-bold bg-rose-600 text-white px-1 rounded">
                    {chip.drift}
                  </span>
                )}
              </span>
            ))
          )}
        </div>
      </div>
    ))}
  </div>
);

export const BalabalaBoard: React.FC<BalabalaBoardProps> = ({
  board,
  onResolveDriftClick,
  onDateChange,
  stationSelector,
}) => {
  const { lang, t } = useI18n();
  const isDeltaZero = board.conservation.delta === 0 && board.drifts.length === 0;

  const totals = board.strength.reduce(
    (acc, r) => ({
      sanctioned: acc.sanctioned + r.sanctioned,
      actual: acc.actual + r.actual,
      ood: acc.ood + r.ood,
      vacant: acc.vacant + r.vacant,
      present: acc.present + r.present,
    }),
    { sanctioned: 0, actual: 0, ood: 0, vacant: 0, present: 0 },
  );

  return (
    <div className="space-y-4 print-full">
      {/* Toolbar (hidden when printing) */}
      <div className="flex flex-wrap items-center justify-between gap-3 no-print">
        <div className="flex flex-wrap items-center gap-2">
          {stationSelector}
          {onDateChange && (
            <input
              type="date"
              value={board.date}
              onChange={(e) => onDateChange(e.target.value)}
              className="rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-medium text-navy-900"
            />
          )}
          <Badge tone={isDeltaZero ? 'success' : 'danger'} className="py-1 px-2.5 text-xs">
            {isDeltaZero ? (
              <>
                <CheckCircle2 className="w-3.5 h-3.5" />
                {t('board.conservationOk')}
              </>
            ) : (
              <>
                <AlertTriangle className="w-3.5 h-3.5" />
                {t('board.conservationErr', { delta: board.conservation.delta })}
              </>
            )}
          </Badge>
        </div>
        <Button variant="primary" onClick={() => window.print()}>
          <Printer className="w-3.5 h-3.5" />
          {t('app.printA4')}
        </Button>
      </div>

      {/* Red Drift Banner (D1–D4) */}
      {board.drifts.length > 0 && (
        <div className="bg-rose-50 border border-rose-300 border-l-4 border-l-rose-600 rounded-lg p-3.5 no-print">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div className="flex items-start gap-2.5">
              <ShieldAlert className="w-5 h-5 text-rose-600 shrink-0 mt-0.5" />
              <div>
                <div className="text-sm font-bold text-rose-900 flex items-center gap-2">
                  <span>{t('board.driftBannerTitle')}</span>
                  <Badge tone="danger">{t('board.driftCount', { count: board.drifts.length })}</Badge>
                </div>
                <ul className="mt-1.5 space-y-1 text-xs text-rose-800">
                  {board.drifts.map((d) => (
                    <li key={d.id} className="flex items-baseline gap-1.5">
                      <span className="font-mono font-bold text-[10px] px-1 py-0.2 bg-rose-600 text-white rounded">
                        {d.code}
                      </span>
                      <span className="font-semibold">{d.officer_label}:</span>
                      <span>{lang === 'kn' ? d.detail_kn : d.detail_en}</span>
                    </li>
                  ))}
                </ul>
              </div>
            </div>
            {onResolveDriftClick && (
              <Button variant="danger" size="sm" onClick={onResolveDriftClick}>
                {t('board.resolveDrift')}
                <ArrowRight className="w-3 h-3" />
              </Button>
            )}
          </div>
        </div>
      )}

      {/* Printable A4 Board Mirror (Page 6 layout) */}
      <div className="bg-white border-2 border-navy-900 rounded-lg shadow-sm overflow-hidden print-board">
        {/* Header Bar */}
        <div className="bg-navy-900 text-white px-4 py-3 flex flex-wrap items-center justify-between gap-2 border-b-2 border-brass-500">
          <div>
            <div className="text-[10px] uppercase tracking-widest text-brass-300 font-semibold">
              {t('app.department')}
            </div>
            <h1 className="text-base sm:text-lg font-bold tracking-tight mt-0.5">
              {lang === 'kn' ? `${board.station_name_kn}` : `${board.station_name_en}`}{' '}
              <span className="text-navy-200 font-normal text-sm">
                ({lang === 'kn' ? board.station_name_en : board.station_name_kn})
              </span>
            </h1>
          </div>
          <div className="text-right">
            <div className="text-xs text-brass-200 font-semibold">ಬಲಾಬಲ • STRENGTH BOARD</div>
            <div className="text-sm font-bold tabular-nums">
              {t('board.dateLabel')}: {board.date.split('-').reverse().join('-')}
            </div>
          </div>
        </div>

        {/* Strength Matrix (Sanctioned / Actual / OOD / Vacant / Present × PI..PC) */}
        <div className="overflow-x-auto border-b border-slate-300">
          <table className="w-full text-xs text-center border-collapse">
            <thead>
              <tr className="bg-slate-100 text-navy-900">
                <th className="py-2 px-3 text-left font-bold border-r border-slate-300 w-44">
                  ವಿವರ / Particulars
                </th>
                {board.strength.map((col) => (
                  <th key={col.rank} className="py-2 px-2 font-bold border-r border-slate-300">
                    {col.rank}
                  </th>
                ))}
                <th className="py-2 px-3 font-bold bg-slate-200/80">{t('board.total')}</th>
              </tr>
            </thead>
            <tbody className="tabular-nums divide-y divide-slate-200">
              <tr>
                <td className="py-1.5 px-3 text-left font-semibold border-r border-slate-200 bg-slate-50/70">
                  {t('board.sanctioned')} <span className="text-[10px] text-slate-400 font-normal">(ಮಂಜೂರಾದ)</span>
                </td>
                {board.strength.map((c) => (
                  <td key={c.rank} className="py-1.5 px-2 border-r border-slate-200 font-semibold">
                    {c.sanctioned}
                  </td>
                ))}
                <td className="py-1.5 px-3 font-bold bg-slate-50">{totals.sanctioned}</td>
              </tr>
              <tr>
                <td className="py-1.5 px-3 text-left font-semibold border-r border-slate-200 bg-slate-50/70">
                  {t('board.actual')} <span className="text-[10px] text-slate-400 font-normal">(ಹಾಲಿ ಇರುವ)</span>
                </td>
                {board.strength.map((c) => (
                  <td key={c.rank} className="py-1.5 px-2 border-r border-slate-200 font-semibold text-navy-900">
                    {c.actual}
                  </td>
                ))}
                <td className="py-1.5 px-3 font-bold bg-slate-50 text-navy-900">{totals.actual}</td>
              </tr>
              <tr>
                <td className="py-1.5 px-3 text-left font-semibold border-r border-slate-200 bg-slate-50/70">
                  {t('board.ood')} <span className="text-[10px] text-slate-400 font-normal">(ಓಓಡಿ)</span>
                </td>
                {board.strength.map((c) => (
                  <td key={c.rank} className="py-1.5 px-2 border-r border-slate-200 text-sky-800">
                    {c.ood}
                  </td>
                ))}
                <td className="py-1.5 px-3 font-bold bg-slate-50 text-sky-800">{totals.ood}</td>
              </tr>
              <tr>
                <td className="py-1.5 px-3 text-left font-semibold border-r border-slate-200 bg-slate-50/70">
                  {t('board.vacant')} <span className="text-[10px] text-slate-400 font-normal">(ಖಾಲಿ ಇರುವ)</span>
                </td>
                {board.strength.map((c) => (
                  <td
                    key={c.rank}
                    className={`py-1.5 px-2 border-r border-slate-200 font-semibold ${
                      c.vacant > 0 ? 'text-rose-700 bg-rose-50/60' : 'text-slate-500'
                    }`}
                  >
                    {c.vacant}
                  </td>
                ))}
                <td className={`py-1.5 px-3 font-bold ${totals.vacant > 0 ? 'text-rose-700 bg-rose-50' : 'bg-slate-50'}`}>
                  {totals.vacant}
                </td>
              </tr>
              <tr className="bg-emerald-50/50">
                <td className="py-1.5 px-3 text-left font-bold border-r border-slate-200 text-emerald-950">
                  {t('board.present')} <span className="text-[10px] text-emerald-700 font-normal">(ಪ್ರಸ್ತುತ)</span>
                </td>
                {board.strength.map((c) => (
                  <td key={c.rank} className="py-1.5 px-2 border-r border-slate-200 font-bold text-emerald-900">
                    {c.present}
                  </td>
                ))}
                <td className="py-1.5 px-3 font-bold text-emerald-900 bg-emerald-100/60">{totals.present}</td>
              </tr>
            </tbody>
          </table>
        </div>

        {/* Row 2: Registered Cases | Station Supervision */}
        <div className="grid grid-cols-1 md:grid-cols-12 border-b border-slate-300">
          <div className="md:col-span-5 border-b md:border-b-0 md:border-r border-slate-300 p-3">
            <h3 className="text-xs font-bold uppercase tracking-wide text-navy-900 mb-2">
              ದಾಖಲಾದ ಪ್ರಕರಣಗಳು / {t('board.casesTitle')}
            </h3>
            <div className="grid grid-cols-5 gap-1.5 text-center">
              {board.cases.map((c) => (
                <div key={c.head} className="border border-slate-200 rounded py-1.5 bg-slate-50">
                  <div className="text-[10px] font-semibold text-slate-600">
                    {c.head.replace('_', ' ')}
                  </div>
                  <div className="text-sm font-bold text-navy-900 tabular-nums mt-0.5">{c.n}</div>
                </div>
              ))}
            </div>
          </div>
          <div className="md:col-span-7 p-3 flex flex-col justify-between">
            <h3 className="text-xs font-bold uppercase tracking-wide text-navy-900 mb-1.5">
              ಠಾಣಾ ಮೇಲ್ವಿಚಾರಣೆ / {t('board.supervisionTitle')}
            </h3>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 text-xs">
              <div className="bg-slate-50 border border-slate-200 rounded px-3 py-2">
                <span className="text-[10px] uppercase text-slate-500 block">PI / Officer-in-Charge</span>
                <span className="font-bold text-navy-900">{board.supervision.pi}</span>
              </div>
              <div className="bg-brass-50 border border-brass-200 rounded px-3 py-2 flex items-center justify-between gap-2">
                <div>
                  <span className="text-[10px] uppercase text-brass-700 block">
                    {t('board.stationCharge')}
                  </span>
                  <span className="font-bold text-navy-900">{board.supervision.station_charge}</span>
                </div>
                {board.supervision.acting && <Badge tone="brass">ACTING</Badge>}
              </div>
            </div>
          </div>
        </div>

        {/* Main 2-column Board Sections mirroring Page 6 */}
        <div className="grid grid-cols-1 lg:grid-cols-2 divide-y lg:divide-y-0 lg:divide-x divide-slate-300 border-b border-slate-300">
          {/* Left: Roll-call pool + On Leave */}
          <div className="divide-y divide-slate-300">
            <div>
              <div className="bg-slate-100 px-3 py-1.5 border-b border-slate-200 flex items-center justify-between">
                <span className="text-xs font-bold text-navy-900">
                  ಹಾಜರಾತಿಗೆ ಹಾಜರಾಗಬೇಕಾದವರು — {t('board.rollcallPoolTitle')}
                </span>
              </div>
              <BucketList groups={board.rollcall_pool} lang={lang} noneText={t('board.none')} />
            </div>
            <div>
              <div className="bg-slate-100 px-3 py-1.5 border-b border-slate-200">
                <span className="text-xs font-bold text-navy-900">
                  ರಜೆಯ ಮೇಲಿರುವವರು — {t('board.onLeaveTitle')}
                </span>
              </div>
              <BucketList groups={board.on_leave} lang={lang} noneText={t('board.none')} />
            </div>
          </div>

          {/* Right: On Duty (Night/Away) */}
          <div>
            <div className="bg-slate-100 px-3 py-1.5 border-b border-slate-200">
              <span className="text-xs font-bold text-navy-900">
                ಕರ್ತವ್ಯದ ಮೇಲಿರುವವರು — {t('board.onDutyNightTitle')}
              </span>
            </div>
            <BucketList groups={board.on_duty_night} lang={lang} noneText={t('board.none')} compact />
          </div>
        </div>

        {/* Assigned Day Duty Details */}
        <div className="border-b border-slate-300">
          <div className="bg-slate-100 px-3 py-1.5 border-b border-slate-200">
            <span className="text-xs font-bold text-navy-900">
              ಕರ್ತವ್ಯಕ್ಕೆ ನೇಮಿಸಿದ ವಿವರ — {t('board.dayDutyTitle')}
            </span>
          </div>
          <div className="grid grid-cols-1 md:grid-cols-2 divide-y md:divide-y-0 md:divide-x divide-slate-100">
            <BucketList
              groups={board.day_duty.slice(0, Math.ceil(board.day_duty.length / 2))}
              lang={lang}
              noneText={t('board.none')}
            />
            <BucketList
              groups={board.day_duty.slice(Math.ceil(board.day_duty.length / 2))}
              lang={lang}
              noneText={t('board.none')}
            />
          </div>
        </div>

        {/* Separate Auxiliary HG/WHG Row */}
        <div className="bg-navy-50/60 px-3 py-2.5 border-b border-slate-300">
          <div className="flex flex-wrap items-center justify-between gap-2 mb-1.5">
            <span className="text-xs font-bold text-navy-900">{t('board.auxRowTitle')}</span>
            <span className="text-[10px] text-slate-500">{t('board.hgNote')}</span>
          </div>
          <div className="flex flex-wrap gap-1.5">
            {board.aux_hg.map((hg) => (
              <span
                key={hg.label}
                className="inline-flex items-center gap-1.5 bg-white border border-navy-200 rounded px-2 py-1 text-xs"
              >
                <span className="font-bold text-navy-900 tabular-nums">{hg.label}</span>
                <span className="text-slate-500">{hg.assignment}</span>
                {hg.paired_with && (
                  <span className="text-[10px] bg-slate-100 text-slate-700 px-1 rounded">
                    ↔ {hg.paired_with}
                  </span>
                )}
              </span>
            ))}
          </div>
        </div>

        {/* Conservation Footer */}
        <div className="px-3 py-2 bg-slate-50 flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-600 tabular-nums">
          <div className="flex flex-wrap items-center gap-3">
            <span>
              Actual: <strong className="text-navy-900">{board.conservation.actual_total}</strong>
            </span>
            <span>
              Bucketed: <strong className="text-navy-900">{board.conservation.bucketed_total}</strong>
            </span>
            <span className={isDeltaZero ? 'text-emerald-700 font-bold' : 'text-rose-700 font-bold'}>
              Δ = {board.conservation.delta}
            </span>
            {board.conservation.missing.length > 0 && (
              <span className="text-rose-700">Missing: {board.conservation.missing.join(', ')}</span>
            )}
            {board.conservation.double.length > 0 && (
              <span className="text-amber-700">Dual/Double: {board.conservation.double.join(', ')}</span>
            )}
          </div>
          <div className="text-[10px] text-slate-400">
            Duty Forge Digital Twin • Page 6 Ground-Truth Layout • Legend:{' '}
            <Pin className="w-2.5 h-2.5 inline text-brass-600" /> Pinned ·{' '}
            <GitMerge className="w-2.5 h-2.5 inline text-amber-600" /> Dual Charge
          </div>
        </div>
      </div>
    </div>
  );
};
