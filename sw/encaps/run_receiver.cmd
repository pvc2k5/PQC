@echo off
cd /d "%~dp0"
python apps\receiver_app\app.py
if errorlevel 1 pause
