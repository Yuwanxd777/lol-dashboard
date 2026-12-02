@echo off
rem LOL dashboard data update (local only; publish.bat pushes to GitHub)
rem
rem 2026-09-05: the step list moved into scripts\run_update.py so independent steps can run
rem in parallel (they are network-bound; running them one by one just adds up the waiting).
rem That file also prints per-step timing, which this .bat never did.
rem
rem   python scripts\run_update.py --dry-run     show the plan, run nothing
rem   python scripts\run_update.py --jobs 1      fully sequential (old behaviour)
rem   python scripts\run_update.py --only a,b    run only those steps (for testing)
rem
rem Two steps in the old sequential list had been silently dead since 2026-08-22:
rem the path strings had been written by a tool that expanded \t and \b, so
rem "scripts\trim_data_cols.py" held a TAB and "scripts\build_font_subset.py" a BACKSPACE.
rem Keep this file pure ASCII and never let an editor re-escape these paths.

cd /d "%~dp0"

rem 2026-12-02 (#4130): force UTF-8 for every python this shift starts.
rem Until that day's 15:18 reboot the system ANSI code page was 65001, so python wrote UTF-8
rem everywhere without being told. After the reboot it was 950 again: in the 22:00 shift 7 steps
rem whose print() carries an emoji died with UnicodeEncodeError (exit 1) - solo-queue ranks and
rem matches were not refreshed, yet preflight passed and the shift pushed.
rem PYTHONUTF8=1 pins the old behaviour (stdio AND the default open() encoding) whatever the
rem machine's code page is. chcp 65001 keeps the echo / date lines in update_log.txt UTF-8 like
rem every earlier shift (cp950 bytes there made the log mixed-encoding).
chcp 65001 >nul
set PYTHONUTF8=1

set LOG=update_log.txt
echo ==== %date% %time% ==== > "%LOG%"
echo ==== %date% %time% ==== > update_console.txt

rem 2026-09-06: capture run_update.py's own stdout/stderr too. The 2026-09-05 22:00 run
rem crashed after stage 2 and fell back to sequential (94 min instead of ~20), but the
rem traceback went to the hidden console and was lost. Now it lands in the log.
rem 2026-09-06 10:00 lesson: NEVER redirect into update_log.txt here. run_update.py opens that
rem same file itself; cmd's redirection holds it and Python gets PermissionError -> nothing runs.
rem Console output (summary + tracebacks) goes to update_console.txt; update_health.py reads both.
python scripts\run_update.py --jobs 4 >> update_console.txt 2>&1
if errorlevel 1 (
  echo run_update.py failed - falling back to sequential >> "%LOG%"
  python scripts\run_update.py --jobs 1 >> update_console.txt 2>&1
)

type "%LOG%"
