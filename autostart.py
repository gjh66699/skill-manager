# -*- coding: utf-8 -*-
"""管理 Skills Manager 的开机自启

用法：
    python autostart.py on     开启
    python autostart.py off    关闭
    python autostart.py status 查看状态
"""
import sys
from pathlib import Path

import win32com.client

HUB = Path(r"D:\devtool-hub")
PYW = Path(r"C:\Users\gjh66\.workbuddy\binaries\python\envs\default\Scripts\pythonw.exe")
LAUNCH = HUB / "launch.py"
ICO = HUB / "icons" / "app.ico"
LNK = (Path.home() / "AppData" / "Roaming" / "Microsoft" / "Windows"
       / "Start Menu" / "Programs" / "Startup" / "Skills Manager.lnk")


def enable():
    if not (PYW.is_file() and LAUNCH.is_file()):
        print("缺少 pythonw 或 launch.py")
        return 1
    LNK.parent.mkdir(parents=True, exist_ok=True)
    shell = win32com.client.Dispatch("WScript.Shell")
    lnk = shell.CreateShortCut(str(LNK))
    lnk.TargetPath = str(PYW)
    # --silent：开机只拉起服务，不弹浏览器
    lnk.Arguments = f'"{LAUNCH}" --silent'
    lnk.WorkingDirectory = str(HUB)
    lnk.IconLocation = f"{ICO},0"
    lnk.Description = "Skills Manager 开机静默启动"
    lnk.save()
    print("已开启开机自启")
    print("  快捷方式:", LNK)
    return 0


def disable():
    if LNK.is_file():
        LNK.unlink()
        print("已关闭开机自启")
    else:
        print("当前没有开启开机自启")
    return 0


def status():
    print("开机自启:", "已开启" if LNK.is_file() else "未开启")
    if LNK.is_file():
        print("  快捷方式:", LNK)
    return 0


if __name__ == "__main__":
    act = (sys.argv[1] if len(sys.argv) > 1 else "status").lower()
    sys.exit({"on": enable, "off": disable, "status": status}.get(act, status)())
