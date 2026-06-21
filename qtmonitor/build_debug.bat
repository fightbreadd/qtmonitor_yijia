@echo off
cd /d "%~dp0"

REM 所有输出写入日志，方便双击运行闪退时排错
set "LOG=%~dp0build_debug.log"
call :main > "%LOG%" 2>&1
set "EXITCODE=%errorlevel%"

echo.
if %EXITCODE% neq 0 (
    echo [错误] 打包失败！退出码: %EXITCODE%
) else (
    echo [完成] 打包成功
)
echo 完整日志: %LOG%
type "%LOG%"
pause
exit /b %EXITCODE%

:main
title qtmonitor 打包脚本
echo ==========================================
echo   qtmonitor Windows 打包脚本
echo ==========================================
echo.

REM 检查 Python
python --version >nul 2>&1
if errorlevel 1 (
    echo [错误] 未检测到 Python！
    echo 请访问 https://www.python.org/downloads/ 安装 Python 3.10+
    echo 安装时务必勾选 "Add Python to PATH"
    exit /b 1
)
for /f "tokens=*" %%a in ('python --version') do echo [OK] 检测到: %%a

REM 检查 pip
pip --version >nul 2>&1
if errorlevel 1 (
    echo [错误] 未检测到 pip！
    exit /b 1
)

REM 安装 PyInstaller
echo [1/4] 检查 PyInstaller ...
pip show pyinstaller >nul 2>&1
if errorlevel 1 (
    echo         正在安装 PyInstaller ...
    pip install pyinstaller
    if errorlevel 1 (
        echo [错误] PyInstaller 安装失败！
        exit /b 1
    )
) else (
    echo         PyInstaller 已安装
)

REM 安装项目依赖
echo [2/4] 安装项目依赖 ...
if exist requirements.txt (
    pip install -r requirements.txt
    if errorlevel 1 (
        echo [错误] 依赖安装失败！
        exit /b 1
    )
) else (
    echo         未找到 requirements.txt，跳过
)

REM 清理旧构建
echo [3/4] 清理旧构建 ...
if exist build rmdir /s /q build
if exist dist  rmdir /s /q dist

REM 执行打包
echo [4/4] 开始打包 ...
pyinstaller qtmonitor.spec --clean

if errorlevel 1 (
    echo.
    echo [错误] 打包失败！请查看上方报错信息。
    exit /b 1
)

echo.
echo ==========================================
echo   打包完成！
echo   输出目录: dist\qtmonitor\
echo   可执行文件: dist\qtmonitor\qtmonitor.exe
echo ==========================================
exit /b 0