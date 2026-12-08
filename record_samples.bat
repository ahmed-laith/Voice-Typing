@echo off
rem Opens the voice sample recorder in your browser. Keep this window open while recording.
cd /d "%~dp0"
".venv\Scripts\python.exe" recorder.py
