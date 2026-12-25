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
