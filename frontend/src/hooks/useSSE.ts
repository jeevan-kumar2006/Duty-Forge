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

    let es: EventSource | null = null;
    let timer: ReturnType<typeof setTimeout> | null = null;
    let closed = false;
    let attempt = 0;

    const connect = () => {
      if (closed) return;
      const params = new URLSearchParams({ topics: topics.join(',') });
      if (token) params.set('token', token);

      try {
        es = new EventSource(`/api/v1/stream?${params.toString()}`);

        es.onopen = () => {
          attempt = 0;
          setStatus('connected');
        };

        for (const topic of topics) {
          es.addEventListener(topic, (raw) => {
            try {
              const data = JSON.parse((raw as MessageEvent).data);
              handlerRef.current?.({ topic, data, at: new Date().toISOString() });
            } catch {
              handlerRef.current?.({
                topic,
                data: (raw as MessageEvent).data,
                at: new Date().toISOString(),
              });
            }
          });
        }

        es.onmessage = (raw) => {
          try {
            const parsed = JSON.parse(raw.data);
            handlerRef.current?.({
              topic: parsed?.topic ?? 'message',
              data: parsed,
              at: new Date().toISOString(),
            });
          } catch {
            // ignore non-json heartbeat
          }
        };

        es.onerror = () => {
          es?.close();
          if (closed) return;
          attempt += 1;
          if (attempt > 4) {
            setStatus('offline');
            return;
          }
          setStatus('reconnecting');
          const backoff = Math.min(15000, 1500 * Math.pow(2, attempt - 1));
          timer = setTimeout(connect, backoff);
        };
      } catch {
        setStatus('offline');
      }
    };

    connect();

    return () => {
      closed = true;
      if (timer) clearTimeout(timer);
      es?.close();
    };
  }, [enabled, topics.join(',')]);

  return status;
}
