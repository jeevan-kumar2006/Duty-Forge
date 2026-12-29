import React, { useMemo } from 'react';
import { Printer } from 'lucide-react';
import type { StationBoard, BoardBucketGroup } from '../types/api';
import { useI18n } from '../i18n';
import { Button } from '../components/ui';
import { PersonnelLink, StationLink } from '../components/EntityPreview';

interface BalabalaBoardProps {
  board: StationBoard;
  onDateChange?: (date: string) => void;
  stationSelector?: React.ReactNode;
}

const ChipsCell: React.FC<{ chips: BoardBucketGroup['chips']; noneText: string }> = ({
  chips,
  noneText,
}) => {
  if (!chips || chips.length === 0) return <>{noneText}</>;
  return (
    <>
      {chips.map((c, idx) => {
        const suffix = `${c.partner ? ` + ${c.partner}` : ''}${c.detail ? ` (${c.detail})` : ''}`;
        const hasRealId = Boolean(c.id && !c.id.startsWith('c-'));
        return (
          <React.Fragment key={`${c.id}-${idx}`}>
            {idx > 0 && ', '}
            {hasRealId ? (
              <PersonnelLink
                personnelId={c.id}
                seed={{ id: c.id, label: c.label, current_status: c.status }}
                label={c.label}
                className="font-normal text-slate-900"
              />
            ) : (
              <span>{c.label}</span>
            )}
            {suffix}
          </React.Fragment>
        );
      })}
    </>
  );
};

export const BalabalaBoard: React.FC<BalabalaBoardProps> = ({
  board,
  onDateChange,
  stationSelector,
}) => {
  const { lang, t } = useI18n();

  const totals = useMemo(
    () =>
      board.strength.reduce(
        (acc, r) => ({
          sanctioned: acc.sanctioned + r.sanctioned,
          actual: acc.actual + r.actual,
          ood: acc.ood + r.ood,
          vacant: acc.vacant + r.vacant,
          present: acc.present + r.present,
        }),
        { sanctioned: 0, actual: 0, ood: 0, vacant: 0, present: 0 },
      ),
    [board.strength],
  );

  const formattedDate = board.date.split('-').reverse().join('-');
  const { leaveLeft, leaveRight, nightLeft, nightRight, dayLeft, dayRight } = useMemo(() => {
    const lLeft = board.on_leave.filter((g) => ['W/OFF', 'CL', 'EL', 'C-OFF'].includes(g.label_en));
    const lRight = board.on_leave.filter((g) => !['W/OFF', 'CL', 'EL', 'C-OFF'].includes(g.label_en));
    const nHalf = Math.ceil(board.on_duty_night.length / 2);
    const dHalf = Math.ceil(board.day_duty.length / 2);
    return {
      leaveLeft: lLeft,
      leaveRight: lRight,
      nightLeft: board.on_duty_night.slice(0, nHalf),
      nightRight: board.on_duty_night.slice(nHalf),
      dayLeft: board.day_duty.slice(0, dHalf),
      dayRight: board.day_duty.slice(dHalf),
    };
  }, [board.on_leave, board.on_duty_night, board.day_duty]);

  const hgText =
    board.aux_hg.length > 0
      ? board.aux_hg
          .map((h) => (h.paired_with ? `${h.label} (${h.paired_with})` : h.label))
          .join(', ')
      : t('board.none');

  return (
    <div className="space-y-3 print-full">
      {/* Toolbar (hidden when printing) */}
      <div className="flex flex-wrap items-center justify-between gap-2 no-print">
        <div className="flex flex-wrap items-center gap-2">
          {stationSelector}
          {onDateChange && (
            <input
              type="date"
              aria-label={t('board.dateLabel')}
              value={board.date}
              onChange={(e) => onDateChange(e.target.value)}
              className="rounded-md border border-slate-300 bg-white px-2.5 min-h-[36px] text-xs font-medium text-navy-900"
            />
          )}
          <span className="text-xs text-slate-600 tabular-nums">
            {t('board.present')}: <strong className="text-navy-900">{totals.present}</strong> / {t('board.actual')}:{' '}
            <strong className="text-navy-900">{totals.actual}</strong> ({t('board.sanctioned')}:{' '}
            {totals.sanctioned})
          </span>
        </div>
        <Button type="button" variant="primary" onClick={() => window.print()}>
          <Printer className="w-3.5 h-3.5" />
          {t('app.printA4')}
        </Button>
      </div>

      {/* Exact Page 6 Report Format — Single A4 Page */}
      <div className="bg-white border-2 border-slate-900 rounded print-board text-slate-900">
        {/* Top Station & Date Bar */}
        <div className="grid grid-cols-2 border-b-2 border-slate-900 bg-slate-100 px-3 py-1.5 font-bold text-xs sm:text-sm">
          <div>
            <StationLink
              stationId={board.station_id}
              seed={{
                station_id: board.station_id,
                code: board.station_code,
                name_en: board.station_name_en,
                name_kn: board.station_name_kn,
                sanctioned: totals.sanctioned,
                actual: totals.actual,
                vacant: totals.vacant,
                open_drifts: board.drifts.length,
              }}
              label={
                <>
                  {board.station_name_kn}
                  {lang === 'en' && (
                    <span className="ml-1.5 text-xs font-normal text-slate-600">
                      ({board.station_name_en})
                    </span>
                  )}
                </>
              }
              className="font-bold text-slate-900"
            />
          </div>
          <div className="text-right tabular-nums">
            ದಿನಾಂಕ: {formattedDate}
          </div>
        </div>

        {/* Top Grid: Left = ದಾಖಲಾದ ಪ್ರಕರಣಗಳ ವಿವರ | Right = ಅಧಿಕಾರಿ ಮತ್ತು ಸಿಬ್ಬಂದಿಯವರ ಬಲಾಬಲ */}
        <div className="grid grid-cols-1 md:grid-cols-12 border-b border-slate-900 p6-top-grid">
          {/* Left: Case Heads */}
          <div className="md:col-span-4 border-b md:border-b-0 md:border-r border-slate-900">
            <div className="bg-slate-100 border-b border-slate-700 px-2 py-1 text-[11px] font-bold text-center">
              ದಾಖಲಾದ ಪ್ರಕರಣಗಳ ವಿವರ
            </div>
            <table className="w-full text-[11px] border-collapse tabular-nums">
              <tbody>
                {board.cases.map((c) => (
                  <tr key={c.head} className="border-b border-slate-300 last:border-b-0">
                    <td className="px-2 py-0.5 font-semibold border-r border-slate-300 w-24">
                      {c.head.replace('_', ' ')}-
                    </td>
                    <td className="px-2 py-0.5 font-bold text-right">{c.n}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          {/* Right: 5-Row Strength Matrix */}
          <div className="md:col-span-8 overflow-x-auto">
            <div className="bg-slate-100 border-b border-slate-700 px-2 py-1 text-xs font-bold text-center">
              ಅಧಿಕಾರಿ ಮತ್ತು ಸಿಬ್ಬಂದಿಯವರ ಬಲಾಬಲ
            </div>
            <table className="w-full text-xs text-center border-collapse tabular-nums">
              <thead>
                <tr className="bg-slate-50 border-b border-slate-700">
                  <th className="py-0.5 px-1.5 border-r border-slate-400 w-7">ಕ್ರ.ಸಂ</th>
                  <th className="py-0.5 px-2 text-left border-r border-slate-400">ವಿವರ</th>
                  {board.strength.map((col) => (
                    <th key={col.rank} className="py-0.5 px-1.5 border-r border-slate-400 last:border-r-0">
                      {col.rank}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                <tr className="border-b border-slate-300">
                  <td className="py-0.5 px-1 border-r border-slate-300">1.</td>
                  <td className="py-0.5 px-2 text-left border-r border-slate-300 font-medium">
                    ಮಂಜೂರಾದ ಸಿಬ್ಬಂದಿ
                  </td>
                  {board.strength.map((c) => (
                    <td key={c.rank} className="py-0.5 px-1 border-r border-slate-300 last:border-r-0">
                      {String(c.sanctioned).padStart(2, '0')}
                    </td>
                  ))}
                </tr>
                <tr className="border-b border-slate-300">
                  <td className="py-0.5 px-1 border-r border-slate-300">2.</td>
                  <td className="py-0.5 px-2 text-left border-r border-slate-300 font-medium">
                    ಹಾಲಿ ಇರುವ ಅಧಿಕಾರಿ/ಸಿಬ್ಬಂದಿ
                  </td>
                  {board.strength.map((c) => (
                    <td key={c.rank} className="py-0.5 px-1 border-r border-slate-300 last:border-r-0">
                      {String(c.actual).padStart(2, '0')}
                    </td>
                  ))}
                </tr>
                <tr className="border-b border-slate-300">
                  <td className="py-0.5 px-1 border-r border-slate-300">3.</td>
                  <td className="py-0.5 px-2 text-left border-r border-slate-300 font-medium">
                    ಓಓಡಿ
                  </td>
                  {board.strength.map((c) => (
                    <td key={c.rank} className="py-0.5 px-1 border-r border-slate-300 last:border-r-0">
                      {c.ood > 0 ? String(c.ood).padStart(2, '0') : '-'}
                    </td>
                  ))}
                </tr>
                <tr className="border-b border-slate-300">
                  <td className="py-0.5 px-1 border-r border-slate-300">4.</td>
                  <td className="py-0.5 px-2 text-left border-r border-slate-300 font-medium">
                    ಖಾಲಿ ಇರುವ ಅಧಿಕಾರಿ/ಸಿಬ್ಬಂದಿ
                  </td>
                  {board.strength.map((c) => (
                    <td key={c.rank} className="py-0.5 px-1 border-r border-slate-300 last:border-r-0">
                      {c.vacant > 0 ? String(c.vacant).padStart(2, '0') : '-'}
                    </td>
                  ))}
                </tr>
                <tr className="font-bold bg-slate-50">
                  <td className="py-0.5 px-1 border-r border-slate-300">5.</td>
                  <td className="py-0.5 px-2 text-left border-r border-slate-300">
                    ಪ್ರಸ್ತುತ ಅಧಿಕಾರಿ/ಸಿಬ್ಬಂದಿ
                  </td>
                  {board.strength.map((c) => (
                    <td key={c.rank} className="py-0.5 px-1 border-r border-slate-300 last:border-r-0">
                      {String(c.present).padStart(2, '0')}
                    </td>
                  ))}
                </tr>
              </tbody>
            </table>
          </div>
        </div>

        {/* Station Supervision Line */}
        <div className="px-2.5 py-1 border-b border-slate-900 text-[11px] font-bold bg-white">
          ಠಾಣಾ ಮೇಲ್ವಿಚಾರಣೆ:- PI/ Station Charge:{' '}
          <span className="font-semibold">
            {board.supervision.pi}
            {board.supervision.station_charge && board.supervision.station_charge !== '—'
              ? ` | ${board.supervision.station_charge}`
              : ''}
          </span>
        </div>

        {/* Section 1: ಹಾಜರಾತಿಗೆ ಹಾಜರಾಗಬೇಕಾದವರು */}
        <div className="border-b border-slate-900">
          <div className="bg-slate-200/80 border-b border-slate-700 px-2 py-0.5 text-[11px] font-bold text-center">
            ಹಾಜರಾತಿಗೆ ಹಾಜರಾಗಬೇಕಾದವರು
          </div>
          <table className="w-full text-[11px] border-collapse">
            <tbody>
              {board.rollcall_pool.map((g) => (
                <tr key={g.label_en} className="border-b border-slate-300 last:border-b-0">
                  <td className="px-2 py-0.5 font-bold border-r border-slate-400 w-28 whitespace-nowrap">
                    {g.label_en}
                  </td>
                  <td className="px-2 py-0.5 tabular-nums">
                    <ChipsCell chips={g.chips} noneText={t('board.none')} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        {/* Section 2: ರಜೆಯ ಮೇಲಿರುವವರು */}
        <div className="border-b border-slate-900">
          <div className="bg-slate-200/80 border-b border-slate-700 px-2 py-0.5 text-[11px] font-bold text-center">
            ರಜೆಯ ಮೇಲಿರುವವರು
          </div>
          <div className="grid grid-cols-1 md:grid-cols-2 divide-y md:divide-y-0 md:divide-x divide-slate-400 p6-two-col">
            <table className="w-full text-[11px] border-collapse">
              <tbody>
                {leaveLeft.map((g) => (
                  <tr key={g.label_en} className="border-b border-slate-300 last:border-b-0">
                    <td className="px-2 py-0.5 font-bold border-r border-slate-400 w-24 whitespace-nowrap">
                      {g.label_en}
                    </td>
                    <td className="px-2 py-0.5 tabular-nums">
                      <ChipsCell chips={g.chips} noneText={t('board.none')} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            <table className="w-full text-[11px] border-collapse">
              <tbody>
                {leaveRight.map((g) => (
                  <tr key={g.label_en} className="border-b border-slate-300 last:border-b-0">
                    <td className="px-2 py-0.5 font-bold border-r border-slate-400 w-24 whitespace-nowrap">
                      {g.label_en}
                    </td>
                    <td className="px-2 py-0.5 tabular-nums">
                      <ChipsCell chips={g.chips} noneText={t('board.none')} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>

        {/* Section 3: ಕರ್ತವ್ಯದ ಮೇಲಿರುವವರು */}
        <div className="border-b border-slate-900">
          <div className="bg-slate-200/80 border-b border-slate-700 px-2 py-0.5 text-[11px] font-bold text-center">
            ಕರ್ತವ್ಯದ ಮೇಲಿರುವವರು
          </div>
          <div className="grid grid-cols-1 md:grid-cols-2 divide-y md:divide-y-0 md:divide-x divide-slate-400 p6-two-col">
            <table className="w-full text-[11px] border-collapse">
              <tbody>
                {nightLeft.map((g) => (
                  <tr key={g.label_en} className="border-b border-slate-300 last:border-b-0">
                    <td className="px-2 py-0.5 font-bold border-r border-slate-400 w-28 whitespace-nowrap">
                      {g.label_en}
                    </td>
                    <td className="px-2 py-0.5 tabular-nums">
                      <ChipsCell chips={g.chips} noneText={t('board.none')} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            <table className="w-full text-[11px] border-collapse">
              <tbody>
                {nightRight.map((g) => (
                  <tr key={g.label_en} className="border-b border-slate-300 last:border-b-0">
                    <td className="px-2 py-0.5 font-bold border-r border-slate-400 w-28 whitespace-nowrap">
                      {g.label_en}
                    </td>
                    <td className="px-2 py-0.5 tabular-nums">
                      <ChipsCell chips={g.chips} noneText={t('board.none')} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>

        {/* Section 4: ಕರ್ತವ್ಯಕ್ಕೆ ನೇಮಿಸಿದ ವಿವರ */}
        <div>
          <div className="bg-slate-200/80 border-b border-slate-700 px-2 py-0.5 text-[11px] font-bold text-center">
            ಕರ್ತವ್ಯಕ್ಕೆ ನೇಮಿಸಿದ ವಿವರ
          </div>
          <div className="grid grid-cols-1 md:grid-cols-2 divide-y md:divide-y-0 md:divide-x divide-slate-400 p6-two-col">
            <table className="w-full text-[11px] border-collapse">
              <tbody>
                {dayLeft.map((g) => (
                  <tr key={g.label_en} className="border-b border-slate-300 last:border-b-0">
                    <td className="px-2 py-0.5 font-bold border-r border-slate-400 w-28 whitespace-nowrap">
                      {g.label_en}
                    </td>
                    <td className="px-2 py-0.5 tabular-nums">
                      <ChipsCell chips={g.chips} noneText={t('board.none')} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            <table className="w-full text-[11px] border-collapse">
              <tbody>
                {dayRight.map((g) => (
                  <tr key={g.label_en} className="border-b border-slate-300 last:border-b-0">
                    <td className="px-2 py-0.5 font-bold border-r border-slate-400 w-28 whitespace-nowrap">
                      {g.label_en}
                    </td>
                    <td className="px-2 py-0.5 tabular-nums">
                      <ChipsCell chips={g.chips} noneText={t('board.none')} />
                    </td>
                  </tr>
                ))}
                <tr className="border-t border-slate-300">
                  <td className="px-2 py-0.5 font-bold border-r border-slate-400 w-28 whitespace-nowrap">
                    DAY (HG/WHG)
                  </td>
                  <td className="px-2 py-0.5 tabular-nums break-words">{hgText}</td>
                </tr>
              </tbody>
            </table>
          </div>
        </div>

        {/* Section 5: Shortages & Approval Footer (A4 Print Register) */}
        <div className="border-t border-slate-900 grid grid-cols-1 md:grid-cols-2 divide-y md:divide-y-0 md:divide-x divide-slate-900 text-[10px] p6-two-col">
          <div className="px-2.5 py-1.5">
            <span className="font-bold">ಕೊರತೆ / Shortages &amp; Drift: </span>
            {board.drifts.length > 0 ? (
              <span className="font-semibold text-rose-800">
                {board.drifts.length} open drift(s) ({board.drifts.map((d) => d.code).join(', ')})
              </span>
            ) : (
              <span>
                Vacant: {totals.vacant} • Conservation Δ = {board.conservation.delta} (Verified)
              </span>
            )}
          </div>
          <div className="px-2.5 py-1.5 flex items-center justify-between gap-2">
            <span>
              <strong>Prepared by:</strong> SW / ASW
            </span>
            <span>
              <strong>Approved by:</strong> {board.supervision.acting ? 'Acting PSI / ' : ''}PI / SHO ({board.station_code})
            </span>
          </div>
        </div>
      </div>
    </div>
  );
};
