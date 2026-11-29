"""Responsive OBS source discovery, capture and analysis."""
from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import (QDialog, QFormLayout, QVBoxLayout, QComboBox, QLineEdit,
                               QSpinBox, QPushButton, QLabel, QFileDialog, QCheckBox)
from ..core.obs_capture import OBSClient, save_capture
from ..core.analysis import ImageAnalysis

class CaptureWorker(QThread):
    succeeded = Signal(object)
    failed = Signal(str)

    def __init__(self, port, password, source=None, directory=None, params=None, chamber=None):
        super().__init__()
        self.args = port, password, source, directory, params, chamber

    def run(self):
        port, password, source, directory, params, chamber = self.args
        try:
            with OBSClient(port, password) as client:
                result = client.sources() if source is None else client.screenshot(source)
            if source is not None:
                path = save_capture(result, directory)
                result = ImageAnalysis.load(path)
                result.run(params, chamber)
            self.succeeded.emit(result)
        except Exception as exc:
            self.failed.emit(f"OBS capture failed: {exc}. Check OBS is running, WebSocket server is enabled, and the port/password/source are correct.")

class OBSDialog(QDialog):
    captured = Signal(object)

    def __init__(self, parent, temp_dir, params_getter, chamber_getter):
        super().__init__(parent)
        self.setWindowTitle("Capture image from OBS Studio")
        self.temp_dir, self.params_getter, self.chamber_getter = temp_dir, params_getter, chamber_getter
        self.worker = None
        self.port = QSpinBox()
        self.port.setRange(1, 65535)
        self.port.setValue(4455)
        self.password = QLineEdit()
        self.password.setEchoMode(QLineEdit.EchoMode.Password)
        self.source = QComboBox()
        self.archive = QCheckBox("Archive original PNG screenshots")
        self.folder = QLineEdit()
        self.folder.setPlaceholderText("Choose archive folder")
        self.browse = QPushButton("Choose archive folder…")
        self.browse.clicked.connect(self.choose_folder)
        self.connect_btn = QPushButton("Connect / refresh sources")
        self.connect_btn.clicked.connect(self.discover)
        self.capture_btn = QPushButton("Capture image")
        self.capture_btn.clicked.connect(self.capture)
        self.capture_btn.setEnabled(False)
        self.close_btn = QPushButton("Close")
        self.close_btn.clicked.connect(self.reject)
        self.status = QLabel("Not connected. Enable OBS WebSocket server (OBS 28+).")
        self.status.setWordWrap(True)
        form = QFormLayout()
        form.addRow("Local port:", self.port)
        form.addRow("Password:", self.password)
        form.addRow("Source:", self.source)
        form.addRow(self.archive)
        form.addRow(self.folder)
        form.addRow(self.browse)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        for w in (self.connect_btn, self.capture_btn, self.status, self.close_btn):
            lay.addWidget(w)

    def choose_folder(self):
        path = QFileDialog.getExistingDirectory(self, "Archive PNGs", self.folder.text())
        if path:
            self.folder.setText(path)
            self.archive.setChecked(True)

    def discover(self):
        self.source.clear()
        self.launch(CaptureWorker(self.port.value(), self.password.text()), "Connecting…")

    def capture(self):
        source = self.source.currentText()
        if not source:
            return
        directory = self.folder.text().strip() if self.archive.isChecked() else self.temp_dir
        if not directory:
            self.status.setText("Choose an archive folder or disable archiving.")
            return
        self.launch(CaptureWorker(self.port.value(), self.password.text(), source, directory,
                                  self.params_getter(), self.chamber_getter()), "Capturing and analysing…")

    def launch(self, worker, status):
        self.worker = worker
        self.status.setText(status)
        for w in (self.connect_btn, self.capture_btn, self.close_btn, self.port, self.password, self.source):
            w.setEnabled(False)
        worker.succeeded.connect(self.success)
        worker.failed.connect(self.failure)
        worker.finished.connect(self.finished)
        worker.start()

    def success(self, result):
        if isinstance(result, list):
            self.source.addItems(result)
            self.status.setText(f"Connected: {len(result)} inputs found. Select the microscope video input.")
        else:
            self.captured.emit(result)
            self.status.setText(f"Captured and added {result.name}. Ready for another capture.")

    def failure(self, message):
        self.status.setText(message)

    def finished(self):
        for w in (self.connect_btn, self.close_btn, self.port, self.password, self.source):
            w.setEnabled(True)
        self.capture_btn.setEnabled(bool(self.source.count()))
        self.worker = None

    def reject(self):
        if self.worker is None:
            super().reject()

    def closeEvent(self, event):
        if self.worker is not None:
            event.ignore()
        else:
            super().closeEvent(event)
