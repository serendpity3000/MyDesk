# MyDesk

MyDesk is a local Windows study workspace for memos and schedules, notebooks, PDF documents, and timed study sessions.

## Install and run on Windows

Use CPython 3.14 x64. Open PowerShell in the project directory and run the following commands.

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-windows-x64.txt
.\.venv\Scripts\python.exe -m mydesk
```

With a workspace-local CPython distribution, use its executable to create `.venv`. DEV-001 used the official x64 NuGet package extracted under `.python\3.14.11`. With that layout, the first command is `.\.python\3.14.11\tools\python.exe -m venv .venv`. [CPython 3.14.11 x64 package](https://www.nuget.org/packages/python/3.14.11)

On first launch MyDesk creates `%LOCALAPPDATA%\MyDesk`, `mydesk.sqlite3`, and a `documents` subdirectory. Later launches use the same location. A startup dialog explains storage errors and databases that require a newer MyDesk version. For manual checks with disposable data, point `LOCALAPPDATA` to a temporary directory in a dedicated PowerShell session before launching MyDesk from that session.

## Windows packaging

Run `.\.venv\Scripts\python.exe -m PyInstaller MyDesk.spec` from the project directory. Distribute the complete `dist\MyDesk` folder. The build includes the Word export resources and the [Nunito Sans font](https://github.com/google/fonts/tree/main/ofl/nunitosans) with its [SIL Open Font License 1.1](mydesk/assets/fonts/OFL.txt). MyDesk loads the font locally at startup. Windows provides the Chinese, Japanese and Korean fallback fonts.

## Memos and Schedule

The Desk shows up to four active notes for today. It checks the local date and event order every 30 seconds while visible. Open the memo board for past, future and undated notes.

Open **Create Memo** to write a note for today, tomorrow or a day you select in **Calendar**. Check **Event time** to add a time. Moving an event to another day keeps its time. Clear the checkbox to keep just the date. The board highlights days with active notes in bold. Use **Undated** for older notes with no known date. Saving keeps the current filter. Select **View Memo** to jump to a saved note outside that filter. Timed notes appear first, closest to the current time. Untimed notes appear newest first.

Click a note to edit it. Hover over the note to lift its lower-right corner and click the corner to remove it. With the note focused, press **Tab** to select the corner and **Space** to remove it. Use the upper-right **Rubbish bin** icon to restore a note within 14 days. Close the panel with **Escape** or **Close**.

**Clear Expired Memos** shows how many active memos are dated before today. It covers all dates, even when the board shows only one day. Confirm to move those memos to the rubbish bin, where you can restore them for 14 days. Today’s, future, undated and already removed memos stay untouched.

## Notebooks

Open a notebook from the Desk or choose **View all notebooks**. The Desk, **All** and each collection put recently opened notebooks first. In both libraries, use **+** beside Collections to create a collection. Right-click a named collection or focus it and press **Shift+F10** to rename or delete it. Confirmed deletion keeps its contents in **All**.

Right-click a cover or press **Shift+F10** on a focused cover to change its color, rename it, move it, export it or delete it. Choose **No collection** to clear its assignment. In the editor, the sidebar icon toggles the notebook list. The back arrow returns to the previous filter and scroll position. Save your edits before exporting.

Use the toolbar for headings, bold, italic, underline and lists. **Image** inserts a local PNG or JPEG. Each image can be up to 10 MiB, 8192 pixels per side and 16 megapixels. **Save** stores the text, formatting and images together in MyDesk’s local database. You can move the original image after insertion.

Choose **Export as** on a cover to export the last saved version. MyDesk asks before replacing a file. **TXT** uses UTF-8 with image placeholders. **PDF** prints formatted pages with images. **Word document (DOCX)** keeps text editable and includes inline images. Word may change line breaks, fonts, spacing, list numbering and page breaks.

## Documents

Scroll horizontally through the Desk folders and click one to open its collection. **All** shows the entire library. **Unfiled** is a library filter for documents without a collection. Those documents are included in the All folder. Folder counts exclude pending removals.

**Import PDF** copies a PDF into MyDesk and assigns it to the selected named collection. Search by title within any collection.

Right-click a cover or press **Shift+F10** on a focused cover. Select **Move to collection** and choose a destination or **No collection**. You can also rename the document or remove the MyDesk copy after confirmation. For a locked copy, close other viewers and choose **Retry removal**.

Click a cover to read the PDF. Use **Previous**, **Next** or enter a page number. **−** and **+** change zoom. **Fit** shows the whole page. The back arrow returns to the same library filter and scroll position. Reopening starts on page one. Protected PDFs prompt for a password when opened.

## Focus mode

Open **Focus** from the Desk. Enter study and break durations of 1–1,440 whole minutes and press **Start**. The defaults are 25 and 5 minutes. **Pause** and **Resume** preserve the remaining time. **Reset** restores the current session's full duration and unlocks both settings. **Skip Break** ends a running or paused break. **Restart Cycle** works from either phase. Both return to the full study duration and wait for **Start**.

The countdown continues while you use other modules. When a session ends, the banner offers **Start break** or **Start study**. You can dismiss it and start the next session from Focus later. Closing MyDesk ends the session.

**Silent** is the default. Select **Music** and click the playlist icon to the right of the volume slider. Use **Add tracks** to select one or more local audio files. Select a numbered entry and press **Play**, or double-click it. Hover over an entry to see its full path.

**Previous** and **Next** switch tracks. **Repeat** loops the current track by default. Turn it off to play through the list once. Switching to Silent stops playback and hides the player. Returning to Music keeps the selection and volume. Starting a new study or break session plays the selected track unless music is already playing. Resuming a paused timer respects a manual music pause. Use the playback icon to start or pause music independently. The timer continues in either mode, even if audio fails.

The playlist lasts until you close MyDesk. In local development, **Piano · Aria** appears when `.local-data/piano-aria.mp3` is available. Keep that private recording and `piano_music_track.zip` outside distributable builds. The packaged app starts with an empty playlist.

## Run the automated tests

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m pip check
```

Each database test creates its own temporary data directory. The tests cover initial schema creation, persistence after reinitialization, newer and unfamiliar schemas, and filesystem errors.

## Windows verification

All 164 automated tests passed on Windows 10 22H2 x64. A PyInstaller test executable exported all three formats. Include `--collect-data docx` in Windows builds to package the Word template and XML resources. Windows checks confirmed that Focus continued across navigation, displayed a single completion notice per session, and played, paused, resumed, and repeated a local WAV test fixture. Qt reported volume changes. Listening checks and clean offline packaging verification remain open. See the [test plan and results](TEST_PLAN.md).
