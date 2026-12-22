# -*- coding: utf-8 -*-
"""翻译服务选择 + 内联 API 配置 + 连接测试控件。"""
from __future__ import annotations

import logging

from PyQt5.QtCore import pyqtSignal
from PyQt5.QtWidgets import (
    QComboBox, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QVBoxLayout, QWidget,
)

from ui.config import UserConfigManager
from ui.services import (
    SERVICE_ENVS, SERVICES, TestConnWorker, friendly_env,
)
from ui.translate_worker import get_translator_class

logger = logging.getLogger(__name__)


class ServicePanel(QWidget):
    config_changed = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._api_inputs: dict[str, QLineEdit] = {}
        self._test_worker = None
        self._busy = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)

        svc_row = QHBoxLayout()
        svc_row.setSpacing(4)
        self.service_combo = QComboBox()
        self.service_combo.addItems(list(SERVICES.keys()))
        self.service_combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.service_combo.setMinimumContentsLength(3)
        self.service_combo.setAccessibleName("翻译服务")
        self.service_combo.currentTextChanged.connect(self._on_service_changed)
        self.test_conn_btn = QPushButton("测试")
        self.test_conn_btn.setToolTip("用「hello」试翻一次，检查配置是否可用")
        self.test_conn_btn.setAccessibleName("测试翻译服务连接")
        self.test_conn_btn.clicked.connect(self.test_connection)
        svc_row.addWidget(self.service_combo, 1)
        svc_row.addWidget(self.test_conn_btn)
        layout.addLayout(svc_row)

        self.service_hint = QLabel("")
        self.service_hint.setObjectName("Hint")
        self.service_hint.setWordWrap(True)
        layout.addWidget(self.service_hint)

        self.api_panel = QWidget()
        self.api_layout = QVBoxLayout(self.api_panel)
        self.api_layout.setContentsMargins(0, 0, 4, 0)
        self.api_layout.setSpacing(4)
        layout.addWidget(self.api_panel)

        self._on_service_changed(self.service_combo.currentText())

    def current_service(self) -> str:
        return self.service_combo.currentText()

    def current_translator_class_name(self) -> str:
        return SERVICES.get(self.current_service(), ("", ""))[0]

    def _clear_layout(self, layout):
        while layout.count():
            it = layout.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
            elif it.layout():
                self._clear_layout(it.layout())

    def _on_service_changed(self, service_name: str):
        _, hint = SERVICES.get(service_name, ("", ""))
        self.service_hint.setText(hint)
        self._clear_layout(self.api_layout)
        self._api_inputs = {}

        envs_def = SERVICE_ENVS.get(service_name, {})
        if not envs_def:
            self.api_panel.setVisible(False)
            self.config_changed.emit()
            return
        self.api_panel.setVisible(True)

        for env_name, placeholder in envs_def.items():
            row = QHBoxLayout()
            row.setSpacing(4)
            lab = QLabel(friendly_env(env_name))
            lab.setObjectName("Hint")
            lab.setFixedWidth(56)
            lab.setToolTip(env_name)
            edit = QLineEdit()
            edit.setPlaceholderText(placeholder)
            edit.setText(UserConfigManager.get_api_value(env_name, "") or "")
            edit.setAccessibleName(friendly_env(env_name))
            edit.setEnabled(not self._busy)
            if "KEY" in env_name.upper():
                edit.setEchoMode(QLineEdit.Password)
            edit.editingFinished.connect(self.config_changed.emit)
            row.addWidget(lab)
            row.addWidget(edit, 1)
            self.api_layout.addLayout(row)
            self._api_inputs[env_name] = edit

        tip = QLabel("API 地址、密钥、模型填完自动保存")
        tip.setObjectName("Hint")
        self.api_layout.addWidget(tip)
        self.config_changed.emit()

    def set_service(self, service_name: str):
        """按配置恢复服务选择，不额外触发重复保存。"""
        if service_name not in SERVICES:
            return
        self.service_combo.blockSignals(True)
        self.service_combo.setCurrentText(service_name)
        self.service_combo.blockSignals(False)
        self._on_service_changed(service_name)

    def api_inputs(self) -> dict[str, QLineEdit]:
        return dict(self._api_inputs)

    def collect_envs(self) -> dict:
        envs = {}
        for env_name, edit in self._api_inputs.items():
            value = edit.text().strip()
            if value:
                envs[env_name] = value
        return envs

    def validate_envs(self) -> list[str]:
        problems = []
        for env_name, edit in self._api_inputs.items():
            if not edit.text().strip():
                problems.append(f"{friendly_env(env_name)}未填写")
        return problems

    def set_busy(self, busy: bool):
        self._busy = bool(busy)
        self.service_combo.setEnabled(not busy)
        for edit in self._api_inputs.values():
            edit.setEnabled(not busy)
        testing = self._test_worker is not None and self._test_worker.isRunning()
        self.test_conn_btn.setEnabled(not busy and not testing)

    def test_connection(self):
        if self._busy:
            return
        if self._test_worker is not None and self._test_worker.isRunning():
            return
        service = self.current_service()
        cls_name = self.current_translator_class_name()
        tr_cls = get_translator_class(cls_name) if cls_name else None
        if not tr_cls:
            QMessageBox.warning(self, "提示", "无法加载这个翻译服务")
            return
        problems = self.validate_envs()
        if problems:
            QMessageBox.warning(self, "提示", "请先填写：\n" + "\n".join(f"· {p}" for p in problems))
            return

        self.test_conn_btn.setText("测试中")
        self.test_conn_btn.setEnabled(False)

        def _done(ok, msg):
            self.test_conn_btn.setText("测试")
            self.test_conn_btn.setEnabled(not self._busy)
            self._test_worker = None
            if ok:
                QMessageBox.information(self, "连接成功", msg)
            else:
                QMessageBox.warning(self, "连接失败", msg)

        self._test_worker = TestConnWorker(tr_cls, self.collect_envs(), self)
        self._test_worker.done.connect(_done)
        self._test_worker.start()

    def is_testing(self) -> bool:
        return self._test_worker is not None and self._test_worker.isRunning()

    def shutdown(self):
        worker = self._test_worker
        if worker is not None and worker.isRunning():
            if not worker.wait(3000):
                logger.warning("连接测试线程未在 3 秒内退出，尝试强制结束")
                worker.terminate()
                worker.wait(1000)
        self._test_worker = None