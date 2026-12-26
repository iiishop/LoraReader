@echo off
setlocal
cd /d "%~dp0"
uv run --locked --no-dev app.py %*
