# MyDesk system and UI design

**Task** DESIGN-001  
**Submission deadline** 2026-12-30  
**Status** Architecture and stack approved. UI and technical details ready for owner review.

MyDesk is a single-user Windows desktop application. The release prioritizes the 16 P0 requirements, offline operation, and reliable local saves. Windows 10 22H2 x64 is the first verification target because it matches the development machine. Qt also supports Windows 11 x64, which can be verified separately if a machine is available. [Approved requirements](REQUIREMENTS.md) · [Qt for Windows](https://doc.qt.io/qt-6.12/windows.html)

## 1. Stack and module boundaries

| Component | Choice and rationale |
| --- | --- |
| Desktop application | CPython 3.14 x64 and PySide6 6.12 with Qt Widgets. Qt supplies a main window, forms, a calendar, and keyboard-accessible controls. |
| Storage | Python's `sqlite3` with parameterized SQL and transactions. The small schema can be maintained directly in SQL. |
| Notebook editing | `QTextEdit` with a white page, a compact formatting toolbar and notebook-local images. |
| PDF reading | `QPdfDocument` validates and loads PDFs. `QPdfView` displays pages inside the application. |
| Audio playback | `QMediaPlayer` and `QAudioOutput` handle local playback, pause, and volume. Qt's FFmpeg backend and required libraries travel with the bundle. |
| Distribution and tests | Build a Windows x64 folder with PyInstaller `--onedir` and distribute it as a ZIP. Use `unittest` for Python logic and persistence and manual checks for Qt UI and packaged playback. |

[Python on Windows](https://docs.python.org/3.14/using/windows.html) · [SQLite in Python](https://docs.python.org/3.14/library/sqlite3.html) · [Notebook editor](https://doc.qt.io/qt-6.12/qtextedit.html) · [Qt PDF viewer](https://doc.qt.io/qtforpython-6/PySide6/QtPdfWidgets/QPdfView.html) · [Qt Multimedia](https://doc.qt.io/qt-6/qtmultimedia-index.html) · [PyInstaller packaging](https://pyinstaller.org/en/stable/operating-mode.html)

The main window hosts four feature views. Each feature owns its UI and workflows and calls shared storage functions where needed. The storage module opens the database, manages schema versions, and resolves local data paths. Views map validation and storage errors to useful messages. The focus timer is plain Python and can be tested without launching Qt.

| Module | Responsibility and requirement coverage |
| --- | --- |
| Workspace | Open each feature from the desk and keep navigation available in feature views (`SYS-01`). Show focus completion even when the user is in another view. |
| Memos and Schedule | Manage text and scheduled memos. Read calendar markers and the selected day's entries from the same memo records (`MEM-01`–`MEM-03`). |
| Notebooks | Show individually named notebooks, manage their titles, and save or delete their content (`NOT-01`–`NOT-05`). |
| Documents | Own import and removal workflows, collections, first-page previews and the in-app PDF reader (`DOC-01`–`DOC-04`). |
| Focus | Validate positive study and break durations, run the countdown, signal completion once, and let the user start the next session. Manage audio independently of the countdown (`FOC-01`–`FOC-04`). |
| Shared storage | Serve saved records on startup, commit changes before reporting success, and give features a consistent way to handle read and write failures (`SYS-02`, `SYS-03`). |

The focus module keeps its session state in memory while the application is open. `FocusTimer` uses a monotonic deadline in nanoseconds. A Qt timer samples the remaining time every 200 ms, so a delayed update catches up on the next sample. The display rounds up to whole seconds. Pausing preserves the exact remaining time, and resuming sets a new deadline. Reset restores the configured duration for the current phase.

## 2. Workspace design and wireframes

The Desk uses an oak surface with original Qt illustrations for Documents and Focus. The upper-right stack shows up to four notebooks, with the most recently opened cover on top. Unopened notebooks follow in descending ID order. The left column and top row each receive six of ten layout shares, giving up to four of today’s memos a larger two-by-two area in the upper-left. Qt draws the wood grain, paper shadows, and folded corners locally at the current window size.

MyDesk registers the bundled Nunito Sans variable font through QFontDatabase at startup. Interface text uses 10 pt regular, buttons use semibold and headings use 12 pt semibold. The Desk title and countdown use bold. Memo previews use 9 or 11 pt and the editor uses 13 pt. Notebook covers use 9 or 10 pt semibold. The UI prefers Windows CJK fallback fonts according to the system locale. Notebook documents retain their own typography and the PDF reader renders the original pages. [Nunito Sans](https://github.com/google/fonts/tree/main/ofl/nunitosans) · [Font license](mydesk/assets/fonts/OFL.txt)

The workspace uses dark ink on ivory for reading and teal for primary actions and the active navigation button. A visible border identifies keyboard focus. Muted gray distinguishes disabled controls, and rust identifies destructive actions. The shared stylesheet in `mydesk/theme.py` applies to the workspace. The Desk and shelf use the same Qt cover drawing. Long titles have a full-title tooltip.

The default window is 900 × 580 logical pixels, with a minimum of 680 × 450. Editors, lists, and the PDF reader expand with the window. The Focus completion banner stays above the active page. Bracketed labels in the wireframes show controls.

### Main workspace

```text
+----------------------------------------------------------------+
|                             MyDesk                             |
|                                                                |
|  +------------------------+   +-----------------------------+  |
|  | [Note]  [Note]         |   | Overlapping covers          |  |
|  | [Note]  [Note]         |   | [View all notebooks]        |  |
|  | [View all · 7]         |   |                             |  |
|  +------------------------+   +-----------------------------+  |
|                                                                |
|  +------------------------+   +-----------------------------+  |
|  | Document folders       |   | Desk timer                  |  |
|  | [All (8)] [Course (3)] |   | [Focus]                     |  |
|  +------------------------+   +-----------------------------+  |
+----------------------------------------------------------------+
```

Tab moves between the Desk buttons. Space opens a focused note or module. Selecting a note opens its editor directly. Selecting the surrounding area opens the board. When more than four memos match today, View all shows today’s count and opens the complete board. The Desk uses shortened previews when space is limited.

The Desk reads active memos for the current local date and applies the board’s ordering before selecting the first four. While visible, it checks every 30 seconds for a date change or a shift in event priority. Returning to the Desk refreshes it immediately. A check that finds the same notes in the same order leaves their widgets in place. Rollover changes the preview only. Past, future and undated notes remain accessible through the board.

The Desk presents a horizontally scrollable strip of physical folders. All comes first, followed by every named collection, including empty ones. Unassigned documents count toward All and appear in the library’s Unfiled filter. Each folder shows its active count and up to five paper sheets. A grouped SQLite count excludes pending removals. The strip refreshes after library changes and on return to the Desk. It never opens PDFs or renders previews. Keyboard focus scrolls the selected folder into view. Activating it opens that collection and clears the previous search.

### Memos and Schedule

```text
+----------------------------------------------------------------+
| [Desk] [Memos and Schedule] [Notebooks] [Documents] [Focus]    |
| [Calendar] [All] [Today] [Tomorrow] [Undated]       [Bin icon] |
|                                                                |
|   Review notes     Lab meeting       Read chapter 4            |
|                    30 Dec 14:30                                |
|                                                                |
|                         [Clear Expired Memos (2)] [Create Memo] |
+----------------------------------------------------------------+
```

The memo module opens directly on the board. All includes undated notes. Today, Tomorrow and a selected calendar day filter by intended date. Undated shows notes with no known date. The board and editor mark dates with active memos in bold.

On each refresh, SQLite supplies all active records matching the filter. The board shows each ID once in a scrollable grid. Timed notes appear first with a clock and time, ordered by absolute distance from the current local time. Overdue events stay visible. Equal distances favor the earlier event, then the higher ID. Untimed notes follow in descending ID order. Editing preserves their creation order. Only the Desk preview limits the display to four notes.

Create Memo and editing use a floating sticky note inside the main window. The workspace stays visible behind a dim layer and temporarily ignores input. The editor keeps its draft during resizing. Color choices sit above the text, with the date, optional event time and actions below. Escape, Cancel and window close use the same discard check. Validation or storage errors keep the editor open. The focus timer and audio continue while the overlay is active.

New notes default to Today. Saving keeps the selected filter and reveals the saved note when it matches. For a note outside the filter, View Memo selects its date and focuses its ID on request. The board reuses unchanged widgets by ID. After Qt lays out an insertion, displaced notes move to their new positions over 180 ms. A new operation, resize or navigation finishes the motion before the next layout.

The editor uses Qt grapheme and line boundaries to measure text against the available width. Whole words move to the next line when needed. An English word wider than a full line can split at a grapheme boundary with a painted hyphen. Chinese text wraps at natural boundaries. The provisional limit is 40 visible characters per line and seven lines for new memos. Explicit blank lines count. Visible hyphens and soft wraps stay out of stored text. Overflow remains editable. Existing long memos retain their full editor. Previews may show an ellipsis when space is limited.

**Paper corner.** Hovering over a note on the Desk or board lifts its lower-right corner. Press and release inside the corner to move the saved memo to the rubbish bin. The corner has a tooltip, an accessible name and a distinct focus outline. Tab moves from the note to its corner. Space activates the focused control. The editor's Delete action uses the same removal operation after confirmation.

After a successful removal, Qt paints a mouse-transparent snapshot. A diagonal fold moves from the lower-right corner to the upper-left over 260 ms. The surface ignores repeated removal requests during the animation. A failed write leaves the note visible and starts no animation.

**Clear Expired Memos.** The board footer counts active memos with an effective intended date before the current local day, across all filters. The board refreshes the count on changes and checks for local date rollover during the existing minute timer. The confirmation gives the cutoff, count and 14-day restoration period. SQLite takes a write lock and compares the exact eligible IDs and date with the confirmed set. A changed set requires renewed consent. One update sets a shared removal timestamp for the entire set. An error rolls back all changes. The board, calendar, Desk and bin refresh after commit. The selected filter stays in place.

**Rubbish bin.** The upper-right bin icon opens a side panel. Close or Escape returns to the same board filter and scroll position. Removed notes disappear from the Desk, board, date filters and calendar markers. The bin shows the local expiry date and time. Restore returns the same row with its original content, color, intended date, posting date and event time.

Both libraries use a shared collection sidebar. The plus icon creates a collection. Right-click or press Shift+F10 on a focused named collection to rename it or request confirmed deletion. The menu captures the collection ID when it opens. All and Unfiled are virtual views with no management menu.

### Notebooks

```text
+----------------------------------------------------------------+
| [Desk] [Memos and Schedule] [Notebooks] [Documents] [Focus]    |
|----------------------------------------------------------------|
| Collections   [+] | All                              [New book] |
| All               |                                            |
| Computer Science  | [Algorithms]  [Databases]  [Networks]      |
| Research          | [Reading log] [Project journal]            |
|                   |                                            |
|                   |                                            |
|                   |                                            |
+----------------------------------------------------------------+

+----------------------------------------------------------------+
| [←] [Sidebar icon]  Algorithms                                 |
| [Style] [B] [I] [U] [Lists] [Image]                           |
|                                                                |
| White paper editor                                             |
|                                                                |
| Unsaved changes                                         [Save] |
+----------------------------------------------------------------+
```

The module opens on All, a permanent virtual collection showing every notebook. Selecting a named collection filters the shelf. New notebooks inherit the selected collection, or start without a collection in All. Names are trimmed and must be nonempty. All is reserved. Each notebook can belong to one collection. Right-click a cover or press Shift+F10 on a focused cover to change its color, rename it, move it, export it or delete it. The library header also offers Move to Collection. No collection clears the assignment. A successful move updates the shelf and sidebar without reloading the draft.

Selecting a cover opens a dedicated editor. The sidebar icon toggles the notebook list for switching by ID. The back arrow restores the previous filter and scroll position, limited to the available range if the collection has shrunk. Returning to the library uses the same draft check as switching notebooks. Canceling or failing to save leaves the current draft open.

Each cover has its own notebook ID. Click an exposed title on the Desk or focus it and press Space to open that notebook. View all notebooks opens the full shelf, which wraps covers into rows and scrolls vertically. Returning to the Desk reloads the stack. A successful open records the next sequence number after the editor has loaded the page. Canceling navigation or failing to load a notebook leaves the order intact. A new notebook, rename, color change or deletion appears there on return.

The shelf highlights the selected cover. Cover color offers six presets and a custom Qt color picker. The title uses black or white ink based on the cover’s brightness. Saving a color updates only the chosen ID’s color field. The editor keeps any unsaved draft. Switching notebooks, leaving the view, or closing the app with edits prompts for Save, Discard, or Cancel. A failed save keeps the draft open. Delete prompts for confirmation with the notebook title.

### Documents

```text
+----------------------------------------------------------------+
| Collections  [+] | [Search by title]              [Import PDF] |
| All              |                                             |
| Unfiled          | [First page]   [First page]   [First page]  |
| Computer science |  Algorithms     Databases      Calculus     |
|                  |                                             |
|                  |                                             |
+----------------------------------------------------------------+

+----------------------------------------------------------------+
| [←] Algorithms       [Previous] [1] of 8 [Next]  [−] [+] [Fit] |
|                                                                |
|                           PDF page                             |
|                                                                |
+----------------------------------------------------------------+
```

The library sorts documents by title and ID. All is a virtual view of every record, including pending removals. Unfiled shows documents with a null collection ID. Title search combines with the selected collection. Users can create, rename and delete named collections. Names are trimmed and must be nonempty and unique. All, Unfiled and Uncategorized are reserved. Confirmed deletion clears assignments and leaves every PDF available in All and Unfiled.

Right-click or press Shift+F10 on a focused cover to rename it, move it to a collection, choose No collection or remove it. Document changes match both the ID and managed path. Import assigns the selected named collection in the same transaction as the new record. Import from All or Unfiled leaves the document unfiled. The new cover is selected and the search clears.

A single background task renders page one for a visible cover. The task opens a separate Qt PDF document, closes the file before publishing its image, and never prompts for a password. Missing, damaged or protected files use a generic cover. A memory cache holds 96 previews or enough to fill a larger viewport. Its keys include the record ID, managed path, file identity, size and modification time. A late result can only match a cover with the same key. No thumbnail files are written.

Click a cover or activate it with the keyboard to open the reader. The reader starts on page one and uses the full module area. The page number field, Previous and Next navigate within the document. Zoom starts from the displayed size, and Fit restores the full-page view. The back arrow releases the PDF and returns to the library with the previous collection, search and scroll position. Schema v11 stores no reading history. [Qt PDF document API](https://doc.qt.io/qtforpython-6/PySide6/QtPdf/QPdfDocument.html)

### Focus

```text
+----------------------------------------------------------------+
| [Desk] [Memos and Schedule] [Notebooks] [Documents] [Focus]    |
|----------------------------------------------------------------|
|                       [Silent] [Music]                         |
|                        Break session                           |
|                            04:52                               |
|          [Pause] [Reset] [Skip Break] [Restart Cycle]          |
|              Study [25] min      Break [5] min                 |
|                                                                |
|  Piano · Aria  [Prev] [Play] [Next] [Repeat] [Volume] [List]   |
+----------------------------------------------------------------+
```

Study and break durations default to 25 and 5 minutes. Both accept whole minutes from 1 to 1,440. Invalid input disables Start and displays the allowed range. Running and paused sessions keep their original settings.

Reset restores the current phase. Skip Break appears during running and paused breaks. It and Restart Cycle cancel the active deadline, clear the completion banner and return to the full configured study duration in Ready. Starting again requires an explicit action. A late timer refresh ignores a canceled session. Reset checks for expiry first, so a deadline reached before a delayed refresh still generates one completion notice.

The same Focus view remains active across navigation. A natural completion shows a single banner with Start break or Start study and Dismiss. Dismissing leaves the next-session action available in Focus.

Silent is the default. It stops playback, closes the playlist and hides the player. Music restores the selection and volume. Starting a new study or break session starts the selected track if playback is idle. The completion banner uses the same rule. Music already playing continues uninterrupted. Resuming a paused timer preserves manual audio pauses. Switching to Music mid-session waits for Play or the next session. The timer starts before playback and keeps running if audio fails.

The single-row player shows the track title, Previous, Play or Pause, Next, Repeat, volume and a playlist icon. The playback icon has a tooltip and accessible name for Play, Pause or Resume. Long titles have a full-text tooltip. The playlist opens as a scrollable popup so it does not move the countdown. Add tracks accepts multiple local files. Numbered entries store their individual paths, with the full path available on hover. The playlist lasts for the current application session.

Selecting an entry loads it. Double-click or Enter plays it. Previous and Next continue playback only if the user was already playing music. Repeat loops the current track by default. With Repeat off, a natural end advances to the next track and the last track stops. The player checks the current media status and active playback request before advancing. Silent clears that request before stopping the player, so a delayed event cannot restart music. Closing MyDesk releases the media source.

Source runs offer Piano · Aria when the private file `.local-data/piano-aria.mp3` is present. The archive and private file are Git-ignored and excluded from release resources. Packaged builds start with an empty playlist. No database changes are needed.

## 3. Local storage and notebook evolution

Use `%LOCALAPPDATA%\MyDesk` for user data so a new application bundle can use the existing data directory. The app stores documents as managed files under `documents/` and structured records in `mydesk.sqlite3`.

| Table | Fields |
| --- | --- |
| `memos` | `id INTEGER PRIMARY KEY AUTOINCREMENT`, `body`, nullable `scheduled_at`, `color`, nullable `posted_on`, nullable `removed_at`, nullable `intended_on`. Store local event times as `YYYY-MM-DDTHH:MM:SS` and both dates as `YYYY-MM-DD`. |
| `notebooks` | `id INTEGER PRIMARY KEY AUTOINCREMENT`, `title`, `body`, `cover_color`, `content_format` as SQLite text, plus nullable `collection_id` and `last_opened_order`. The format is `plain` or `html`. Cover colors use `#RRGGBB` and default to `#48776F`. Trim titles and reject blank names. A new notebook starts with an empty body. |
| `notebook_collections` | `id INTEGER PRIMARY KEY AUTOINCREMENT`, `name TEXT NOT NULL COLLATE NOCASE UNIQUE`. All is a virtual filter. |
| `notebook_images` | `notebook_id`, `image_id`, `media_type`, `data BLOB`. The notebook and image IDs form the primary key. Deleting a notebook cascades to its own image rows. |
| `document_collections` | Non-reusable `id` and unique `name`. All and Unfiled are virtual. |
| `documents` | `id`, `title`, legacy `category`, unique `relative_path`, `pending_delete` and nullable `collection_id`. The collection ID determines current membership. |

Track the database schema using SQLite's `user_version`. If the application sees a newer schema than it supports, stop before opening it for writes and explain that a newer MyDesk version is required. Confirm destructive actions in the feature UI. [SQLite schema version setting](https://www.sqlite.org/pragma.html#pragma_user_version)

### Schema v11 and record identity

Fresh databases start at version 11. SQLite assigns new IDs independently for memos and notebooks. Version 2 introduced non-reusable memo IDs and version 3 extends that protection to notebooks. An edit, rename, cover change or deletion targeting a removed ID reports that the item is no longer available, even if a replacement has identical content. [SQLite AUTOINCREMENT](https://www.sqlite.org/autoinc.html)

For a v1–v10 database, close all older MyDesk instances before starting the upgrade. Startup checks for other Qt windows titled MyDesk before and after asking the user to confirm closure. The user must also close any instances outside the current desktop session. Canceling stops the upgrade.

Under a SQLite write lock, MyDesk creates one backup in the data folder with a unique `mydesk-v<version>-*.sqlite3` name. It reopens the backup, checks its integrity and version, and compares its schema and rows with the source before changing the schema.

- **v1 to v6** rebuilds both memo and notebook tables with non-reusable IDs before adding memo metadata.
- **v2 to v6** rebuilds notebooks and retains the existing memo ID counter before adding memo metadata.
- **v3 to v6** adds the memo columns in place, preserving both ID counters and unrelated tables.
- **v4 to v6** adds `removed_at` and `intended_on`. All existing memos remain active.
- **v5 to v6** adds only nullable `intended_on`. Active and removed records retain their existing fields.
- **v6 to v7** adds `cover_color` to notebooks with a default teal cover. The same step follows the earlier upgrades for v1–v5. Existing notebook IDs, titles and bodies stay intact.
- **v7 to v8** adds `content_format` with default `plain` and creates `notebook_images`. Older upgrades also finish with this step. Existing text and cover colors stay intact.
- **v8 to v9** creates `notebook_collections` and adds a nullable notebook foreign key with `ON DELETE SET NULL`. Existing notebooks start in All. Deleting a collection clears its members’ collection IDs and preserves their content, covers and images.
- **v9 to v10** adds nullable `last_opened_order` to notebooks. Existing rows start with a null sequence. SQLite assigns the next sequence in one update after an open succeeds. The Desk, All and each collection sort by descending sequence and then descending ID. Unopened notebooks follow opened ones, newest ID first.

- **v10 to v11** creates `document_collections` and adds a nullable foreign key with `ON DELETE SET NULL`. Uncategorized becomes Unfiled. Each distinct legacy category receives its own collection. Reserved or colliding names get a suffix, such as All (category). The original category text stays in place for verification. Document IDs, paths, pending flags and managed files are preserved.

The effective date comes from the event date when present, then `intended_on`, then `posted_on`. The migration leaves the new column null for legacy rows. This lets an older timed memo appear on its event day, a posted memo on its posting day and a memo with no known date under Undated. The board and calendar use the same rule.

When upgrading from v1–v3, existing memos receive the default butter paper color and a null posting date. Neither the event time nor the migration date establishes when a memo was posted. New rows receive the local date at creation. Updates preserve that date, including an unknown date. The allowed colors are butter, sage, peach, and sky.

All steps and the version update commit in one transaction. A failure rolls back the entire upgrade. Later v11 launches skip the migration and backup.

A null `removed_at` identifies an active memo. Removal sets the UTC timestamp in microseconds since the Unix epoch only if the record is active. Repeated removal cannot extend the retention period. Restore matches both ID and removal timestamp, and checks the deadline inside the write transaction. Only removed memos at least 14 × 24 hours old qualify for permanent deletion. MyDesk checks at startup and every minute while running. If it is closed at expiry, cleanup takes place at the next launch. The bin stops offering restoration at the deadline.

The editor checks the visible date and time text for unsaved changes. Save validates `YYYY-MM-DD` and 24-hour `HH:mm`. Changing the date keeps the existing time down to the second. Changing the displayed time saves the new minute with zero seconds. Clearing Event time removes the timestamp and retains the intended day. A single update saves the body, color, intended day and optional time while preserving the posting date.

### Notebook editing and inline images

The shelf loads IDs, titles and colors. The editor displays a white page with a compact toolbar for normal paragraphs, two heading levels, bold, italic, underline, bullets, numbering and image insertion. Opening a plain notebook uses `setPlainText()` so HTML-like strings remain literal. The first saved formatting change or image insertion stores Qt HTML and the `html` format flag. Pasting inserts plain text.

The Image action reads a local PNG or JPEG into memory. The original file stays untouched. The size limit is 10 MiB per image. The editor checks the image header before decoding and verifies the decoded dimensions. Each side can be at most 8192 pixels, with up to 16 million pixels in total. The displayed copy scales down to the page width with its aspect ratio intact. Resizing updates the layout without editing the document.

The HTML refers to images by generated `mydesk-image:` IDs. The editor registers only the open notebook’s validated image data in the Qt document. Its resource loader declines every other request, including file paths and remote URLs. Missing or invalid references cause a load error before the current draft is replaced.

The notebook body and images load from one SQLite snapshot. Save updates the body and format, then replaces the notebook’s image rows with the images referenced by the draft. These steps share one transaction. If a write fails, SQLite rolls it back and the draft stays available for retry. The unsaved indicator clears after success. The editor retains image data in memory for undo while the notebook is open.

SQLite foreign keys are enabled on each connection. Confirmed deletion removes only the selected notebook and its image rows. The existing database backup includes image data.

[Qt rich-text editor](https://doc.qt.io/qt-6.12/qtextedit.html) · [Supported HTML subset](https://doc.qt.io/QT-6/richtext-html-subset.html) · [Qt document resources](https://doc.qt.io/qtforpython-6/PySide6/QtGui/QTextDocument.html)

### Notebook export

Export as reads the last saved body and images in one SQLite snapshot by notebook ID. It builds a separate document with the same restricted image loader as the editor. Export leaves the editor, unsaved draft and recent-use sequence untouched. MyDesk checks the final filename after adding the chosen extension and asks before replacing an existing file. It renders the output in memory, writes and flushes a temporary file beside the destination, then publishes it in one filesystem operation. On Windows, an unconfirmed rename fails if another file appears at that path. Write and publish failures trigger temporary file cleanup and an error message.

- **TXT** writes UTF-8. Plain notebooks retain literal text and line endings. Rich notebooks use text list markers and `[Image]` placeholders.
- **PDF** uses Qt's paginated document layout on A4 with 15 mm margins. Images scale proportionally to fit the printable page. The page width determines wrapping.
- **DOCX** uses python-docx to create editable paragraphs, heading and list styles, bold, italic, underline and inline PNG images. Word controls fonts, spacing, list numbering, wrapping and page breaks. List numbering may continue across separate lists. The exported document title is limited to 255 characters in Word metadata. The stored notebook title remains intact.

The Windows bundle includes python-docx 1.2.0, lxml 6.2.1 and typing-extensions 4.15.0. Use PyInstaller's `--collect-data docx` to include the default Word template and XML resources. [python-docx](https://python-docx.readthedocs.io/en/latest/) · [PyInstaller options](https://pyinstaller.org/en/stable/usage.html)

## 4. PDF file and database error handling

SQLite and the filesystem commit changes separately. Order the operations so an active document record always has a complete managed file at the point the app reports success. The Documents module owns this sequence. File operations apply only to generated paths resolved inside MyDesk's managed documents directory.

**Import.** Use the existing documents table. Acquire a SQLite write lock with `BEGIN IMMEDIATE` before creating any files. Generate a lowercase hexadecimal UUID and create `.mydesk-<uuid>.import` and `.mydesk-<uuid>.part` exclusively. Read the volume and file IDs from the open staging file using `os.fstat`. Write and flush the marker before copying any bytes. The marker contains a single ASCII line, `v1:<uuid>:<volume ID>:<file ID>`, ending in a newline. Both IDs are positive decimal integers.

Flush the copy, validate it with Qt PDF, and close the reader and its explicit `QFile` handle. Rename the copy to `<uuid>.pdf` in the same directory. Windows preserves the file identity across this rename and refuses to overwrite an existing destination. Insert the metadata, commit, then verify and remove the marker. The original stays at its source location.

**Import recovery.** After a failed operation or on startup, take the same write lock on a fresh connection. A busy or unavailable database defers recovery. Validate the marker's name, version, UUID, and IDs before cleanup. Compare the recorded identity with the actual file and check for a committed row. A committed PDF stays in place. For a verified interrupted import, remove the matching uncommitted copy and then its marker. If rename failed, the importer may clean up only the verified staging copy and its marker. It leaves the destination untouched.

Startup recovery expects exactly one matching copy. If both names exist, the identity is missing or different, or the marker is malformed or empty, preserve the files and report the problem. Legacy empty markers require manual inspection. Recovery ignores unmarked copies.

**Identity and file safety.** Match both the row ID and the unique generated path on every edit and removal. This protects a replacement document even if SQLite reuses an ID. Accept only `documents/<uuid>.pdf` with exactly 32 lowercase hexadecimal digits. Resolve the folder beside the database and check the actual directory entry before opening or deleting it. Reject links, junctions, other reparse points, hard links, and paths outside that folder. A refused operation leaves the file in place.

**Rename or move.** Update only SQLite. On failure, keep showing the last saved values and let the user retry the edit.

**Remove.** After the user confirms, commit `pending_delete = true`. Close the viewer and release its file handle before removing the managed file. If a preview is active for the same document, defer the removal until the worker releases its handle. Pending documents receive no new previews. Remove the database row once the file is deleted or confirmed absent. A locked file or failed final database write leaves a pending item with a Retry removal action. Retry pending removals on startup using the recorded confirmation. The same steps work if the app was interrupted after deleting the file and before removing the row.

**Reader lifetime.** Leaving Documents or closing the window releases the reader and its file handle. Only explicit activation of a visible cover opens a PDF. Passwords stay in memory for the current open operation. If the stored copy is missing or unreadable, show the error and keep the record visible for review or confirmed removal. When the data directory or database is inaccessible, report the failure and avoid presenting an empty library as a successful read.

**Recovery limits.** The lock coordinates MyDesk instances using the same database. External changes between an identity check and file removal can invalidate that check. A crash before the marker is complete or after the copy is gone can leave files for manual inspection. A persistent lock or permission problem requires the user to restore access before retrying. Import runs synchronously, so a large PDF can delay the interface and other writes. Closing MyDesk waits for an active preview to finish. A confirmed removal interrupted during shutdown remains pending for startup recovery. Qt checks that the PDF opens and has pages. Damage confined to an individual page may only appear during rendering.

Verification cases cover a bad PDF, a copy or metadata write failure, canceled deletion, a Windows file lock, reopening a copy after moving the source file, and interruption after either the import rename or the pending-delete commit. The expected outcome in each case is understandable status, preservation of existing data, and a consistent result after retry or restart (`DOC-01`–`DOC-03`, `SYS-02`, `SYS-03`, `NFR-01`, `NFR-04`).

## 5. Dependency versions and release build

- Start feasibility testing with standard CPython **3.14 x64**, **PySide6 6.12.1**, and **PyInstaller 6.22.3** in a fresh project virtual environment. The existing Windows launcher lists Python 3.10, so selecting a supported interpreter is part of the later setup task. Record the exact 3.14 patch version used. [Python release status](https://www.python.org/downloads/) · [PySide6 6.12.1](https://pypi.org/project/PySide6/6.12.1/) · [PyInstaller 6.22.3](https://pypi.org/project/pyinstaller/6.22.3/)
- After the feasibility test passes, capture exact versions of direct and transitive packages from that clean environment in one version-controlled Windows x64 requirements file. Include PyInstaller and its hook package as build dependencies. Record the Python patch, architecture, Windows build, and packaging command or spec alongside the build instructions. Use the file to recreate release environments.
- Use the SQLite library supplied by CPython and the Qt libraries and media plugin compatible with the pinned PySide6 wheels. Verify that the bundle contains the Windows Qt platform plugin, Qt PDF, and the media backend and FFmpeg DLLs it needs. Use the resulting ZIP to verify offline startup and playback. [Qt media deployment](https://doc.qt.io/qt-6/qtmultimedia-index.html) · [PyInstaller options](https://pyinstaller.org/en/stable/usage.html)
- Treat an upgrade as a deliberate change. Rebuild in a fresh environment and rerun the feasibility checks and persistence regression tests before updating the pins. Preserve the previous tested pins until the replacement passes. For distribution, record bundled components and recordings and satisfy the applicable notices and source-availability terms. Use original or appropriately licensed tracks. [Qt distribution obligations](https://www.qt.io/development/open-source-lgpl-obligations)

## 6. Windows feasibility test

After authorization, make a disposable Qt Widgets window with a PDF viewer and audio controls. Use a small two-page PDF with visibly different pages, an invalid file with a `.pdf` extension, and a short original or authorized local track in the intended release format. The test window uses those bundled fixtures and stays separate from production code and user data.

Run the PDF and audio checks from source first. From the prototype directory, a candidate packaging command is shown below. Resolve fixture paths relative to the bundled script so the launch directory does not determine where assets are found. [PyInstaller usage](https://pyinstaller.org/en/stable/usage.html) · [Bundled resource paths](https://pyinstaller.org/en/stable/runtime-information.html)

```powershell
python -m PyInstaller --onedir --windowed --name MyDeskFeasibility --add-data "fixtures:fixtures" feasibility.py
```

| Check | Pass criterion | Status |
| --- | --- | --- |
| Qt PDF (`DOC-01`, `DOC-03`) | Open the valid file and see distinct pages when going forward and back. Opening the invalid fixture shows an understandable error, and the valid file can still be opened afterward. | Not Run |
| Qt Multimedia (`FOC-04`) | Hear the local track, pause and resume it, and hear a clear volume change. The test window remains responsive throughout. | Not Run |
| PyInstaller (`NFR-06`) | ZIP the entire output folder and extract it to a path with spaces on a clean Windows x64 machine or VM. As a standard user with networking disabled and no Python, Qt, or FFmpeg installed separately, launch the executable and pass both checks above. | Not Run |

Record the Windows edition and build, Python and package versions, command, test results, and any missing plugin or DLL. A clean offline run confirms the candidate bundle is suitable for development. If a check fails, capture the error, fix the packaging or integration issue, and rerun the affected check before finalizing the dependency pins. Use `TEST_PLAN.md` to track evidence once that file exists.

## 7. Implementation and release order

1. Verify PDF, audio, and packaging on Windows. Identify release tracks and confirm redistribution rights early.
2. Build the workspace and storage. Implement memos and notebooks, then verify calendar updates, input errors, deletion confirmation, and persistence after restart.
3. Complete the Documents and Focus views. Test PDF failures and retry behavior, and test timer transitions with a controlled clock. Test playback independently from the timer.
4. Aim to reserve December 29–30 for the offline release candidate, P0 regression checks, and submission. Measure routine actions against the one-second target on the development machine, observe another student using the core workflows, and verify the extract-and-launch instructions. Consider P1 work once P0 is stable and time permits.
