# MyDesk

MyDesk is a local Windows study workspace. DEV-001 opens the Desk and four placeholder views for Memos and Schedule, Notebooks, Documents, and Focus.

## Install and run on Windows

Use CPython 3.14 x64. Open PowerShell in the project directory and run the following commands.

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-windows-x64.txt
.\.venv\Scripts\python.exe -m mydesk
```

With a workspace-local CPython distribution, use its executable to create `.venv`. DEV-001 used the official x64 NuGet package extracted under `.python\3.14.11`. With that layout, the first command is `.\.python\3.14.11\tools\python.exe -m venv .venv`. [CPython 3.14.11 x64 package](https://www.nuget.org/packages/python/3.14.11)

On first launch MyDesk creates `%LOCALAPPDATA%\MyDesk`, `mydesk.sqlite3`, and a `documents` subdirectory. Later launches use the same location. A startup dialog explains storage errors and databases that require a newer MyDesk version. For manual checks with disposable data, point `LOCALAPPDATA` to a temporary directory in a dedicated PowerShell session before launching MyDesk from that session.

## Run the automated tests

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m pip check
```

Each database test creates its own temporary data directory. The tests cover initial schema creation, persistence after reinitialization, newer and unfamiliar schemas, and filesystem errors.

## DEV-001 verification

DEV-001 passed its six acceptance criteria on Windows 10 22H2 x64. See the [test plan and results](TEST_PLAN.md) for evidence and the remaining Windows packaging and audio checks.
