@echo off
REM Zasbiz launcher — double-click to open the chat window.
REM Uses pythonw so no console window pops up.
cd /d "%~dp0"
start "" ".venv\Scripts\pythonw.exe" -m zasbiz.ui
