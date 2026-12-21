import { describe, it, expect, vi, beforeEach } from 'vitest';
import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import AddLinkBox from './AddLinkBox';
import { readingLink } from '../../test/readingLinks';
import { renderWithProviders } from '../../test/renderWithProviders';

vi.mock('../../api/tags', () => ({ fetchTags: vi.fn() }));

vi.mock('../../api/reading', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../api/reading')>()),
  addLink: vi.fn(),
}));

import { fetchTags } from '../../api/tags';
import { addLink } from '../../api/reading';

const URL = 'https://example.com/post';

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(fetchTags).mockResolvedValue([{ id: 't1', name: 'Databases' }]);
  vi.mocked(addLink).mockResolvedValue(readingLink());
});

describe('AddLinkBox', () => {
  it('saves a link without tags', async () => {
    const user = userEvent.setup();
    renderWithProviders(<AddLinkBox />);
    await user.type(screen.getByRole('textbox', { name: 'Link to add' }), URL);
    await user.click(screen.getByRole('button', { name: 'Add link' }));
    await waitFor(() => expect(addLink).toHaveBeenCalledWith(URL, '', []));
  });

  it('sends the chosen tags by name and clears them after', async () => {
    const user = userEvent.setup();
    renderWithProviders(<AddLinkBox />);
    await user.type(screen.getByRole('textbox', { name: 'Link to add' }), URL);
    const tagInput = screen.getByRole('combobox', { name: 'Add tag' });
    await user.click(tagInput);
    await user.click(await screen.findByRole('option', { name: 'Databases' }));
    // Enter in the tag input adds the tag; it does not submit the form.
    await user.type(tagInput, 'Papers{Enter}');
    expect(addLink).not.toHaveBeenCalled();
    const chips = screen.getByRole('list', { name: 'Tags' });
    expect(within(chips).getByText('Databases')).toBeInTheDocument();
    expect(within(chips).getByText('Papers')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Add link' }));
    await waitFor(() =>
      expect(addLink).toHaveBeenCalledWith(URL, '', ['Databases', 'Papers']),
    );
    await waitFor(() => expect(within(chips).queryByText('Papers')).not.toBeInTheDocument());
  });

  it('adds a name once and removes a chosen tag', async () => {
    const user = userEvent.setup();
    renderWithProviders(<AddLinkBox />);
    const tagInput = screen.getByRole('combobox', { name: 'Add tag' });
    await user.type(tagInput, 'Papers{Enter}');
    await user.type(tagInput, 'papers{Enter}');
    const chips = screen.getByRole('list', { name: 'Tags' });
    expect(within(chips).getAllByRole('listitem')).toHaveLength(1);
    await user.click(screen.getByRole('button', { name: 'Remove tag Papers' }));
    expect(within(chips).queryAllByRole('listitem')).toHaveLength(0);
  });
});
