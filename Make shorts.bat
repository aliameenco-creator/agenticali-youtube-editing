@echo off
REM Opens AgenticAli Shorts: drop many voiceovers / face videos, review each short
REM on its timeline, approve, render them all. "Long videos" in the app opens the Studio.
cd /d "%~dp0"
python _tools\shorts\app.py %*
if errorlevel 1 pause
