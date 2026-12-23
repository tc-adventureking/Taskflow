@echo off
"%~dp0python\python.exe" -I -B -X utf8 "%~dp0install.py" %*
exit /b %errorlevel%
