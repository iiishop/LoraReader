@echo off
setlocal
cd /d "%~dp0"
pushd LoraReader || exit /b 1
call npm ci || exit /b 1
call npm run build || exit /b 1
popd
uv run --locked --no-dev app.py %*
