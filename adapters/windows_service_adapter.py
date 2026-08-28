"""Windows 服务类型适配器：通过 pywin32（SCM）控制已注册的服务。"""
from typing import Dict, List, Optional, Tuple

from adapters.base import (
    ServiceAdapter,
    STATE_RUNNING,
    STATE_STOPPED,
    STATE_ERROR,
    STATE_UNKNOWN,
)
from core.logger import get_logger

log = get_logger("winsvc_adapter")

# win32service 常量（延迟导入，避免非 Windows 环境 import 失败）
try:
    import win32service
    import win32serviceutil
    import pywintypes
    _WIN32 = True
except ImportError:
    _WIN32 = False

# 服务状态映射
_SVC_STATUS_MAP = {
    win32service.SERVICE_STOPPED: STATE_STOPPED,
    win32service.SERVICE_START_PENDING: STATE_RUNNING,
    win32service.SERVICE_STOP_PENDING: STATE_RUNNING,
    win32service.SERVICE_RUNNING: STATE_RUNNING,
    win32service.SERVICE_CONTINUE_PENDING: STATE_RUNNING,
    win32service.SERVICE_PAUSE_PENDING: STATE_RUNNING,
    win32service.SERVICE_PAUSED: STATE_RUNNING,
} if _WIN32 else {}


class WindowsServiceAdapter(ServiceAdapter):
    """封装 SCM 中已注册的 Windows 服务。

    说明：Windows 服务通常不直接暴露 stdout，日志读取依赖于用户在配置
    中指定的日志文件路径（record["log_file"]）。
    """

    def __init__(self, record: Dict):
        super().__init__(record)
        self.service_name = record.get("service_name") or ""

    # 当 win32 不可用时报错，避免崩溃
    def _ensure_win32(self) -> Tuple[bool, str]:
        if not _WIN32:
            return False, "当前环境缺少 pywin32，无法管理 Windows 服务"
        if not self.service_name:
            return False, "未配置服务名 (service_name)"
        return True, ""

    def _query(self):
        """查询服务状态，返回 win32service 状态整型值。

        win32serviceutil.QueryServiceStatus 返回形如
        (scvType, currentState, controlsAccepted, win32ExitCode,
         serviceSpecificExitCode, checkPoint, waitHint) 的元组，
        其中第 2 个元素即当前服务状态码。
        """
        ok, msg = self._ensure_win32()
        if not ok:
            raise RuntimeError(msg)
        status = win32serviceutil.QueryServiceStatus(self.service_name)
        if isinstance(status, (tuple, list)):
            return status[1]
        return status

    # ---- 生命周期 ----
    def start(self) -> Tuple[bool, str]:
        ok, msg = self._ensure_win32()
        if not ok:
            return False, msg
        try:
            if self.get_status() == STATE_RUNNING:
                return True, "服务已在运行"
            win32serviceutil.StartService(self.service_name)
            return True, "启动命令已发送"
        except pywintypes.error as exc:
            return False, f"启动失败: {exc}"
        except Exception as exc:
            return False, f"启动失败: {exc}"

    def stop(self) -> Tuple[bool, str]:
        ok, msg = self._ensure_win32()
        if not ok:
            return False, msg
        try:
            if self.get_status() == STATE_STOPPED:
                return True, "服务已停止"
            win32serviceutil.StopService(self.service_name)
            return True, "停止命令已发送"
        except pywintypes.error as exc:
            return False, f"停止失败: {exc}"
        except Exception as exc:
            return False, f"停止失败: {exc}"

    def restart(self) -> Tuple[bool, str]:
        ok, msg = self._ensure_win32()
        if not ok:
            return False, msg
        try:
            win32serviceutil.RestartService(self.service_name)
            return True, "重启命令已发送"
        except pywintypes.error as exc:
            return False, f"重启失败: {exc}"
        except Exception as exc:
            return False, f"重启失败: {exc}"

    # ---- 查询 ----
    def get_status(self) -> str:
        if not _WIN32:
            return STATE_UNKNOWN
        try:
            status = self._query()
            return _SVC_STATUS_MAP.get(status, STATE_UNKNOWN)
        except pywintypes.error as exc:
            log.error("查询服务 %s 状态失败: %s", self.service_name, exc)
            return STATE_ERROR
        except Exception as exc:
            log.error("查询服务 %s 状态失败: %s", self.service_name, exc)
            return STATE_ERROR

    def get_logs(self, lines: int = 200) -> List[str]:
        """Windows 服务没有 stdout；读取配置中指定的日志文件。"""
        path = self.record.get("log_file") or ""
        if not path:
            return ["[此 Windows 服务未配置日志文件 (log_file)，无法显示日志]"]
        try:
            import os
            if not os.path.exists(path):
                return [f"[日志文件不存在: {path}]"]
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                all_lines = f.read().splitlines()
            return all_lines[-lines:][::-1]  # 倒序，最新在前
        except Exception as exc:
            return [f"[读取日志失败: {exc}]"]

    def is_healthy(self) -> bool:
        url = self.record.get("health_check_url") or ""
        if url:
            return _http_healthy(url)
        return self.get_status() == STATE_RUNNING

    # ---- 监控 ----
    def get_metrics(self) -> Optional[Dict]:
        # Windows 服务进程的 CPU/内存需映射到实际 PID，较复杂，暂不实现
        return None


def _http_healthy(url: str, timeout: float = 3.0) -> bool:
    import urllib.request
    try:
        req = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return 200 <= resp.status < 400
    except Exception:
        return False