"""统一服务适配器抽象基类。

所有服务类型（进程 / Windows 服务 / Docker 容器）都实现同一套接口，
UI 层只依赖本基类，不感知具体类型。
"""
import abc
from typing import Dict, List, Optional, Tuple

# 状态枚举（字符串常量，便于 JSON/序列化）
STATE_RUNNING = "running"
STATE_STOPPED = "stopped"
STATE_ERROR = "error"
STATE_UNKNOWN = "unknown"


class ServiceAdapter(abc.ABC):
    """服务适配器基类。

    每个适配器持有一条服务记录（dict），提供统一的控制与查询接口。
    所有方法必须自行捕获异常，不得向上抛未处理异常（非功能需求）。
    """

    def __init__(self, record: Dict):
        self.record = record
        self.name = record.get("name") or "unnamed"

    # ---- 生命周期控制 ----
    @abc.abstractmethod
    def start(self) -> Tuple[bool, str]:
        """启动服务。返回 (成功?, 消息/错误描述)。"""

    @abc.abstractmethod
    def stop(self) -> Tuple[bool, str]:
        """停止服务。返回 (成功?, 消息/错误描述)。"""

    @abc.abstractmethod
    def restart(self) -> Tuple[bool, str]:
        """重启服务。返回 (成功?, 消息/错误描述)。"""

    # ---- 查询 ----
    @abc.abstractmethod
    def get_status(self) -> str:
        """返回当前状态：running / stopped / error / unknown。"""

    @abc.abstractmethod
    def get_logs(self, lines: int = 200) -> List[str]:
        """分段返回最近日志（倒序，最新在前）。"""

    @abc.abstractmethod
    def is_healthy(self) -> bool:
        """健康检查。未配置检查项时返回 True（视为健康）。"""

    # ---- 监控可选信息 ----
    def get_metrics(self) -> Optional[Dict]:
        """返回 CPU%/内存 等监控信息，无则 None。"""
        return None

    # ---- 工具方法 ----
    @staticmethod
    def _err(prefix: str, exc: BaseException) -> Tuple[bool, str]:
        return False, f"{prefix}: {exc}"

    def type_label(self) -> str:
        return self.record.get("type", "process")