import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { ApiError, apiFetch, renewSession, setSessionExpiredHandler } from './client';

const mockFetch = vi.fn();
vi.stubGlobal('fetch', mockFetch);

function response(status: number, body: unknown = {}): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText: 'Status',
    json: () => Promise.resolve(body),
  } as Response;
}

function calledPaths(): string[] {
  return mockFetch.mock.calls.map(([url]) => new URL(url as string).pathname);
}

const onExpired = vi.fn();

beforeEach(() => {
  vi.clearAllMocks();
  setSessionExpiredHandler(onExpired);
});

afterEach(() => {
  setSessionExpiredHandler(null);
});

// --- Renew on 401 ---

describe('apiFetch on a 401', () => {
  it('renews the session and retries the request', async () => {
    mockFetch
      .mockResolvedValueOnce(response(401))
      .mockResolvedValueOnce(response(200))
      .mockResolvedValueOnce(response(200, { id: 'n1' }));

    const result = await apiFetch<{ id: string }>('/notebook/n1', {
      method: 'PATCH',
      body: JSON.stringify({ name: 'x' }),
    });

    expect(result).toEqual({ id: 'n1' });
    expect(calledPaths()).toEqual(['/notebook/n1', '/auth/refresh', '/notebook/n1']);
    const [, retryInit] = mockFetch.mock.calls[2];
    expect(retryInit.body).toBe(JSON.stringify({ name: 'x' }));
    expect(retryInit.credentials).toBe('include');
  });

  it('throws the 401 and reports the session expired when renewal is refused', async () => {
    mockFetch.mockResolvedValueOnce(response(401)).mockResolvedValueOnce(response(401));

    const err = await apiFetch('/auth/me').catch((e) => e);

    expect(err).toBeInstanceOf(ApiError);
    expect((err as ApiError).status).toBe(401);
    expect(calledPaths()).toEqual(['/auth/me', '/auth/refresh']);
    expect(onExpired).toHaveBeenCalledTimes(1);
  });

  it('does not report the session expired when renewal fails on the network', async () => {
    mockFetch.mockResolvedValueOnce(response(401)).mockRejectedValueOnce(new TypeError('offline'));

    const err = await apiFetch('/auth/me').catch((e) => e);

    expect((err as ApiError).status).toBe(401);
    expect(onExpired).not.toHaveBeenCalled();
  });

  it.each(['/auth/login', '/auth/refresh', '/auth/logout', '/auth/google/swap'])(
    'does not renew for %s',
    async (path) => {
      mockFetch.mockResolvedValueOnce(response(401));

      await apiFetch(path, { method: 'POST' }).catch(() => {});

      expect(calledPaths()).toEqual([path]);
    },
  );

  it('does not renew on other errors', async () => {
    mockFetch.mockResolvedValueOnce(response(500));

    await apiFetch('/auth/me').catch(() => {});

    expect(calledPaths()).toEqual(['/auth/me']);
  });
});

// --- Single flight ---

describe('renewSession', () => {
  it('shares one refresh between concurrent callers', async () => {
    let resolveRefresh: (r: Response) => void = () => {};
    mockFetch.mockReturnValueOnce(new Promise((resolve) => (resolveRefresh = resolve)));

    const first = renewSession();
    const second = renewSession();
    resolveRefresh(response(200));

    await expect(first).resolves.toBe(true);
    await expect(second).resolves.toBe(true);
    expect(mockFetch).toHaveBeenCalledTimes(1);
  });

  it('starts a new refresh once the previous one settled', async () => {
    mockFetch.mockResolvedValue(response(200));

    await renewSession();
    await renewSession();

    expect(mockFetch).toHaveBeenCalledTimes(2);
  });
});
