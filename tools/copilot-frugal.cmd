@echo off
rem Windows shim for copilot_frugal.py: the py launcher when there is one, else python.
rem cmd.exe looks for a program in the current folder before PATH, and the current folder can be a project you
rem cloned: this variable turns that off, and where.exe is told to search PATH only.
setlocal
set "NoDefaultCurrentDirectoryInExePath=1"
"%SystemRoot%\System32\where.exe" /q $PATH:py.exe || goto :python
py -3 "%~dp0copilot_frugal.py" %*
exit /b %errorlevel%
:python
python "%~dp0copilot_frugal.py" %*
exit /b %errorlevel%
