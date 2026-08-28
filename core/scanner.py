"""本地端口扫描：用 netstat -ano 提取 127.0.0.1 IP 段正在监听的地址。

自动忽略 PID=0 的地址、过滤重复地址。这些"地址"大多是运行在 localhost
上的服务监听端口，可用于快速发现并登记为进程型服务。
"""
import re
import subprocess
from typing import Dict, List, Optional

from core.logger import get_logger

log = get_logger("scanner")

# netstat 一行示例（Windows 简体/繁体编码不同，本地地址与状态用空格分隔）：
#   TCP    127.0.0.1:3080    0.0.0.0:0    LISTENING    12345
#   TCP    [::1]:3080        [::]:0         LISTENING    12345
# 只匹配以 127. 开头的 IPv4 本地地址（监听环回接口）。
_LOCAL_LISTEN_RE = re.compile(
    r"^\s*TCP\s+"
    r"(127\.\d{1,3}(?:\.\d{1,3}){2}):(\d{1,5})"
    r"\s+\S+\s+LISTENING\s+(\d+)\s*$",
    re.IGNORECASE,
)


def scan_local_listeners() -> List[Dict]:
    """运行 netstat -ano，返回按端口去重后的监听条目列表。

    每条: {"address": "127.0.0.1:3080", "host": "127.0.0.1",
            "port": 3080, "pid": 12345}
    自动忽略 pid=0（通常为系统/内核占用的非可管理服务）。
    """
    try:
        res = subprocess.run(
            ["netstat", "-ano"],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=15,
        )
        raw = res.stdout
        if res.returncode != 0:
            raw = (res.stdout + res.stderr) or ""
    except FileNotFoundError:
        log.error("netstat 命令未找到")
        return []
    except subprocess.TimeoutExpired:
        log.error("netstat 执行超时")
        return []
    except Exception as exc:
        log.error("netstat 执行失败: %s", exc)
        return []

    seen: Dict[int, Dict] = {}   # 按端口去重
    for line in raw.splitlines():
        m = _LOCAL_LISTEN_RE.match(line.strip())
        if not m:
            continue
        host, port_str, pid_str = m.groups()
        try:
            port = int(port_str)
            pid = int(pid_str)
        except ValueError:
            continue
        if pid == 0:
            continue  # 忽略 PID 0
        # 只保留可解析的地址；已见过的端口跳过（不录入重复）
        if port in seen:
            continue
        seen[port] = {
            "address": f"{host}:{port}",
            "host": host,
            "port": port,
            "pid": pid,
        }
    result = list(seen.values())
    result.sort(key=lambda x: x["port"])
    # 附加进程名（psutil，失败则 None，不阻塞扫描）
    for it in result:
        it["process_name"] = _process_name(it["pid"])
    return result


def _process_name(pid: int) -> Optional[str]:
    """用 psutil 取进程显示名，失败返回 None。"""
    try:
        import psutil
        p = psutil.Process(pid)
        return p.name()
    except Exception:
        return None