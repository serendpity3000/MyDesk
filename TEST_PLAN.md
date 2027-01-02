# MyDesk test plan and results

## DEV-001 — Project Foundation

**Review status** Approved by the project owner.

**Verified environment** Windows 10 22H2 x64, build 19045. The isolated environment used CPython 3.14.11, pip 26.3, SQLite 3.50.4, PySide6 and Qt 6.12.1, and PyInstaller 6.22.3 with hooks 2026.11. [Pinned packages](requirements-windows-x64.txt)

### Acceptance results

| Acceptance criterion | Result | Evidence |
| --- | --- | --- |
| The application launches successfully on Windows. | Pass | `python -m mydesk` opened a native Windows window and exited normally when the window closed. |
| All four placeholder module views are accessible. | Pass | Opened Memos and Schedule, Notebooks, Documents, and Focus from the Desk. Checked return navigation and direct navigation between feature views. |
| The application data directory and database are initialized correctly. | Pass | A first launch with temporary `LOCALAPPDATA` created the `MyDesk` directory, the `documents` subdirectory, and `mydesk.sqlite3`. The schema test verified all three tables and schema version 1. |
| Repeated launches preserve existing data. | Pass | Seeded a memo after the first Windows launch and verified it after a second launch against the same temporary data directory. Automated tests also verified that notebook and document records and a managed file survived reinitialization. |
| Basic database initialization tests pass with temporary test data. | Pass | `python -m unittest discover -s tests -v` passed all five tests for schema initialization, persistence, newer and unfamiliar database schemas, and filesystem errors. Each test used a separate temporary directory. |
| Installation and launch instructions are documented. | Pass | The README describes creating the virtual environment, installing pinned dependencies, launching the app, and running the tests. The documented launch and test commands were verified with the isolated environment. [Setup instructions](README.md#install-and-run-on-windows) |

### Additional verification

| Check | Result | Evidence |
| --- | --- | --- |
| Dependency consistency | Pass | The pin file matched the virtual environment, and `python -m pip check` reported no broken requirements. |
| Qt PDF | Pass | From source and the extracted feasibility bundle, rendered two distinct pages, navigated forward and back, rejected an invalid PDF, and reopened the valid file. |
| Qt Multimedia | Pass | From source and the extracted bundle, decoded a local PCM WAV fixture with FFmpeg and verified play, pause, resume, and a change to the audio output's volume setting. |
| PyInstaller on the development machine | Pass | Built and zipped the `--onedir --windowed` test window, extracted it into a path with spaces, and ran the PDF and audio checks with a Windows-only `PATH` from a separate working directory. The extracted bundle included the Windows platform plugin, Qt PDF, and the FFmpeg media libraries. |

### Remaining verification

| Check | Result | How to verify |
| --- | --- | --- |
| Clean offline Windows launch | Not Run | On a clean Windows x64 machine or VM without separate Python, Qt, or FFmpeg installations, disable networking, extract the feasibility ZIP, and rerun the PDF and audio checks as a standard user. |
| Audible volume change | Not Run | Listen to the local track while changing the volume and confirm that its loudness changes. Also confirm that pause silences playback and resume continues the track. |

## DEV-002A — Text Memo Management

**Review status** Ready for project owner review.

**Verified environment** Windows x64 with CPython 3.14.11 and PySide6 6.12.1. Tests used fresh temporary data directories and generated memo text.

| Check | Result | Evidence |
| --- | --- | --- |
| Store, list, edit, and delete text memos (`MEM-01`) | Pass | The isolated Windows Qt widget test created and viewed two memos, edited one, and deleted the other after confirmation. The saved list and SQLite records reflected each operation. |
| Reopen saved memos (`SYS-02`) | Pass | Saved a multiline memo in one Windows app process and reopened it in a second process using the same temporary database. The widget test also verified that a confirmed deletion remained in effect after reopening. |
| Validate memo text (`SYS-03`) | Pass | The Windows widget test displayed the empty-input warning. Storage tests rejected empty, ASCII whitespace, and Unicode whitespace on create and edit, and preserved the previously saved body. |
| Confirm or cancel deletion (`NFR-04`) | Pass | The Windows widget test canceled deletion and verified that the memo and its draft were preserved. Confirming deletion removed only the selected memo. |
| Protect unsaved text (`NFR-04`) | Pass | The isolated Windows Qt widget test checked both Cancel and Discard when selecting another memo, creating a new memo, navigating away, and closing. Cancel preserved the draft and its context. Discard proceeded without saving the draft. |
| Preserve workspace navigation | Pass | The Windows widget test opened the Memos and Schedule page from the Desk, switched to each of the other three modules, and returned to the memo page. Canceling a discard kept the memo page selected. |
| Descending memo list and scheduled-row isolation | Pass | Storage tests verified stable IDs for identical memo bodies, listed text memos by newest ID, and left a seeded scheduled row out of the text list and intact after attempted text-memo updates or deletions. |
| Storage and foundation regression tests | Pass | `python -m unittest discover -s tests -v` passed five memo tests and five foundation storage tests. |
| Manual Windows desktop checks | Pass | Observed the discard prompt when selecting another memo, starting a new memo, navigating away, and closing. Cancel kept the displayed draft in all four cases. Created and edited test memos, checked the blank-input message, canceled and confirmed deletion, and visited all four workspace views. |

## DEV-002B — Schedule Memo and Calendar Integration

**Review status** Approved by the project owner after follow-up review.

**Verified environment** Windows 10 22H2 x64 with CPython 3.14.11 and PySide6 6.12.1. Automated and live checks used temporary databases.

### Automated verification

| Check | Result | Evidence |
| --- | --- | --- |
| Schedule CRUD and local ISO storage (`MEM-02`, `SYS-02`) | Pass | Created, updated, and deleted schedule memos across database reopens. Checked the raw SQLite values for the local `YYYY-MM-DDTHH:MM:SS` format. |
| Date filtering and calendar marks (`MEM-03`) | Pass | Checked chronological order, ties, midnight and leap-day boundaries, a move from December to January, and removal of the final schedule memo on a marked date. A date with a remaining memo stayed marked. |
| Input validation and draft protection (`SYS-03`, `NFR-04`) | Pass | Rejected blank text, missing or offset-aware times, and impossible date and time entries. Verified that an impossible date edit restored the last accepted date and that a valid leap date was accepted. Canceling a calendar change preserved the selected date and time-only draft. |
| Text memo and foundation regressions | Pass | The full `python -m unittest discover -s tests -v` run passed all 19 tests. A separate Windows Qt widget check replayed the DEV-002A workflows, including deletion confirmation and navigation. |
| Windows process restart (`SYS-02`) | Pass | Saved a scheduled memo in one Windows app process. A second process using the same temporary database showed its text, date, time, and calendar mark. |

### Manual Windows verification

| Check | Result | Evidence |
| --- | --- | --- |
| Calendar filtering and scheduling | Pass | Switched between December 28 and 29 and saw only the selected day's memos. Opened a saved memo and moved it to January 1 at 14:00. January 1 gained a mark, December 29 lost its mark, and December 28 remained marked. |
| Discard and deletion prompts | Pass | Changed only the time and attempted a calendar date change. Cancel restored the previous date selection and kept the edited time. Canceling deletion preserved both the memo and date mark. Confirming deletion of the final memo cleared the mark. |
| Validation and text memo regression | Pass | A blank schedule memo displayed the validation message. Entering text and saving created a scheduled entry for the selected date. The pre-existing plain-text memo remained available in the saved memo list. |

**Known limits** The editor accepts times to the minute. The database stores local wall time at second precision, with no timezone offset or conversion. The Schedule option sets the memo type at creation. Saved scheduled memos can be rescheduled through the date and time fields.

## DEV-002B-FIX — Memo input and record identity

**Review status** Approved by the project owner after follow-up review.

**Environment** Windows x64, CPython 3.14.11, PySide6 6.12.1. The relocated project used its local interpreter with the existing virtual environment's packages. All database checks used temporary directories.

| Check | Result | Evidence |
| --- | --- | --- |
| BUG-001 — Unsaved input (`NFR-04`) | Pass | Before the fix, closing with a focused time edit bypassed the prompt. After the fix, the regression test and native Windows Qt check showed the prompt. Cancel preserved the typed time, memo text, and open window. The Windows check also covered a focused date edit. |
| BUG-002 — Invalid input (`SYS-03`) | Pass | Before the fix, Save used the previous date after typing February 30. The corrected editor warned about `2026-02-30` and `25:00`, kept the draft, and preserved the stored row. The test verified that the invalid date never reached the update function. Correcting the values allowed saving. |
| BUG-003 — Stale records (`MEM-01`, `MEM-02`, `NFR-04`) | Pass | Both memo types reused IDs before the fix. With v2, identical replacements received new IDs. Stale edits and deletions reported that the original memo was no longer available. The replacement stayed intact. |
| Schema v2 and repeat initialization (`SYS-02`) | Pass | Fresh databases used v2. A v1 fixture preserved all memo IDs, bodies, timestamps, notebook and document records, and unrelated table definitions. The verified backup matched v1. Reopening twice produced no additional backup. After deleting ID 12, the next memo received ID 13. |
| Upgrade safeguards and rollback (`NFR-04`) | Pass | A missing confirmation, an open MyDesk window, and a simulated backup verification failure each blocked the upgrade. A forced failure after rebuilding the table restored the original v1 schema and records. A native Windows startup check confirmed the upgrade on a temporary v1 database. |
| Full suite and Windows UI regressions | Pass | All 29 unittest cases passed. Native Windows Qt checks exercised the dialogs, date picker, calendar move, stale writes, and the DEV-002A text memo and navigation workflows. |

**Known limits** The window check covers Qt windows titled MyDesk on the current Windows desktop. The user confirms that all other instances are closed before upgrading. The ID guarantee starts with schema v2. The editor displays minutes and preserves existing seconds on body-only edits.

### Low-priority QA improvement

The backup failure test in `tests/test_storage.py` simulates an error from the entire backup routine. Add cases that alter a temporary backup's rows or schema version before verification and exercise the integrity check with a damaged copy. Verify that each failure blocks migration and preserves the original v1 schema and records. The follow-up review checked row and version mismatches in memory.

## DEV-003 — Notebook Management

**Review status** Approved by the project owner.

**Environment** Windows x64, CPython 3.14.11 with PySide6 6.12.1 from the project environment. All checks used temporary databases.

| Check | Result | Evidence |
| --- | --- | --- |
| Notebook management and display (`NOT-01`, `NOT-03`) | Pass | Created two notebooks, renamed one, and opened each from the shelf. Inspected the rendered Windows view and verified that the selected item stayed highlighted while typing. Canceling deletion preserved the notebook and draft. Confirming removed the selected item. |
| Content and persistence (`NOT-02`, `SYS-02`) | Pass | Saved a multiline body and reopened the renamed notebook in a second Windows process. Storage tests also covered Unicode, blank lines, literal markup, and saving an empty body. |
| Validation (`SYS-03`) | Pass | Blank and whitespace-only titles were rejected on creation and rename. The Windows dialog prompted for a title. Empty content was accepted. |
| Draft protection (`NFR-04`) | Pass | Cancel preserved the draft when switching notebooks, starting a new notebook, navigating away, and closing. A failed save blocked each transition. A SQLite trigger forced a write error in the Windows view. The draft stayed editable, and retrying after removing the trigger succeeded. |
| Record identity (`NFR-04`) | Pass | A replacement with the same title and body received a new ID. Stale rename, save, and delete operations failed. The replacement stayed intact and the editor retained the unsaved draft after a stale save. |
| Schema v3 and upgrades (`SYS-02`, `NFR-04`) | Pass | Fresh databases used v3. Both v1 and v2 upgrades preserved every memo, notebook, and document row. Each backup matched the original database. Reopening skipped the upgrade, and the v2 memo ID counter survived. Both Windows startup checks opened the migrated notebook. |
| Transaction rollback (`NFR-04`) | Pass | Forced a failure after the second v1 rebuild and verified that both original table definitions, all rows, and version 1 were restored. The backup still matched the original. |
| Regression suite | Pass | All 38 unittest cases passed, including the full text memo and calendar suite. The separate Windows memo widget check passed for CRUD, navigation, and unsaved changes. |

**UI verification method** Inspected native Windows Qt window and dialog captures while exercising the controls with Qt test events. Direct desktop interaction was unavailable.

## DEV-004 — Document Management

**Environment** Windows x64, CPython 3.14.11, PySide6 6.12.1. All checks used temporary databases and PDF files. The Windows startup checks used a temporary `LOCALAPPDATA`.

| Check | Result | Evidence |
| --- | --- | --- |
| Import and restart (`DOC-01`, `SYS-02`) | Pass | Imported a two-page PDF, moved the original, and reopened the copy in a second Windows process. The saved title and category persisted, and the copy matched the moved original byte for byte. |
| Organization and reading (`DOC-02`, `DOC-03`) | Pass | Renamed the document, changed its category, filtered the library, and switched through Memos and Notebooks. Windows captures showed the distinct red and blue pages. Previous and Next stopped at the page limits. |
| Validation (`SYS-03`) | Pass | Windows dialogs reported a damaged PDF and a blank title. Tests rejected unsupported extensions, missing sources, and blank categories. A missing managed copy kept its metadata visible and disabled navigation. |
| Failed imports (`NFR-04`) | Pass | Simulated a partial copy, rename failure, rejected insert, and blocked SQLite commit. Each left the source intact with no new row or file. An unavailable database preserved the marker and copy for later recovery. |
| Concurrent and interrupted imports (`NFR-04`) | Pass | Paused a separate process after renaming the copy and before inserting metadata. Recovery reported a busy database and preserved both files. After terminating the importer, recovery removed the uncommitted PDF and marker. Repeating with a successful commit preserved the PDF. Tests also covered a partial copy, a committed marker, and an unrelated unmarked PDF. |
| Removal and retry (`DOC-02`, `NFR-04`) | Pass | Cancel preserved the copy and row. A Windows file lock produced a warning and Retry removal. Releasing the lock and retrying removed the managed copy and row, leaving the original intact. Startup recovery also completed pending removal after a lock and after a failed final database write. |
| Identity and path checks (`NFR-04`) | Pass | Reused a document ID and rejected stale rename, category, and deletion requests. Tests protected existing filenames, absolute and traversal paths, unexpected filenames, and a hard link to the original. |
| Regression suite | Pass | All 52 tests passed, including 14 document tests and the existing memo, calendar, notebook, and storage tests. The separate Windows memo widget check passed. |
| Password-protected PDF and native file picker | Not Run | The Windows check supplied a temporary filename through the picker call. No encrypted fixture was available. |

**UI verification method** Used Qt test events with the Windows platform plugin and inspected rendered window and dialog captures. Direct desktop interaction was unavailable.

**Recovery limits** A busy database defers cleanup until a later launch. A locked pending copy can also be retried from Documents. Recovery depends on the marker and database records. External changes to managed files and damage within individual PDF pages remain outside these checks.

## DEV-004-FIX — Import ownership and reader lifetime

**Environment** Windows x64, CPython 3.14.11, PySide6 6.12.1. All checks used disposable databases and files. The three review findings reproduced before the fixes.

| Check | Result | Evidence |
| --- | --- | --- |
| BUG-004 — Rename collision | Pass | Created a PDF at the destination immediately before the Windows rename. The import failed, the destination and source remained byte-for-byte intact, and only the staging copy and marker were removed. The database stayed empty after recovery. |
| BUG-005 — Marker validation | Pass | Empty, unrelated, non-ASCII, truncated, wrong-version, wrong-UUID, and zero-ID records preserved both copies and the marker. A native Windows dialog reported the legacy marker and explained that the files were preserved. |
| BUG-005 — Identity checks | Pass | The open staging handle and the paths before and after rename returned the same nonzero volume and file IDs. Missing, zero, and negative IDs blocked cleanup. A replacement with identical bytes but a different ID survived recovery. Both copies survived an ambiguous interruption. |
| Interrupted and committed imports | Pass | Recovery removed verified uncommitted copies before and after rename. A locked marker left after commit was removed on retry while the PDF and row survived. A separate importing process blocked recovery until it exited. Recovery then cleaned up after termination and preserved the PDF after a successful commit. |
| BUG-006 — Reader lock | Pass | Queued a selection and switched to Notebooks before processing events. The reader stayed closed and Windows allowed a rename. Returning to Documents opened the PDF and enabled page navigation. Windows blocked rename while the reader was active and allowed it after switching to Memos. |
| Locked removal and regressions | Pass | A Windows lock preserved the pending row and file. Recovery completed removal after release and preserved the source. All 58 tests passed, including 20 document tests and all memo, calendar, notebook, and storage tests. |

**Verification** Ran `.\.venv\Scripts\python.exe -B -m unittest discover -s tests` and exercised the Windows Qt widgets with test events. Inspected the recovery dialog capture. The native file picker and password-protected PDFs remain unverified.

**Recovery limits** Legacy or incomplete markers, ambiguous copies, and unavailable file IDs require inspection. A busy database or locked file can delay cleanup. The database lock coordinates MyDesk instances. External programs can still change a file between verification and removal.

## DEV-005 — Focus Mode

**Environment** Windows 10 22H2 x64, CPython 3.14.11, PySide6 6.12.1. Used temporary databases, Qt test events, and native Windows window captures. The only audio source was the existing five-second PCM WAV fixture under `build/dev001-checks/fixtures`. It remains a test asset.

| Check | Result | Evidence |
| --- | --- | --- |
| Configuration (`FOC-01`) | Pass | Verified the 25-minute study and 5-minute break defaults. Both fields rejected blank, negative, zero, fractional, nonnumeric, and out-of-range values. The timer accepted 1 and 1,440 minutes. Running and paused sessions blocked changes. Reset unlocked both fields. |
| Timer controls and accuracy (`FOC-02`) | Pass | Clock-controlled tests verified precise pause and resume, repeated Start, reset in both phases, and delayed updates. A real one-minute Windows session completed in 60.223 seconds. After blocking UI updates for 2.2 seconds, the display caught up to 00:56 at about four seconds elapsed. |
| Completion and navigation (`FOC-03`, `SYS-01`) | Pass | The countdown continued through Documents, Notebooks, the Desk, and Memos. With an unsaved memo open, one notice offered Start break. Starting it preserved the draft. The break produced one Start study notice. Dismissal and repeated refreshes produced no duplicate. A late pause also produced a single notice. |
| Local playback (`FOC-04`) | Pass | Qt decoded WAV frames across navigation and session changes. Pause held the position for 300 ms, Resume advanced it, and playback continued beyond the five-second file length. The output volume property changed from 12% to 40%. Reset kept playback running. Closing stopped playback and timer updates. |
| Audio errors (`FOC-04`) | Pass | A missing path produced a warning in the Windows view. Automated tests simulated an unavailable output device and a format error. The timer continued to zero and notified the user. |
| DEV-005-FIX — Reset at expiry (`FOC-02`, `FOC-03`) | Pass | Before the fix, pressing Reset one nanosecond after the deadline and before the next refresh produced zero notices. The regression test now verifies one notice, a stopped countdown at 00:00, and a working Start break action. Another refresh produces no duplicate. Reset one nanosecond before the deadline restores the full duration and unlocks settings without a notice. |
| Full regression suite | Pass | All 70 tests passed, including 12 Focus tests and the previous 58 tests. Ran `.\.venv\Scripts\python.exe -B -m unittest discover -s tests`. |
| Listening and native picker | Not Run | The Windows checks supplied a path through the file picker call and verified Qt output settings and decoded frames. Manually choose an authorized local track, listen for silence during pause, and compare volume levels after resuming. |
| Offline release verification (`NFR-06`) | Not Run | The source checks used local files. Verify launch, countdown, and playback on the packaged application with networking disabled. |

**Scope** Timer state lasts for the current application session. Music is selected locally. Release music will be prepared separately.

## DEV-006 — Workspace Integration and UI Refinement

**Environment** Windows 10 22H2 x64, CPython 3.14.11, PySide6 6.12.1. Used native Windows Qt windows, keyboard and mouse test events, temporary data, and the existing WAV test fixture. Set `QT_SCALE_FACTOR` to 1, 1.25, and 1.5 for separate runs.

| Check | Result | Evidence |
| --- | --- | --- |
| Desk and navigation (`SYS-01`) | Pass | Focused each illustrated Desk button and opened the corresponding module with Space. Inspected keyboard focus borders, the active navigation button, and disabled controls in the window captures. |
| Readability and resizing (`NFR-02`) | Pass | Checked 680 × 450, 821 × 500, 822 × 500, 900 × 580, and larger windows up to 1200 × 720 logical pixels. At 150% scaling the largest check used 1200 × 660. Buttons and fields remained accessible. The memo view scrolled vertically at the minimum size and Tab reached the calendar. Long titles retained their full text in tooltips. |
| Contrast | Pass | Calculated contrast from the theme colors. Ink on ivory measured 11.76:1, white on teal 6.71:1, and disabled text on gray 4.66:1. The light calendar header made the native black arrows visible. |
| Drafts and calendar (`NFR-04`) | Pass | Repeated resizing preserved the selected schedule item, draft body, date and time edits, calendar month, bold dates, and field focus. Canceling navigation or close preserved drafts. A new regression test caught horizontal overflow in the offscreen renderer. Wrapping the calendar heading and hint resolved it. |
| Documents and Focus (`DOC-03`, `FOC-02`–`FOC-04`) | Pass | The PDF reader retained its selected document and page during resize. The timer and decoded WAV playback continued across all modules. Validation and completion controls remained accessible at 680 × 450. |
| Full regression suite | Pass | All 71 automated tests passed, including the new resize test and the 70 existing cases. Ran `.\.venv\Scripts\python.exe -B -m unittest discover -s tests`. |

**Review captures** Five 1080 × 660 PNGs with sample data are in `build/dev006-checks/screenshots`. The captures are local review files. Listening, native file picker, clean offline launch, and student usability checks remain open for system testing.

## DEV-006A — Memo Experience Redesign

**Environment** Windows x64, CPython 3.14.11, PySide6 6.12.1. Used disposable databases, Qt test events, and native Windows window captures. The Windows layout checks used 100% and 150% scaling at 680 × 450, 900 × 580, and 1120 × 660 logical pixels.

| Check | Result | Evidence |
| --- | --- | --- |
| Desk and board (`MEM-01`, `SYS-01`) | Pass | With seven memos, the Desk showed the four newest in a 2×2 arrangement. Clicking a scheduled note opened that exact record. View all opened the full scrollable board. The grid reflowed without horizontal scrolling and Create Memo remained accessible. |
| Posting dates and colors (`SYS-02`) | Pass | The posting calendar marked dates with memos. Creating a sage note while browsing a previous date returned to Today and placed the new note first. Reopening preserved the color, posting date, and text. Changing an event time preserved its posting date and color. |
| Input limits (`SYS-03`) | Pass | Tested English typing, Qt Chinese preedit and commit events, combining characters, explicit blank lines, and pasted text. An 85-character paste remained intact with Create disabled. Removing one character displayed all seven lines of 12 Chinese characters and enabled Create. Stored text preserved explicit newlines without display-only wraps. |
| Editing and protection (`MEM-01`, `NFR-04`) | Pass | Canceling discard and deletion preserved edited content. Confirmed deletion removed the record. A long existing memo opened in full and retained its original text after editing. A dirty schedule draft survived resizing and a canceled switch to the board. |
| Schedule and calendar (`MEM-02`, `MEM-03`) | Pass | A scheduled memo displayed a clock and event time. Editing from the Desk updated the event calendar and preserved the posting day. Existing tests covered canceled calendar changes, invalid event dates and times, preserved seconds, and stale IDs. |
| Schema v4 (`SYS-02`, `NFR-04`) | Pass | Fresh databases used v4. Tests upgraded v1, v2, and v3, checked verified backups and sequence counters, and forced a rollback after adding metadata on every path. A Windows startup upgraded a temporary v3 database and a second process reopened it without another migration. The long memo, scheduled event, and notebook survived. Existing posts stayed Undated. |
| Regression suite | Pass | All 80 tests passed, including seven new board tests and two additional migration tests. Ran `.\.venv\Scripts\python.exe -B -m unittest discover -s tests`. |
| Live Chinese IME | Not Run | Qt events exercised the Windows editor. A manual check with an installed Chinese input method remains open for candidate selection and composition. |

**Review captures** The Desk, board, and creation dialog are saved under `build/dev006a-checks/screenshots`. The screenshots use sample data. The earlier manual audio, native picker, clean offline release, and student usability checks remain open.

## DEV-006B — Sticky Note Interaction and Lifecycle

**Environment** Windows x64, CPython 3.14.11 and PySide6 6.12.1. Used temporary databases, Qt input events and controlled clock values. Checked native Windows views at 100% and 150% scaling with window sizes of 680 × 450, 900 × 580 and 1100 × 660.

| Check | Result | Evidence |
| --- | --- | --- |
| Text layout (`MEM-01`, `SYS-03`) | Pass | Checked measured word breaks, the provisional 40-character ceiling, explicit blank lines, combining characters and Chinese text. Long English words displayed hyphens while the saved text retained the original spelling. Resizing preserved text and the draft's modified state. |
| Input and existing memos | Pass | Qt preedit and commit events and pasted text preserved Chinese content. The editor blocked an eighth line without discarding the excess. Existing long memo content survived editing and reopening. |
| Desk and board (`SYS-01`) | Pass | The enlarged upper-left area retained four notes in two rows. Tear Off remained accessible on both surfaces. The board reflowed without horizontal scrolling. |
| Removal and restoration (`MEM-01`–`MEM-03`, `NFR-04`) | Pass | Removed notes disappeared from active views, counts, posting-date markers and the event calendar. Restoration preserved IDs, text, colors, posting dates and event times. The bin survived restart. Repeated removal, stale edits and an outdated restore request left the current removal timestamp intact. |
| Retention | Pass | A memo was restorable one microsecond before the 14-day deadline. At the deadline, restoration failed and expired records were permanently deleted. Startup and periodic checks removed only expired bin entries. Active and restored memos survived. |
| Animation | Pass | The diagonal fold appeared after the removal committed. Navigation to another module worked during the 260 ms animation. A database trigger that rejected the removal left the note visible and produced no animation. |
| Schema v5 (`SYS-02`) | Pass | Fresh databases used v5. Tested upgrades and transaction rollback from v1–v4, backup verification, unchanged records and preserved counters. A Windows startup upgraded a temporary v4 database and reopened it in another process without a second migration. |
| Regression suite | Pass | All 88 automated tests passed, including six lifecycle tests, the editor resize test and the v4 upgrade test. Ran `.\.venv\Scripts\python.exe -B -m unittest discover -s tests`. |

**Timing and verification limits** MyDesk checks expiry once a minute and on startup. A closed application removes expired rows when it next launches. A restore attempt checks the exact deadline. The live Chinese IME candidate selection check remains open. The Windows captures are in `build/dev006b-checks/screenshots`.

## DEV-006C — Unified memo scheduling and paper corners

**Environment** Windows x64, CPython 3.14.11 and PySide6 6.12.1. Automated tests used temporary databases. Native Windows checks used exposed Qt windows, simulated mouse and keyboard input and disposable sample memos.

| Check | Result | Evidence |
| --- | --- | --- |
| Schema v6 and preservation (`SYS-02`, `NFR-04`) | Pass | Fresh initialization and upgrades from v1–v5 preserved existing fields, counters and unrelated records. A failure after adding the new column rolled back each upgrade. A native Windows startup upgraded v5 and a second process reopened the database with one verified backup. The original long undated memo, event seconds, bin entry and notebook survived. |
| Intended dates (`MEM-01`–`MEM-03`) | Pass | Checked Today, Tomorrow, historical leap days, future dates, All and Undated. Existing events appeared on their scheduled days. Older text memos used known posting dates. Creating while browsing another day focused the new note on its chosen day. Both Windows calendar popups marked active dates in bold. |
| Editing and validation (`SYS-03`, `NFR-04`) | Pass | Moving an event from December to January retained 09:30:45, the original posting date and color. Clearing Event time retained the intended day. Adding midnight worked. Invalid dates and times preserved drafts without writing. Canceling navigation or close preserved date-only and focused-time changes. |
| Paper corner and retention | Pass | Hover lifted the corner and leaving restored it. A body click opened the editor. Clicking the corner removed the note without opening the editor. Dragging out canceled removal. Tab and Space activated the corner. Repeated removal during the peel was ignored. Failed writes produced no animation. Removal cleared the date filter and marker. Restoration recovered the original metadata. Expiration and stale requests passed regression checks. |
| Layout | Pass | At 100% and 150% scaling, checked the board at 680 × 450, 900 × 580 and 1100 × 660 logical pixels. Filters and Create Memo stayed within bounds, with no horizontal scrolling. The dialog's date and time controls and actions fit at both scales. |
| Full regression suite | Pass | All 93 tests passed with `.\.venv\Scripts\python.exe -B -m unittest discover -s tests`. |

**Review captures** The unified board, creation dialog and lifted corner are in `build/dev006c-checks/screenshots`. The live Chinese IME candidate selection check remains open. Existing manual audio and offline checks remain listed under DEV-005.

## DEV-006D and DEV-006D-FIX — Memo overlays and board ordering

**Environment** Windows x64, CPython 3.14.11 and PySide6 6.12.1. Used disposable databases, native Qt windows and simulated input. The WAV fixture was played at zero volume.

| Check | Result | Evidence |
| --- | --- | --- |
| Filter regression | Pass | Before the fix, creating on All switched to Today and showed 8 of 11 active IDs. After the fix, All retained all 11. Further insertions, date filters and resizing matched SQLite IDs exactly, with 13 notes on All, 9 on Today and 3 on Tomorrow. View Memo revealed an out-of-filter note only on request. |
| Ordering and persistence | Pass | Checked timed insertion at the start, middle and end, tied timestamps, overdue notes and reprioritization after advancing the clock. Untimed notes retained descending ID order through editing and reopening. The Desk preview showed four notes while the board showed all nine in the restart test. |
| Rendering and motion | Pass | Checked intermediate positions during the 180 ms shift, consecutive saves, resize and navigation interruptions. Each final grid had unique positions and IDs. A note added below the viewport scrolled into view. |
| Editor and bin | Pass | At 100% and 150% Windows scaling, checked 680 × 450, 900 × 580 and 1100 × 660 windows. The editor stayed within the workspace. Clicking behind it left the active module unchanged. Tab, canceled Escape, failed saves and resizing preserved drafts. Closing the bin preserved the filter and scroll position. Removal, restoration and expiry passed. |
| Focus and audio | Pass | The countdown advanced while the overlays were open. Qt Multimedia reported PlayingState and advancing playback position for the local test WAV. The completion notification appeared once and the draft survived. |
| Regression suite | Pass | All 101 tests passed with `.\.venv\Scripts\python.exe -B -m unittest discover -s tests`. |

**Review captures** See `build/dev006d-checks/screenshots` for the board, editor and bin. Audible playback, offline system testing and live Chinese IME candidate selection remain open.

## DEV-006E — Date-aware Desk memos

**Environment** Windows x64, CPython 3.14.11 and PySide6 6.12.1. Used temporary databases and a controlled local clock.

| Check | Result | Evidence |
| --- | --- | --- |
| Local date rollover | Pass | A native Windows window stayed open across a simulated December 31 to January 1 transition. The unmodified 30-second Qt timer fired after 30,021 ms. The previous day’s note left the Desk and four eligible notes appeared. Every SQLite memo field matched the pre-rollover snapshot, including the removed record. |
| Priority and stability | Pass | Timed notes took priority over newer untimed notes. Equal distances favored the earlier event. Advancing the clock within the same day reversed the two events. An unchanged check kept widget identities and keyboard focus without removing grid items. The Windows check used a shorter interval for these follow-up ticks. |
| Board and persistence | Pass | The Desk excluded past, future, undated and removed notes. The full board retained active notes across dates. Returning to the Desk refreshed immediately. Reopening the database and window reproduced the same four IDs in order. The tear-off, restoration and expiration tests passed. |
| Regression suite | Pass | All 103 tests passed with `.\.venv\Scripts\python.exe -B -m unittest discover -s tests`. |

The visible Desk can take up to one refresh interval to reflect a date or priority change. The rollover check used a simulated clock with a real timer.

## DEV-007A — Notebook covers and shelf

**Environment** Windows x64, CPython 3.14.11 and PySide6 6.12.1. Used temporary databases and native Windows Qt windows.

| Check | Result | Evidence |
| --- | --- | --- |
| Schema v7 and preservation | Pass | Fresh initialization, upgrades from v1–v6, verified backups and repeat startup passed. An injected failure after adding the color column rolled back each upgrade. Existing notebook IDs, titles, bodies, sequence counters, memos and document rows survived. |
| Windows startup and restart | Pass | Upgraded a temporary v6 database and reopened it in a second process. Two notebooks with identical titles retained separate bodies, including Unicode and blank lines. The customized color persisted. Memo records, a removed memo and document metadata survived. The first fixture used a pending deletion with an invalid managed PDF path. Its recovery warning blocked startup automation. The rerun used an active document row. |
| Desk and shelf | Pass | Clicked each of four exposed titles in a stack of identical names and verified its ID and body. The shelf displayed all 14 notebooks in the scroll test. Creation, rename and confirmed deletion updated the stack on return. Keyboard activation opened the correct notebook. |
| Color and draft safety | Pass | Preset and custom colors persisted. Canceling the picker or simulating a failed write preserved the previous color. Color changes left the stored body and unsaved draft intact. Invalid colors and stale IDs were rejected. |
| Layout and regression | Pass | Checked 680 × 450, 900 × 580 and 1100 × 660 at 100% and 150% Windows scaling. The covers were individually clickable and shelf controls fit without horizontal scrolling. All 109 tests passed with `.\.venv\Scripts\python.exe -B -m unittest discover -s tests`. |

**Review captures** The Desk, shelf, preset menu and custom color picker are in `build/dev007a-checks/screenshots`.

## DEV-007B — Rich-text notebooks and inline images

**Environment** Windows x64, CPython 3.14.11 and PySide6 6.12.1. Used temporary databases and local test images. The example diagram was drawn with Qt for the review captures.

| Check | Result | Evidence |
| --- | --- | --- |
| Schema v8 and legacy content | Pass | Fresh initialization and upgrades from v1–v7 passed with verified backups and repeat startup. An injected failure after adding the image table rolled back every upgrade path. A v7 notebook retained its exact UTF-8 bytes, including Unicode, literal tags, CRLF, blank lines and nonbreaking space. Its cover color survived. |
| Formatting and drafts | Pass | Headings, bold, italic, underline, bullets and numbering survived reopening. Resizing kept the draft and its modified state. Canceling navigation preserved the draft. Existing save, discard and deletion prompts passed regression tests. |
| Images and resource isolation | Pass | PNG and JPEG bytes survived reopening. Large images scaled proportionally and small images kept their size. Rejected invalid files, files above 10 MiB, sides above 8192 pixels and images above 16 million pixels. Local paths, remote URLs and unknown image IDs failed to resolve. Pasted HTML could not insert an external image. |
| Transactions and deletion | Pass | SQLite triggers rejected the body update and image insert in separate runs. Both preserved the previous saved version and draft. Retry succeeded. Removing an image removed its saved row, and undo restored it. Confirmed deletion removed only the chosen notebook’s images. |
| Windows restart and layout | Pass | A native v7 upgrade and a second process reopened formatted content and a PNG after the source was renamed. Checked 680 × 450, 900 × 580 and 1100 × 660 at 100% and 150% scaling. The toolbar remained accessible and the editor had no horizontal overflow. |
| Regression suite | Pass | All 119 tests passed with `.\.venv\Scripts\python.exe -B -m unittest discover -s tests`. |

**Review captures** The formatted page and narrower inline-image view are in `build/dev007b-checks/screenshots`. The restart used local data. A separate system test with the network disconnected remains open.

## DEV-007C — Notebook library and collections

**Environment** Windows x64, CPython 3.14.11 and PySide6 6.12.1. Used temporary databases and native Windows Qt windows.

| Check | Result | Evidence |
| --- | --- | --- |
| Schema v9 | Pass | Fresh initialization, verified backups, repeat startup and upgrades from v1–v8 passed. A failure after adding the collection field rolled back each upgrade. The v8 fixture preserved notebook IDs, cover colors, formatted bodies and image bytes. A second Windows process reopened a migrated notebook with its image and collection membership intact. |
| Collection management | Pass | All displayed every notebook and disabled collection rename and deletion. Tested creation, rename, blank and reserved names, duplicate names, moves and deletion. Deletion preserved the notebooks, rich text, images and covers. |
| Navigation and drafts | Pass | Opening a cover selected its persistent ID. Switching from the editor sidebar, returning to the library, changing modules and closing the window respected draft prompts. Moving a notebook left its saved body and draft intact. A canceled return kept the editor open. |
| Library state and layout | Pass | Returning from the editor restored the selected collection and scroll position, including after a move. Windows checks covered 680 × 450, 900 × 580 and 1100 × 660 at 100% and 150% scaling. The editor header wrapped at the minimum width with the sidebar open. |
| Regression suite | Pass | All 125 tests passed with `.\.venv\Scripts\python.exe -B -m unittest discover -s tests`. |

**Review captures** The library, collection view and editor with its sidebar open are in `build/dev007c-checks/screenshots`.

## DEV-007C follow-up — Collection actions and recent notebooks

**Environment** Windows x64, CPython 3.14.11 and PySide6 6.12.1. Used temporary databases and native Qt windows.

| Check | Result | Evidence |
| --- | --- | --- |
| Schema v10 | Pass | Fresh initialization, verified backups, repeat startup and upgrades from v1–v9 passed. Forced failure after adding the opening sequence rolled back every upgrade. A native v9 upgrade and a second process preserved existing IDs, formatted text, images, collection membership, covers, memo records and document metadata. |
| Move to Collection | Pass | The visible library menu distinguished duplicate titles by ID. Moving or clearing membership refreshed the shelf and editor sidebar. Moving a notebook preserved its stored body and unsaved edits. The library action left opening order intact. |
| Recent notebooks | Pass | Opening a notebook placed its cover in front. Reopening an earlier notebook moved it back to the top. The Desk used descending IDs for unopened notebooks. Canceled navigation and an injected load failure issued no order update. The Windows restart restored the order. |
| Layout and regression | Pass | Verified the editor and library at 680 × 450, 900 × 580 and 1100 × 660, at 100% and 150% scaling. The editor header wrapped with the sidebar open. Returning to the library retained the filter and scroll position. All 130 tests passed with `.\.venv\Scripts\python.exe -B -m unittest discover -s tests`. |

**Review captures** Updated screenshots are in `build/dev007c-checks/screenshots`.

## DEV-007C-FIX — Notebook navigation and export

Windows 10 22H2 x64 (build 19045), CPython 3.14.11, SQLite 3.50.4 and pip 26.3. Used temporary databases and export folders. The project `.venv` matched the pins in [requirements-windows-x64.txt](requirements-windows-x64.txt), including python-docx 1.2.0, lxml 6.2.1 and typing-extensions 4.15.0. Verified with `.\.venv\Scripts\python.exe -m pip freeze --all` and `.\.venv\Scripts\python.exe -m pip check`. No dependency conflicts.

| Check | Result | Evidence |
| --- | --- | --- |
| Cover actions and navigation | Pass | Native Qt checks opened the menu by mouse context event and Shift+F10. Tested all five actions, keyboard activation of the sidebar and back arrow, canceled navigation and draft preservation. The selected collection and scroll position survived return at 680 × 450, 900 × 580 and 1100 × 660 at 100% and 150% scaling. |
| Recent order | Pass | Reopening an older notebook moved it to the top of All and its collection. Reinitializing the database and opening a new window retained the order. Canceling a switch or failing to load a notebook left the order intact. |
| Export safety | Pass | Canceling the chooser or declining replacement preserved the destination. Confirmed replacement exported the saved snapshot. Injected flush and publication failures preserved existing bytes and removed temporary files. All three exports preserved the draft, modified flag and database rows, including recent-use order. |
| TXT and DOCX | Pass | Verified literal Unicode and HTML-like text, line endings in plain TXT, list markers and image placeholders. Reopened DOCX with python-docx and checked headings, emphasis, list styles, editable Unicode, inline image proportions and long-title handling. |
| PDF | Pass | Qt PDF recovered all 250 lines in order within page bounds and rendered the embedded image. A native four-page test placed a tall image on its own page with the preceding and following text intact. |
| Windows packaging | Pass | Built a disposable export check with PyInstaller 6.22.3, `--onedir --console --collect-data docx`. With only Windows directories on PATH, the executable exported TXT, PDF and DOCX, reopened the Word file with its inline image and recovered all 150 numbered lines across four PDF pages. Qt text extraction split some words across lines. Checked the rendered page and compared the extracted text ignoring whitespace. |
| Regression suite | Pass | All 138 tests passed with `.\.venv\Scripts\python.exe -B -m unittest discover -s tests`. |
| Microsoft Word and clean-machine installation | Not Run | Word may reflow text, change fonts and spacing, continue list numbering and paginate differently from the editor. Verify the layout in Word and repeat the packaged checks on a clean offline Windows machine during release testing. |

## DEV-008 — Document folder, library and reader

Windows 10 22H2 x64, CPython 3.14.11, PySide6 6.12.1 and schema v10. Used temporary databases, generated two-page PDFs and native Qt windows.

| Check | Result | Evidence |
| --- | --- | --- |
| Desk and library | Pass | The folder opened the library and showed the active count for zero, one and multiple documents. Repeated Desk refreshes rendered no thumbnails. Verified combined search and category filters, duplicate titles, a user category named All, rename, category changes and confirmed or canceled removal. |
| First-page covers | Pass | Checked visible-only rendering, cache reuse and loading after scrolling. The test PDF had a red first page and blue second page. A delayed result for a reused database ID left the replacement cover intact. A simulated password requirement produced a fallback cover and prompted only on explicit open. |
| Reader and navigation | Pass | Verified explicit opening, page entry, page limits, zoom in and out, Fit and Back. Back retained search, category and scroll position. Windows file renames succeeded after leaving the reader, navigating away and closing the window. Selection alone left the reader closed. |
| Windows locks and recovery | Pass | A held preview handle deferred confirmed removal without blocking navigation. An external lock kept the row pending until retry. The original file survived. Existing tests passed for active imports, malformed markers, unsafe paths, stale IDs and interrupted removals. |
| Layout | Pass | Checked 680 × 450, 900 × 580 and 1100 × 660 at 100% and 150% scaling. Opened context menus using mouse events and Shift+F10. Verified toolbar visibility, library scrolling and full-width reading area. Corrected zoom from Fit and reran both scales. |
| Regression suite | Pass | All 144 tests passed with `.\.venv\Scripts\python.exe -B -m unittest discover -s tests`, including 26 document tests. |
| Native file picker and encrypted PDF | Not Run | Automated import supplied a temporary source path. Password handling used a simulated Qt PDF error. Verify the native chooser and an encrypted PDF during final Windows testing. |

**Review captures** See `build/dev008-checks/screenshots` for the Desk, library and reader at 1100 × 660. The screenshots use generated study PDFs.

## DEV-009 — Focus cycle and listening modes

Windows 10 22H2 x64, CPython 3.14.11, PySide6 6.12.1 and Qt Multimedia. Used temporary application data and the original local piano recording.

| Check | Result | Evidence |
| --- | --- | --- |
| Cycle and timing | Pass | Controlled-clock tests covered running and paused breaks, repeated Skip Break, Restart Cycle, expired deadlines, delayed refreshes and fractional pause/resume. Cancellation restored the configured study duration and produced no extra notice. Reset retained the current phase and its existing completion boundary. |
| Modes and navigation | Pass | Silent hid and disabled playback controls. Switching modes retained the timer deadline and volume. Music required Play after selection and after returning from Silent. Completion notices remained visible in Silent. Tested navigation across all four modules and the Desk. |
| Local recording | Pass | The archive contained 31 MP3s. Extracted only the first Aria to `.local-data/piano-aria.mp3` and verified its CRC. Qt decoded the 299.52-second recording. Pause held position, Resume advanced it, and seeking near the end confirmed looping. Missing-file and device errors left the timer running. |
| Output volume | Pass | Windows audio session peak readings on the same passage rose from 0.004711 at 12% to 0.011779 at 30%. At 0% the peak was zero. These readings measure the application output signal. |
| Layout | Pass | Checked 680 × 450, 900 × 580 and 1100 × 660 at 100% and 150% scaling. The countdown, break controls and music controls fit. Captures are in `build/dev009-checks/screenshots`. |
| Packaged playback | Pass | Ran a PyInstaller 6.22.3 one-folder Windows test executable with only Windows directories on PATH. Python network calls were blocked during the test. The external WAV fixture played, paused and resumed. Navigation and Silent preserved the countdown. Inspected the package and verified the private archive, MP3 and test WAV were absent. Git ignored the archive and extracted recording. |
| Regression suite | Pass | All 148 tests passed with `.\.venv\Scripts\python.exe -B -m unittest discover -s tests`, including 16 Focus tests. |
| Listening and clean offline Windows | Not Run | Physical speaker or headphone audibility requires a listener. The development machine's network state could not be confirmed. A clean Windows test with networking disabled remains open. |

## DEV-009A — Compact music player

Windows 10 22H2 x64, CPython 3.14.11, PySide6 6.12.1. Used temporary application data and local audio files.

| Check | Result | Evidence |
| --- | --- | --- |
| Playlist and controls | Pass | Added ten files alongside the local piano entry. The list scrolled and distinguished equal titles by row and path. Keyboard activation started playback. Previous and Next switched sources. With Repeat off, a natural end advanced to the next entry. Tests covered Play, Pause, Resume, volume, repeat and missing files. |
| Silent and timer | Pass | Silent stopped playback and hid the player and popup. Delayed end and playback-state signals during Silent and after returning to Music did not restart audio. Track operations preserved the countdown. Closing released the temporary files. |
| Windows layout | Pass | At 680 × 450, 900 × 580 and 1100 × 660 with 100% and 150% scaling, the bar was 520 × 34 logical pixels and the countdown was at least 95 pixels high. The popup started closed and dismissed with Escape. See `build/dev009a-review/compact.png` and `playlist.png`. |
| Packaged playback | Pass | The PyInstaller test executable used external WAV entries with Python network calls blocked. Verified selection, pause, resume, navigation, switching tracks and Silent. The package contained neither the private archive nor the recording or WAV fixture. Git ignored both private assets. |
| Regression suite | Pass | All 151 tests passed with `.\.venv\Scripts\python.exe -B -m unittest discover -s tests`, including 19 Focus tests. |
| Physical listening and clean offline Windows | Not Run | The packaged test ran on the development machine. Host network disconnection and speaker audibility remain unverified. |

## DEV-010 — Bulk expired memo cleanup

Windows 10 22H2 x64, CPython 3.14.11 and PySide6 6.12.1. Tests used temporary SQLite databases and a controlled clock.

| Check | Result | Evidence |
| --- | --- | --- |
| Eligibility and retention | Pass | Moved past text and scheduled memos with a shared timestamp. Excluded today's midnight event, future and undated memos. Existing bin timestamps survived. Reopened the database, restored original content and metadata, and verified purge at exactly 14 days. |
| Confirmation and date changes | Pass | Cancel preserved all records. Changing eligible IDs while keeping the count constant required a new confirmation. Simulated midnight while the prompt was open and verified renewed consent and the updated count. |
| Rollback | Pass | A SQLite trigger raised an error on the second row. All three eligible records remained active and the bin stayed empty. |
| Windows interface | Pass | The Today filter remained selected while cleanup covered all dates. The board, calendar, Desk and bin refreshed. Verified Cancel as the default, the all-dates message and the footer at 680 × 450, 900 × 580 and 1100 × 660 at 100% and 150% scaling. |
| Regression suite | Pass | All 156 tests passed with `.\.venv\Scripts\python.exe -B -m unittest discover -s tests`, including 14 memo lifecycle tests. |

## DEV-011A — Document collections and Desk folders

Windows 10 22H2 x64, CPython 3.14.11 and PySide6 6.12.1. Used temporary databases and PDF fixtures.

| Check | Result | Evidence |
| --- | --- | --- |
| Schema v11 | Pass | Checked fresh initialization, upgrades from v1–v10, verified backups and repeat startup. Injected a failure after collection migration on each upgrade path and verified full rollback. Preserved document IDs, legacy category text, paths, pending flags, file bytes, notebook opening order, images and memos. |
| Category migration | Pass | Verified distinct assignments for All, All (category), Unfiled, Class and class. Uncategorized became unfiled. SQLite foreign key checks passed. |
| Collection operations | Pass | Verified creation, name validation, rename, import into a collection, move, unfiling and restart. Canceling deletion retained membership. Confirmed deletion preserved document records and the original and managed PDF bytes. Stale and pending document moves were rejected. |
| Desk and library | Pass | Verified counts for All, Unfiled, named and empty collections. Pending removals were excluded from active counts. Horizontal scrolling and keyboard activation opened the correct collection, clearing the previous search. Returning from the reader preserved the collection. |
| Windows layout | Pass | Checked 680 × 450, 900 × 580 and 1100 × 660 at 100% and 150% scaling. The folder strip stayed within the Desk area and keyboard focus revealed off-screen folders. Captures are in `build/dev011a-review`. |
| Regression suite | Pass | All 162 tests passed with `.\.venv\Scripts\python.exe -B -m unittest discover -s tests`, including 57 storage and document tests. |

## DEV-012 — Collection controls and Focus interaction

Windows 10 22H2 x64, CPython 3.14.11 and PySide6 6.12.1. Used temporary databases and the local WAV fixture.

| Check | Result | Evidence |
| --- | --- | --- |
| Collection controls | Pass | Both libraries used a 34-pixel plus button and the same Rename and Delete menu. Checked mouse context events and Shift+F10, protected virtual rows, creation, rename, canceled deletion and preservation of notebooks and managed PDFs. |
| Desk | Pass | All included unassigned documents, with no separate Unfiled folder. The library retained its Unfiled filter. |
| Focus | Pass | Starting a new session played the selected file. Starting the next phase from the banner issued no second play request for music already playing. Timer Resume preserved a manual music pause. Silent stopped playback. Missing files and device or format errors left the timer running. |
| Windows layout | Pass | Checked 680 × 450, 900 × 580 and 1100 × 660 at 100% and 150% scaling. The mode selector stayed above the countdown. Playback icons and the compact bar stayed within the available area. |
| Regression suite | Pass | All 164 tests passed with `.\.venv\Scripts\python.exe -B -m unittest discover -s tests`. Separate pre-integration runs passed for DEV-008 (144 tests) and DEV-011A (162 tests with preceding patches applied). |

## Global typography

Windows 10 x64, PySide6 6.12.1 and PyInstaller 6.22.3. Used temporary data.

| Check | Result | Evidence |
| --- | --- | --- |
| Interface and fallback | Pass | Qt resolved Nunito Sans at weights 400, 600 and 700. Checked navigation, buttons, sticky notes, covers and the countdown. Chinese, Japanese and Korean sample strings produced valid glyphs using Windows fallback fonts. |
| Wrapping and resizing | Pass | Checked all modules at 680 × 450, 900 × 580 and 1100 × 660 at 100%, 125% and 150% scaling. Mixed-script memos and long words retained their text without horizontal overflow. |
| Content | Pass | Compared rich notebook HTML, font and size before and after registration. PDF bytes and rendered page pixels matched. |
| Windows bundle | Pass | Built with `MyDesk.spec` and launched from a temporary directory with a Windows-only PATH. Compared the rendered title to the source app and checked the font and license bytes. The [packaged Desk capture](build/typography-checks/packaged.png) shows mixed-script text. |
| Regression | Pass | All 164 tests passed in the regular suite and with Nunito Sans registered in the offscreen test process. |
