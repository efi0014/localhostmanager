"""添加/编辑服务条目对话框。字段随类型联动显示。"""
from typing import Any, Dict, Optional

from PyQt6.QtWidgets import (
    QAbstractSpinBox,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)


class EditServiceDialog(QDialog):
    """新增（record=None）或编辑（record=dict）一条服务记录。

    字段随类型联动显示：
      process          -> command / working_dir / env
      windows_service  -> service_name / log_file
      docker           -> container_name / image
    通用字段（port / health_check_url / auto_start）始终显示。
    """

    TYPE_LABELS = {
        "process": "进程 (Process)",
        "windows_service": "Windows 服务",
        "docker": "Docker 容器",
    }

    def __init__(self, parent=None, record: Optional[Dict] = None):
        super().__init__(parent)
        self._record = record
        self.setWindowTitle("编辑服务" if record else "添加服务")
        self.setMinimumWidth(540)
        self._build_ui()
        self._load_record()
        self._on_type_changed()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)

        form = QFormLayout()
        self.name_edit = QLineEdit()
        form.addRow("名称 *", self.name_edit)

        self.type_combo = QComboBox()
        for key, label in self.TYPE_LABELS.items():
            self.type_combo.addItem(label, key)
        self.type_combo.currentIndexChanged.connect(self._on_type_changed)
        form.addRow("类型", self.type_combo)

        # --- 进程类型字段 ---
        self.process_box = QWidget()
        pf = QFormLayout(self.process_box)
        pf.setContentsMargins(0, 0, 0, 0)
        self.cmd_edit = QLineEdit()
        self.cmd_edit.setPlaceholderText("例如: python -m http.server 8000")
        pf.addRow("命令", self.cmd_edit)
        self.workdir_edit = QLineEdit()
        btn_browse_wd = QPushButton("浏览…")
        btn_browse_wd.clicked.connect(self._browse_workdir)
        wd_row = QHBoxLayout()
        wd_row.addWidget(self.workdir_edit)
        wd_row.addWidget(btn_browse_wd)
        wd_w = QWidget()
        wd_w.setLayout(wd_row)
        pf.addRow("工作目录", wd_w)
        self.env_edit = QPlainTextEdit()
        self.env_edit.setPlaceholderText("每行一个环境变量：KEY=VALUE")
        self.env_edit.setFixedHeight(70)
        pf.addRow("环境变量", self.env_edit)

        # --- windows_service 字段 ---
        self.winsvc_box = QWidget()
        wf = QFormLayout(self.winsvc_box)
        wf.setContentsMargins(0, 0, 0, 0)
        self.svcname_edit = QLineEdit()
        wf.addRow("服务名 (SCM)", self.svcname_edit)
        self.logfile_edit = QLineEdit()
        btn_logfile = QPushButton("浏览…")
        btn_logfile.clicked.connect(self._browse_logfile)
        lf_row = QHBoxLayout()
        lf_row.addWidget(self.logfile_edit)
        lf_row.addWidget(btn_logfile)
        lf_w = QWidget()
        lf_w.setLayout(lf_row)
        wf.addRow("日志文件", lf_w)

        # --- docker 字段 ---
        self.docker_box = QWidget()
        df = QFormLayout(self.docker_box)
        df.setContentsMargins(0, 0, 0, 0)
        self.container_edit = QLineEdit()
        df.addRow("容器名", self.container_edit)
        self.image_edit = QLineEdit()
        df.addRow("镜像", self.image_edit)

        # --- 通用字段 ---
        # 端口：QSpinBox 显示为文本框，默认空（0 表示不检查端口）
        self.port_spin = QSpinBox()
        self.port_spin.setRange(0, 65535)
        self.port_spin.setValue(0)
        self.port_spin.setSpecialValueText("")
        self.port_spin.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        self.port_spin.setKeyboardTracking(False)
        self.port_spin.setLineEdit(QLineEdit(self.port_spin))
        self.port_spin.lineEdit().setPlaceholderText("端口号（留空不检查）")
        self.port_spin.lineEdit().setText("")
        self.port_spin.setToolTip("输入监听端口号（留空表示不检查端口）")
        self.health_edit = QLineEdit()
        self.health_edit.setPlaceholderText("http://127.0.0.1:8000/health")
        self.autostart_cb = QCheckBox("GUI 启动时自动拉起")

        # 通用字段容器
        self.general_box = QWidget()
        gf = QFormLayout(self.general_box)
        gf.setContentsMargins(0, 0, 0, 0)
        gf.addRow("端口", self.port_spin)
        gf.addRow("健康检查 URL", self.health_edit)
        gf.addRow("", self.autostart_cb)

        root.addLayout(form)
        root.addWidget(self.process_box)
        root.addWidget(self.winsvc_box)
        root.addWidget(self.docker_box)
        root.addWidget(self.general_box)

        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        self.buttons.accepted.connect(self._on_accept)
        self.buttons.rejected.connect(self.reject)
        root.addWidget(self.buttons)

    def _on_type_changed(self, _=None) -> None:
        """按当前类型显隐对应字段容器。"""
        svc_type = self.type_combo.currentData()
        self.process_box.setVisible(svc_type == "process")
        self.winsvc_box.setVisible(svc_type == "windows_service")
        self.docker_box.setVisible(svc_type == "docker")

    def _browse_workdir(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "选择工作目录")
        if path:
            self.workdir_edit.setText(path)

    def _browse_logfile(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "选择日志文件")
        if path:
            self.logfile_edit.setText(path)

    # --- 加载/保存 ---
    def _load_record(self) -> None:
        if not self._record:
            return
        r = self._record
        self.name_edit.setText(r.get("name", ""))
        idx = self.type_combo.findData(r.get("type", "process"))
        if idx >= 0:
            self.type_combo.setCurrentIndex(idx)
        self.cmd_edit.setText(r.get("command", ""))
        self.workdir_edit.setText(r.get("working_dir", ""))
        env = r.get("env") or {}
        self.env_edit.setPlainText("\n".join(f"{k}={v}" for k, v in env.items()))
        self.svcname_edit.setText(r.get("service_name", ""))
        self.logfile_edit.setText(r.get("log_file", ""))
        self.container_edit.setText(r.get("container_name", ""))
        self.image_edit.setText(r.get("image", ""))
        port = r.get("port")
        self.port_spin.setValue(int(port) if port else 0)
        # 编辑时若端口为 0（不检查），把输入框清空以显示占位提示
        if not port:
            self.port_spin.lineEdit().clear()
        self.health_edit.setText(r.get("health_check_url", ""))
        self.autostart_cb.setChecked(bool(r.get("auto_start", False)))

    def _on_accept(self) -> None:
        name = self.name_edit.text().strip()
        if not name:
            QMessageBox.warning(self, "提示", "名称不能为空")
            return
        svc_type = self.type_combo.currentData()
        record: Dict[str, Any] = {
            "name": name,
            "type": svc_type,
            "command": self.cmd_edit.text().strip(),
            "working_dir": self.workdir_edit.text().strip(),
            "env": self._parse_env(),
            "service_name": self.svcname_edit.text().strip(),
            "log_file": self.logfile_edit.text().strip(),
            "container_name": self.container_edit.text().strip(),
            "image": self.image_edit.text().strip(),
            "port": self.port_spin.value() or None,
            "health_check_url": self.health_edit.text().strip(),
            "auto_start": self.autostart_cb.isChecked(),
        }
        self._result = record
        self.accept()

    def _parse_env(self) -> Dict[str, str]:
        env = {}
        for line in self.env_edit.toPlainText().splitlines():
            line = line.strip()
            if not line:
                continue
            if "=" in line:
                k, _, v = line.partition("=")
                env[k.strip()] = v.strip()
        return env

    def result_record(self) -> Optional[Dict]:
        return getattr(self, "_result", None)