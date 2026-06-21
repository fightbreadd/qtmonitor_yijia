@echo off
REM 启动 qtmonitor（确保工作目录为 exe 所在目录，以便读取同目录的 .env）
cd /d "%~dp0"
qtmonitor.exe
