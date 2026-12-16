@echo off
cd /d "%~dp0..\..\.."
".venv\Scripts\python.exe" clients\windows\panel\demo.py
if errorlevel 1 pause
