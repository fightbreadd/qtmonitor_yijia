@echo off
REM ============================================================
REM  qtmonitor SSH 隧道（Windows 客户端用）
REM    8765: WebSocket 数据推送（运行主程序/打包 exe 必需）
REM    5901: VNC 远程查看界面(本机5900被占用，改用5901)（不需要可删除对应 -L 行）
REM  使用方法：双击运行 -> 输入 SSH 密码 -> 保持窗口开着
REM ============================================================

set SERVER_IP=10.0.0.31
set SSH_USER=mgadmin
REM 如使用私钥登录，取消下一行注释并改成实际路径
REM set SSH_KEY=-i "%USERPROFILE%\.ssh\id_rsa"

:reconnect
echo.
echo [%date% %time%] 正在建立 SSH 隧道到 %SSH_USER%@%SERVER_IP% ...
echo   本地 8765 -^> 服务器 127.0.0.1:8765  (WebSocket 数据)
echo   本地 5901 -^> 服务器 127.0.0.1:5900  (VNC 界面)
echo.

ssh -N -o ServerAliveInterval=30 -o ServerAliveCountMax=3 -o ExitOnForwardFailure=yes ^
    -L 8765:127.0.0.1:8765 ^
    -L 5901:127.0.0.1:5900 ^
    %SSH_KEY% %SSH_USER%@%SERVER_IP%

echo.
echo [%date% %time%] 隧道已断开，5 秒后自动重连...（按 Ctrl+C 退出）
timeout /t 5 /nobreak >nul
goto reconnect
