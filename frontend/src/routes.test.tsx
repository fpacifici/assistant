import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { act, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useState } from 'react';
import { useParams } from 'react-router';
import { routes } from './routes';
import { renderWithProviders } from './test/renderWithProviders';

vi.mock('./api/auth', () => ({
  getMe: vi.fn(),
  logout: vi.fn(),
}));

// Stateful stand-in for Layout: local state survives only if the instance is reused.
vi.mock('./components/Layout', () => ({
  default: function FakeLayout() {
    const { noteId } = useParams();
    const [text, setText] = useState('');
    return (
      <div data-testid="layout">
        <span data-testid="note-id">{noteId ?? 'none'}</span>
        <input aria-label="scratch" value={text} onChange={(e) => setText(e.target.value)} />
      </div>
    );
  },
}));

vi.mock('./pages/ReadingPage', () => ({
  default: function FakeReadingPage({ state }: { state: string }) {
    return <div data-testid="reading">{state}</div>;
  },
}));

vi.mock('./pages/NoteWindow', () => ({
  default: function FakeNoteWindow() {
    const { noteId } = useParams();
    return <div data-testid="note-window">{noteId}</div>;
  },
}));

import { getMe } from './api/auth';
import { ApiError } from './api/client';
const mockGetMe = vi.mocked(getMe);

const USER = {
  uid: 'u1',
  email: 'a@b.com',
  firstname: 'A',
  lastname: 'B',
  invite_quota_remaining: 3,
  auth_provider: 'password' as const,
};

const originalLocation = window.location;

beforeEach(() => {
  vi.clearAllMocks();
  Object.defineProperty(window, 'location', {
    configurable: true,
    value: { ...originalLocation, href: 'http://localhost/' },
  });
});

afterEach(() => {
  Object.defineProperty(window, 'location', { configurable: true, value: originalLocation });
});

// --- Redirects ---

it('redirects / to /notebooks', async () => {
  mockGetMe.mockResolvedValue(USER);
  const { router } = renderWithProviders(null, { routes, initialEntries: ['/'] });

  await screen.findByTestId('layout');
  expect(router.state.location.pathname).toBe('/notebooks');
});

it('sends unauthenticated users on protected routes to /login', async () => {
  mockGetMe.mockRejectedValue(new ApiError(401, 'Authentication required'));
  renderWithProviders(null, { routes, initialEntries: ['/notebooks'] });

  await waitFor(() => expect(window.location.href).toBe('/login'));
  expect(screen.queryByTestId('layout')).not.toBeInTheDocument();
});

it('offers a retry instead of logging out when the server is unreachable', async () => {
  mockGetMe.mockRejectedValueOnce(new ApiError(503, 'Unavailable'));
  renderWithProviders(null, { routes, initialEntries: ['/notebooks'] });

  const retry = await screen.findByRole('button', { name: 'Retry' });
  expect(window.location.href).toBe('http://localhost/');

  mockGetMe.mockResolvedValue(USER);
  await userEvent.click(retry);
  expect(await screen.findByTestId('layout')).toBeInTheDocument();
});

// --- Reading ---

it.each([
  ['/reading', 'to_read'],
  ['/reading/archive', 'discarded'],
  ['/reading/promoted', 'promoted'],
])('renders the reading view at %s', async (path, state) => {
  mockGetMe.mockResolvedValue(USER);
  renderWithProviders(null, { routes, initialEntries: [path] });

  expect(await screen.findByTestId('reading')).toHaveTextContent(state);
});

// --- Layout instance sharing ---

describe('note routes', () => {
  it('reuse the same Layout instance across note, notebook and list URLs', async () => {
    mockGetMe.mockResolvedValue(USER);
    const user = userEvent.setup();
    const { router } = renderWithProviders(null, {
      routes,
      initialEntries: ['/notebooks/nb-1/notes/note-1'],
    });

    await user.type(await screen.findByLabelText('scratch'), 'kept');

    await act(() => router.navigate('/notebooks/nb-1/notes/note-2'));
    expect(screen.getByTestId('note-id')).toHaveTextContent('note-2');
    expect(screen.getByLabelText('scratch')).toHaveValue('kept');

    await act(() => router.navigate('/notebooks/nb-1/notes'));
    expect(screen.getByTestId('note-id')).toHaveTextContent('none');
    expect(screen.getByLabelText('scratch')).toHaveValue('kept');

    await act(() => router.navigate('/notebooks'));
    expect(screen.getByLabelText('scratch')).toHaveValue('kept');
  });
});

describe('note window route', () => {
  it('renders the standalone note window instead of the Layout', async () => {
    mockGetMe.mockResolvedValue(USER);
    renderWithProviders(null, { routes, initialEntries: ['/notebooks/nb-1/notes/note-1/window'] });

    expect(await screen.findByTestId('note-window')).toHaveTextContent('note-1');
    expect(screen.queryByTestId('layout')).not.toBeInTheDocument();
  });
});
