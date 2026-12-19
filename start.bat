@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ============================================
echo   火车票订票系统  一键启动
echo ============================================
where py >nul 2>nul
if %errorlevel%==0 (
    py -3 bootstrap.py %*
) else (
    where python >nul 2>nul
    if %errorlevel%==0 (
        python bootstrap.py %*
    ) else (
        echo [错误] 未找到 Python，请先安装 Python 3.9+ 并勾选 "Add to PATH"
        echo         下载地址： https://www.python.org/downloads/
    )
)
echo.
pause