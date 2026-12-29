@echo off
setlocal
echo Close the launcher and study assistant before restoring.
choice /C YN /M "Restore V2.4 launcher code only? Your games and saves will be kept"
if not "%errorlevel%"=="1" exit /b
python -I "%~dp0restore_study.py"
pause
