"""日志面板：多服务日志查看、搜索过滤、自动滚动、清空、导出。"""
from typing import List, Optional, Tuple

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor, QTextCursor
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)


class LogPanel(QWidget):
    """展示一个服务的最新日志。按服务筛选、关键字搜索过滤、实时追加、可导出。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._build_ui()
        # 当前正在跟踪日志的服务 id（None 表示查看全部）
        self._current_service_id = None
        # 全量已追加日志行（供搜索过滤）
        self._log_lines: List[Tuple[str, str, str]] = []

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)

        # 顶部工具条
        toolbar = QHBoxLayout()
        toolbar.addWidget(QLabel("日志:"))
        self.filter_combo = QComboBox()
        self.filter_combo.setMinimumWidth(180)
        self.filter_combo.addItem("全部服务", None)
        toolbar.addWidget(self.filter_combo)

        toolbar.addWidget(QLabel("搜索:"))
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("过滤日志行…")
        self.search_edit.setMaximumWidth(200)
        toolbar.addWidget(self.search_edit)

        self.autoscroll_cb = QCheckBox("自动滚动")
        self.autoscroll_cb.setChecked(True)
        toolbar.addWidget(self.autoscroll_cb)

        btn_clear = QPushButton("清空")
        btn_clear.clicked.connect(self.clear)
        toolbar.addWidget(btn_clear)

        btn_export = QPushButton("导出")
        btn_export.clicked.connect(self.export_logs)
        toolbar.addWidget(btn_export)

        toolbar.addStretch()
        root.addLayout(toolbar)

        # 日志显示区
        self.view = QPlainTextEdit()
        self.view.setReadOnly(True)
        self.view.setMaximumBlockCount(5000)  # 防止无限增长
        root.addWidget(self.view)

        self.search_edit.textChanged.connect(self._apply_search)

    # ---- 对外接口 ----
    def set_service_filter(self, svc_id: Optional[str], name: str) -> None:
        """切换当前查看的服务。"""
        self._current_service_id = svc_id
        # 在筛选下拉框里同步选中项（若存在）
        idx = self.filter_combo.findData(svc_id)
        if idx >= 0:
            self.filter_combo.setCurrentIndex(idx)
        self._render()

    def rebuild_filter(self, services: list) -> None:
        """重建筛选下拉框的服务列表（新增/删除服务后调用）。"""
        current = self.filter_combo.currentData()
        self.filter_combo.blockSignals(True)
        self.filter_combo.clear()
        self.filter_combo.addItem("全部服务", None)
        for s in services:
            self.filter_combo.addItem(f"{s['name']} ({s['type']})", s["id"])
        # 尽量恢复之前选中
        idx = self.filter_combo.findData(current)
        if idx >= 0:
            self.filter_combo.setCurrentIndex(idx)
        self.filter_combo.blockSignals(False)

    def append_logs(self, logs: list, force: bool = False) -> None:
        """把日志行追加到全量缓存，并按当前服务/搜索关键字重渲染。
        logs 形如 [(service_id, name, line), ...]，仅保留当前查看服务相关行。"""
        if not logs and not force:
            return
        if not force:
            if self._current_service_id is None:
                pass  # 全部服务都要
            else:
                logs = [
                    (sid, name, line) for sid, name, line in logs
                    if sid == self._current_service_id
                ]
                if not logs:
                    return
        # 全部服务模式：只追加当前筛选服务相关行；单服务模式则都属该服务
        if self._current_service_id is None:
            logs = [
                (sid, name, line) for sid, name, line in logs
            ]
        self._log_lines.extend(logs)
        # 裁剪缓存，避免无限增长
        if len(self._log_lines) > 5000:
            self._log_lines = self._log_lines[-5000:]
        self._render()

    def _render(self) -> None:
        """按当前服务 + 搜索关键字过滤并重绘日志视图。"""
        kw = self.search_edit.text().strip().lower()
        cur = self._current_service_id
        text = ""
        for sid, name, line in self._log_lines:
            if cur is not None and sid != cur:
                continue
            if kw and kw not in line.lower():
                continue
            text += f"[{name}] {line}\n"
        self.view.setPlainText(text)
        if self.autoscroll_cb.isChecked():
            c = self.view.textCursor()
            c.movePosition(QTextCursor.MoveOperation.End)
            self.view.setTextCursor(c)

    def clear(self) -> None:
        self._log_lines.clear()
        self.view.clear()

    def export_logs(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self, "导出日志", "service_logs.txt", "文本文件 (*.txt)"
        )
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write(self.view.toPlainText())
        except Exception as exc:
            from PyQt6.QtWidgets import QMessageBox
            QMessageBox.warning(self, "导出失败", str(exc))

    # ---- 搜索过滤 ----
    def _apply_search(self) -> None:
        """搜索关键字变化时重新过滤日志。"""
        self._render()