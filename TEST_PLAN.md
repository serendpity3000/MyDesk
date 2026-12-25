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
