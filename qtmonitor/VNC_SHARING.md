# qtmonitor 远程共享使用指南（SSH + TigerVNC）

> 适用场景：qtmonitor 运行在本机（Xvfb 虚拟桌面 :99），其他人通过 SSH 隧道 + TigerVNC 远程查看/操作界面。
> 更新日期：2026-08-17

---

## 1. 原理

```
观看者电脑                          本机（运行 qtmonitor）
┌──────────────┐   SSH 隧道      ┌─────────────────────────┐
│ ssh -N -L    │ ──────────────► │ sshd (端口 22)           │
│ 5900:127.0.0.1:5900            │                          │
│ TigerVNC ──► 127.0.0.1:5900 ──►│ x11vnc 127.0.0.1:5900 ──►│ Xvfb :99 (qtmonitor 界面)
└──────────────┘                 └─────────────────────────┘
```

- VNC 流量全部走 SSH 隧道加密，x11vnc 只监听本机回环地址，**不暴露任何额外端口**。
- x11vnc 以 `-shared` 运行，**多人可同时连接**，都看到同一个桌面、都能操作（共享控制）。
- 无需给观看者安装 qtmonitor，也无需打包 exe——他们只需要 SSH 客户端和 TigerVNC Viewer。

---

## 2. 服务端（本机）一次性设置

### 2.1 为观看者创建受限 SSH 账号

每个观看者一个账号（也可以多人共用一个）：

```bash
cd /home/mgadmin/qtmonitor

# 方式一：密码登录（简单）
sudo bash setup_viewer.sh viewer1

# 方式二：密钥登录（推荐，让对方先把他的 id_rsa.pub / id_ed25519.pub 发给你）
sudo bash setup_viewer.sh viewer1 ~/viewer1.pub
```

脚本创建的用户：**不能登录 shell、不能访问文件**，只允许把端口转发到 `127.0.0.1:5900`（VNC）。

### 2.2 确认 qtmonitor 在运行

```bash
bash /home/mgadmin/qtmonitor/start.sh   # 启动/重启（Xvfb + x11vnc + server + 主程序）
ss -tln | grep 5900                      # 应只看到 127.0.0.1:5900
```

### 2.3 把以下信息发给观看者

- 本机 IP / 域名（即你平时 SSH 用的地址）
- 他的 SSH 用户名和密码（或告知用密钥）

---

## 3. 观看者侧操作（Windows）

### 3.1 安装软件

1. **TigerVNC Viewer**：https://github.com/TigerVNC/tigervnc/releases 下载 `vncviewer64-*.exe`（免安装）。
2. SSH 客户端：Windows 10/11 自带（PowerShell 里直接用 `ssh`），或用 PuTTY。

### 3.2 建立 SSH 隧道

打开 **PowerShell**：

```powershell
ssh -N -L 5900:127.0.0.1:5900 viewer1@<服务器IP>
```

- 输入密码（首次连接输入 `yes` 确认指纹）。
- `-N` 表示不打开 shell，**窗口停在那里不动就是正常**，挂着即可；关闭窗口则断开。

PuTTY 用户：Connection → SSH → Tunnels → Source port 填 `5900`，Destination 填 `127.0.0.1:5900`，点 Add，再正常登录。

### 3.3 连接 VNC

打开 TigerVNC Viewer，地址填：

```
127.0.0.1:5900
```

点 Connect 即可看到 qtmonitor 界面（1920×1080 桌面）。无密码（安全由 SSH 隧道保证）。

### 3.4 日常使用顺序

1. 先开 PowerShell 跑 ssh 隧道（挂着不动）；
2. 再开 TigerVNC 连 `127.0.0.1:5900`；
3. 用完先关 TigerVNC，再关 PowerShell 隧道。

---

## 4. 常见问题

| 问题 | 排查 |
|---|---|
| TigerVNC 提示 Connection refused | SSH 隧道没建立或已断开，重新执行 3.2 |
| ssh 提示 Permission denied | 用户名/密码错；或用密钥时服务器没装好公钥（让管理员重跑 setup_viewer.sh） |
| 画面模糊/花屏 | TigerVNC Options → 把画质调高；本机 x11vnc 已用 arrow 光标防闪退 |
| 多人同时操作互相抢鼠标 | 正常现象（共享控制同一桌面），注意协调 |
| 想看但连不上，显示 IPv6 地址 ::1 | 隧道目标统一用 `127.0.0.1:5900`，不要用 `localhost:5900` |

---

## 5. 安全说明

1. **VNC 不直接暴露**：x11vnc 仅绑定 `127.0.0.1`（`-localhost -noipv6`，2026-08-17 修复了此前 `-listen localhost` 会额外暴露 IPv6 `[::]:5900` 的问题），外网无法绕过 SSH 直连 VNC。
2. **观看者权限边界**：受限账号只能转发 VNC 端口，但 **VNC 画面是共享控制的**——能看到界面的人就能点击交易按钮，请只把账号发给可信的人。
3. **WSS 8765 端口**：服务端监听在 `0.0.0.0:8765`（所有网卡）。虽然使用自签名证书加密，但任何能访问本机 8765 的人都能收到行情/委托推送。如不需要远程客户端直连，建议在防火墙中限制该端口来源。
4. **撤销观看者**：`sudo userdel -r viewer1` 即可，立即生效。
