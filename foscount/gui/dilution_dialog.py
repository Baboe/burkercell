"""Working dilution calculator."""
from PySide6.QtWidgets import (QApplication, QComboBox, QDialog, QDialogButtonBox,
                               QFormLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout)
from ..core.dilution import working_dilution

class DilutionDialog(QDialog):
    def __init__(self, summary, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Calculate working dilution")
        self.summary = summary
        self.basis = QComboBox()
        if summary.live_per_ml is not None:
            self.basis.addItem("Live cells", summary.live_per_ml)
        self.basis.addItem("Total cells", summary.concentration_per_ml)
        self.start = QLabel()
        self.target = QLineEdit()
        self.target.setPlaceholderText("e.g. 1e6")
        self.volume = QLineEdit("1")
        self.result = QLabel()
        self.result.setWordWrap(True)
        self.copy = QPushButton("Copy dilution recipe")
        self.copy.clicked.connect(lambda: QApplication.clipboard().setText(self.result.text()))
        form = QFormLayout()
        form.addRow("Concentration basis:", self.basis)
        form.addRow("Starting concentration:", self.start)
        form.addRow("Desired cells/mL:", self.target)
        form.addRow("Final volume (mL):", self.volume)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(QLabel("Use the original cell suspension represented by the corrected concentration, not the stained counting aliquot."))
        layout.itemAt(1).widget().setWordWrap(True)
        layout.addWidget(self.result)
        layout.addWidget(self.copy)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        for signal in (self.basis.currentIndexChanged, self.target.textChanged, self.volume.textChanged):
            signal.connect(self.refresh)
        self.refresh()

    def refresh(self, *_):
        start = self.basis.currentData()
        self.start.setText(f"{start:.4e} cells/mL")
        self.copy.setEnabled(False)
        try:
            target, volume = float(self.target.text()), float(self.volume.text())
            suspension, medium = working_dilution(start, target, volume)
        except ValueError as exc:
            self.result.setText(str(exc) if self.target.text() else "Enter the desired concentration and volume.")
            return
        self.result.setText(f"{self.basis.currentText()}: {start:.4e} to {target:.4e} cells/mL\n"
                            f"Cell suspension: {suspension:.6g} mL ({suspension*1000:.6g} µL)\n"
                            f"Culture medium: {medium:.6g} mL ({medium*1000:.6g} µL)\n"
                            f"Final volume: {volume:.6g} mL")
        self.copy.setEnabled(True)
