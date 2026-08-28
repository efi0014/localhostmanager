"""状态监控：定时轮询各服务的真实运行状态、端口监听与健康检查。

以纯 Python 线程 + 回调方式实现，UI 层注册 on_update 回调即可收到
最新状态快照（不依赖 Qt 定时器，便于测试与复用）。
"""
import socket
import threading
import time
from typing import Callable, Dict, List, Optional

from adapters.base import (
    ServiceAdapter,
    STATE_RUNNING,
    STATE_STOPPED,
    STATE_ERROR,
    STATE_UNKNOWN,
)
from adapters import create_adapter
from core.logger import get_logger

log = get_logger("monitor")


def _port_listening(port: Optional[int]) -> bool:
    """检测端口是否在监听（TCP connect 测试 + psutil 双保险）。"""
    if not port:
        return False
    # 1) socket 连接测试
    try:
        s = socket.create_connection(("127.0.0.1", port), timeout=1.0)
        s.close()
        return True
    except OSError:
        pass
    # 2) psutil 确认是否有进程在监听该端口
    try:
        import psutil
        for conn in psutil.net_connections(kind="listeners"):
            if conn.laddr.port == port and conn.status == "LISTEN":
                return True
    except Exception:
        pass
    return False


class ServiceMonitor:
    """周期性地刷新每个服务的状态快照。

    每个轮询周期产生一个快照 dict：
      {
        <service_id>: {
          "status": running/stopped/error/unknown,
          "port_listening": bool|None,
          "healthy": bool|None,
          "metrics": {...} | None,
        }
      }
    """

    def __init__(self, interval: float = 5.0):
        self.interval = interval
        self._adapters: Dict[str, ServiceAdapter] = {}
        self._lock = threading.RLock()
        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()
        self._callback: Optional[Callable[[Dict], None]] = None

    # ---- 生命周期 ----
    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True, name="monitor")
        self._thread.start()
        log.info("监控线程已启动，轮询间隔 %.1fs", self.interval)

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2)

    def set_callback(self, cb: Callable[[Dict], None]) -> None:
        self._callback = cb

    # ---- 适配器注册 ----
    def set_adapters(self, adapters: Dict[str, ServiceAdapter]) -> None:
        with self._lock:
            self._adapters = dict(adapters)

    def upsert_adapter(self, svc_id: str, adapter: ServiceAdapter) -> None:
        with self._lock:
            self._adapters[svc_id] = adapter

    def remove_adapter(self, svc_id: str) -> None:
        with self._lock:
            self._adapters.pop(svc_id, None)

    def get_adapter(self, svc_id: str) -> Optional[ServiceAdapter]:
        with self._lock:
            return self._adapters.get(svc_id)

    # ---- 轮询 ----
    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                snapshot = self.poll_once()
                if self._callback and snapshot:
                    self._callback(snapshot)
            except Exception as exc:
                log.error("监控轮询出错: %s", exc)
            self._stop.wait(self.interval)

    def poll_once(self) -> Dict:
        with self._lock:
            adapters = dict(self._adapters)
        snapshot: Dict = {}
        for svc_id, adapter in adapters.items():
            try:
                snapshot[svc_id] = self._probe(adapter)
            except Exception as exc:
                log.error("探测服务 %s 出错: %s", svc_id, exc)
                snapshot[svc_id] = {
                    "status": STATE_UNKNOWN, "port_listening": None,
                    "healthy": None, "metrics": None,
                }
        return snapshot

    def _probe(self, adapter: ServiceAdapter) -> Dict:
        status = adapter.get_status()
        port = adapter.record.get("port")
        healthy = None
        if status == STATE_RUNNING:
            # 仅运行中才做端口/健康检查，避免误报
            healthy = adapter.is_healthy()
        port_listening = _port_listening(port) if port else None
        metrics = adapter.get_metrics() if status == STATE_RUNNING else None
        return {
            "status": status,
            "port_listening": port_listening,
            "healthy": healthy,
            "metrics": metrics,
        }