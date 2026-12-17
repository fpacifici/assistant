// `??` (not `||`): an empty string is a deliberate "same origin, use relative URLs"
// setting for production builds behind a reverse proxy, and must not fall through
// to the localhost default.
const BASE_URL = import.meta.env.VITE_API_BASE_URL ?? 'http://localhost:8000';

export function apiUrl(path: string): string {
  return `${BASE_URL}${path}`;
}

export class ApiError extends Error {
  /** The JSON error body, for endpoints that send more than `detail`. */
  constructor(
    public status: number,
    message: string,
    public body: Record<string, unknown> = {},
  ) {
    super(message);
  }
}

/**
 * Endpoints whose 401 doesn't mean "the access token expired": they don't
 * need one, or their 401 is an answer of its own (wrong password, no
 * pending Google switch). A 401 from any other endpoint renews the session
 * and retries once.
 */
const NO_RENEW_PREFIXES = [
  '/auth/refresh',
  '/auth/login',
  '/auth/logout',
  '/auth/register',
  '/auth/confirm-email',
  '/auth/resend-confirmation',
  '/auth/google/swap',
];

let renewal: Promise<boolean> | null = null;
let sessionExpiredHandler: (() => void) | null = null;

/** Called when the session can't be renewed anymore (the refresh token is gone). */
export function setSessionExpiredHandler(handler: (() => void) | null): void {
  sessionExpiredHandler = handler;
}

/**
 * Exchange the refresh cookie for fresh session cookies. Concurrent callers
 * share one request: two refreshes with the same cookie would race.
 * Resolves to whether the session was renewed; a 401 also calls the
 * session-expired handler, a network error doesn't.
 */
export function renewSession(): Promise<boolean> {
  renewal ??= (async () => {
    try {
      const response = await fetch(apiUrl('/auth/refresh'), {
        method: 'POST',
        credentials: 'include',
      });
      if (response.status === 401) sessionExpiredHandler?.();
      return response.ok;
    } catch {
      return false;
    } finally {
      renewal = null;
    }
  })();
  return renewal;
}

/**
 * `fetch` an API path with the session cookies. On a 401, renew the session
 * and send the request once more: the access cookie is short-lived, and a
 * page that was hidden, asleep or just opened may only have the refresh
 * cookie left. The body must be replayable (not a stream).
 */
export async function authFetch(path: string, init: RequestInit = {}): Promise<Response> {
  const send = () => fetch(apiUrl(path), { ...init, credentials: 'include' });
  const response = await send();
  if (response.status !== 401 || NO_RENEW_PREFIXES.some((p) => path.startsWith(p))) {
    return response;
  }
  return (await renewSession()) ? send() : response;
}

export async function apiFetch<T>(
  path: string,
  options: RequestInit = {},
): Promise<T> {
  const headers: Record<string, string> = {};

  if (options.body) {
    headers['Content-Type'] = 'application/json';
  }

  const response = await authFetch(path, {
    ...options,
    headers: { ...headers, ...(options.headers as Record<string, string>) },
  });

  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new ApiError(response.status, body.detail || response.statusText, body);
  }

  if (response.status === 204) return undefined as T;
  return response.json();
}
