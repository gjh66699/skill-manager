# -*- coding: utf-8 -*-
"""Skills Manager 启动器

双击后：
- 服务已在跑 → 直接开浏览器
- 服务没跑 → 后台静默启动（不弹黑窗口），就绪后开浏览器
- 启动失败 → 弹窗说明原因

用 pythonw.exe 运行本文件，全程无控制台窗口。
"""
import socket
import subprocess
import sys
import time
import webbrowser
from pathlib import Path

HUB_DIR = Path(__file__).resolve().parent
PORT = 8899
URL = f"http://127.0.0.1:{PORT}/"


def port_open(port=PORT, timeout=0.35):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(timeout)
        return s.connect_ex(("127.0.0.1", port)) == 0


def service_ok(timeout=1.5):
    """端口能连上不代表服务活着 —— 进程刚退出时端口会残留 TIME_WAIT，
       这时 port_open() 仍为 True。必须真正请求一次健康检查。"""
    import urllib.error
    import urllib.request
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/api/health",
                                    timeout=timeout) as r:
            return r.status == 200
    except Exception:
        return False


def notify_error(msg):
    """无控制台环境下的错误提示"""
    try:
        import tkinter as tk
        from tkinter import messagebox
        root = tk.Tk()
        root.withdraw()
        messagebox.showerror("Skills Manager 启动失败", msg)
        root.destroy()
    except Exception:
        pass


def main():
    # --silent：只确保服务在跑，不打开浏览器（开机自启用）
    silent = "--silent" in sys.argv

    if service_ok():
        if not silent:
            webbrowser.open(URL)
        return

    hub = HUB_DIR / "hub.py"
    if not hub.is_file():
        notify_error(f"找不到 {hub}\n请确认这个启动器放在 Skills Manager 目录里")
        return

    py = sys.executable
    creationflags = 0
    if sys.platform == "win32":
        # CREATE_NO_WINDOW + DETACHED_PROCESS：不弹窗、不随启动器退出
        creationflags = 0x08000000 | 0x00000008

    try:
        proc = subprocess.Popen(
            [py, str(hub), "--port", str(PORT)],
            cwd=str(HUB_DIR),
            creationflags=creationflags,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL,
            close_fds=True,
        )
    except Exception as e:
        notify_error(f"启动服务失败：{e}")
        return

    # 等到端口就绪，最多 20 秒
    for _ in range(80):
        if service_ok():
            if not silent:
                webbrowser.open(URL)
            return
        if proc.poll() is not None:          # 进程已退出
            break
        time.sleep(0.25)

    if silent:
        return
    notify_error(
        f"服务启动超时。\n\n"
        f"可能原因：\n"
        f"1. 端口 {PORT} 被其它程序占用\n"
        f"2. Python 环境异常\n\n"
        f"可以手动在目录里运行：\n  python hub.py --port {PORT}\n\n"
        f"目录：{HUB_DIR}"
    )


if __name__ == "__main__":
    main()
