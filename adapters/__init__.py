"""适配器包。统一入口：根据服务记录类型创建对应的适配器实例。"""
from adapters.base import (
    ServiceAdapter,
    STATE_RUNNING,
    STATE_STOPPED,
    STATE_ERROR,
    STATE_UNKNOWN,
)
from adapters.process_adapter import ProcessServiceAdapter
from adapters.windows_service_adapter import WindowsServiceAdapter
from adapters.docker_adapter import DockerServiceAdapter

ADAPTER_TYPES = {
    "process": ProcessServiceAdapter,
    "windows_service": WindowsServiceAdapter,
    "docker": DockerServiceAdapter,
}


def create_adapter(record: dict) -> ServiceAdapter:
    """根据服务记录的类型创建对应的适配器实例。"""
    cls = ADAPTER_TYPES.get(record.get("type"), ProcessServiceAdapter)
    return cls(record)