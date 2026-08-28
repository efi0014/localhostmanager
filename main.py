"""本地服务管理器 - 程序入口。

功能：
- 统一管理 localhost 上的本地进程 / Windows 服务 / Docker 容器
- 启动/停止/重启、实时日志、状态监控（端口+健康检查）
- 开机自启动（GUI 本身 + auto_start 服务自动拉起）
- 单实例保护、系统托盘、管理员权限处理
"""
import ctypes
import os
import sys

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication, QMessageBox

# 让 `python main.py` 与 `python -m service-manager` 都能 import
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from core.config_manager import ConfigManager  # noqa: E402
from core.logger import setup_logger  # noqa: E402
from core.monitor import ServiceMonitor  # noqa: E402
from core.single_instance import is_already_running  # noqa: E402
from ui.main_window import MainWindow  # noqa: E402

log = None


def _is_admin() -> bool:
    """判断当前进程是否以管理员身份运行。"""
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def _relaunch_as_admin() -> None:
    """以管理员权限重新启动本程序（UAC 提示），当前进程退出。"""
    import subprocess
    import win32api  # pywin32

    script = os.path.abspath(sys.argv[0])
    try:
        if getattr(sys, "frozen", False):  # PyInstaller 打包
            params = subprocess.list2cmdline(sys.argv[1:])
            ctypes.windll.shell32.ShellExecuteW(
                None, "runas", sys.executable, f'"{script}" {params}', None, 1
            )
        else:
            win32api.ShellExecute(
                None, "runas", sys.executable, f'"{script}"', None, 1
            )
    except Exception as exc:
        QMessageBox.warning(None, "权限", f"无法以管理员身份重启: {exc}")
    sys.exit(0)


def main() -> int:
    global log

    # 开机自启动相关：若以管理员运行，写注册表时用 HKCU 依旧生效
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    app = QApplication(sys.argv)
    app.setApplicationName("本地服务管理器")

    log = setup_logger()
    log.info("=== 本地服务管理器启动 ===")

    # 单实例保护
    if is_already_running():
        QMessageBox.warning(None, "提示", "本地服务管理器已在运行中。")
        return 0

    # 配置
    config = ConfigManager()
    monitor = ServiceMonitor(interval=5.0)

    # 管理员权限提示（非强制：仅当存在 windows_service 类型时建议）
    _maybe_elevate_hint(config)

    win = MainWindow(config, monitor)
    win.show()
    return app.exec()


def _maybe_elevate_hint(config: ConfigManager) -> None:
    """若配置里包含 Windows 服务类型，提示用户当前权限可能不足。"""
    has_winsvc = any(s["type"] == "windows_service" for s in config.all())
    if not has_winsvc or _is_admin():
        return
    ret = QMessageBox.question(
        None,
        "权限提示",
        "检测到已配置 Windows 服务。\n管理 Windows 服务通常需要管理员权限。\n\n是否以管理员身份重新启动？",
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
    )
    if ret == QMessageBox.StandardButton.Yes:
        _relaunch_as_admin()


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        if log:
            log.exception("程序异常退出")
        import traceback
        try:
            QMessageBox.critical(None, "错误", f"程序异常: {exc}\n\n{traceback.format_exc()}")
        except Exception:
            print("程序异常:", exc)
        sys.exit(1)