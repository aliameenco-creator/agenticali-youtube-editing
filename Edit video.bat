@echo off
REM Opens the AgenticAli Studio. Pick a screen recording and voice file per part,
REM or open a video you already made. Drag a video folder onto this file to open it directly.
cd /d "%~dp0"
python _tools\studio\edit.py %*
if errorlevel 1 pause
