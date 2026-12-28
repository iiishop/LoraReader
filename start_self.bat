@echo off
:: 中文编码方案选择（二选一）
:: 方案1: ANSI + GBK (默认中文环境)
chcp 936 >nul

:: 方案2: UTF-8 + 65001 (需配置控制台字体)
:: chcp 65001 >nul

:: 获取 ANSI 转义字符
for /f %%i in ('powershell -command "Write-Host ([char]27)"') do set "ESC=%%i"

:: 设置颜色代码
set "GREEN=%ESC%[32m"
set "BLUE=%ESC%[34m"
set "RED=%ESC%[31m"
set "YELLOW=%ESC%[33m"
set "RESET=%ESC%[0m"

:: 启用虚拟终端支持
reg add HKCU\Console /v VirtualTerminalLevel /t REG_DWORD /d 1 /f >nul 2>&1

title LoraReader
setlocal enabledelayedexpansion
echo.
echo %BLUE%[服务启动]%RESET%
start "LoraReader 后端" cmd /k "uv run --project backend backend/main.py"
start "LoraReader 前端" cmd /k "cd LoraReader && npm run dev"
timeout /t 5 >nul
start "" http://localhost:5173
echo %GREEN%[完成]%RESET% 服务已启动，浏览器即将打开
echo 注意：服务完全启动可能需要 30-60 秒
pause