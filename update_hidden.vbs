' Scheduled task helper: run publish.bat (update data + push to GitHub Pages) in a hidden window.
' No console window, no keyboard-focus steal.
' ASCII ONLY in this file. A UTF-8 Chinese comment gets misread as Big5 by Windows Script Host,
' which swallowed the line break and commented out the next line ("Object required: 'fso'", 2026-12-02).
Set fso = CreateObject("Scripting.FileSystemObject")
here = fso.GetParentFolderName(WScript.ScriptFullName)
Set sh = CreateObject("WScript.Shell")
rc = sh.Run("""" & here & "\publish.bat""", 0, True)
' Pass publish.bat's exit code (#46: the preflight gate verdict) back to Task Scheduler,
' otherwise "Last Run Result" would always be 0.
WScript.Quit rc
