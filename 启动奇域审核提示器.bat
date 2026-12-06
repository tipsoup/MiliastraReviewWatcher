@echo off
chcp 65001 >nul
cd /d "%~dp0"

where pythonw >nul 2>nul
if %errorlevel%==0 (
    start "" pythonw -m src.main
    exit /b 0
)

where py >nul 2>nul
if %errorlevel%==0 (
    start "" py -3w -m src.main
    exit /b 0
)

where python >nul 2>nul
if %errorlevel%==0 (
    start "" python -m src.main
    exit /b 0
)

echo 未在系统 PATH 中找到 Python 环境，请先安装 Python 3.10+ 或直接运行独立打包的 .exe。
pause
