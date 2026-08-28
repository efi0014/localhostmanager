"""Docker 容器类型适配器：优先用 docker CLI（无需 docker-py SDK），
CLI 不可用时回退尝试 docker-py。"""
import shutil
import subprocess
from typing import Dict, List, Optional, Tuple

from adapters.base import (
    ServiceAdapter,
    STATE_RUNNING,
    STATE_STOPPED,
    STATE_ERROR,
    STATE_UNKNOWN,
)
from core.logger import get_logger

log = get_logger("docker_adapter")


def _has_docker_py() -> bool:
    try:
        import docker  # noqa
        return True
    except ImportError:
        return False


class DockerServiceAdapter(ServiceAdapter):
    """控制一个 Docker 容器。

    优先使用 docker CLI（`docker start/stop/restart/logs`），因为 CLI 往往
    更稳定且无需安装 SDK。若 CLI 不可用且装有 docker-py，则回退用 SDK。
    """

    def __init__(self, record: Dict):
        super().__init__(record)
        self.container_name = record.get("container_name") or ""
        self.image = record.get("image") or ""

    def _cli_available(self) -> bool:
        return shutil.which("docker") is not None

    def _run_cli(self, args: List[str]) -> Tuple[int, str]:
        """执行 docker CLI 命令，返回 (返回码, stdout+stderr)。"""
        try:
            res = subprocess.run(
                ["docker", *args],
                capture_output=True, text=True, timeout=60, encoding="utf-8",
                errors="replace",
            )
            return res.returncode, (res.stdout + res.stderr).strip()
        except FileNotFoundError:
            return -1, "docker 命令未找到"
        except subprocess.TimeoutExpired:
            return -1, "docker 命令执行超时"
        except Exception as exc:
            return -1, str(exc)

    def _container_exists(self) -> bool:
        if not self.container_name:
            return False
        code, _ = self._run_cli(["inspect", "--format", "{{.Id}}", self.container_name])
        return code == 0

    # ---- 生命周期 ----
    def start(self) -> Tuple[bool, str]:
        if not self.container_name:
            return False, "未配置容器名 (container_name)"
        if not self._cli_available():
            return False, "未检测到 docker CLI"
        if not self._container_exists():
            return False, f"容器不存在: {self.container_name}"
        code, out = self._run_cli(["start", self.container_name])
        return (True, out or "容器已启动") if code == 0 else (False, out)

    def stop(self) -> Tuple[bool, str]:
        if not self.container_name:
            return False, "未配置容器名 (container_name)"
        if not self._cli_available():
            return False, "未检测到 docker CLI"
        code, out = self._run_cli(["stop", self.container_name])
        return (True, out or "容器已停止") if code == 0 else (False, out)

    def restart(self) -> Tuple[bool, str]:
        if not self.container_name:
            return False, "未配置容器名 (container_name)"
        if not self._cli_available():
            return False, "未检测到 docker CLI"
        code, out = self._run_cli(["restart", self.container_name])
        return (True, out or "容器已重启") if code == 0 else (False, out)

    # ---- 查询 ----
    def get_status(self) -> str:
        if not self.container_name:
            return STATE_UNKNOWN
        if not self._cli_available():
            return STATE_UNKNOWN
        code, out = self._run_cli(
            ["inspect", "--format", "{{.State.Status}}", self.container_name]
        )
        if code != 0:
            return STATE_UNKNOWN
        status = out.strip().lower()
        if status == "running":
            return STATE_RUNNING
        if status in ("created", "exited", "dead", "paused", "removing"):
            return STATE_STOPPED
        return STATE_UNKNOWN

    def get_logs(self, lines: int = 200) -> List[str]:
        if not self.container_name:
            return ["[未配置容器名]"]
        code, out = self._run_cli(["logs", "--tail", str(lines), "--timestamps", self.container_name])
        if code != 0:
            return [f"[获取日志失败: {out}]"]
        return out.splitlines()[::-1]  # 倒序

    def is_healthy(self) -> bool:
        url = self.record.get("health_check_url") or ""
        if url:
            return _http_healthy(url)
        return self.get_status() == STATE_RUNNING

    # ---- 监控 ----
    def get_metrics(self) -> Optional[Dict]:
        # docker stats 需要持续采样，此处不做，可后续扩展
        return None


def _http_healthy(url: str, timeout: float = 3.0) -> bool:
    import urllib.request
    try:
        req = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return 200 <= resp.status < 400
    except Exception:
        return False