@echo off
chcp 65001 >nul
echo ==========================================
echo   qtmonitor Windows 打包脚本
echo ==========================================
echo.

REM 检查 Python 是否安装
python --version >nul 2>&1
if errorlevel 1 (
    echo [错误] 未检测到 Python，请先安装 Python 3.10+
    pause
    exit /b 1
)

REM 安装/升级 PyInstaller
echo [1/4] 检查 PyInstaller ...
pip show pyinstaller >nul 2>&1
if errorlevel 1 (
    echo         正在安装 PyInstaller ...
    pip install pyinstaller
) else (
    echo         PyInstaller 已安装
)

REM 安装项目依赖
echo [2/4] 安装项目依赖 ...
if exist requirements.txt (
    pip install -r requirements.txt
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
    echo [错误] 打包失败！
    pause
    exit /b 1
)

echo.
echo ==========================================
echo   打包完成！
echo   输出目录: dist\qtmonitor\
echo   可执行文件: dist\qtmonitor\qtmonitor.exe
echo ==========================================
pause
