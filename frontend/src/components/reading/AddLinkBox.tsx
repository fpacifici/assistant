/**
 * Saves a link, with the user's notes and tags on it if they gave any. It
 * appears at once, being analyzed, and fills in when done.
 * Tags are sent by name: the backend reuses the user's tag of that name or
 * creates it. Until then a new tag is shown with its name as id.
 * A link already saved, in any state, is refused, and the box links to it.
 */

import { useState } from 'react';
import { Link } from 'react-router';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { ApiError } from '../../api/client';
import { addLink, fetchLink, linkLocation, READING_KEY } from '../../api/reading';
import { linkTitle } from '../../lib/readingLinks';
import type { ReadingLink, Tag } from '../../types';
import TagChips from '../TagChips';
import type { TagChoice } from '../TagChips';

class DuplicateLink extends Error {
  constructor(public link: ReadingLink) {
    super('This link is already in your reading list');
  }
}

/** Save the URL; on a duplicate, load the link already saved. */
async function save(url: string, notes: string, tags: Tag[]): Promise<ReadingLink> {
  try {
    return await addLink(url, notes, tags.map((tag) => tag.name));
  } catch (err) {
    const existing = err instanceof ApiError && err.status === 409 ? err.body.link_id : null;
    if (typeof existing !== 'string') throw err;
    throw new DuplicateLink(await fetchLink(existing));
  }
}

export default function AddLinkBox() {
  const queryClient = useQueryClient();
  const [url, setUrl] = useState('');
  const [notes, setNotes] = useState('');
  const [tags, setTags] = useState<Tag[]>([]);
  const add = useMutation({
    mutationFn: () => save(url.trim(), notes, tags),
    onSuccess: () => {
      if (tags.length) void queryClient.invalidateQueries({ queryKey: ['tags'] });
      setUrl('');
      setNotes('');
      setTags([]);
      return queryClient.invalidateQueries({ queryKey: [...READING_KEY] });
    },
  });

  const addTag = (choice: TagChoice) => {
    let tag: Tag | undefined;
    if ('tagId' in choice) {
      tag = queryClient.getQueryData<Tag[]>(['tags'])?.find((t) => t.id === choice.tagId);
    } else {
      // A name may match a tag the user has; the backend resolves it either way.
      const name = choice.name.trim();
      tag = { id: `new:${name.toLowerCase()}`, name };
    }
    if (!tag) return;
    const key = tag.name.trim().toLowerCase();
    if (tags.some((t) => t.name.trim().toLowerCase() === key)) return;
    setTags([...tags, tag]);
  };

  return (
    <form
      className="add-link"
      aria-label="Add link"
      onSubmit={(e) => {
        e.preventDefault();
        add.mutate();
      }}
    >
      <input
        type="url"
        required
        aria-label="Link to add"
        placeholder="https://… a page, PDF or video to read later"
        value={url}
        onChange={(e) => setUrl(e.target.value)}
      />
      <button type="submit" className="btn-secondary" disabled={!url.trim() || add.isPending}>
        {add.isPending ? 'Adding…' : 'Add link'}
      </button>
      <textarea
        aria-label="Notes on the link"
        placeholder="Your notes (optional): why you saved it, what to look for"
        rows={notes ? 2 : 1}
        maxLength={10000}
        value={notes}
        onChange={(e) => setNotes(e.target.value)}
      />
      <TagChips
        tags={tags}
        onAdd={addTag}
        onRemove={(tagId) => setTags(tags.filter((t) => t.id !== tagId))}
      />
      {add.error instanceof DuplicateLink ? (
        <p className="auth-error">
          {add.error.message}:{' '}
          <Link to={linkLocation(add.error.link)}>{linkTitle(add.error.link)}</Link>
        </p>
      ) : (
        add.isError && <p className="auth-error">{add.error.message}</p>
      )}
    </form>
  );
}
