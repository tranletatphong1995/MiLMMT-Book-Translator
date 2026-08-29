from __future__ import annotations

import os
import sys
import threading
from pathlib import Path

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QAction, QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QComboBox, QFileDialog, QFormLayout, QHBoxLayout,
    QHeaderView, QLabel, QMainWindow, QMessageBox, QProgressBar, QPushButton, QSpinBox, QSplitter,
    QStatusBar, QTabWidget, QTableWidget, QTableWidgetItem, QTextEdit, QVBoxLayout, QWidget
)
from PySide6.QtCore import QUrl

from . import APP_NAME, __version__
from .config import DATA_DIR, MODEL_DIR, Settings, is_portable
from .documents import SUPPORTED_EXTENSIONS, default_output_path, export_project, iter_segments
from .glossary import export_sample, load_glossary_file
from .storage import Database
from .worker import TranslationRunner


class Bridge(QObject):
    log = Signal(str)
    progress = Signal(int, int)
    state = Signal(str)
    download = Signal(str, int, int)
    refresh = Signal()
    import_done = Signal()


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.db = Database()
        self.settings = Settings.load()
        self.bridge = Bridge()
        self.runner: TranslationRunner | None = None
        self.worker_thread: threading.Thread | None = None
        self.setWindowTitle(f"{APP_NAME} {__version__}")
        self.resize(1280, 820)
        self._build_ui()
        self._connect()
        self.refresh_projects()
        self.refresh_glossary()

    def _build_ui(self):
        tabs = QTabWidget()
        self.setCentralWidget(tabs)

        # Translation tab
        translate_tab = QWidget()
        layout = QVBoxLayout(translate_tab)
        banner = QLabel("Dịch Trung → Việt hoàn toàn local • Tự lưu checkpoint • Có thể tắt máy và dịch tiếp")
        banner.setObjectName("banner")
        layout.addWidget(banner)
        buttons = QHBoxLayout()
        self.btn_add = QPushButton("Thêm sách")
        self.btn_remove = QPushButton("Xóa dự án")
        self.btn_start = QPushButton("Bắt đầu / Tiếp tục")
        self.btn_pause = QPushButton("Tạm dừng")
        self.btn_stop = QPushButton("Dừng an toàn")
        self.btn_export = QPushButton("Xuất bản dịch")
        self.btn_retry_failed = QPushButton("Thử lại đoạn lỗi")
        self.btn_folder = QPushButton("Mở thư mục dữ liệu")
        for b in (self.btn_add, self.btn_remove, self.btn_start, self.btn_pause, self.btn_stop, self.btn_retry_failed, self.btn_export, self.btn_folder):
            buttons.addWidget(b)
        buttons.addStretch()
        layout.addLayout(buttons)

        self.project_table = QTableWidget(0, 7)
        self.project_table.setHorizontalHeaderLabels(["ID", "Tên sách", "Trạng thái", "Đã dịch", "Tổng đoạn", "Lỗi", "Tệp nguồn"])
        self.project_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.project_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.project_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.project_table.horizontalHeader().setSectionResizeMode(6, QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.project_table, 3)
        self.progress_bar = QProgressBar()
        self.progress_bar.setFormat("%v / %m đoạn — %p%")
        layout.addWidget(self.progress_bar)
        self.download_label = QLabel("")
        self.download_progress = QProgressBar()
        self.download_progress.setVisible(False)
        self.download_label.setVisible(False)
        layout.addWidget(self.download_label)
        layout.addWidget(self.download_progress)
        self.log_box = QTextEdit()
        self.log_box.setReadOnly(True)
        self.log_box.setMaximumHeight(220)
        layout.addWidget(self.log_box)
        tabs.addTab(translate_tab, "Dịch sách")

        # Glossary tab
        glossary_tab = QWidget()
        gl = QVBoxLayout(glossary_tab)
        gl_buttons = QHBoxLayout()
        self.btn_term_add = QPushButton("Thêm dòng")
        self.btn_term_save = QPushButton("Lưu thay đổi")
        self.btn_term_delete = QPushButton("Xóa dòng chọn")
        self.btn_term_import = QPushButton("Nạp file thuật ngữ")
        self.btn_term_sample = QPushButton("Tải file mẫu")
        for b in (self.btn_term_add, self.btn_term_save, self.btn_term_delete, self.btn_term_import, self.btn_term_sample):
            gl_buttons.addWidget(b)
        gl_buttons.addStretch()
        gl.addLayout(gl_buttons)
        note = QLabel("Hỗ trợ CSV, XLSX hoặc TXT phân cách bằng Tab. Thuật ngữ dài được ưu tiên trước và được khóa bằng placeholder.")
        gl.addWidget(note)
        self.glossary_table = QTableWidget(0, 5)
        self.glossary_table.setHorizontalHeaderLabels(["ID", "Tiếng Trung", "Tiếng Việt", "Phân biệt hoa thường", "Bật"])
        self.glossary_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.glossary_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        gl.addWidget(self.glossary_table)
        tabs.addTab(glossary_tab, "Thuật ngữ")

        # Settings tab
        settings_tab = QWidget()
        form = QFormLayout(settings_tab)
        self.source_language_combo = QComboBox()
        self.source_language_combo.addItem("Trung giản thể", "Chinese (Simplified)")
        self.source_language_combo.addItem("Trung phồn thể", "Chinese (Traditional)")
        source_idx = self.source_language_combo.findData(self.settings.source_language)
        self.source_language_combo.setCurrentIndex(max(0, source_idx))
        self.backend_combo = QComboBox()
        self.backend_combo.addItem("Tự động: NVIDIA CUDA nếu có", "auto")
        self.backend_combo.addItem("NVIDIA CUDA 12.4", "cuda12")
        self.backend_combo.addItem("Vulkan GPU", "vulkan")
        self.backend_combo.addItem("CPU", "cpu")
        idx = self.backend_combo.findData(self.settings.backend)
        self.backend_combo.setCurrentIndex(max(0, idx))
        self.context_spin = QSpinBox(); self.context_spin.setRange(2048, 16384); self.context_spin.setSingleStep(1024); self.context_spin.setValue(self.settings.context_size)
        self.chars_spin = QSpinBox(); self.chars_spin.setRange(300, 4000); self.chars_spin.setValue(self.settings.max_chars_per_segment)
        self.batch_spin = QSpinBox(); self.batch_spin.setRange(1, 12); self.batch_spin.setValue(self.settings.batch_segments)
        self.retry_spin = QSpinBox(); self.retry_spin.setRange(0, 5); self.retry_spin.setValue(self.settings.max_retries)
        self.threads_spin = QSpinBox(); self.threads_spin.setRange(1, 64); self.threads_spin.setValue(self.settings.cpu_threads)
        self.auto_export_check = QCheckBox(); self.auto_export_check.setChecked(self.settings.auto_export)
        self.btn_save_settings = QPushButton("Lưu cài đặt")
        form.addRow("Ngôn ngữ nguồn:", self.source_language_combo)
        form.addRow("Backend:", self.backend_combo)
        form.addRow("Context token:", self.context_spin)
        form.addRow("Độ dài tối đa mỗi đoạn (ký tự):", self.chars_spin)
        form.addRow("Số đoạn trong một batch:", self.batch_spin)
        form.addRow("Số lần thử lại:", self.retry_spin)
        form.addRow("Luồng CPU:", self.threads_spin)
        form.addRow("Tự xuất file khi hoàn tất:", self.auto_export_check)
        form.addRow(self.btn_save_settings)
        tabs.addTab(settings_tab, "Cài đặt")

        # About tab
        about = QTextEdit()
        about.setReadOnly(True)
        _mode = "✅ Portable (model tích hợp sẵn)" if is_portable() else "📦 Standard (tải model khi cần)"
        about.setHtml(f"""
        <h2>{APP_NAME} {__version__}</h2>
        <p><b>Chế độ:</b> {_mode}</p>
        <p>Model: MiLMMT-46-4B-v0.1, bản GGUF Q4_K_M khoảng 3 GB.</p>
        <p>Lần chạy dịch đầu tiên, chương trình tự tải model và llama.cpp. Từ lần sau có thể sử dụng hoàn toàn offline.</p>
        <p>Dữ liệu dự án nằm tại: <code>{DATA_DIR}</code></p>
        <p><b>Khuyến nghị RTX 4060 8 GB:</b> Backend Auto/CUDA, context 4096, 2 đoạn mỗi batch, 800 ký tự mỗi đoạn.</p>
        <p>PDF phải có lớp chữ. PDF scan cần OCR trước. DOCX xuất mới giữ thứ tự nội dung và style đoạn cơ bản, không đảm bảo giữ nguyên mọi định dạng phức tạp.</p>
        """)
        tabs.addTab(about, "Thông tin")

        self.setStatusBar(QStatusBar())
        self.setStyleSheet("""
        QWidget { font-size: 13px; }
        #banner { background: #1f6feb; color: white; padding: 12px; border-radius: 6px; font-weight: 600; }
        QPushButton { padding: 7px 12px; }
        QTableWidget { gridline-color: #d0d7de; }
        """)

    def _connect(self):
        self.btn_add.clicked.connect(self.add_projects)
        self.btn_remove.clicked.connect(self.remove_project)
        self.btn_start.clicked.connect(self.start_translation)
        self.btn_pause.clicked.connect(self.pause_translation)
        self.btn_stop.clicked.connect(self.stop_translation)
        self.btn_export.clicked.connect(self.export_selected)
        self.btn_retry_failed.clicked.connect(self.retry_failed)
        self.btn_folder.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(DATA_DIR))))
        self.btn_term_add.clicked.connect(self.add_term_row)
        self.btn_term_save.clicked.connect(self.save_terms)
        self.btn_term_delete.clicked.connect(self.delete_terms)
        self.btn_term_import.clicked.connect(self.import_terms)
        self.btn_term_sample.clicked.connect(self.save_sample)
        self.btn_save_settings.clicked.connect(self.save_settings)
        self.bridge.log.connect(self.append_log)
        self.bridge.progress.connect(self.update_progress)
        self.bridge.state.connect(self.on_runner_state)
        self.bridge.download.connect(self.on_download_progress)
        self.bridge.refresh.connect(self.refresh_projects)
        self.bridge.import_done.connect(lambda: self.btn_add.setEnabled(True))
        self.project_table.itemSelectionChanged.connect(self.sync_selected_progress)

    def selected_project_id(self) -> int | None:
        rows = self.project_table.selectionModel().selectedRows()
        if not rows:
            return None
        return int(self.project_table.item(rows[0].row(), 0).text())

    def refresh_projects(self):
        projects = self.db.list_projects()
        self.project_table.setRowCount(len(projects))
        for r, p in enumerate(projects):
            values = [p["id"], p["name"], p["status"], p["completed_segments"], p["total_segments"], p["failed_segments"], p["source_path"]]
            for c, value in enumerate(values):
                self.project_table.setItem(r, c, QTableWidgetItem(str(value)))
        self.sync_selected_progress()

    def sync_selected_progress(self):
        pid = self.selected_project_id()
        p = self.db.get_project(pid) if pid else None
        if p:
            self.update_progress(int(p["completed_segments"]), int(p["total_segments"]))

    def add_projects(self):
        files, _ = QFileDialog.getOpenFileNames(self, "Chọn sách cần dịch", "", "Tài liệu (*.txt *.md *.docx *.pdf)")
        if not files:
            return
        self.btn_add.setEnabled(False)

        def import_job():
            try:
                for name in files:
                    path = Path(name)
                    pid = None
                    try:
                        self.bridge.log.emit(f"Đang đọc và lập chỉ mục {path.name}...")
                        out = default_output_path(path)
                        pid = self.db.create_project(path.stem, str(path), path.suffix.lower(), str(out), {"max_chars": self.settings.max_chars_per_segment})
                        count = self.db.add_segments(pid, iter_segments(path, self.settings.max_chars_per_segment))
                        self.bridge.log.emit(f"Đã thêm {path.name}: {count} đoạn. Dữ liệu đã được ghi tuần tự vào SQLite.")
                    except Exception as exc:
                        if pid:
                            self.db.set_project_status(pid, "error")
                        self.bridge.log.emit(f"Không thể nhập {path.name}: {exc}")
                    self.bridge.refresh.emit()
            finally:
                self.bridge.import_done.emit()

        threading.Thread(target=import_job, daemon=True).start()

    def remove_project(self):
        pid = self.selected_project_id()
        if not pid:
            return
        if self.runner and self.worker_thread and self.worker_thread.is_alive() and self.runner.project_id == pid:
            QMessageBox.warning(self, "Dự án đang chạy", "Hãy dừng an toàn dự án trước khi xóa.")
            return
        if QMessageBox.question(self, "Xóa dự án", "Xóa dự án và toàn bộ checkpoint? Tệp nguồn không bị xóa.") == QMessageBox.StandardButton.Yes:
            self.db.delete_project(pid)
            self.refresh_projects()

    def start_translation(self):
        pid = self.selected_project_id()
        if not pid:
            QMessageBox.information(self, "Chưa chọn", "Hãy chọn một dự án.")
            return
        if self.worker_thread and self.worker_thread.is_alive():
            if self.runner:
                self.runner.resume()
            return
        self.save_settings(silent=True)
        self.runner = TranslationRunner(
            self.db, self.settings, pid,
            log=lambda s: self.bridge.log.emit(s),
            progress=lambda a, b: (self.bridge.progress.emit(a, b), self.bridge.refresh.emit()),
            state=lambda s: self.bridge.state.emit(s),
            download_progress=lambda label, done, total: self.bridge.download.emit(label, done, total),
        )
        self.worker_thread = threading.Thread(target=self.runner.run, daemon=True)
        self.worker_thread.start()

    def pause_translation(self):
        if self.runner:
            self.runner.pause()
            self.append_log("Đã yêu cầu tạm dừng sau đoạn hiện tại.")

    def stop_translation(self):
        if self.runner:
            self.runner.stop()
            self.append_log("Đã yêu cầu dừng an toàn.")

    def retry_failed(self):
        pid = self.selected_project_id()
        if not pid:
            return
        count = self.db.retry_failed(pid)
        self.refresh_projects()
        QMessageBox.information(self, "Đã đưa lại vào hàng đợi", f"{count} đoạn lỗi sẽ được thử lại.")

    def export_selected(self):
        pid = self.selected_project_id()
        project = self.db.get_project(pid) if pid else None
        if not project:
            return
        suggested = project["output_path"]
        path, _ = QFileDialog.getSaveFileName(self, "Xuất bản dịch", suggested, "Word (*.docx);;Text (*.txt);;Markdown (*.md)")
        if not path:
            return
        try:
            output = export_project(project, self.db.iter_segments(pid), Path(path))
            QMessageBox.information(self, "Đã xuất", str(output))
        except Exception as exc:
            QMessageBox.critical(self, "Lỗi xuất file", str(exc))

    def refresh_glossary(self):
        rows = self.db.list_glossary()
        self.glossary_table.setRowCount(len(rows))
        for r, item in enumerate(rows):
            self.glossary_table.setItem(r, 0, QTableWidgetItem(str(item["id"])))
            self.glossary_table.setItem(r, 1, QTableWidgetItem(item["source"]))
            self.glossary_table.setItem(r, 2, QTableWidgetItem(item["target"]))
            for c, checked in ((3, item["case_sensitive"]), (4, item["enabled"])):
                cell = QTableWidgetItem()
                cell.setFlags(cell.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                cell.setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
                self.glossary_table.setItem(r, c, cell)
        self.glossary_table.setColumnHidden(0, True)

    def add_term_row(self):
        row = self.glossary_table.rowCount()
        self.glossary_table.insertRow(row)
        self.glossary_table.setItem(row, 0, QTableWidgetItem(""))
        self.glossary_table.setItem(row, 1, QTableWidgetItem(""))
        self.glossary_table.setItem(row, 2, QTableWidgetItem(""))
        for c in (3, 4):
            item = QTableWidgetItem(); item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable); item.setCheckState(Qt.CheckState.Checked)
            self.glossary_table.setItem(row, c, item)
        self.glossary_table.editItem(self.glossary_table.item(row, 1))

    def save_terms(self):
        for row in range(self.glossary_table.rowCount()):
            source_item = self.glossary_table.item(row, 1)
            target_item = self.glossary_table.item(row, 2)
            if not source_item or not target_item:
                continue
            self.db.upsert_glossary(
                source_item.text(), target_item.text(),
                self.glossary_table.item(row, 3).checkState() == Qt.CheckState.Checked,
                self.glossary_table.item(row, 4).checkState() == Qt.CheckState.Checked,
            )
        self.refresh_glossary()
        self.statusBar().showMessage("Đã lưu thuật ngữ", 3000)

    def delete_terms(self):
        ids = []
        for idx in self.glossary_table.selectionModel().selectedRows():
            item = self.glossary_table.item(idx.row(), 0)
            if item and item.text().isdigit():
                ids.append(int(item.text()))
        self.db.delete_glossary(ids)
        self.refresh_glossary()

    def import_terms(self):
        path, _ = QFileDialog.getOpenFileName(self, "Nạp thuật ngữ", "", "Thuật ngữ (*.csv *.xlsx *.txt)")
        if not path:
            return
        try:
            items = load_glossary_file(Path(path))
            for item in items:
                self.db.upsert_glossary(**item)
            self.refresh_glossary()
            QMessageBox.information(self, "Hoàn tất", f"Đã nạp {len(items)} thuật ngữ.")
        except Exception as exc:
            QMessageBox.critical(self, "Lỗi nạp thuật ngữ", str(exc))

    def save_sample(self):
        path, _ = QFileDialog.getSaveFileName(self, "Lưu file mẫu", "mau_thuat_ngu.csv", "CSV (*.csv)")
        if path:
            export_sample(Path(path))

    def save_settings(self, silent=False):
        self.settings.backend = self.backend_combo.currentData()
        self.settings.source_language = self.source_language_combo.currentData()
        self.settings.context_size = self.context_spin.value()
        self.settings.max_chars_per_segment = self.chars_spin.value()
        self.settings.batch_segments = self.batch_spin.value()
        self.settings.max_retries = self.retry_spin.value()
        self.settings.cpu_threads = self.threads_spin.value()
        self.settings.auto_export = self.auto_export_check.isChecked()
        self.settings.save()
        if not silent:
            QMessageBox.information(self, "Đã lưu", "Cài đặt mới áp dụng cho lần dịch tiếp theo.")

    def append_log(self, text: str):
        self.log_box.append(text)
        self.statusBar().showMessage(text, 5000)

    def update_progress(self, done: int, total: int):
        self.progress_bar.setMaximum(max(1, total))
        self.progress_bar.setValue(done)

    def on_download_progress(self, label: str, done: int, total: int):
        self.download_label.setVisible(True)
        self.download_progress.setVisible(True)
        self.download_label.setText(label)
        if total > 0:
            self.download_progress.setRange(0, total)
            self.download_progress.setValue(done)
            self.download_progress.setFormat(f"%p% — {done / 1024**2:.0f}/{total / 1024**2:.0f} MB")
        else:
            self.download_progress.setRange(0, 0)

    def on_runner_state(self, state: str):
        self.refresh_projects()
        if state in {"completed", "completed_with_errors", "error", "stopped"}:
            self.download_label.setVisible(False)
            self.download_progress.setVisible(False)
        messages = {
            "preparing": "Đang chuẩn bị model...", "running": "Đang dịch", "paused": "Đã tạm dừng",
            "completed": "Đã dịch xong", "completed_with_errors": "Đã xong nhưng còn đoạn lỗi", "error": "Có lỗi", "stopped": "Đã dừng an toàn",
        }
        self.statusBar().showMessage(messages.get(state, state))

    def closeEvent(self, event):
        if self.runner and self.worker_thread and self.worker_thread.is_alive():
            self.runner.stop()
            self.runner.server.stop()
        event.accept()


def run_app() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setOrganizationName("Local Translation Tools")
    window = MainWindow()
    window.show()
    return app.exec()
