import { refreshAccessToken } from '../api/client';
import { useEffect, useRef, useState } from 'react';

export type SSEStatus = 'connected' | 'syncing' | 'reconnecting' | 'offline';

export interface SSEEventPayload {
  id?: number;
  event_uid?: string;
  topic: string;
  data: unknown;
  at: string;
}

export interface LiveSyncState {
  status: SSEStatus;
  lastSyncedAt: string | null;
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
  'notification.created',
];

const HEARTBEAT_TIMEOUT_MS = 38_000;

export function useSSE(
  enabled: boolean,
  onEvent?: (evt: SSEEventPayload) => void,
  topics: string[] = DEFAULT_TOPICS,
): LiveSyncState {
  const [status, setStatus] = useState<SSEStatus>('offline');
  const [lastSyncedAt, setLastSyncedAt] = useState<string | null>(null);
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
    let timer: ReturnType<typeof setTimeout> | undefined;
    let heartbeatTimer: ReturnType<typeof setTimeout> | undefined;
    let failures = 0;
    let lastEventId: number | null = null;
    let hasConnectedOnce = false;
    const seenKeys = new Set<string>();

    const markSynced = () => {
      setLastSyncedAt(new Date().toLocaleTimeString('en-IN', { hour12: false }));
    };

    const connect = async () => {
      let streamController: AbortController | null = null;
      const resetHeartbeat = () => {
        if (heartbeatTimer) clearTimeout(heartbeatTimer);
        heartbeatTimer = setTimeout(() => {
          streamController?.abort();
        }, HEARTBEAT_TIMEOUT_MS);
      };

      try {
        setStatus(hasConnectedOnce ? 'syncing' : 'reconnecting');
        const access = localStorage.getItem('df_access_token');
        const params = new URLSearchParams({ topics: topics.join(',') });
        if (lastEventId !== null) params.set('since_id', String(lastEventId));

        streamController = new AbortController();
        const onOuterAbort = () => streamController?.abort();
        controller.signal.addEventListener('abort', onOuterAbort, { once: true });

        const response = await fetch('/api/v1/stream?' + params, {
          headers: {
            Authorization: 'Bearer ' + access,
            ...(lastEventId !== null ? { 'Last-Event-ID': String(lastEventId) } : {}),
          },
          signal: streamController.signal,
        });
        if (response.status === 401) await refreshAccessToken();
        if (!response.ok || !response.body) throw Error();

        const isReconnect = hasConnectedOnce;
        hasConnectedOnce = true;
        failures = 0;
        setStatus('connected');
        markSynced();
        resetHeartbeat();

        if (isReconnect) {
          window.dispatchEvent(new Event('df:refresh'));
        }

        const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
        let buffer = '';
        while (!controller.signal.aborted && !streamController.signal.aborted) {
          const { value, done } = await reader.read();
          if (done) break;
          resetHeartbeat();
          buffer += value;
          const frames = buffer.split(/\r?\n\r?\n/);
          buffer = frames.pop() ?? '';
          for (const frame of frames) {
            if (!frame.trim()) continue;
            if (frame.trim().startsWith(':')) {
              // Heartbeat comment from server
              markSynced();
              continue;
            }
            const lines = frame.split('\n');
            const idLine = lines.find((l) => l.startsWith('id:'));
            let parsedId: number | undefined;
            if (idLine) {
              const n = Number(idLine.slice(3).trim());
              if (Number.isFinite(n)) {
                parsedId = n;
                lastEventId = n;
              }
            }
            const line = lines.find((l) => l.startsWith('data:'));
            if (!line) continue;
            const data = JSON.parse(line.slice(5)) as Record<string, unknown>;
            if (typeof data.last_id === 'number') lastEventId = data.last_id;
            if (typeof data.id === 'number') {
              parsedId = data.id;
              lastEventId = data.id;
            }

            const topic = String(data.topic ?? 'connected');
            markSynced();

            if (topic === 'connected') continue;
            if (topic === 'resync.required') {
              setStatus('syncing');
              window.dispatchEvent(new Event('df:refresh'));
              setStatus('connected');
              continue;
            }

            // Client-side deduplication
            const dedupKey =
              typeof data.event_uid === 'string'
                ? data.event_uid
                : parsedId !== undefined
                  ? `${topic}:${parsedId}`
                  : null;
            if (dedupKey) {
              if (seenKeys.has(dedupKey)) continue;
              seenKeys.add(dedupKey);
              if (seenKeys.size > 1500) {
                const first = seenKeys.values().next().value;
                if (first) seenKeys.delete(first);
              }
            }

            const evt: SSEEventPayload = {
              id: parsedId,
              event_uid: typeof data.event_uid === 'string' ? data.event_uid : undefined,
              topic,
              data,
              at: new Date().toISOString(),
            };
            window.dispatchEvent(new CustomEvent('df:sse', { detail: evt }));
            handlerRef.current?.(evt);
          }
        }
      } catch {
        if (controller.signal.aborted) return;
      } finally {
        if (heartbeatTimer) clearTimeout(heartbeatTimer);
      }

      if (!controller.signal.aborted) {
        setStatus(++failures > 4 ? 'offline' : 'reconnecting');
        timer = setTimeout(connect, Math.min(12_000, 1_000 * 2 ** Math.min(failures, 4)));
      }
    };

    void connect();
    return () => {
      controller.abort();
      if (timer) clearTimeout(timer);
      if (heartbeatTimer) clearTimeout(heartbeatTimer);
    };
  }, [enabled, topics.join(',')]);

  return { status, lastSyncedAt };
}
