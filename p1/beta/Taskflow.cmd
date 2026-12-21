@echo off
setlocal
chcp 65001 >nul
set "PYTHONUTF8=1"
py -3 -I -B -c "import sys;sys.exit(sys.version_info < (3,13))" >nul 2>&1
if not errorlevel 1 (
  py -3 -I -B -X utf8 "%~dp0setup.py" %*
  goto :end
)
python -I -B -c "import sys;sys.exit(sys.version_info < (3,13))" >nul 2>&1
if not errorlevel 1 (
  python -I -B -X utf8 "%~dp0setup.py" %*
  goto :end
)
echo Python 3.13+ required. Install for current user from https://www.python.org/downloads/windows/ then retry.
if "%~1"=="" pause
exit /b 1
:end
set "RESULT=%ERRORLEVEL%"
if "%~1"=="" pause
exit /b %RESULT%
