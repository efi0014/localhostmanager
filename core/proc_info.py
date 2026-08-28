"""获取进程名、可执行文件路径与图标。

图标提取基于 exe 路径：
  1) 优先用 Qt 的 QFileIconProvider（QIcon，Windows 下自动取 exe 嵌入图标）
  2) 备选：Shell API 的 SHGetFileInfo（pywin32），返回 QPixmap
"""
import os
from typing import Dict, Optional

from PyQt6.QtCore import QSize
from PyQt6.QtGui import QIcon, QPixmap

from core.logger import get_logger

log = get_logger("proc_info")


def process_exe_path(pid: int) -> Optional[str]:
    """返回进程的可执行文件完整路径，失败返回 None。"""
    try:
        import psutil
        p = psutil.Process(pid)
        return p.exe() or None
    except Exception:
        return None


def _pid_for_port(port: int) -> Optional[int]:
    """返回监听给定端口的 PID（netstat 探测），失败 None。"""
    if not port:
        return None
    try:
        import psutil
        for c in psutil.net_connections():
            if c.status == "LISTEN" and getattr(c.laddr, "port", None) == port:
                return c.pid
    except Exception:
        pass
    return None


def exe_file_icon(exe_path: str, size: int = 32) -> Optional[QIcon]:
    """从 exe 路径提取文件图标（Windows）。"""
    if not exe_path or not os.path.isfile(exe_path):
        return None
    try:
        # 方式一：Qt 的 QFileIconProvider（按 exe 路径取，Windows 自动读嵌入图标）
        from PyQt6.QtWidgets import QFileIconProvider
        from PyQt6.QtCore import QFileInfo
        prov = QFileIconProvider()
        icon = prov.icon(QFileInfo(exe_path))
        if icon is not None and not icon.isNull():
            return icon
    except Exception:
        pass
    try:
        # 方式二：pywin32 Shell 图标
        import win32gui
        import win32ui
        from win32con import SHGFI_ICON, SHGFI_LARGEICON, SHGFI_SMALLICON
        import struct
        # SHGetFileInfo 取图标句柄
        from ctypes import windll, wintypes, byref
        class SHFILEINFO(wintypes.HANDLE):  # 简化：仅取 hIcon
            _fields_ = [
                ("hIcon", wintypes.HANDLE),
            ]
        info = SHFILEINFO()
        flags = SHGFI_ICON | (SHGFI_SMALLICON if size <= 24 else SHGFI_LARGEICON)
        res = windll.shell32.SHGetFileInfoW(
            exe_path, 0, byref(info), 0, flags
        )
        if res and info.hIcon:
            pm = QPixmap.fromWinHICON(int(info.hIcon))
            windll.user32.DestroyIcon(info.hIcon)
            return QIcon(pm)
    except Exception:
        pass
    return None


def process_icon(pid: int, size: int = 32) -> Optional[QIcon]:
    """根据 pid 获取进程图标（通过 exe 路径）。"""
    path = process_exe_path(pid)
    if not path:
        return None
    return exe_file_icon(path, size)


def build_scanned_record(it: Dict) -> Dict:
    """把扫描条目 + 进程名/exe 组装成服务记录（command 留空由用户补）。"""
    pid = it.get("pid")
    exe = process_exe_path(pid) if pid else None
    disp_name = it.get("process_name") or os.path.basename(exe or "") or f"扫描服务 :{it.get('port')}"
    return {
        "name": disp_name,
        "type": "process",
        "command": "",
        "working_dir": os.path.dirname(exe) if exe else "",
        "env": {},
        "service_name": "",
        "log_file": "",
        "container_name": "",
        "image": "",
        "port": it.get("port"),
        "health_check_url": "",
        "auto_start": False,
    }