"""配置管理：加载/保存服务清单到本地 JSON 文件，并支持实时修改。"""
import json
import os
import threading
from typing import Any, Dict, List

from core.logger import get_logger

log = get_logger("config_manager")

# 配置文件路径与程序同目录（打包 exe 后与 exe 同目录）
_APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG_PATH = os.path.join(_APP_DIR, "config.json")

# 允许的字段白名单（用于校验）
ALLOWED_FIELDS = {
    "id", "name", "type",
    "command", "working_dir", "env",
    "service_name", "log_file",
    "container_name", "image",
    "port", "health_check_url",
    "auto_start", "log_file",
}

# 类型白名单
ALLOWED_TYPES = {"process", "windows_service", "docker"}


def _default_service() -> Dict[str, Any]:
    """返回一条全新（空白）服务记录的默认模板。"""
    return {
        "id": None,
        "name": "",
        "type": "process",
        "command": "",
        "working_dir": "",
        "env": {},
        "service_name": "",
        "log_file": "",
        "container_name": "",
        "image": "",
        "port": None,
        "health_check_url": "",
        "auto_start": False,
    }


def _sanitize(record: Dict[str, Any]) -> Dict[str, Any]:
    """清洗单条记录：只保留白名单字段、修正类型默认值。"""
    cleaned = _default_service()
    cleaned["id"] = record.get("id")
    cleaned["name"] = str(record.get("name") or "").strip()
    raw_type = str(record.get("type") or "process")
    cleaned["type"] = raw_type if raw_type in ALLOWED_TYPES else "process"
    cleaned["command"] = str(record.get("command") or "")
    cleaned["working_dir"] = str(record.get("working_dir") or "")
    env = record.get("env")
    if isinstance(env, dict):
        cleaned["env"] = {str(k): str(v) for k, v in env.items()}
    else:
        cleaned["env"] = {}
    cleaned["service_name"] = str(record.get("service_name") or "")
    cleaned["log_file"] = str(record.get("log_file") or "")
    cleaned["container_name"] = str(record.get("container_name") or "")
    cleaned["image"] = str(record.get("image") or "")
    port = record.get("port")
    try:
        cleaned["port"] = int(port) if port not in (None, "") else None
    except (TypeError, ValueError):
        cleaned["port"] = None
    cleaned["health_check_url"] = str(record.get("health_check_url") or "").strip()
    cleaned["auto_start"] = bool(record.get("auto_start", False))
    return cleaned


class ConfigManager:
    """负责服务清单的读取、保存与新增。线程安全。"""

    def __init__(self, path: str = CONFIG_PATH):
        self._path = path
        self._lock = threading.RLock()
        self._services: List[Dict[str, Any]] = []
        self._load()

    def _load(self) -> None:
        if not os.path.exists(self._path):
            log.info("配置文件不存在，创建空清单: %s", self._path)
            self._services = []
            self.save()
            return
        try:
            with open(self._path, "r", encoding="utf-8") as f:
                data = json.load(f)
            raw_list = data.get("services", []) if isinstance(data, dict) else data
            if not isinstance(raw_list, list):
                raw_list = []
            self._services = [_sanitize(r) for r in raw_list]
            log.info("已加载 %d 条服务记录", len(self._services))
        except Exception as exc:  # 文件损坏等
            log.error("读取配置文件失败: %s", exc)
            self._services = []

    def save(self) -> None:
        """原子写回配置文件（临时文件 + 替换）。"""
        with self._lock:
            payload = {"services": self._services}
            tmp = self._path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(payload, f, ensure_ascii=False, indent=2)
            os.replace(tmp, self._path)

    def all(self) -> List[Dict[str, Any]]:
        with self._lock:
            return list(self._services)

    def get(self, svc_id: str) -> Dict[str, Any] | None:
        with self._lock:
            for s in self._services:
                if s["id"] == svc_id:
                    return dict(s)
        return None

    def add(self, record: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock:
            rec = _sanitize(record)
            # 生成唯一 id
            import uuid
            rec["id"] = uuid.uuid4().hex[:12]
            self._services.append(rec)
            self.save()
            return dict(rec)

    def update(self, svc_id: str, record: Dict[str, Any]) -> Dict[str, Any] | None:
        with self._lock:
            rec = _sanitize(record)
            rec["id"] = svc_id
            for i, s in enumerate(self._services):
                if s["id"] == svc_id:
                    self._services[i] = rec
                    self.save()
                    return dict(rec)
        return None

    def remove(self, svc_id: str) -> bool:
        with self._lock:
            before = len(self._services)
            self._services = [s for s in self._services if s["id"] != svc_id]
            if len(self._services) != before:
                self.save()
                return True
        return False

    def auto_start_list(self) -> List[Dict[str, Any]]:
        with self._lock:
            return [dict(s) for s in self._services if s.get("auto_start")]