export type SmsMode = {
  enabled: boolean;
  problems: string[];
  allowed_count: number;
  device: string;
};

export function parseSmsMode(value: unknown): SmsMode {
  const data = value as Partial<SmsMode> | null;
  if (!data || typeof data.enabled !== 'boolean' ||
      !Array.isArray(data.problems) || !data.problems.every(v => typeof v === 'string') ||
      typeof data.allowed_count !== 'number' || typeof data.device !== 'string') {
    throw new Error('Incompatible SMS API. Restart the backend from the same DutyForge folder as the frontend, then refresh status.');
  }
  return {
    enabled: data.enabled && data.problems.length === 0,
    problems: data.problems,
    allowed_count: data.allowed_count,
    device: data.device,
  };
}
