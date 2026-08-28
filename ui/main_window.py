"""主窗口：服务表格 + 操作 + 底部日志面板 + 系统托盘。"""
import os
import sys
import threading
from typing import Dict, Optional

from PyQt6.QtCore import QObject, Qt, QTimer, pyqtSignal

class ActionResultSignal(QObject):
    """工作线程 -> 主线程 的操作结果回传信号。"""
    done = pyqtSignal(str, bool, str, str)  # svc_id, ok, msg, action
from PyQt6.QtGui import QAction, QCloseEvent, QColor, QIcon, QPainter, QPixmap
from PyQt6.QtWidgets import (
    QComboBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from adapters import create_adapter
from adapters.base import STATE_RUNNING, STATE_STOPPED, STATE_ERROR
from core.config_manager import ConfigManager
from core.logger import get_logger
from core.monitor import ServiceMonitor
from ui.edit_service_dialog import EditServiceDialog
from ui.log_panel import LogPanel
from ui.service_row_widget import ServiceRowWidget

log = get_logger("main_window")


def _make_app_icon() -> QIcon:
    """生成一个简单的应用图标（纯色圆角方块 + 字母）。"""
    pm = QPixmap(64, 64)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setBrush(QColor("#1a73e8"))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawRoundedRect(2, 2, 60, 60, 12, 12)
    p.setPen(QColor("white"))
    f = p.font()
    f.setPointSize(26)
    f.setBold(True)
    p.setFont(f)
    p.drawText(pm.rect(), Qt.AlignmentFlag.AlignCenter, "SM")
    p.end()
    return QIcon(pm)


class MainWindow(QMainWindow):
    def __init__(self, config: ConfigManager, monitor: ServiceMonitor):
        super().__init__()
        self.config = config
        self.monitor = monitor

        self.setWindowTitle("本地服务管理器")
        self.setMinimumSize(980, 640)
        self.setWindowIcon(_make_app_icon())

        # svc_id -> 行控件 与 适配器
        self._rows: Dict[str, ServiceRowWidget] = {}
        self._adapters: Dict[str, object] = {}
        # 状态缓存（供筛选）与行可见性
        self._status_cache: Dict[str, str] = {}
        self._row_visible: Dict[str, bool] = {}
        self._service_records: Dict[str, dict] = {}   # svc_id -> 最新记录
        # 服务状态缓存（用于筛选）
        self._status_cache: Dict[str, str] = {}
        # 搜索/状态筛选后的过滤
        self._row_visible: Dict[str, bool] = {}

        # 跨线程结果回传：用信号（Qt 线程安全的排队连接），
        # 不能直接在线程里 QTimer.singleShot 调 UI。
        self._action_result = ActionResultSignal()
        self._action_result.done.connect(self._finish_action)

        self._build_ui()
        self._load_services()
        self._wire_monitor()

        # 日志拉取定时器
        self._last_log_line: Dict[str, Optional[str]] = {}
        self.log_timer = QTimer(self)
        self.log_timer.timeout.connect(self._poll_logs)
        self.log_timer.start(300)

        # 监控线程
        self.monitor.set_callback(self._on_snapshot)
        self.monitor.start()

        # 为已登记服务行刷新一次进程图标（端口->pid->exe->图标）
        QTimer.singleShot(500, self._refresh_all_row_icons)

        self._auto_start_services()

    # ================= UI 构建 =================
    def _build_ui(self) -> None:
        central = QWidget()
        root = QVBoxLayout(central)
        root.setContentsMargins(8, 8, 8, 8)

        # 顶部工具栏（层级：添加=主色实心，其余=描边幽灵；全部停止=橙色警示）
        toolbar = QHBoxLayout()
        toolbar.addWidget(QLabel("本地服务管理器"))
        toolbar.addStretch()

        btn_add = QPushButton("添加服务")
        btn_add.setStyleSheet(
            "QPushButton { background:#1a73e8; color:#fff; border:none; "
            "padding:6px 14px; border-radius:5px; font-weight:bold; }"
            "QPushButton:hover { background:#1765cc; }")
        btn_add.clicked.connect(self._on_add_service)
        toolbar.addWidget(btn_add)

        _ghost = (
            "QPushButton { background:transparent; color:#1a73e8; border:1px solid #1a73e8; "
            "padding:5px 12px; border-radius:5px; }"
            "QPushButton:hover { background:#e8f0fe; }")
        btn_all_start = QPushButton("全部启动")
        btn_all_start.setStyleSheet(_ghost)
        btn_all_start.clicked.connect(self._on_all_start)
        toolbar.addWidget(btn_all_start)

        btn_all_stop = QPushButton("全部停止")
        btn_all_stop.setStyleSheet(
            "QPushButton { background:transparent; color:#e53935; border:1px solid #e53935; "
            "padding:5px 12px; border-radius:5px; }"
            "QPushButton:hover { background:#fdecea; }")
        btn_all_stop.clicked.connect(self._on_all_stop)
        toolbar.addWidget(btn_all_stop)

        btn_refresh = QPushButton("立即刷新")
        btn_refresh.setStyleSheet(_ghost)
        btn_refresh.clicked.connect(self._refresh_now)
        toolbar.addWidget(btn_refresh)

        btn_scan = QPushButton("扫描本机服务")
        btn_scan.setStyleSheet(_ghost)
        btn_scan.setToolTip("用 netstat 扫描 127.0.0.1 IP 段正在监听的地址")
        btn_scan.clicked.connect(self._on_scan_services)
        toolbar.addWidget(btn_scan)

        root.addLayout(toolbar)

        # 搜索/筛选工具条
        filter_bar = QHBoxLayout()
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("搜索服务名/进程名/端口…")
        self.search_edit.setMaximumWidth(220)
        self.search_edit.textChanged.connect(self._apply_service_filter)
        filter_bar.addWidget(self.search_edit)
        self.status_filter = QComboBox()
        self.status_filter.addItem("状态：全部", None)
        self.status_filter.addItem("运行中", STATE_RUNNING)
        self.status_filter.addItem("已停止", STATE_STOPPED)
        self.status_filter.addItem("异常", STATE_ERROR)
        self.status_filter.currentIndexChanged.connect(self._apply_service_filter)
        filter_bar.addWidget(self.status_filter)
        filter_bar.addStretch()
        root.addLayout(filter_bar)

        # 服务列表列头
        header = self._build_header()
        root.addWidget(header)

        # 服务列表容器（垂直堆叠行控件）
        self.list_scroll = QWidget()
        self.list_layout = QVBoxLayout(self.list_scroll)
        self.list_layout.setContentsMargins(0, 0, 0, 0)
        self.list_layout.setSpacing(2)
        self.list_layout.addStretch()
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(self.list_scroll)
        scroll.setMinimumHeight(200)
        root.addWidget(scroll, 3)

        # 底部日志面板
        self.log_panel = LogPanel()
        self.log_panel.filter_combo.currentIndexChanged.connect(self._on_log_filter_changed)
        root.addWidget(self.log_panel, 2)

        self.setCentralWidget(central)
        self._build_tray()

    def _build_header(self) -> QWidget:
        """服务列表列头（固定宽度，与行控件对齐）。"""
        from ui.service_row_widget import (
            COL_STATUS, COL_ICON, COL_NAME, COL_PROC,
            COL_TYPE, COL_PID, COL_PORT,
        )
        hw = QWidget()
        lay = QHBoxLayout(hw)
        lay.setContentsMargins(4, 2, 4, 2)
        lay.setSpacing(4)
        hdr_style = "font-weight: bold; color: #616161;"
        self._hdr(lay, "状态", hdr_style, COL_STATUS + 40)
        self._hdr(lay, "图标", hdr_style, COL_ICON)
        self._hdr(lay, "服务名称", hdr_style, COL_NAME)
        self._hdr(lay, "进程名", hdr_style, COL_PROC)
        self._hdr(lay, "类型", hdr_style, COL_TYPE)
        self._hdr(lay, "PID", hdr_style, COL_PID, right=True)
        self._hdr(lay, "端口", hdr_style, COL_PORT, right=True)
        lay.addStretch()
        self._hdr(lay, "操作", hdr_style, 160)
        return hw

    @staticmethod
    def _hdr(lay, text, style, width, right=False) -> None:
        from PyQt6.QtWidgets import QLabel
        from PyQt6.QtCore import Qt
        l = QLabel(text)
        l.setStyleSheet(style)
        l.setFixedWidth(width)
        if right:
            l.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        lay.addWidget(l)

    def _build_tray(self) -> None:
        self.tray = QSystemTrayIcon(_make_app_icon(), self)
        self.tray.setToolTip("本地服务管理器")
        menu = QMenu()
        act_show = QAction("显示主窗口", self)
        act_show.triggered.connect(self._show_from_tray)
        act_quit = QAction("退出", self)
        act_quit.triggered.connect(self._quit)
        menu.addAction(act_show)
        menu.addSeparator()
        menu.addAction(act_quit)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self._on_tray_activated)
        self.tray.show()

    # ================= 服务加载 =================
    def _load_services(self) -> None:
        for rec in self.config.all():
            self._service_records[rec["id"]] = rec
            self._add_row(rec)
        self.log_panel.rebuild_filter(self.config.all())

    def _add_row(self, record: dict) -> ServiceRowWidget:
        row = ServiceRowWidget(record)
        row.start_requested.connect(self._on_start)
        row.stop_requested.connect(self._on_stop)
        row.restart_requested.connect(self._on_restart)
        row.edit_requested.connect(self._on_edit)
        row.delete_requested.connect(self._on_delete)
        self._rows[record["id"]] = row
        self._service_records[record["id"]] = record
        self._row_visible[record["id"]] = True
        self._adapters[record["id"]] = create_adapter(record)
        # 插入到 stretch 之前
        self.list_layout.insertWidget(self.list_layout.count() - 1, row)
        return row

    def _apply_service_filter(self) -> None:
        """按搜索关键字 + 状态筛选服务行。"""
        kw = self.search_edit.text().strip().lower()
        status = self.status_filter.currentData()
        for svc_id, row in self._rows.items():
            rec = self._service_records.get(svc_id) or {}
            name = str(rec.get("name") or "").lower()
            proc = str(rec.get("process_name") or "").lower()
            port = str(rec.get("port") or "")
            hit_kw = True
            if kw:
                hit_kw = kw in name or kw in proc or (kw.isdigit() and kw == port)
            hit_status = True
            if status is not None:
                st = self._status_cache.get(svc_id)
                hit_status = (st == status)
            visible = hit_kw and hit_status
            self._row_visible[svc_id] = visible
            row.setVisible(visible)

    def _refresh_now(self) -> None:
        self._on_snapshot(self.monitor.poll_once())

    def _refresh_all_row_icons(self) -> None:
        """为所有进程型服务行尝试刷新图标（端口监听进程的 exe 图标）。"""
        for row in self._rows.values():
            try:
                row._refresh_icon()
            except Exception:
                pass

    def _wire_monitor(self) -> None:
        self.monitor.set_adapters(self._adapters)

    # ================= monitor 回调 =================
    def _on_snapshot(self, snapshot: dict) -> None:
        """主线程更新行状态，并缓存用于筛选。"""
        for svc_id, info in snapshot.items():
            row = self._rows.get(svc_id)
            if not row:
                continue
            status = info.get("status")
            self._status_cache[svc_id] = status
            row.set_state(
                status,
                health=info.get("healthy"),
                port_listening=info.get("port_listening"),
                metrics=info.get("metrics"),
            )
            self._status_cache[svc_id] = info.get("status")

    # ================= 操作处理 =================
    def _do_action(self, svc_id: str, action: str) -> None:
        """在后台线程执行启停，结果回主线程。"""
        adapter = self._adapters.get(svc_id)
        row = self._rows.get(svc_id)
        if not adapter or not row:
            return

        def work():
            ok, msg = False, ""
            try:
                if action == "start":
                    ok, msg = adapter.start()
                elif action == "stop":
                    ok, msg = adapter.stop()
                else:
                    ok, msg = adapter.restart()
            except Exception as exc:  # 任何未捕获异常都兜底，恢复按钮
                ok, msg = False, f"发生未捕获异常: {exc}"
            # 用信号回传（排队到主线程），确保按钮一定恢复
            self._action_result.done.emit(svc_id, ok, msg, action)

        row.set_busy(True)
        t = threading.Thread(target=work, daemon=True)
        t.start()

    def _finish_action(self, svc_id: str, ok: bool, msg: str, action: str) -> None:
        # 操作完成，无条件恢复该行按钮为可用
        row = self._rows.get(svc_id)
        if row:
            row.set_busy(False)
        rec = self.config.get(svc_id)
        label = rec["name"] if rec else svc_id
        if ok:
            self._status_message(f"[{label}] {msg}")
            self._refresh_now()
        else:
            QMessageBox.warning(self, "操作失败", f"[{label}] {action}: {msg}")

    def _status_message(self, text: str) -> None:
        self.statusBar().showMessage(text, 5000)

    # ---- 各按钮槽 ----
    def _on_start(self, svc_id: str) -> None:
        self._do_action(svc_id, "start")

    def _on_stop(self, svc_id: str) -> None:
        self._do_action(svc_id, "stop")

    def _on_restart(self, svc_id: str) -> None:
        self._do_action(svc_id, "restart")

    def _on_all_start(self) -> None:
        for svc_id in list(self._rows.keys()):
            self._do_action(svc_id, "start")

    def _on_all_stop(self) -> None:
        for svc_id in list(self._rows.keys()):
            self._do_action(svc_id, "stop")

    def _on_add_service(self) -> None:
        dlg = EditServiceDialog(self)
        if dlg.exec():
            rec = dlg.result_record()
            saved = self.config.add(rec)
            row = self._add_row(saved)
            self.log_panel.rebuild_filter(self.config.all())
            self.monitor.upsert_adapter(saved["id"], self._adapters[saved["id"]])
            self._refresh_now()
            # 立即为该行刷新进程图标（新添加的服务应第一时间显示图标）
            try:
                row._refresh_icon()
            except Exception:
                pass

    def _on_edit(self, svc_id: str) -> None:
        rec = self.config.get(svc_id)
        if not rec:
            return
        dlg = EditServiceDialog(self, record=rec)
        if dlg.exec():
            new = dlg.result_record()
            updated = self.config.update(svc_id, new)
            if updated:
                row = self._rows.get(svc_id)
                if row:
                    row.update_record(updated)
                self._adapters[svc_id] = create_adapter(updated)
                self.monitor.upsert_adapter(svc_id, self._adapters[svc_id])
                self.log_panel.rebuild_filter(self.config.all())
                self._refresh_now()

    def _on_delete(self, svc_id: str) -> None:
        rec = self.config.get(svc_id)
        if not rec:
            return
        ret = QMessageBox.question(
            self, "删除服务", f"确定删除服务 '{rec['name']}' 吗？\n(不会停止其正在运行的进程)",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if ret == QMessageBox.StandardButton.No:
            return
        self.config.remove(svc_id)
        row = self._rows.pop(svc_id, None)
        if row:
            row.deleteLater()
        self._adapters.pop(svc_id, None)
        self.monitor.remove_adapter(svc_id)
        self.log_panel.rebuild_filter(self.config.all())

    # ================= 本机服务扫描 =================
    def _on_scan_services(self) -> None:
        """用 netstat 扫描 127.0.0.1 监听地址，弹窗展示并允许登记/停止。"""
        from core.scanner import scan_local_listeners

        listeners = scan_local_listeners()
        if not listeners:
            QMessageBox.information(self, "扫描", "未扫描到 127.0.0.1 段监听的地址，或 netstat 执行失败。")
            return

        # 已登记服务占用的端口，用于标记
        existing_ports = {r.get("port") for r in self.config.all() if r.get("port")}

        dlg = QDialog(self)
        dlg.setWindowTitle(f"扫描到 {len(listeners)} 个本机监听地址")
        dlg.setMinimumSize(520, 380)
        lay = QVBoxLayout(dlg)

        tip = QLabel(
            "选中后点击下方按钮。\n"
            "PID=0 已自动忽略，重复地址已去重。● 表示该端口已在服务列表中。"
        )
        lay.addWidget(tip)

        self._scan_list = QListWidget()
        lay.addWidget(self._scan_list)

        # 加入条目（含进程名 + 可执行文件图标）
        from core.proc_info import exe_file_icon
        for it in listeners:
            marked = " ●" if it["port"] in existing_ports else ""
            pname = it.get("process_name") or ""
            name_part = f"  [{pname}]" if pname else ""
            text = f"{it['address']}{name_part}  (pid={it['pid']}){marked}"
            item = QListWidgetItem(text)
            item.setData(Qt.ItemDataRole.UserRole, it)
            # 尝试附进程 exe 图标
            icon = None
            try:
                exe = self._proc_exe_for(it)
                if exe:
                    icon = exe_file_icon(exe, 16)
            except Exception:
                icon = None
            if icon is not None and not icon.isNull():
                item.setIcon(icon)
            self._scan_list.addItem(item)

        row = QHBoxLayout()
        btn_add = QPushButton("登记选中")
        btn_add.clicked.connect(lambda: self._scan_add_selected())
        btn_stop = QPushButton("停止选中进程")
        btn_stop.clicked.connect(lambda: self._scan_stop_selected())
        btn_close = QPushButton("关闭")
        btn_close.clicked.connect(dlg.accept)
        row.addWidget(btn_add)
        row.addWidget(btn_stop)
        row.addStretch()
        row.addWidget(btn_close)
        lay.addLayout(row)
        self._scan_dialog = dlg
        dlg.exec()

    def _scan_selected_item(self):
        item = self._scan_list.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def _proc_exe_for(self, it) -> Optional[str]:
        """返回扫描条目对应进程的可执行文件路径（None=不可得）。"""
        pid = it.get("pid")
        if not pid:
            return None
        try:
            import psutil
            p = psutil.Process(pid)
            return p.exe() or None
        except Exception:
            return None

    def _scan_add_selected(self):
        it = self._scan_selected_item()
        if not it:
            QMessageBox.information(self, "登记", "请先在列表中选中一个条目。")
            return
        # 已存在同端口则提示
        for r in self.config.all():
            if r.get("port") == it["port"]:
                QMessageBox.warning(self, "登记", f"端口 {it['port']} 已在服务列表中登记过。")
                return
        from core.proc_info import build_scanned_record

        rec = build_scanned_record(it)
        saved = self.config.add(rec)
        row = self._add_row(saved)
        self.log_panel.rebuild_filter(self.config.all())
        self.monitor.upsert_adapter(saved["id"], self._adapters[saved["id"]])
        self._refresh_now()
        # 立即为该行刷新进程图标
        try:
            row._refresh_icon()
        except Exception:
            pass
        QMessageBox.information(
            self, "登记成功",
            f"已将 {it['address']} 登记为进程服务。\n"
            "请在列表中点击该服务行的“编辑”补全启动命令。"
        )

    def _scan_stop_selected(self):
        it = self._scan_selected_item()
        if not it:
            QMessageBox.information(self, "停止", "请先在列表中选中一个条目。")
            return
        pid = it["pid"]
        name = it["address"]
        ret = QMessageBox.question(
            self, "停止进程",
            f"确定要结束进程 {name} (PID={pid}) 吗？\n"
            "该操作会强制结束此进程，请确认其不影响关键服务。",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if ret == QMessageBox.StandardButton.No:
            return
        try:
            import psutil
            p = psutil.Process(pid)
            p.terminate()
            try:
                p.wait(timeout=5)
            except Exception:
                p.kill()
            QMessageBox.information(self, "停止", f"已结束进程 {name} (PID={pid})。")
            self._refresh_now()
        except Exception as exc:
            QMessageBox.warning(self, "停止失败", f"无法结束进程: {exc}")

    # ================= 日志轮询 =================
    def _poll_logs(self) -> None:
        """对每个 process 适配器增量拉取新增日志（非阻塞，见 wait_new_logs）。"""
        batch = []
        for svc_id, adapter in self._adapters.items():
            rec = self.config.get(svc_id)
            if not rec or rec["type"] != "process":
                continue
            # 仅对在运行的进程拉取；启动器已退出但端口仍在监听时，
            # 日志读取已收尾，跳过以避免空转。
            wait = getattr(adapter, "wait_new_logs", None)
            if not callable(wait):
                continue
            try:
                last = self._last_log_line.get(svc_id)
                _, new_lines = wait(last, timeout=0)
                buf = getattr(adapter, "_log_buffer", None)
                self._last_log_line[svc_id] = buf[0] if buf else None
            except Exception as exc:
                log.error("拉取服务 %s 日志失败: %s", svc_id, exc)
                continue
            for line in reversed(new_lines):
                batch.append((svc_id, rec["name"], line))
        if batch:
            self.log_panel.append_logs(batch)

    def _on_log_filter_changed(self, index: int) -> None:
        svc_id = self.log_panel.filter_combo.currentData()
        self.log_panel.set_service_filter(svc_id, "svc")
        self._show_existing_logs(svc_id)

    def _show_existing_logs(self, svc_id) -> None:
        adapter = self._adapters.get(svc_id)
        if not adapter:
            self.log_panel.append_logs([], force=True)
            return
        logs = adapter.get_logs(200)
        rec = self.config.get(svc_id)
        name = rec["name"] if rec else svc_id
        batch = [(svc_id, name, line) for line in logs]
        self.log_panel.append_logs(batch, force=True)

    # ================= 开机自启动 =================
    def _auto_start_services(self) -> None:
        """GUI 启动后自动拉起 auto_start=true 的服务。"""
        for rec in self.config.auto_start_list():
            svc_id = rec["id"]
            adapter = self._adapters.get(svc_id)
            if not adapter:
                continue
            if adapter.get_status() != STATE_RUNNING:
                self._do_action(svc_id, "start")

    # ================= 托盘 / 关闭 =================
    def _show_from_tray(self) -> None:
        self.show()
        self.raise_()
        self.activateWindow()

    def _on_tray_activated(self, reason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.DoubleClick:
            self._show_from_tray()

    def closeEvent(self, event: QCloseEvent) -> None:
        # 关闭窗口 -> 最小化到托盘（除非真的退出）
        event.ignore()
        self.hide()
        self.tray.showMessage(
            "本地服务管理器", "已最小化到系统托盘，双击图标恢复。",
            QSystemTrayIcon.MessageIcon.Information, 2000,
        )

    def _quit(self) -> None:
        self.monitor.stop()
        self.tray.hide()
        self.close()