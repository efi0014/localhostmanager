"""单实例保护：通过命名互斥量（Windows）防止重复启动多个 GUI。"""
import sys
from core.logger import get_logger

log = get_logger("single_instance")

# 用于全局命名的唯一字符串（可改成你自己的标识）
_MUTEX_NAME = "LocalhostServiceManager_SingleInstance_7f3a"


class SingleInstanceGuard:
    """持有 Windows 命名 mutex，构造时若已被持有则返回 already_running=True。"""

    def __init__(self):
        self._mutex = None
        self.already_running = False
        try:
            import win32event
            import win32api
            # 先尝试打开已有 mutex
            try:
                win32event.OpenMutex(win32event.MUTEX_MODIFY_STATE, False, _MUTEX_NAME)
                self.already_running = True
                return
            except win32api.error:
                pass
            # 创建新 mutex 并持有
            self._mutex = win32event.CreateMutex(None, False, _MUTEX_NAME)
        except ImportError:
            # 非 Windows 或缺少 pywin32：退化为文件锁
            import os
            import tempfile
            self._lockfile = os.path.join(tempfile.gettempdir(), _MUTEX_NAME + ".lock")
            import fcntl  # type: ignore (仅类 Unix)
            try:
                self._fh = open(self._lockfile, "w")
                fcntl.flock(self._fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except (IOError, OSError):
                self.already_running = True
        except Exception as exc:
            log.warning("单实例检测失败: %s", exc)

    def release(self) -> None:
        if self._mutex is not None:
            try:
                import win32event
                win32event.ReleaseMutex(self._mutex)
                self._mutex.Close()
            except Exception:
                pass
            self._mutex = None


# 模块级便捷函数：返回 True 表示已有实例在运行，不应继续启动
def is_already_running() -> bool:
    guard = SingleInstanceGuard()
    return guard.already_running