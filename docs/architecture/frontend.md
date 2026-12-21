# Frontend Architecture

The frontend is a React single-page application that provides a notebook/note editing interface backed by the REST API. It is built with Vite, TypeScript, React Router, TanStack React Query, and **BlockNote** (WYSIWYG block editor).

## High-Level Overview

```mermaid
graph TB
    Browser["Browser (React SPA)"]

    subgraph Frontend["Frontend (Vite dev server :5173)"]
        Router["React Router"]
        RQ["React Query Cache"]
        API["API Client (apiFetch)"]
        BN["BlockNote Editor"]
        MD["Markdown Engine<br/>(mapper + ServerRegistry + reconcile)"]
    end

    subgraph Backend["Backend API (:8000)"]
        REST["/notebook, /note, /node endpoints"]
        DB[(PostgreSQL)]
    end

    Browser --> Router
    Router --> RQ
    RQ --> API
    API -- "HTTP (JSON)" --> REST
    REST --> DB

    BN -- "editor.document" --> MD
    MD -- "executeSave()" --> API
    RQ -- "nodes response" --> MD
    MD -- "replaceBlocks()" --> BN
```

The frontend runs as a Node/Vite dev server on port 5173 and communicates with the Python backend API on port 8000 over HTTP/JSON. All server state is managed through React Query; there is no client-side persistence.

## Provider Hierarchy

`main.tsx` first calls `initSentry(routes)` (`lib/sentry.ts`, see
[Observability](observability.md)), then builds a data router
(`Sentry.wrapCreateBrowserRouter(createBrowserRouter)(routes)`) from the route
table in `routes.tsx` and mounts it with `Sentry.reactErrorHandler()` on the
React root's error hooks:

```
StrictMode
  QueryClientProvider        -- React Query cache (refetchOnWindowFocus: false)
    RouterProvider           -- React Router v7 data router
      RootProviders          -- root layout route (components/RouteLayouts.tsx)
       ThemeProvider         -- resolves 'light' | 'dark' (see Theming)
        LayoutModeProvider   -- resolves 'mobile' | 'desktop' | 'tui' (see Responsive layout, TUI layout)
          Sentry.ErrorBoundary -- reports render errors, shows a reload fallback
            <public pages>
            ProtectedLayout  -- pathless layout route
              AuthProvider   -- GET /auth/me (sets the Sentry user); redirects to
                                /login without a session
                <protected pages>
```

The root route also has `errorElement: <RouteErrorElement />`, which reports
errors the data router catches itself (they never reach a React boundary).

A data router is required for `useBlocker` (the unsaved-changes guard).
Authentication is cookie based: `apiFetch` sends `credentials: 'include'`,
and `AuthProvider` exposes `{ user, logout }` via `useAuth()`. The access
cookie lives 5 minutes, so `AuthProvider` runs `useSessionHeartbeat`: while
the page is visible it calls `POST /auth/refresh` every 4 minutes, and right
away when a tab hidden for longer becomes visible again.

## Routing

Routes are declared in `src/routes.tsx`.

| Route | Page |
|---|---|
| `/login`, `/register` | `LoginPage`, `RegisterPage` (password + Google sign-in) — public |
| `/login/switch-to-google` | `SwitchToGooglePage`: confirm converting a password account to Google sign-in — public |
| `/invite/:inviteId` | `AcceptInvitePage` — public |
| `/confirm-email/:token` | `ConfirmEmailPage` — public |
| `/` | Redirects to `/notebooks` |
| `/notebooks` | `Layout`: notebook list |
| `/notebooks/:notebookId/notes` | `Layout`: notebook list + note list |
| `/notebooks/:notebookId/notes/:noteId` | `Layout`: lists + note editor |
| `/search?q=…` | `SearchPage`: note search results (see Search below) |
| `/ask?thread=…` | `AskPage`: questions to the AI agent about the notes (see Ask AI below) |
| `/blogs/triage`, `/blogs`, `/blogs/relevant` | `BlogsPage`: Triage (new posts), All and Relevant (see Blogs below). `/blogs/review` redirects to Triage |
| `/blogs/sources` | `BlogSourcesPage`: add, edit, pause and delete sources; Manage categories |
| `/blogs/sources/:sourceId/log?run=…` | `BlogSourceLogPage`: the collection history of one source, with Refresh now |
| `/reading`, `/reading/archive`, `/reading/promoted` | `ReadingPage`: To read, Archive and Promoted links (see Reading list below) |
| `/notebooks/:notebookId/notes/:noteId/window` | `NoteWindow`: the note editor alone, in its own browser window |
| `/invites` | `InvitesPage`: send, resend and void invites |
| `/settings` | `SettingsPage`: sign-in method; a Google user can switch to password after re-authenticating with Google |

The three note routes are siblings that render the same `<Layout />` element
at the same position, so React reuses one `Layout` (and `NoteEditor`)
instance while navigating between them (`routes.test.tsx` covers this).

## Responsive layout

The same SPA serves desktop, tablets and phones
([spec](../specs/0006-mobile-layout.md)).

- **Mode rule** (`layout/layoutMode.ts`): `mobile` iff viewport width
  `< 768px` or height `< 500px`, else `desktop`. Phones stay mobile in both
  orientations; tablets are desktop.
- **Override**: `?layout=mobile|desktop` on any URL forces the mode and
  persists it in `sessionStorage` (`assistant.layoutMode`); `?layout=auto`
  clears it.
- **Resolution** (`layout/LayoutModeContext.tsx`): `LayoutModeProvider`
  combines the override with a `matchMedia` subscription and exposes
  `useLayoutMode()` / `useIsMobile()`. Structural decisions (which panels
  render) are made in JS so they are testable in jsdom.
- **Styling**: the provider mirrors the mode on `<html data-layout="…">`;
  mobile CSS is scoped under `[data-layout="mobile"]` so the override affects
  styling too. Media queries are only used for sizing (e.g. the desktop
  sidebar and notes column narrow below 1024px). `.app-shell` uses `100dvh` and
  safe-area insets (`viewport-fit=cover`).
- **Single tree**: `Layout` renders one component tree in both modes — the
  header slot swaps between `DesktopHeader` and `MobileTopBar`, the sidebar
  and notes column are conditionally rendered, and `.main` keeps its position — so switching
  mode (resize, override) never remounts `NoteEditor` or loses unsaved edits.
- **Mobile navigation**: only the deepest URL level is shown (notebook list,
  note list, or editor) under a `[← back] [title] [⋯]` top bar. The back
  link goes one URL level up.
- **Top bar extension points** (provided by `Layout`):
  - `TopBarSlot.tsx`: `<TopBarActions>` portals children (NoteEditor's
    save state) into the top bar; renders nothing on desktop.
  - `TopBarMenuContext.tsx`: `useTopBarMenuItems(items)` adds entries
    (Share, Debug) to the `⋯` `OverflowMenu` while the caller is mounted.
- **Mobile editor**: save state in the top bar, save errors in a status line under it, Share/Debug
  in the `⋯` menu, debug view full screen, sticky horizontally scrolling
  formatting toolbar.
- **Editor scrolling**: on desktop the note editor fills `.main` and the
  BlockNote container (`.editor-content > .bn-container`) is the scroll
  area, so the formatting toolbar and the bottom bar stay visible. On mobile the
  editor grows with its content and `.main` scrolls instead.
- **Dialogs**: `.modal` (share dialog, confirmations) is full screen on
  mobile. Auth pages, `InvitesPage` and `SettingsPage` are responsive CSS
  only; `InvitesPage` and `SettingsPage` render `MobileTopBar` on mobile.
- **Tests**: `renderWithProviders(ui, { layout })` forces a mode
  (default `'desktop'`; `'auto'` uses real detection), and
  `test/matchMedia.ts` provides `mockViewport` / `resizeViewport`.

## TUI layout

A third layout mode, `tui`, draws the desktop columns as text-framed panes
in a monospace font, with a menu bar on top and a Midnight Commander style
function-key bar at the bottom. The viewport never selects it: it is turned
on with `?layout=tui` (the **TUI** link in `DesktopHeader`) and persisted
like the other overrides; `?layout=auto` (F10, or View → Classic layout)
turns it off. Code lives in `components/tui/`.

- **Same tree**: `Layout` always renders `TuiProvider` and keeps the
  `.sidebar` / `.notes-column` / `.main` slots; in TUI mode it swaps
  `NotebookList` / `NoteList` for `TuiNotebookPanel` / `TuiNotePanel`, adds a
  `TuiBorder` before `NoteEditor` and swaps the header for `TuiMenuBar`.
  Switching modes never remounts `NoteEditor`.
- **Frames** (`TuiBorder`): an overlay of box-drawing characters (double
  lines on the active pane) inside a `.tui-framed` parent that leaves one
  line / one character of padding. Edges are long character runs clipped by
  `overflow: hidden`, so frames follow any size. Colors use the theme tokens,
  so every theme works.
- **Panes**: `notebooks`, `notes` and `editor`, marked with `data-tui-pane`.
  `TuiProvider` tracks the active pane (it follows `focusin`) and moves DOM
  focus with `focus(target)`. List panes register a handle with
  `useTuiList(pane, { run })` and receive `ListCommand`s; the cursor
  (`listCursor.ts`) follows an item id and starts on the open item.
- **Keys** (`keys.ts`, pure and unit-tested): F1 Help, F2 Share, F3
  Hide/show notebooks, F4 Edit, F5 Tags, F6 Filter, F7 New, F8 Delete, F9
  Menu, F10 Classic. Alt+1…0 and Esc-then-digit are equivalents (laptops and
  browsers often eat F-keys). ↑/↓/PgUp/PgDn/Home/End move the cursor, Enter
  opens, `/` opens the search window, Tab/Shift+Tab and ←/→ switch panes.
  While focus is in the editor or a text field, only F-keys, their
  equivalents and Esc (back to the list) are taken. The controller ignores
  keys while the menu, help, search or any `.modal-overlay` dialog is open;
  the key bar and menus also work with the mouse.
- **Dialogs**: new notebook / note and filter use `TuiPrompt`; share,
  confirm and import reuse the classic dialogs with a TUI skin.
- **Search window** (`TuiSearch`): a separate framed window, not a header
  search bar.
  - Opening: `/` from a list pane (`resolveKey` returns
    `{ type: 'search' }`), or File → Search notes….
  - `TuiProvider` owns the open state and the last query, so the window
    reopens on it. While the window is open, the controller ignores keys.
  - Results follow the `Find:` field through a 250 ms debounce, sharing the
    `['search', q]` query cache with `SearchResults`. The result list is a
    `TuiList`.
  - Focus stays in the field: ↑/↓/PgUp/PgDn move the cursor (the cursor bar
    is always drawn as active), and reaching the last row loads the next
    page.
  - Enter navigates to the note at its first snippet's block
    (`searchResultUrl` → `?node=`, see NoteEditor) and focuses the editor.
    Esc closes the window and refocuses the previous pane.
  - Highlights use the shared `Highlighted` component.

## Blogs

Posts collected from the user's sources ([spec](../specs/0008-blogs.md),
[backend](blogs.md)). Notes and Blogs are the top-level sections: the
`Sections` nav in `DesktopHeader` (also shown in TUI mode on the Blogs pages)
and the mobile `⋯` menu link to both, with the current one marked. The **Blogs**
link there and in the TUI File menu opens Triage and is gated on
`useAskEnabled()`. The pages themselves and the API are not. Code: `pages/BlogsPage.tsx`, `pages/BlogSourcesPage.tsx`,
`components/blogs/`.

- **Filters** live in the URL: `?category=` (an id, `unfiled` or `all`),
  `?source=` (an archived source), `?tag=` and `?read=` (`read` or `unread`).
  Switching between All and Relevant keeps them.
- **Triage** (view `new`) shows the new posts of every category, with no
  sidebar: a category `<select>` in the toolbar narrows it. It only reads
  `category`, and its tab always opens it with no filter.
- **Categories** are edited in `ManageCategoriesDialog`, opened from the
  sources page (see [Categories](categories.md)).
- **Mobile** shows one level at a time: `CategoryList` at `/blogs`, and the
  posts alone once a `category` or `source` is chosen, with the back link
  dropping it. Triage goes straight to the posts. **TUI** mode shows the
  desktop page.
- **Read** is separate from the verdict: Mark read / Mark to read on the card
  sets `read_at`, and a read card is dimmed with a Read badge. Under a read
  filter, a post that no longer matches leaves the list with the same undo as
  a verdict.
- **`PostList`** is one `useInfiniteQuery` per view and filter set, paged by the
  server's cursor. A verdict or a read change is written to the cached pages right away. If the
  post no longer belongs to the view it leaves the list, with an undo that stays
  for `UNDO_MS`. A failed save restores the pages. Other views are only marked
  stale, so the list on screen doesn't reload under the user.
- **Mark visible as not useful** sends the ids of the loaded cards, after a
  `ConfirmDialog`, so it can't touch a post the user has not seen.
- **Safety**: `lib/safeLink.ts` only allows `http(s)` post URLs to become links,
  which open with `target="_blank"` and `rel="noopener noreferrer"`. Everything
  from a feed or the model is rendered as text.
- **Tags**: `TagChips` is the chips and combobox with `tags`, `onAdd` and
  `onRemove`. `TagEditor` applies them to a note, `PostCard` to a post.
- **History** (`BlogSourceLogPage`, the History button on each source): the
  runs, newest first, and the chosen run's entries (`?run=`, the newest by
  default) with their verdict and the model's answer. A run whose
  `finished_at` is null is polled every `POLL_MS`, and so is the run list while
  one is going. Refresh now starts a run and selects it; it is disabled while a
  run is going and for a paused source, and a 409 shows its message. Entry links
  go through `isSafeLink` like post titles.

## Reading list

Saved links, analyzed by the AI ([spec](../specs/0009-reading-list.md),
[backend](reading.md)). **Reading** is a top-level section next to Notes and
Blogs, gated on `useAskEnabled()` like Blogs in the `Sections` nav, the mobile
`⋯` menu and the TUI File menu. Code: `pages/ReadingPage.tsx`,
`components/reading/`, `api/reading.ts`.

- **Views**: `/reading` (To read), `/reading/archive`, `/reading/promoted`, one
  `ReadingPage` with a `state` prop. `?category=` (an id or `unfiled`) narrows
  any view and is kept when switching view.
- **To read** with no filter shows one collapsible `<section>` per category
  that has links, then Unfiled, from `GET /reading/link/counts`. Each section
  is its own `LinkList`. Archive and Promoted are a single `LinkList`.
- **Sidebar** (desktop): every category with its count for the view, Unfiled,
  and Manage categories (`ManageCategoriesDialog`). **Mobile**: a category
  `<select>` with the same counts, and Manage categories next to it.
- **`LinkList`** is one `useInfiniteQuery` per state and filter, paged by the
  server's cursor with a Show more button. While a link on it is `pending` it
  polls every `PENDING_POLL_MS`, but never when AI is off (nothing analyzes
  links then: the card says Waiting for analysis) and not past `MAX_POLL_MS`
  without a change. When a pending link is done it invalidates every
  `['reading']` query, since the link may move section.
- **`LinkCard`**: title (opens the URL in a new tab, editable), domain, type,
  added date, status, summary, category picker, notes (saved on blur),
  `TagChips` (in every state and analysis status), and the actions of its
  state. Tag errors show next to the chips. Any change invalidates `['reading']`: no optimistic
  updates. URLs go through `isSafeLink`; everything else is text.
- **`AddLinkBox`** (To read only): the URL, optional notes and `TagChips`,
  sent together and all cleared once saved. Tags are kept locally and sent by
  name: a tag created there shows with `new:<name>` as its id until the link
  is saved. On a duplicate (409) it loads the existing
  link from the `link_id` in `ApiError.body` and links to it
  (`linkLocation`: its view and category, `#link-<id>`); the card that matches
  the hash scrolls into view and is outlined. A bad URL (422) shows the
  API's message.
- **`PromoteDialog`**: suggested notes (`/suggestions`, unavailable without
  AI), keyword search with `/search/notes` (paged with More results) where
  notes without the `update` permission are disabled, a new note in a
  notebook with `create_notes` (every page of notebooks is loaded), and Copy
  as markdown (`lib/readingLinks.ts`). Promoting navigates to the note.

## Live collaboration

Other people on the same note, by polling
([backend](notesservice.md#live-updates-and-presence)). Code:
`api/presence.ts`, `hooks/useNotePresence.ts`, `hooks/useLiveNote.ts`,
`markdown/liveMerge.ts`, `markdown/cursors.ts`, `components/presence/`.

- **`useNotePresence`** gives the tab a `client_id`. It beats every
  `HEARTBEAT_MS` (10 s) while the page is visible, sends cursor moves
  (`editor.onSelectionChange`) at most every `CURSOR_THROTTLE_MS`, and
  leaves on unmount and `pagehide` with a `keepalive` request.
- **`useLiveNote`** polls `live` every `LIVE_POLL_MS` (2 s) with React
  Query, which pauses while the page is hidden. It hands nodes to the editor
  only when no save overlapped the request. `NoteEditor` keeps `saveEpoch`,
  which is odd while saving.
- **`planLiveMerge`** is pure. It turns the server nodes, the document, the
  registry and the snapshot into update, remove, insert and conflict
  operations. `applyLiveMerge` applies them in one transaction, outside the
  undo history, and keeps the registry and snapshot in step so merged blocks
  don't look edited. `NoteEditor` ignores the editor changes it causes
  (`applyingRemote`).
- **Conflicts** (`ConflictBar`) are blocks with unsaved edits that someone
  else changed or deleted. `executeSave` skips them, and a `<style>` rule
  outlines them. Keep mine moves the block to their version and saves the
  local text. Use theirs replaces it. Leaving the note with a conflict asks
  first.
- **Avatars** (`PresenceAvatars`): the first initial on a colour derived from
  the user id. They appear in the editor's toolbar (the top bar on mobile)
  and on `NoteList` rows, which poll the notebook's presence every 10 s.
  `RemoteCursors` draws each caret in `.note-body` with
  `prosemirrorView.coordsAtPos`, in the scroller's content coordinates.

## Theming

Both layouts support six themes: the neutral `light` and `dark`, plus four
color themes — `blossom` (pink + marine green, light base), `sand` (cream +
terracotta, light base), `ocean` (navy + cyan, dark base) and `twilight`
(violet + amber, dark base).

- **Preference** (`theme/theme.ts`): `'system'` or one of `THEMES`, stored in
  `localStorage` (`assistant.theme`; `'system'` clears the key). `'system'`
  follows `(prefers-color-scheme: dark)` and picks `light` or `dark`; an
  explicit choice wins. `colorSchemeOf(theme)` gives each theme's light/dark
  base.
- **Resolution** (`theme/ThemeContext.tsx`): `ThemeProvider` (outermost in
  `RootProviders`, so auth pages are themed too) subscribes to the OS color
  scheme via `matchMedia`, exposes `useTheme()` → `{ theme, colorScheme,
  preference, setPreference }` and mirrors the theme on
  `<html data-theme="…">`.
- **No flash**: an inline script in `index.html` applies the same rule
  before first paint; keep the two (including the theme list) in sync.
- **Styling**: every color in `index.css` is a CSS variable defined on
  `:root`. Dark-based themes share the `:root[data-theme="dark"]` block
  (which also sets `color-scheme`) and each theme then overrides its palette
  tokens under `:root[data-theme="<name>"]`. New styles must use the tokens,
  not literal colors. The header / mobile top bar stays dark in every theme
  (tinted by the color themes).
- **Adding a theme**: add it to `THEMES` and `COLOR_SCHEMES` in `theme.ts`,
  to the list in `index.html`, a label in `ThemeSwitcher.tsx`, and a token
  block in `index.css` (add dark-based ones to the shared dark selector).
- **Editor**: `BlockNoteView` receives `theme={colorScheme}`; its editor
  surface colors are mapped to the app tokens.
- **Controls**: `ThemeSwitcher.tsx` — a `<select aria-label="Theme">` in
  `DesktopHeader`, and `menuitemradio` entries in the mobile `⋯` menu (they
  keep the menu open).
- **Tests**: `setPrefersDark(dark)` in `test/matchMedia.ts` simulates the OS
  scheme. `test/setup.ts` installs an in-memory `localStorage` when the
  runtime's is unusable (Node ≥ 25 shadows jsdom's).

## Component Tree

```mermaid
graph TD
    Layout --> NotebookList
    Layout --> NoteList
    Layout --> NoteEditor

    NotebookList -- "React Query" --> API_Notebooks["api/notebooks"]
    NoteList -- "React Query" --> API_Notes["api/notes"]
    NoteEditor -- "React Query" --> API_Nodes["api/nodes"]
    NoteEditor --> BlockNoteView["BlockNoteView (WYSIWYG)"]
    NoteEditor --> ServerRegistry["ServerRegistry (ref)"]
    NoteEditor -- "save" --> Reconcile["reconcile.executeSave()"]
    Reconcile --> API_Nodes
```

### Layout

Top-level composition component (`components/Layout.tsx`). Reads `notebookId` and `noteId` from URL params. On desktop it renders a header plus three columns:
- **Sidebar** (`.sidebar`, 260px, 200px below 1024px): `NotebookList`, always visible.
- **Notes column** (`.notes-column`, 340px, 280px below 1024px): `NoteList`, shown when a notebook is selected.
- **Main area** (flex): `NoteEditor` when a note is selected; placeholder message otherwise.

A `«`/`»` button at the top of the notes column hides or shows the notebooks column while a notebook is open (`layout/useNotebooksHidden.ts`, remembered in `localStorage` as `assistant.notebooksHidden`). At `/notebooks` the column is always shown, and there is no toggle on mobile.

On mobile it shows one level at a time; see [Responsive layout](#responsive-layout).

### NotebookList

Lists the user's notebooks with create/delete support (`components/NotebookList.tsx`). Uses React Query to fetch and mutate notebooks. Clicking a notebook navigates to its notes route. The active notebook is highlighted based on the URL. Notebooks are sorted by the API with the ones the user last edited a note in first (then by name) and loaded page by page (see [Pagination](#pagination)). Every note mutation (save, title, create, delete, promote from the reading list) invalidates `['notebooks']`, so the edited notebook moves to the top.

It also opens `ImportDialog` (an "Import" button in its header on desktop, an "Import from Evernote" entry in the `⋯` menu on mobile). The dialog uploads an Evernote export zip with `XMLHttpRequest` for progress, runs the import, then shows the report with links to notes that were kept because the user edited them, and invalidates the notebooks and notes queries.

### NoteList

Lists notes within the selected notebook (`components/NoteList.tsx`). Same CRUD pattern as NotebookList. Returns `null` when no notebook is selected. Its heading is the notebook name (`['notebook', id]` query, shared with the mobile top bar title).

Notes are sorted most recently updated first by the API and loaded page by page (see [Pagination](#pagination)). Each row is a card: last-update date (`formatNoteDate`: "May 11", with the year when it isn't the current one), title, and a two-line clamp of `Note.preview` (a plain-text excerpt the API builds from the note's first blocks). Share/delete buttons appear on hover on desktop. After each save `NoteEditor` invalidates `['notes', notebookId]`, so the edited note moves to the top with a fresh preview.

Each row shows the caller's tags on the note as read-only chips under the title (at most three, then a `+N` chip whose tooltip lists the rest), from `Note.tags` in the list response.

### Note window

On desktop the editor toolbar has an **Open in new window** button (`lib/noteWindow.ts`). The click opens a blank popup named `note-<noteId>` right away, because popup blockers only allow `window.open` inside the click. Reopening the same note reuses that window. The editor then flushes pending edits. If the save works, it points the popup at `/notebooks/:notebookId/notes/:noteId/window` and moves the main window back to the note list, so the note isn't open for editing in two places. If the save fails, it closes the popup and stays put.

`NoteWindow` (`pages/NoteWindow.tsx`) renders `<NoteEditor standalone />` (no pop-out button) under a slim title bar, or `MobileTopBar` without a back link in mobile mode, and sets `document.title` to the note title. It sits under `ProtectedLayout`, so it shares the main window's cookie session.

### Pagination

`NotebookList` and `NoteList` use `useInfiniteQuery` over the offset-paginated list endpoints, `PAGE_SIZE` (50, `api/pagination.ts`) items per request; `nextPageOffset` stops when a page comes back short. The query keys stay `['notebooks']` and `['notes', notebookId]`, so existing invalidations refetch every loaded page.

Infinite scroll (`hooks/useInfiniteScroll.ts`) watches a sentinel `<li>` at the end of the list with an `IntersectionObserver` (200px margin). The sentinel is rendered only while there is a next page and none is loading: every fetch remounts it, and a sentinel that is still visible (a list shorter than the screen) fires again right away. Tests drive it with the fake in `test/intersectionObserver.ts`.

Both lists gate share/delete actions on the item's `permissions`, open `ShareDialog` to manage entitlements, and ask for confirmation (`ConfirmDialog`) before deleting.

### NoteEditor

The main editing surface (`components/NoteEditor.tsx`). Uses BlockNote (`useCreateBlockNote`) to create a WYSIWYG block editor that replaces the old textarea. Key responsibilities:

1. **Load**: Fetches `NoteNode[]` from the server via React Query. Calls `buildBlocksFromNodes()` to convert server nodes into BlockNote blocks and populate `ServerRegistry`. Calls `editor.replaceBlocks()` to set the document, then snapshots the initial serialized state.
2. **Edit**: The `BlockNoteView` component provides a rich WYSIWYG editing experience with a built-in formatting toolbar (bold, italic, headings, lists, code, tables, text colors, etc.). Changes are tracked via `editor.onChange()` to set the dirty flag.
3. **Auto-save**: there is no Save button. `useAutoSave` (`hooks/`) starts a timer on the first edit after a save and, after `VITE_AUTOSAVE_SECONDS` (default 5), calls `executeSave()` once for everything edited in that window. Edits made while a save is in flight are saved in the next window. A failed save keeps the edits dirty and retries on the next edit; a 409 conflict stops auto-saving until the note is reloaded. After a save the `['nodes', …]` query is only marked stale (`refetchType: 'none'`): refetching would replace the blocks under the cursor. The save state (`Saved` / `Unsaved changes` / `Saving…` / `Not saved`) shows in the bottom bar (desktop) or the top bar (mobile); it is hidden on read-only notes.
4. **Toolbar and attachments**: `MarkdownToolbar` applies block types/styles, indents/unindents list items (`nestBlock`/`unnestBlock`, same as Tab/Shift+Tab; the nested item is saved inside its parent block's markdown) and uploads files as attachment nodes, listed by `AttachmentList` below the body.
5. **Tags**: `TagEditor` (between the toolbar and the body, both layouts) shows the caller's tags on the note as removable chips and an "Add tag" combobox. Suggestions come from `GET /tag` (query key `['tags']`), filtered case-insensitively and excluding tags already on the note; an unmatched name offers `Create "<name>"`, which tags the note by name so the backend creates the tag. Arrow keys/Enter/Escape drive the list. Tagging needs only `view_note`, so it works on read-only notes. On success it writes the returned tags into the `['note', nb, note]` cache and invalidates `['notes', nb]` (and `['tags']` after a create). Tags are saved immediately, independent of auto-save.
6. **Unsaved-changes guard**: `useUnsavedChangesGuard(isDirty, flush)` (`hooks/`) uses `useBlocker` to intercept pathname-changing navigations (links, the mobile back arrow, browser back/swipe) while edits are pending. It saves them first (`flush`) and proceeds; only if that save fails does it ask "Discard unsaved changes?". It also registers a `beforeunload` prompt while dirty. Query-string-only changes (e.g. `?layout=`) are not blocked.

7. **Title**: `NoteTitle` shows the note's `title` at the top of the text, inside the same scrolling `.note-body` as `BlockNoteView`, as an `<h2>` wrapping an auto-growing `<textarea>` styled like BlockNote's level-2 heading (`## ` in TUI mode). It is not a block of the document: it has its own `useAutoSave`, which sends `PATCH /notebook/{nb}/note/{note}` with the trimmed title, writes the response into `['note', nb, note]` and invalidates `['notes', nb]` so the note moves to the top. While the user types, each change is also written into the cached note list `['notes', nb]`, so the left column follows the title before any save; Escape puts the saved title back. Its dirty, saving and error states join the text's in the save state, the unsaved-changes guard and "Open in new window". Enter saves and moves the cursor to the start of the text; a pasted line break becomes a space; Escape drops the unsaved title; leaving the field saves. Read-only without `update`. Titles are capped at 500 characters, like the column and `NoteUpdate`.

8. **Opened from search**: `?node=<server node id>` scrolls to the block the registry maps to that node (`ServerRegistry.blockIdForNode`, found in the DOM by BlockNote's `data-id`) and flashes it with the `search-hit` class for 1.5s. The param is then removed with a `replace` navigation, so a reload doesn't scroll again. If the node is gone, the note simply opens at the top.

Holds a `ServerRegistry` and a block snapshot in refs that persist across renders. Save state (`isDirty`, `saving`, `error`) comes from `useAutoSave`; only where the controls render differs between layouts.

### Search

- `SearchBox` is a search-role form. Submitting a non-blank query navigates to `/search?q=…`.
  - **Desktop**: the box sits in `DesktopHeader` and shows the current query on the search page.
  - **Mobile**: `MobileTopBar` has a search button linking to `/search`. `SearchPage` then renders a full-screen view with its own autofocused `SearchBox`; `hideSearch` hides the button there.
- `SearchResults` is shared by both layouts. It pages through `GET /search/notes` with `useInfiniteQuery` (key `['search', q]`, 20 per page, "Load more").
- Each result shows:
  - the highlighted title, linking to the note at its first snippet's block
  - the notebook name and the tag chips (`NoteTags` from `NoteList`)
  - up to 3 snippets, each linking to `?node=<its block>`
- Highlights are rendered from API segments as `<mark>` text nodes, never as HTML.
- The empty state, unknown-tag messages and a syntax hint (when there is no query) are text lines.

### Ask AI

The agent and its API are in [`ask.md`](ask.md).

- `useAskEnabled()` reads `GET /ask/status` once (key `['ask', 'status']`). The "Ask AI" link in `DesktopHeader`, the mobile `⋯` menu and the TUI File menu only appear when it is true; `AskPage` says the feature is unavailable otherwise.
- `AskPage` keeps the open thread in the URL (`?thread=<id>`; `thread=new`, or no parameter on desktop, is a new chat).
  - **Desktop**: `DesktopHeader` above `AskThreadList` (sidebar: New chat, threads most recent first, delete with confirmation) and `AskConversation`.
  - **Mobile**: `/ask` is the thread list; with `?thread=` the conversation is full screen and Back returns to the list.
  - **TUI**: the desktop page (File > Ask AI… navigates to it).
- `AskConversation` shows the stored messages (`['ask', 'thread', id]`) and a question box (Enter sends, Shift+Enter is a newline). A new chat creates its thread on the first question and moves the URL to it once the answer is complete.
- Answers stream from `streamAnswer()` (`api/ask.ts`), which POSTs with `fetch` and parses the server-sent events (`parseSse`). While answering, the page shows the text so far and the running tool ("Searching your notes…", "Reading a note…"); an `error` event is shown in place of the answer. When done, the exchange is written into the query cache, then refetched.
- Answers are markdown shown as plain text (`white-space: pre-wrap`). Sources are links to the notes (`/notebooks/:notebookId/notes/:noteId`).

## Markdown Engine

The `src/markdown/` module is the core data layer of the editor. Three files work together to bridge BlockNote's document model with the server's node-per-block API.

### ServerRegistry (`markdown/serverRegistry.ts`)

A side table that maps **BlockNote block IDs → server node state** (`nodeId`, `version`, `nodeType`). This is the block identity invariant: every BlockNote block that has a corresponding server node is registered here.

Key operations:
- `set(blockId, state)` — registers a block's server identity on load or after create.
- `get(blockId)` — looks up server state for a given block.
- `markDeleted(blockId)` — moves the block's server node ID to the deleted queue.
- `consumeDeletedIds()` — drains the deleted queue (used by the reconciler before DELETE calls).
- `updateVersion(blockId, version)` — updates the version after a successful PATCH.
- `blockIdForNode(nodeId)` — reverse lookup, used to scroll to a search hit.
- `clear()` — resets the registry on note change.

### Mapper (`markdown/mapper.ts`)

Converts `NoteNode[]` from the API into BlockNote blocks and populates the `ServerRegistry`.

- `buildBlocksFromNodes(nodes, editor, registry)` — for each server node, calls `editor.tryParseMarkdownToBlocks(node.payload)` to parse markdown into block(s). The first parsed block is the primary block and gets registered against the server node ID. If a node payload parses into multiple blocks, extra blocks are appended but are flagged for creation on the next save.
- `buildSnapshot(blocks, editor)` — serializes the current block array into a `Map<blockId, string>` used by the reconciler to detect content changes.

### Reconcile (`markdown/reconcile.ts`)

The sync engine that persists changes to the server. `executeSave()` runs these phases:

1. **Detect deleted blocks** — blocks present in the previous snapshot but absent from `editor.document` are marked deleted in the registry.
2. **Delete server nodes** — drains `registry.consumeDeletedIds()` and issues `DELETE` calls.
3. **Create / migrate / update blocks** — iterates `editor.document` in order:
   - New blocks (no registry entry): `CREATE` with `afterNodeId`/`beforeNodeId` positional hints.
   - Legacy `text` nodes: delete old node, re-create as `markdown`.
   - Changed blocks (registry entry exists, content differs from snapshot): `PATCH` with `expected_version`.
4. **Return new snapshot** — serialized state of the saved document, used as the baseline for the next save.

## API Layer

All API modules live in `src/api/` and use a shared `apiFetch()` wrapper (`api/client.ts`) that:
- Reads `VITE_API_BASE_URL` (defaults to `http://localhost:8000`)
- Sets `Content-Type: application/json` when there is a body and sends cookies (`credentials: 'include'`)
- Throws `ApiError` (with HTTP status) on non-OK responses

Modules: `auth.ts`, `users.ts`, `notebooks.ts`, `notes.ts`, `nodes.ts`, `files.ts`, `invites.ts`, `imports.ts`, `tags.ts`, `search.ts`, `ask.ts`. `ask.ts` also reads the streamed answers with `fetch` directly (`streamAnswer`), since `apiFetch` only handles JSON responses.

## Data Flow Summary

```
Load:  NoteNode[] --> buildBlocksFromNodes() --> editor.replaceBlocks() --> BlockNoteView
                  ↳ ServerRegistry populated   ↳ snapshot captured

Edit:  User types / formats --> BlockNote internal state --> editor.onChange → isDirty=true

Save:  executeSave() --> diff snapshot vs editor.document
                     --> DELETE/CREATE/PATCH API calls
                     --> registry updated, new snapshot returned
```
