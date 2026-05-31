#Requires -Version 5.1
# encoding: utf-8

Write-Host "==========================================" -ForegroundColor Cyan
Write-Host "  qtmonitor Windows 打包脚本 (PowerShell)" -ForegroundColor Cyan
Write-Host "==========================================" -ForegroundColor Cyan
Write-Host ""

# 检查 Python
$py = Get-Command python -ErrorAction SilentlyContinue
if (-not $py) {
    Write-Host "[错误] 未检测到 Python，请先安装 Python 3.10+" -ForegroundColor Red
    Read-Host "按 Enter 退出"
    exit 1
}

# 安装 PyInstaller
Write-Host "[1/4] 检查 PyInstaller ..." -ForegroundColor Yellow
$pi = pip show pyinstaller 2>$null
if (-not $pi) {
    Write-Host "        正在安装 PyInstaller ..." -ForegroundColor DarkGray
    pip install pyinstaller
} else {
    Write-Host "        PyInstaller 已安装" -ForegroundColor DarkGray
}

# 安装依赖
Write-Host "[2/4] 安装项目依赖 ..." -ForegroundColor Yellow
if (Test-Path "requirements.txt") {
    pip install -r requirements.txt
} else {
    Write-Host "        未找到 requirements.txt，跳过" -ForegroundColor DarkGray
}

# 清理旧构建
Write-Host "[3/4] 清理旧构建 ..." -ForegroundColor Yellow
if (Test-Path "build") { Remove-Item -Recurse -Force "build" }
if (Test-Path "dist")  { Remove-Item -Recurse -Force "dist" }

# 执行打包
Write-Host "[4/4] 开始打包 ..." -ForegroundColor Yellow
pyinstaller qtmonitor.spec --clean

if ($LASTEXITCODE -ne 0) {
    Write-Host ""
    Write-Host "[错误] 打包失败！" -ForegroundColor Red
    Read-Host "按 Enter 退出"
    exit 1
}

Write-Host ""
Write-Host "==========================================" -ForegroundColor Green
Write-Host "  打包完成！" -ForegroundColor Green
Write-Host "  输出目录: dist\qtmonitor\" -ForegroundColor Green
Write-Host "  可执行文件: dist\qtmonitor\qtmonitor.exe" -ForegroundColor Green
Write-Host "==========================================" -ForegroundColor Green
Read-Host "按 Enter 退出"
