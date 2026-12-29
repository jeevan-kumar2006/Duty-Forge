import { refreshAccessToken } from '../api/client';
import { useEffect, useRef, useState } from 'react';

export type SSEStatus = 'connected' | 'reconnecting' | 'offline';

export interface SSEEventPayload {
  topic: string;
  data: unknown;
  at: string;
}

const DEFAULT_TOPICS = [
  'roster.published',
  'assignment.changed',
  'domino.alert',
  'shortage',
  'approval.pending',
  'board.delta',
  'reminder',
  'drift',
  'incident.changed',
  'station.changed',
];

export function useSSE(
  enabled: boolean,
  onEvent?: (evt: SSEEventPayload) => void,
  topics: string[] = DEFAULT_TOPICS,
): SSEStatus {
  const [status, setStatus] = useState<SSEStatus>('offline');
  const handlerRef = useRef(onEvent);
  handlerRef.current = onEvent;

  useEffect(() => {
    if (!enabled) {
      setStatus('offline');
      return;
    }

    const token = localStorage.getItem('df_access_token');
    if (token?.startsWith('demo-jwt-')) {
      setStatus('offline');
      return;
    }

    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    let failures = 0;
    let lastEventId: number | null = null;
    let hasConnectedOnce = false;
    const connect = async () => {
      try {
        const access = localStorage.getItem('df_access_token');
        const params = new URLSearchParams({ topics: topics.join(',') });
        if (lastEventId !== null) params.set('since_id', String(lastEventId));
        const response = await fetch('/api/v1/stream?' + params, {
          headers: {
            Authorization: 'Bearer ' + access,
            ...(lastEventId !== null ? { 'Last-Event-ID': String(lastEventId) } : {}),
          },
          signal: controller.signal,
        });
        if (response.status === 401) await refreshAccessToken();
        if (!response.ok || !response.body) throw Error();
        const isReconnect = hasConnectedOnce;
        hasConnectedOnce = true;
        failures = 0;
        setStatus('connected');
        if (isReconnect) {
          // Recover any state changes missed while disconnected
          window.dispatchEvent(new Event('df:refresh'));
        }
        const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
        let buffer = '';
        while (!controller.signal.aborted) {
          const {value,done} = await reader.read();
          if (done) break;
          buffer += value;
          const frames = buffer.split(/\r?\n\r?\n/);
          buffer = frames.pop() ?? '';
          for (const frame of frames) {
            const lines = frame.split('\n');
            const idLine = lines.find(l => l.startsWith('id:'));
            if (idLine) {
              const parsedId = Number(idLine.slice(3).trim());
              if (Number.isFinite(parsedId)) lastEventId = parsedId;
            }
            const line = lines.find(l => l.startsWith('data:'));
            if (!line) continue;
            const data = JSON.parse(line.slice(5));
            if (typeof data.last_id === 'number') lastEventId = data.last_id;
            if (typeof data.id === 'number') lastEventId = data.id;
            handlerRef.current?.({topic:data.topic ?? 'connected', data, at:new Date().toISOString()});
          }
        }
      } catch {
        if (controller.signal.aborted) return;
      }
      if (!controller.signal.aborted) {
        setStatus(++failures > 4 ? 'offline' : 'reconnecting');
        timer = setTimeout(connect, Math.min(15000, 1500 * 2 ** failures));
      }
    };
    void connect();
    return () => {controller.abort(); clearTimeout(timer)};
  }, [enabled, topics.join(',')]);

  return status;
}
