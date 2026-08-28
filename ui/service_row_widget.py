"""服务列表行控件：每行展示图标、进程名、类型、PID、端口、状态、操作。

由 MainWindow 用表格容纳，行控件负责渲染 + 触发操作信号。
列采用固定宽度并对齐，数字类列右对齐，保证数据与表头对齐。
"""
from typing import Optional

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QToolButton,
    QWidget,
)

from adapters.base import STATE_RUNNING, STATE_STOPPED, STATE_ERROR, STATE_UNKNOWN

# 状态显示配置（点 + 文字，色弱友好）
_STATUS_META = {
    STATE_RUNNING: ("运行中", "#1b7f3b"),
    STATE_STOPPED: ("已停止", "#c62828"),
    STATE_ERROR:   ("异常", "#b23c17"),
    STATE_UNKNOWN: ("未知", "#757575"),
}

_TYPE_LABELS = {
    "process": "进程",
    "windows_service": "Windows服务",
    "docker": "Docker",
}

# 列宽常量（与表头保持一致，保证对齐）
COL_STATUS = 16
COL_ICON = 24
COL_NAME = 120
COL_PROC = 110
COL_TYPE = 66
COL_PID = 66
COL_PORT = 60


class ServiceRowWidget(QWidget):
    """单行服务条目。包含：图标、服务名、进程名、类型、PID、端口、操作。"""

    start_requested = pyqtSignal(str)    # svc_id
    stop_requested = pyqtSignal(str)
    restart_requested = pyqtSignal(str)
    edit_requested = pyqtSignal(str)
    delete_requested = pyqtSignal(str)

    def __init__(self, record: dict, parent=None):
        super().__init__(parent)
        self.record = record
        self.svc_id = record.get("id")
        self._build_ui()
        self.set_state(STATE_UNKNOWN)

    def _build_ui(self) -> None:
        lay = QHBoxLayout(self)
        lay.setContentsMargins(4, 2, 4, 2)
        lay.setSpacing(4)

        self.status_label = QLabel("● 未知")
        self.status_label.setFixedWidth(COL_STATUS + 40)
        lay.addWidget(self.status_label)

        self.icon_label = QLabel()
        self.icon_label.setFixedSize(COL_ICON, COL_ICON)
        lay.addWidget(self.icon_label)

        self.name_label = QLabel(self.record.get("name", ""))
        self.name_label.setFixedWidth(COL_NAME)
        self.name_label.setToolTip(self.record.get("name", ""))
        lay.addWidget(self.name_label)

        self.procname_label = QLabel(self._proc_name_text())
        self.procname_label.setFixedWidth(COL_PROC)
        self.procname_label.setToolTip(self._proc_name_text())
        lay.addWidget(self.procname_label)

        self.type_label = QLabel(_TYPE_LABELS.get(self.record.get("type"), "?"))
        self.type_label.setFixedWidth(COL_TYPE)
        lay.addWidget(self.type_label)

        self.pid_label = QLabel(self._pid_text())
        self.pid_label.setFixedWidth(COL_PID)
        self.pid_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        lay.addWidget(self.pid_label)

        self.port_label = QLabel(self._port_text())
        self.port_label.setFixedWidth(COL_PORT)
        self.port_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        lay.addWidget(self.port_label)

        lay.addStretch()

        # 主操作：启动 / 停止（常用，突出）
        self.btn_start = QPushButton("启动")
        self.btn_start.setFixedWidth(52)
        self.btn_start.setStyleSheet(
            "QPushButton { background:#1a73e8; color:#fff; border:none; padding:4px 8px; border-radius:4px; }"
            "QPushButton:disabled { background:#b0bec5; color:#fff; }")
        self.btn_start.clicked.connect(lambda: self.start_requested.emit(self.svc_id))
        lay.addWidget(self.btn_start)

        self.btn_stop = QPushButton("停止")
        self.btn_stop.setFixedWidth(52)
        self.btn_stop.setStyleSheet(
            "QPushButton { background:#e53935; color:#fff; border:none; padding:4px 8px; border-radius:4px; }"
            "QPushButton:disabled { background:#b0bec5; color:#fff; }")
        self.btn_stop.clicked.connect(lambda: self.stop_requested.emit(self.svc_id))
        lay.addWidget(self.btn_stop)

        # 更多：重启 / 编辑 / 删除（收进下拉，删除红色警示）
        self.more_btn = QToolButton()
        self.more_btn.setText("更多")
        self.more_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.more_btn.setFixedWidth(56)
        more_menu = QMenu(self)
        act_restart = more_menu.addAction("重启")
        act_restart.triggered.connect(lambda: self.restart_requested.emit(self.svc_id))
        more_menu.addSeparator()
        act_edit = more_menu.addAction("编辑")
        act_edit.triggered.connect(lambda: self.edit_requested.emit(self.svc_id))
        act_delete = more_menu.addAction("删除")
        act_delete.triggered.connect(lambda: self.delete_requested.emit(self.svc_id))
        # 删除项红色警示（QAction 无 setStyleSheet，用 QMenu 的样式表作用于菜单项）
        more_menu.setStyleSheet(
            "QMenu::item { padding:4px 24px; }"
            "QMenu::item:selected { background:#fdecea; }"
        )
        self.more_menu = more_menu
        self.more_btn.setMenu(more_menu)
        lay.addWidget(self.more_btn)

    def _port_text(self) -> str:
        port = self.record.get("port")
        return str(port) if port else "-"

    def _proc_name_text(self) -> str:
        return self.record.get("process_name") or "-"

    def _pid_text(self) -> str:
        pid = self.record.get("pid")
        return str(pid) if pid else "-"

    # ---- 对外状态更新 ----
    def update_record(self, record: dict) -> None:
        self.record = record
        self.name_label.setText(record.get("name", ""))
        self.procname_label.setText(self._proc_name_text())
        self.type_label.setText(_TYPE_LABELS.get(record.get("type"), "?"))
        self.pid_label.setText(self._pid_text())
        self.port_label.setText(self._port_text())
        self._refresh_icon()

    def set_proc_info(self, proc_name: str, pid: Optional[int]) -> None:
        """由 MainWindow 设置进程名与 PID（扫描/登记后更新）。"""
        self.record["process_name"] = proc_name
        self.record["pid"] = pid
        self.procname_label.setText(proc_name or "-")
        self.pid_label.setText(str(pid) if pid else "-")

    def set_icon(self, icon) -> None:
        """由 MainWindow 设置进程图标（QIcon），失败则清空。"""
        if icon is not None and not icon.isNull():
            self.icon_label.setPixmap(icon.pixmap(20, 20))
            self.icon_label.setToolTip(icon.availableSizes()[0].toString() if icon.availableSizes() else "")
        else:
            self.icon_label.clear()

    def _refresh_icon(self) -> None:
        """尝试从监听进程刷新图标 + 进程名 + PID。"""
        if self.record.get("type") != "process":
            return
        try:
            from core.proc_info import _pid_for_port, process_exe_path, exe_file_icon
            pid = _pid_for_port(self.record["port"]) if self.record.get("port") else None
            if pid:
                exe = process_exe_path(pid)
                if exe:
                    self.set_icon(exe_file_icon(exe, 20))
                # 更新进程名与 PID
                import psutil
                try:
                    pname = psutil.Process(pid).name()
                except Exception:
                    pname = None
                self.set_proc_info(pname, pid)
        except Exception:
            pass

    def set_state(self, state: str, health: Optional[bool] = None,
                  port_listening: Optional[bool] = None,
                  metrics: Optional[dict] = None) -> None:
        """根据 monitor 快照刷新状态（点+文字）与 tooltip。"""
        label, color = _STATUS_META.get(state, _STATUS_META[STATE_UNKNOWN])
        # 运行但健康失败 -> 黄色
        if state == STATE_RUNNING and health is False:
            color = "#f9a825"
        self.status_label.setText(f"● {label}")
        self.status_label.setStyleSheet(f"color: {color};")

        # 健康信息收进 tooltip（状态列已表达运行与否，不再单列健康）
        tips = [label]
        if health is not None:
            tips.append("健康: " + ("OK" if health else "FAIL"))
        if port_listening is not None:
            tips.append("端口: " + ("监听中" if port_listening else "未监听"))
        if metrics:
            cpu = metrics.get("cpu")
            mem = metrics.get("memory_mb")
            if cpu is not None:
                tips.append(f"CPU {cpu:.0f}%")
            if mem is not None:
                tips.append(f"Mem {mem:.0f}MB")
        self.status_label.setToolTip(" | ".join(tips))

    def set_busy(self, busy: bool) -> None:
        """操作进行中禁用控制按钮（更多菜单保持可用）。"""
        self.btn_start.setEnabled(not busy)
        self.btn_stop.setEnabled(not busy)
        self.more_btn.setEnabled(not busy)