/** Keeps the session alive while the page is visible. */

import { useEffect } from 'react';
import { refreshSession } from '../api/auth';

/** Below the backend's 15-minute access-token lifetime. */
export const HEARTBEAT_INTERVAL_MS = 10 * 60 * 1000;

/**
 * While `enabled`, refresh the session cookies every `HEARTBEAT_INTERVAL_MS`
 * as long as the page is visible, and right away when a hidden page becomes
 * visible again after a full interval. This only spares requests a 401 and
 * a retry: API calls renew an expired access token themselves (see
 * `authFetch`). Failures are ignored: the next beat retries.
 */
export function useSessionHeartbeat(enabled: boolean): void {
  useEffect(() => {
    if (!enabled) return;
    let lastBeat = Date.now();

    const beat = () => {
      lastBeat = Date.now();
      refreshSession().catch(() => {});
    };

    const interval = setInterval(() => {
      if (document.visibilityState === 'visible') beat();
    }, HEARTBEAT_INTERVAL_MS);

    const onVisibilityChange = () => {
      if (
        document.visibilityState === 'visible' &&
        Date.now() - lastBeat >= HEARTBEAT_INTERVAL_MS
      ) {
        beat();
      }
    };
    document.addEventListener('visibilitychange', onVisibilityChange);

    return () => {
      clearInterval(interval);
      document.removeEventListener('visibilitychange', onVisibilityChange);
    };
  }, [enabled]);
}
