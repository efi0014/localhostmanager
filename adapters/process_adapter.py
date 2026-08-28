"""进程类型服务适配器：通过命令行启动本地进程，捕获 stdout/stderr。"""
import os
import signal
import subprocess
import threading
from typing import Dict, List, Optional, Tuple

import psutil

from adapters.base import (
    ServiceAdapter,
    STATE_RUNNING,
    STATE_STOPPED,
    STATE_ERROR,
    STATE_UNKNOWN,
)
from core.logger import get_logger

log = get_logger("process_adapter")


class ProcessServiceAdapter(ServiceAdapter):
    """管理一个本地命令行进程。

    维护一个后台线程持续读取子进程 stdout/stderr 并缓存日志，
    get_logs 返回缓存中最近 N 行。

    启动器语义：某些命令（如 `npx ...`）是"启动器"，它拉起真实后台服务后
    自己立即退出，父进程存活不能代表服务存活。因此：
      - 若命令已指定 `port`，则存活判定以"端口监听"为准，启动器退出后
        服务仍视为 running（启动器退出日志会被保留提示）。
      - 若未指定 `port`，则沿用"父进程存活"判定。
    停止时：若父进程已退出但端口仍监听，无法优雅停止，返回提示由用户处理。
    """

    def __init__(self, record: Dict):
        super().__init__(record)
        self._proc: Optional[subprocess.Popen] = None
        self._lock = threading.Lock()
        self._log_buffer = []            # 最近日志行，倒序（新在前）
        self._MAX_LOG = 2000
        self._log_cond = threading.Condition()
        self._reader_thread: Optional[threading.Thread] = None
        self._stop_reader = threading.Event()
        self._launcher_exited = False    # 启动器是否已退出（父进程已结束）

    @property
    def port(self) -> Optional[int]:
        return self.record.get("port")

    def _port_listening(self) -> bool:
        """复用 monitor 的端口检测逻辑，避免重复实现。"""
        from core.monitor import _port_listening
        return _port_listening(self.port)

    # ---- 生命周期 ----
    def start(self) -> Tuple[bool, str]:
        with self._lock:
            if self._proc is not None and self._proc.poll() is None:
                return True, "已在运行"
            command = self.record.get("command", "").strip()
            if not command:
                return False, "未配置启动命令"
            working_dir = self.record.get("working_dir") or None
            env = dict(os.environ)
            env.update(self.record.get("env") or {})

            # 使用 shell=True 支持带参数的命令（如 "node server.js --port 8080"）
            try:
                if working_dir and not os.path.isdir(working_dir):
                    return False, f"工作目录不存在: {working_dir}"
                if os.name == "nt":
                    creationflags = subprocess.CREATE_NEW_PROCESS_GROUP
                else:
                    creationflags = 0
                self._proc = subprocess.Popen(
                    command,
                    shell=True,
                    cwd=working_dir,
                    env=env,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,  # 合并到同一管道便于统一读取
                    creationflags=creationflags,
                    bufsize=1,
                    universal_newlines=True,
                    encoding="utf-8",
                    errors="replace",
                )
            except FileNotFoundError:
                return False, f"命令未找到: {command}"
            except Exception as exc:
                return False, f"启动失败: {exc}"

            self._stop_reader.clear()
            self._launcher_exited = False
            self._reader_thread = threading.Thread(
                target=self._reader_loop, daemon=True, name="proc-reader"
            )
            self._reader_thread.start()
            log.info("已启动进程服务 '%s' pid=%s", self.name, self._proc.pid)
            return True, f"已启动 (pid={self._proc.pid})"

    def _reader_loop(self) -> None:
        """持续读取子进程输出并缓存。"""
        assert self._proc is not None
        while not self._stop_reader.is_set():
            try:
                line = self._proc.stdout.readline()
            except Exception:
                break
            if not line:
                break
            self._append_log(line.rstrip("\r\n"))
        # 退出后补一行退出标记（若还有剩余输出则继续读完）
        try:
            for line in self._proc.stdout:
                self._append_log(line.rstrip("\r\n"))
        except Exception:
            pass
        # 标记启动器已退出（进程组里可能有后代继续在跑，尤其是 npx 场景）
        self._launcher_exited = True
        if self.port:
            self._append_log(f"[启动器已退出 (返回码={self._proc.returncode})，"
                             f"端口 {self.port} 若仍监听则服务仍在后台运行]")

    def _append_log(self, line: str) -> None:
        if not line:
            return
        with self._log_cond:
            self._log_buffer.insert(0, line)
            if len(self._log_buffer) > self._MAX_LOG:
                del self._log_buffer[self._MAX_LOG:]
            self._log_cond.notify_all()

    def stop(self) -> Tuple[bool, str]:
        with self._lock:
            if self._proc is None:
                return True, "未在运行"
            # 父进程已退出：若配置了端口且仍在监听，说明服务跑在后台，
            # 我们无法优雅停止它，给出明确提示。
            if self._proc.poll() is not None and self.port:
                if self._port_listening():
                    return False, ("启动器已退出，但端口仍被后台服务占用。\n"
                                   "本工具无法关闭它，请在对应终端/任务管理器中手动停止。")
                return True, "服务已停止"
            if self._proc.poll() is not None:
                return True, "未在运行"
            try:
                # Windows 下向进程组发 Ctrl-Break；随后强杀
                self._stop_reader.set()
                if os.name == "nt":
                    try:
                        self._proc.send_signal(signal.CTRL_BREAK_EVENT)
                    except Exception:
                        pass
                # 优雅等待
                try:
                    self._proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    self._proc.kill()
                    self._proc.wait(timeout=5)
            except Exception as exc:
                return False, f"停止失败: {exc}"
            # 清空进程引用，使状态回到 stopped（而非 error）
            self._proc = None
            self._stop_reader.set()
            log.info("已停止进程服务 '%s'", self.name)
            return True, "已停止"

    def restart(self) -> Tuple[bool, str]:
        ok, msg = self.stop()
        if not ok:
            return ok, msg
        return self.start()

    # ---- 查询 ----
    def get_status(self) -> str:
        with self._lock:
            proc = self._proc
        # 配置了端口：只要端口在监听即视为运行中。
        # 覆盖三类情形：①本进程刚启动（父进程存活）；②启动器已退出但后台服务仍监听；
        # ③用户手动添加/扫描登记了一个"已经运行"的服务（本工具从未 start 过，_proc=None）。
        if self.port:
            return STATE_RUNNING if self._port_listening() else STATE_STOPPED
        if proc is None:
            return STATE_STOPPED
        try:
            if proc.poll() is None:
                return STATE_RUNNING
        except Exception:
            pass
        # 启动器已退出（未配置端口）
        return STATE_STOPPED

    def get_logs(self, lines: int = 200) -> List[str]:
        with self._log_cond:
            return list(self._log_buffer[:lines])

    def wait_new_logs(self, last_line: Optional[str] = None, timeout: float = 0.5) -> Tuple[bool, List[str]]:
        """等待并返回新增日志行（倒序，新在前）。

        返回 (超时?, 新增行)。last_line 用于做增量基准：若上次看到的
        最新一行仍是最新，则阻塞等待；否则立刻返回新增部分。
        """
        with self._log_cond:
            if not self._log_buffer:
                self._log_cond.wait(timeout)
            current_latest = self._log_buffer[0] if self._log_buffer else None
            if last_line is not None and current_latest == last_line:
                # 没有新增，等待
                self._log_cond.wait(timeout)
                current_latest = self._log_buffer[0] if self._log_buffer else None
            if current_latest is None:
                return True, []
            # 找出自 last_line 以来的新增行
            new_lines: List[str] = []
            if last_line is None:
                new_lines = list(self._log_buffer)
            else:
                for line in self._log_buffer:
                    if line == last_line:
                        break
                    new_lines.append(line)
            return False, new_lines

    def is_healthy(self) -> bool:
        url = self.record.get("health_check_url") or ""
        if url:
            return _http_healthy(url)
        # 未配置健康检查：运行即健康
        return self.get_status() == STATE_RUNNING
        # （若配置了端口且启动器已退出，get_status 已按端口监听判定，保持健康）

    # ---- 监控 ----
    def get_metrics(self) -> Optional[Dict]:
        proc = self._proc
        if proc is None or proc.poll() is not None:
            return None
        try:
            p = psutil.Process(proc.pid)
            return {
                "cpu": p.cpu_percent(interval=None),
                "memory_mb": p.memory_info().rss / 1024 / 1024,
            }
        except Exception:
            return None

    def process_pid(self) -> Optional[int]:
        return self._proc.pid if self._proc else None


def _http_healthy(url: str, timeout: float = 3.0) -> bool:
    """向 health_check_url 发 GET，2xx/3xx 视为健康。"""
    import urllib.request
    try:
        req = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return 200 <= resp.status < 400
    except Exception:
        return False