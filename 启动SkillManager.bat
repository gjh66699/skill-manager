@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "PORT=8899"
set "URL=http://127.0.0.1:%PORT%/"

netstat -ano | findstr "LISTENING" | findstr ":%PORT% " >nul 2>&1
if %errorlevel%==0 (
    echo Skill Manager 已经在运行，直接打开浏览器…
    start "" "%URL%"
    timeout /t 2 >nul
    exit /b 0
)

rem 优先用 python，找不到试 py 启动器
where python >nul 2>&1
if %errorlevel%==0 (
    set "PY=python"
) else (
    where py >nul 2>&1
    if %errorlevel%==0 (set "PY=py") else (set "PY=python")
)

echo 正在启动 Skill Manager ^(端口 %PORT%^)…
echo 关闭这个窗口就会停止服务。
echo.
start "" "%URL%"
"%PY%" hub.py --port %PORT%
echo.
echo 服务已退出，错误码 %errorlevel%
pause
