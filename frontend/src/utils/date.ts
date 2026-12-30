export function todayIst(): string {
  return new Date().toLocaleDateString('en-CA', { timeZone: 'Asia/Kolkata' });
}

export function addDaysIso(iso: string, days: number): string {
  const d = new Date(`${iso}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() + days);
  return d.toISOString().slice(0, 10);
}

/**
 * Mirrors backend `_compute_period_end(start_d, period)` exactly using true calendar months.
 */
export function computePeriodEndIso(
  startIso: string,
  period: 'DAILY' | 'WEEKLY' | 'MONTHLY',
): string {
  if (period === 'DAILY') return startIso;
  if (period === 'WEEKLY') return addDaysIso(startIso, 6);
  const [yStr, mStr, dStr] = startIso.split('-');
  const year = Number(yStr);
  const month = Number(mStr); // 1-12
  const day = Number(dStr);
  if (!year || !month || !day) return addDaysIso(startIso, 29);

  const lastDayOfMonth = (y: number, m: number) => new Date(Date.UTC(y, m, 0)).getUTCDate();
  if (day === 1) {
    const last = lastDayOfMonth(year, month);
    return `${year}-${String(month).padStart(2, '0')}-${String(last).padStart(2, '0')}`;
  }
  const nextY = month === 12 ? year + 1 : year;
  const nextM = month === 12 ? 1 : month + 1;
  const nextLast = lastDayOfMonth(nextY, nextM);
  const anchor = `${nextY}-${String(nextM).padStart(2, '0')}-${String(Math.min(day, nextLast)).padStart(2, '0')}`;
  return addDaysIso(anchor, -1);
}
