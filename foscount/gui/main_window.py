"""Main application window."""

from __future__ import annotations

import os
import tempfile
import cv2

import numpy as np
from PySide6.QtCore import QSettings, Qt, QTimer
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (QApplication, QButtonGroup, QCheckBox, QComboBox,
                               QDoubleSpinBox, QFileDialog, QFormLayout, QFrame,
                               QHBoxLayout, QLabel, QLayout, QLineEdit, QListWidget,
                               QMainWindow, QMessageBox, QProgressDialog, QPushButton,
                               QScrollArea, QSizePolicy, QSlider, QSplitter,
                               QTabWidget, QVBoxLayout, QWidget)

from .. import __version__
from ..core.analysis import ImageAnalysis, write_image
from ..core.concentration import format_conc, summarize
from ..core.dilution import Dilution
from .dilution_dialog import DilutionDialog
from .allocation_dialog import AllocationDialog
from .obs_dialog import OBSDialog
from ..core.detection import DetectParams, score_single_cell
from ..core.export import make_row, write_rows
from ..core.grid import add_manual_square, empty_grid, to_grid_frame
from ..core.models import Cell, CellState, Chamber, CountResult, Mode, Square
from . import theme
from .batch_dialog import BatchDialog
from .image_view import ImageView, Tool
from .manual_entry import ManualEntry
from .summary_text import summary_html

IMAGE_FILTER = "Images (*.png *.jpg *.jpeg *.tif *.tiff *.bmp *.webp);;All files (*)"

HELP = """
<h3>Foscount — Bürker chamber cell counter</h3>
<ol>
<li><b>Open images</b> (File ▸ Open, or drag &amp; drop). Each image is analysed
automatically: the counting grid is detected and all <i>complete</i> large squares
(0.2 × 0.2 mm) are selected.</li>
<li>Choose the <b>mode</b>: <i>Unstained</i> counts all cells; <i>Trypan blue</i>
classifies cells as live (clear) or dead (blue). Adjust the <b>dead threshold</b>
until the classification matches what you see.</li>
<li>Enter the original dilution factor before dye. In trypan mode enter the actual aliquot volume mixed with dye and the added dye volume; zero dye preserves old settings. The effective dilution is calculated automatically. Do not include the dye correction twice.</li>
<li>Check the result. Correct it with the tools above the image:
 <ul>
 <li><b>Edit cells</b>: left-click empty space = add a cell (Shift+click = add a
 dead cell), left-click a cell = toggle live/dead (trypan mode),
 right-click a cell = remove it.</li>
 <li><b>Select squares</b>: click a square to include/exclude it.</li>
 <li><b>Draw square</b>: drag a rectangle around one large square if the grid
 was not found.</li>
 </ul></li>
<li>All images of the list are pooled into one <b>sample</b> result.</li>
<li>Export with File ▸ Export results (CSV/Excel/PDF) or Export annotated images.</li>
</ol>
<p><b>Counting rule</b>: cells touching the top or left line of a square are
counted, cells touching the bottom or right line are not. Bold circles are
counted, faded circles are outside the selected squares.</p>
<p><b>Concentration</b> = mean cells per large square × dilution ÷ volume of a
square (0.2 mm × 0.2 mm × 0.1 mm = 0.004 µL), i.e. mean × dilution × 250 000
cells/mL for a standard Bürker chamber.</p>
<p>Use <b>Manual entry</b> when you count by eye at the microscope; it has a
keyboard tally counter (L, D, N, Backspace). Select a large or small square row to tally that type. Either square count may be zero, but count at least one square. Concentration uses total cells divided by combined counted volume times dilution. Do not count overlapping areas twice.</p>
<p>Calculate working dilution uses the pooled image or current manual concentration, corrected for dye. Use the original suspension, not the stained aliquot. PDF reports include annotated images when available.</p>
<p>OBS 28+: Tools → WebSocket Server Settings → Enable WebSocket server (port 4455). Set authentication and enter the same password in Capture image. Connect, choose the microscope input, and capture repeatedly; optionally archive PNGs. Avoid duplicate fields.</p>
<p><b>Cell size:</b> the Detection panel shows expected diameter and accepted range in original pixels. A grid without double-line confirmation falls back to pixel limits. Use a known physical distance to enter measured px/mm, or force pixel sizes. Minimum and maximum limits reject automatic objects only; manual edits remain available. Allow bright-rimmed cells relaxes the dark filter; inspect for glare and adjust sensitivity. Cell size settings never alter counting area or depth.</p>
<p><b>Plan cell allocation:</b> enter the total original suspension volume (mL), independent of the stained aliquot. Select the active counting tab and open the planner. Add plates, planned flasks and viable-cell cryovials. Select a plate for a maximum-well suggestion; other destinations and any viable reserve are fixed. Cryovial stock is collected for centrifugation, not mixed directly with freezing medium. Copy or export the plan separately as Excel, CSV or PDF. The planner does not change measured concentration.</p>
<p><b>Grid calibration:</b> the detector fits alternating wide squares and narrow strips on both axes. If the geometry is uncertain, it selects no squares. Choose the correct physical chamber side (not the area override), select Draw square and drag around a complete known square. Confirm its physical size; the new calibration is per image. Additional drawn squares must match the calibrated size and not overlap. If the square is tilted, use the detected deskew where available or align the camera before manual drawing. Re-detect cells only to apply a new calibration; review counts manually.</p>
<p>Navigation: mouse wheel = zoom, middle button or Alt+drag = pan, F = fit.</p>
"""


def _sup(s: str) -> str:
    if "^" in s:
        m, e = s.split("^")
        return f"{m}<sup>{e}</sup>"
    return s


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"Foscount {__version__}")
        self.resize(1400, 860)
        self.setAcceptDrops(True)
        self.analyses: list[ImageAnalysis] = []
        self._capture_dir = tempfile.TemporaryDirectory(prefix="foscount_obs_")
        self.settings = QSettings("Foscount", "Foscount")
        self._redetect = QTimer(self, singleShot=True, interval=500)
        self._redetect.timeout.connect(self._auto_redetect)

        self._build_ui()
        self._build_menu()
        self._load_settings()
        self._refresh()

    # ================================================================== UI
    def _build_ui(self):
        # ---- left: image list
        self.list = QListWidget()
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.list.setWordWrap(True)
        self.list.currentRowChanged.connect(self._show_current)
        b_add = QPushButton("Add images…")
        b_add.setProperty("variant", "primary")
        b_add.clicked.connect(self.open_images)
        b_rem = QPushButton("Remove")
        b_rem.clicked.connect(self._remove_current)
        left = QWidget()
        left.setObjectName("sidePanel")
        ll = QVBoxLayout(left)
        ll.setContentsMargins(14, 14, 10, 14)
        cap = QLabel("Images in this sample")
        cap.setObjectName("eyebrow")
        cap.setFont(theme.eyebrow_font())
        ll.addWidget(cap)
        ll.addWidget(self.list, 1)
        hb = QHBoxLayout()
        hb.addWidget(b_add)
        hb.addWidget(b_rem)
        ll.addLayout(hb)
        b_capture = QPushButton("Capture image")
        b_capture.clicked.connect(self.capture_image)
        ll.addWidget(b_capture)

        # ---- centre: image tab + manual tab
        self.view = ImageView()
        self.view.clicked.connect(self._on_click)
        self.view.rect_drawn.connect(self._on_rect)
        tools = QHBoxLayout()
        tools.setContentsMargins(12, 10, 12, 6)
        seg = QFrame()
        seg.setObjectName("segment")
        segl = QHBoxLayout(seg)
        segl.setContentsMargins(2, 2, 2, 2)
        segl.setSpacing(2)
        self.tool_group = QButtonGroup(self)
        self.tool_group.setExclusive(True)
        for i, (label, tool, tip) in enumerate([
                ("Edit cells", Tool.CELLS, "Left-click: add cell / toggle live-dead. "
                 "Shift+click: add dead cell. Right-click: remove cell."),
                ("Select squares", Tool.SQUARES, "Click a square to include or exclude it."),
                ("Draw square", Tool.DRAW, "Drag a rectangle around one large square (0.2 × 0.2 mm).")]):
            rb = QPushButton(label)
            rb.setCheckable(True)
            rb.setToolTip(tip)
            rb.setProperty("tool", tool)
            self.tool_group.addButton(rb, i)
            segl.addWidget(rb)
            if i == 0:
                rb.setChecked(True)
        tools.addWidget(seg)
        self.tool_group.buttonClicked.connect(lambda b: setattr(self.view, "tool", b.property("tool")))
        tools.addStretch(1)
        b_fit = QPushButton("Fit to window  F")
        b_fit.setProperty("variant", "ghost")
        b_fit.clicked.connect(self.view.fit)
        tools.addWidget(b_fit)
        img_tab = QWidget()
        il = QVBoxLayout(img_tab)
        il.setContentsMargins(0, 0, 0, 0)
        il.addLayout(tools)
        il.addWidget(self.view, 1)
        self.manual = ManualEntry(lambda: self.mode.currentData() if hasattr(self, "mode") else Mode.UNSTAINED,
                                  lambda: self.effective_dilution() if hasattr(self, "dye_ul") else 1.0,
                                  self.chamber)
        b_mexp = QPushButton("Export manual count…")
        b_mexp.setProperty("variant", "primary")
        b_mexp.clicked.connect(self.export_manual)
        man_tab = QWidget()
        ml = QVBoxLayout(man_tab)
        ml.addWidget(self.manual, 1)
        ml.addWidget(b_mexp)
        self.tabs = QTabWidget()
        self.tabs.addTab(img_tab, "Image analysis")
        self.tabs.addTab(man_tab, "Manual entry (no camera)")

        # ---- right: settings + results
        self.sample = QLineEdit()
        self.sample.setPlaceholderText("e.g. culture A, day 3")
        self.mode = QComboBox()
        self.mode.addItem("Unstained (count all cells)", Mode.UNSTAINED)
        self.mode.addItem("Trypan blue (live / dead)", Mode.TRYPAN)
        self.mode.currentIndexChanged.connect(self._mode_changed)
        self.dilution = QDoubleSpinBox()
        self.dilution.setRange(0.001, 1e6)
        self.dilution.setDecimals(3)
        self.dilution.setValue(1.0)
        self.dilution.setToolTip("Original dilution before adding dye. With zero dye, legacy total dilution values still work.")
        sg, sgl = theme.card("Sample")
        sf = QFormLayout()
        sgl.addLayout(sf)
        sf.addRow("Name:", self.sample)
        sf.addRow("Mode:", self.mode)
        sf.addRow("Original dilution factor:", self.dilution)
        self.suspension_ul = QDoubleSpinBox()
        self.suspension_ul.setDecimals(3)
        self.suspension_ul.setRange(0.001, 1e9)
        self.suspension_ul.setValue(100)
        self.suspension_ul.setToolTip("Actual aliquot mixed with dye, not the full prepared suspension")
        self.dye_ul = QDoubleSpinBox()
        self.dye_ul.setDecimals(3)
        self.dye_ul.setRange(0, 1e9)
        self.dye_ul.setValue(0)
        self.effective_label = QLabel()
        self.effective_label.setWordWrap(True)
        sf.addRow("Suspension mixed (µL):", self.suspension_ul)
        sf.addRow("Trypan blue added (µL):", self.dye_ul)
        sf.addRow("Effective dilution:", self.effective_label)
        self.stock_volume = QDoubleSpinBox()
        self.stock_volume.setDecimals(5)
        self.stock_volume.setRange(0.00001, 1e6)
        self.stock_volume.setValue(5.0)
        self.stock_volume.setSuffix(" mL")
        self.stock_volume.setToolTip("Actual available original suspension; never changes measured cells/mL.")
        sf.addRow("Total suspension volume:", self.stock_volume)

        self.diam_um = QDoubleSpinBox()
        self.diam_um.setRange(1, 200)
        self.diam_um.setValue(12)
        self.diam_um.setSuffix(" µm")
        self.diam_um.setToolTip("Typical cell diameter, used with a confirmed or manual scale.")
        self.diam_px = QDoubleSpinBox()
        self.diam_px.setRange(3, 500)
        self.diam_px.setValue(30)
        self.diam_px.setSuffix(" px")
        self.diam_px.setToolTip("Typical diameter in original image pixels when scale is unknown or pixel mode is selected.")
        self.min_um = QDoubleSpinBox()
        self.max_um = QDoubleSpinBox()
        self.min_px = QDoubleSpinBox()
        self.max_px = QDoubleSpinBox()
        for w, default, suffix in ((self.min_um, 8, " µm"), (self.max_um, 32, " µm"),
                                   (self.min_px, 14, " px"), (self.max_px, 60, " px")):
            w.setDecimals(1)
            w.setRange(1, 500)
            w.setValue(default)
            w.setSuffix(suffix)
            w.setToolTip("Reject automatic detections outside this diameter. Manual edits are not filtered.")
        for low, high in ((self.min_um, self.max_um), (self.min_px, self.max_px)):
            low.valueChanged.connect(lambda v, h=high: h.setValue(v) if v > h.value() else None)
            high.valueChanged.connect(lambda v, l=low: l.setValue(v) if v < l.value() else None)
        self.calibration = QDoubleSpinBox()
        self.calibration.setDecimals(2)
        self.calibration.setRange(0, 100000)
        self.calibration.setSpecialValueText("Auto")
        self.calibration.setToolTip("Optional measured pixels/mm, independent of counting square area. Enter 0 for auto.")
        self.pixel_mode = QCheckBox("Use pixel sizes regardless of grid")
        self.relax_dark = QCheckBox("Allow bright-rimmed cells")
        self.relax_dark.setChecked(True)
        self.relax_dark.setToolTip("Relax the dark-outline filter; useful for bright cells, but may admit glare. Size limits still apply.")
        self.size_info = QLabel()
        self.size_info.setWordWrap(True)
        self.sens = QSlider(Qt.Orientation.Horizontal)
        self.sens.setRange(0, 100)
        self.sens.setValue(50)
        self.sens_lbl = QLabel("50")
        self.split = QCheckBox("Split touching cells")
        self.split.setChecked(True)
        self.dead_thr = QSlider(Qt.Orientation.Horizontal)
        self.dead_thr.setRange(-20, 120)
        self.dead_thr.setValue(20)
        self.dead_lbl = QLabel("20")
        self.dead_thr.setToolTip("Stain score above which a cell is counted as dead. "
                                 "Lower = more cells counted as dead.")
        self.show_unc = QCheckBox("Show cells outside counted squares")
        self.show_unc.setChecked(True)
        self.show_unc.toggled.connect(self._show_unc)
        for w in (self.diam_um, self.diam_px, self.min_um, self.max_um, self.min_px, self.max_px, self.calibration):
            w.valueChanged.connect(self._params_changed)
        self.pixel_mode.toggled.connect(self._params_changed)
        self.relax_dark.toggled.connect(self._params_changed)
        self.sens.valueChanged.connect(lambda v: (self.sens_lbl.setText(str(v)), self._params_changed()))
        self.split.toggled.connect(self._params_changed)
        self.dead_thr.valueChanged.connect(self._dead_changed)
        dg, dgl = theme.card("Detection")
        df = QFormLayout()
        dgl.addLayout(df)
        df.addRow("Cell diameter:", self.diam_um)
        df.addRow("Min / max calibrated diameter:", self._size_pair(self.min_um, self.max_um))
        df.addRow("Typical without scale:", self.diam_px)
        df.addRow("Min / max pixel diameter:", self._size_pair(self.min_px, self.max_px))
        df.addRow("Measured scale (px/mm):", self.calibration)
        df.addRow(self.pixel_mode)
        df.addRow(self.relax_dark)
        df.addRow(self.size_info)
        sl = QHBoxLayout()
        sl.addWidget(self.sens, 1)
        sl.addWidget(self.sens_lbl)
        df.addRow("Sensitivity:", sl)
        df.addRow("", self.split)
        dl = QHBoxLayout()
        dl.addWidget(self.dead_thr, 1)
        dl.addWidget(self.dead_lbl)
        self.dead_row_lbl = QLabel("Dead threshold:")
        df.addRow(self.dead_row_lbl, dl)
        df.addRow("", self.show_unc)

        self.sq_side = QDoubleSpinBox()
        self.sq_side.setRange(0.01, 5)
        self.sq_side.setDecimals(3)
        self.sq_side.setValue(0.2)
        self.sq_side.setSuffix(" mm")
        self.sq_area = QDoubleSpinBox()
        self.small_area = QDoubleSpinBox()
        for area in (self.sq_area, self.small_area):
            area.setDecimals(8)
            area.setRange(0.00000001, 100)
            area.setSingleStep(0.0001)
            area.setEnabled(False)
        self.sq_area_manual = QCheckBox("Manual large area override")
        self.small_area_manual = QCheckBox("Manual small area override")
        self.small_side = QDoubleSpinBox()
        self.small_side.setDecimals(5)
        self.small_side.setRange(0.0001, 10)
        self.small_side.setValue(0.05)
        self.chamber_depth = QDoubleSpinBox()
        self.chamber_depth.setRange(0.01, 1)
        self.chamber_depth.setDecimals(3)
        self.chamber_depth.setValue(0.1)
        self.chamber_depth.setSuffix(" mm")
        for w in (self.sq_side, self.chamber_depth, self.dilution, self.sq_area, self.small_side, self.small_area, self.suspension_ul, self.dye_ul):
            w.valueChanged.connect(self._refresh)
            w.valueChanged.connect(self.manual.settings_changed)
        cg, cgl = theme.card("Chamber")
        cf = QFormLayout()
        cgl.addLayout(cf)
        ch_hint = QLabel("Side of the squares the grid detector finds. Bürker: 0.2 mm "
                         "large squares (0.05 mm for small squares), 0.1 mm deep.")
        ch_hint.setWordWrap(True)
        ch_hint.setObjectName("hint")
        cf.addRow("Counting square side (mm):", self.sq_side)
        cf.addRow("Counting square area (mm²):", self.sq_area)
        cf.addRow(self.sq_area_manual)
        cf.addRow("Small square side (mm):", self.small_side)
        cf.addRow("Small square area (mm²):", self.small_area)
        cf.addRow(self.small_area_manual)
        self.area_hint = QLabel()
        self.area_hint.setWordWrap(True)
        cf.addRow(self.area_hint)
        def update_area_hint():
            for side, area, manual in ((self.sq_side, self.sq_area, self.sq_area_manual),
                                        (self.small_side, self.small_area, self.small_area_manual)):
                area.setEnabled(manual.isChecked())
                if not manual.isChecked():
                    blocked = area.blockSignals(True)
                    area.setValue(side.value() ** 2)
                    area.blockSignals(blocked)
            ch = self.chamber()
            self.area_hint.setText(f"Effective areas: large {ch.square_area_mm2:.8g} mm²; "
                                   f"small {ch.small_square_area_mm2:.8g} mm²")
        for widget in (self.sq_side, self.sq_area, self.small_side, self.small_area):
            widget.valueChanged.connect(update_area_hint)
        for manual in (self.sq_area_manual, self.small_area_manual):
            manual.toggled.connect(update_area_hint)
            manual.toggled.connect(self._refresh)
            manual.toggled.connect(self.manual.settings_changed)
        update_area_hint()
        cf.addRow("Depth:", self.chamber_depth)
        cgl.addWidget(ch_hint)

        b_an = QPushButton("Re-analyse image")
        b_an.setProperty("variant", "primary")
        b_an.clicked.connect(self.analyse_current)
        b_cells = QPushButton("Re-detect cells only")
        b_cells.clicked.connect(self.redetect_current)
        b_all = QPushButton("Re-analyse all images")
        b_all.clicked.connect(self.analyse_all)
        b_sel = QPushButton("Select all squares")
        b_sel.clicked.connect(lambda: self._select_all(True))
        b_clr = QPushButton("Remove all squares")
        b_clr.clicked.connect(self._clear_squares)
        ag, al = theme.card("Actions")
        for b in (b_an, b_cells, b_all):
            al.addWidget(b)
        h2 = QHBoxLayout()
        h2.addWidget(b_sel)
        h2.addWidget(b_clr)
        al.addLayout(h2)

        self.res_img = QLabel()
        self.res_sample = QLabel()
        for lab in (self.res_img, self.res_sample):
            lab.setTextFormat(Qt.TextFormat.RichText)
            lab.setWordWrap(True)
            lab.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            # let the label wrap to the panel width instead of widening it
            lab.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
            lab.setMinimumWidth(10)
        rg, rl = theme.card("Results")
        self.res_big = QLabel("–")
        self.res_big.setFont(theme.heading_font(28))
        self.res_big.setTextFormat(Qt.TextFormat.RichText)
        self.res_big.setObjectName("headline")
        self.res_big_sub = QLabel("cells/mL · this image")
        self.res_big_sub.setObjectName("hint")
        rl.addWidget(self.res_big)
        rl.addWidget(self.res_big_sub)
        rl.addWidget(self.res_img)
        rl.addWidget(self.res_sample)
        b_work = QPushButton("Calculate working dilution")
        b_work.clicked.connect(self.calculate_working_dilution)
        rl.addWidget(b_work)
        self.available_cells = QLabel()
        self.available_cells.setWordWrap(True)
        rl.addWidget(self.available_cells)
        b_plan = QPushButton("Plan cell allocation")
        b_plan.clicked.connect(self.plan_cell_allocation)
        rl.addWidget(b_plan)
        self.stock_volume.valueChanged.connect(self._update_available_cells)
        self.manual.changed.connect(self._update_available_cells)
        self.tabs.currentChanged.connect(self._update_available_cells)

        right = QWidget()
        right.setObjectName("sideInner")
        rlay = QVBoxLayout(right)
        rlay.setContentsMargins(12, 14, 14, 14)
        # never squeeze the cards; let the scroll area scroll instead
        rlay.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        rlay.setSpacing(12)
        for g in (rg, sg, dg, ag, cg):
            rlay.addWidget(g)
        rlay.addStretch(1)
        scroll = QScrollArea()
        self.side_scroll = scroll
        scroll.setObjectName("sideScroll")
        scroll.setWidget(right)
        scroll.setWidgetResizable(True)
        # wide enough for the content plus the vertical scrollbar
        scroll.setMinimumWidth(max(380, right.minimumSizeHint().width() + 16))
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        split = QSplitter()
        split.addWidget(left)
        split.addWidget(self.tabs)
        split.addWidget(scroll)
        split.setStretchFactor(1, 1)
        split.setSizes([240, 780, 380])
        split.setHandleWidth(1)

        b_open = QPushButton("Open images")
        b_open.setProperty("variant", "primary")
        b_open.clicked.connect(self.open_images)
        b_batch = QPushButton("Batch folder")
        b_batch.clicked.connect(self.batch)
        b_exp = QPushButton("Export results")
        b_exp.clicked.connect(self.export_results)
        central = QWidget()
        central.setObjectName("central")
        cl = QVBoxLayout(central)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(0)
        cl.addWidget(theme.Header([b_batch, b_exp, b_open]))
        cl.addWidget(split, 1)
        self.setCentralWidget(central)
        self.statusBar().showMessage("Open microscope images of a Bürker chamber to start.")

    def _build_menu(self):
        m = self.menuBar().addMenu("&File")

        def act(menu, text, fn, key=None):
            a = QAction(text, self)
            if key:
                a.setShortcut(QKeySequence(key))
            a.triggered.connect(fn)
            menu.addAction(a)
            return a
        act(m, "&Open images…", self.open_images, QKeySequence.StandardKey.Open)
        act(m, "&Batch process folder…", self.batch, "Ctrl+B")
        m.addSeparator()
        act(m, "&Export results (CSV / Excel / PDF)…", self.export_results, "Ctrl+E")
        act(m, "Export &annotated images…", self.export_annotated, "Ctrl+Shift+E")
        m.addSeparator()
        act(m, "&Quit", self.close, QKeySequence.StandardKey.Quit)
        v = self.menuBar().addMenu("&View")
        act(v, "&Fit image", self.view.fit, "F")
        h = self.menuBar().addMenu("&Help")
        act(h, "&How to use", self._help, "F1")
        act(h, "&About", lambda: QMessageBox.about(
            self, "About", f"Foscount {__version__}\n\n"
            "Automatic cell counting in Bürker chamber micrographs.\n"
            "Always check the automatic result visually."))

    # ============================================================ settings
    def dilution_settings(self):
        return Dilution(self.dilution.value(), self.suspension_ul.value(), self.dye_ul.value())

    def effective_dilution(self):
        return self.dilution_settings().effective(self.mode.currentData())

    def dilution_metadata(self):
        return self.dilution_settings().metadata(self.mode.currentData())

    def active_summary(self):
        return self.manual.summary() if self.tabs.currentIndex() == 1 else self.sample_summary()

    def _update_available_cells(self, *_):
        if not hasattr(self, "available_cells") or not hasattr(self, "side_scroll"):
            return
        s = self.active_summary()
        v = self.stock_volume.value()
        if not s.n_squares:
            self.available_cells.setText("Available cells: count squares first.")
            return
        text = f"Available total cells: {s.concentration_per_ml*v:,.0f}"
        if s.live_per_ml is not None:
            text += f"\nAvailable viable cells: {s.live_per_ml*v:,.0f}"
        self.available_cells.setText(text)

    def plan_cell_allocation(self):
        s = self.active_summary()
        if not s.n_squares:
            QMessageBox.information(self, "Allocation", "Count at least one square first.")
            return
        metadata = self.dilution_metadata()
        metadata.update(sample=self.sample.text().strip() or "sample",
                        source="manual" if self.tabs.currentIndex()==1 else "pooled images")
        dialog = AllocationDialog(s, self.stock_volume.value(), metadata, self)
        dialog.exec()
        try:
            v = float(dialog.volume.text())
            if self.stock_volume.minimum() <= v <= self.stock_volume.maximum():
                self.stock_volume.setValue(v)
        except ValueError:
            pass

    def calculate_working_dilution(self):
        summary = self.active_summary()
        if not summary.n_squares or not summary.total:
            QMessageBox.information(self, "Working dilution", "Count cells first.")
            return
        DilutionDialog(summary, self).exec()

    def capture_image(self):
        dialog = OBSDialog(self, self._capture_dir.name, self.params, self.chamber)
        dialog.captured.connect(self._add_capture)
        dialog.exec()

    def _add_capture(self, analysis):
        self.analyses.append(analysis)
        self.list.addItem(analysis.name)
        self.tabs.setCurrentIndex(0)
        self.list.setCurrentRow(len(self.analyses) - 1)
        self._refresh()

    def chamber(self) -> Chamber:
        if not hasattr(self, "chamber_depth"):  # called while the UI is being built
            return Chamber()
        return Chamber(square_side_mm=self.sq_side.value(), depth_mm=self.chamber_depth.value(),
                       strip_mm=self.sq_side.value() / 4,
                        square_area_override_mm2=self.sq_area.value() if self.sq_area_manual.isChecked() else None,
                        small_square_side_mm=self.small_side.value(),
                        small_square_area_override_mm2=self.small_area.value() if self.small_area_manual.isChecked() else None)

    @staticmethod
    def _size_pair(low, high):
        row = QHBoxLayout()
        row.addWidget(low)
        row.addWidget(high)
        return row

    def _update_size_info(self):
        if not hasattr(self, "size_info"):
            return
        a = self.cur
        grid = a.grid if a is not None and a.grid_found else None
        p = a.detection_params(self.params()) if a is not None else self.params()
        scale, reason = p.scale(grid)
        lo, hi = p.diameter_bounds_px(grid)
        scale_text = f"{scale:.1f} px/mm ({reason})" if scale else f"Pixel fallback ({reason})"
        self.size_info.setText(f"{scale_text}\nExpected {p.diameter_px(grid):.1f} px; accepted {lo:.1f}–{hi:.1f} px."
                               + ("\nVerify physical scale against a known distance." if scale is None else ""))

    def params(self) -> DetectParams:
        return DetectParams(mode=self.mode.currentData(), cell_diameter_um=self.diam_um.value(),
                            cell_diameter_px=self.diam_px.value(), sensitivity=self.sens.value(),
                            split_touching=self.split.isChecked(),
                            dead_threshold=float(self.dead_thr.value()),
                            min_diameter_um=self.min_um.value(), max_diameter_um=self.max_um.value(),
                            min_diameter_px=self.min_px.value(), max_diameter_px=self.max_px.value(),
                            calibration_px_per_mm=self.calibration.value() or None,
                            force_pixel_scale=self.pixel_mode.isChecked(), require_dark=not self.relax_dark.isChecked())

    def _load_settings(self):
        s = self.settings
        try:
            self.mode.setCurrentIndex(int(s.value("mode", 0)))
            self.dilution.setValue(float(s.value("dilution", 1.0)))
            self.stock_volume.setValue(float(s.value("stock_volume_ml", 5.0)))
            self.suspension_ul.setValue(float(s.value("suspension_ul", 100)))
            self.dye_ul.setValue(float(s.value("dye_ul", 0)))
            self.diam_um.setValue(float(s.value("diam_um", 12)))
            self.diam_px.setValue(float(s.value("diam_px", 30)))
            for key, widget, default in (("min_um", self.min_um, 8), ("max_um", self.max_um, 32),
                                         ("min_px", self.min_px, 14), ("max_px", self.max_px, 60),
                                         ("calibration", self.calibration, 0)):
                widget.setValue(float(s.value(key, default)))
            self.pixel_mode.setChecked(str(s.value("pixel_mode", "false")).lower() == "true")
            self.relax_dark.setChecked(str(s.value("relax_dark", "true")).lower() == "true")
            self.sens.setValue(int(s.value("sens", 50)))
            self.dead_thr.setValue(int(s.value("dead_thr", 20)))
            self.split.setChecked(str(s.value("split", "true")).lower() == "true")
            self.sq_side.setValue(float(s.value("sq_side", 0.2)))
            self.chamber_depth.setValue(float(s.value("depth", 0.1)))
            self.sq_area_manual.setChecked(str(s.value("sq_area_manual", "false")).lower() == "true")
            if self.sq_area_manual.isChecked():
                self.sq_area.setValue(float(s.value("sq_area", 0.04)))
            self.small_side.setValue(float(s.value("small_side", 0.05)))
            self.small_area_manual.setChecked(str(s.value("small_area_manual", "false")).lower() == "true")
            if self.small_area_manual.isChecked():
                self.small_area.setValue(float(s.value("small_area", 0.0025)))
        except (TypeError, ValueError):
            pass
        self._mode_changed()

    def closeEvent(self, ev):
        s = self.settings
        s.setValue("mode", self.mode.currentIndex())
        s.setValue("dilution", self.dilution.value())
        s.setValue("stock_volume_ml", self.stock_volume.value())
        s.setValue("suspension_ul", self.suspension_ul.value())
        s.setValue("dye_ul", self.dye_ul.value())
        s.setValue("diam_um", self.diam_um.value())
        s.setValue("diam_px", self.diam_px.value())
        for key, widget in (("min_um", self.min_um), ("max_um", self.max_um),
                            ("min_px", self.min_px), ("max_px", self.max_px),
                            ("calibration", self.calibration)):
            s.setValue(key, widget.value())
        s.setValue("pixel_mode", self.pixel_mode.isChecked())
        s.setValue("relax_dark", self.relax_dark.isChecked())
        s.setValue("sens", self.sens.value())
        s.setValue("dead_thr", self.dead_thr.value())
        s.setValue("split", self.split.isChecked())
        s.setValue("sq_side", self.sq_side.value())
        s.setValue("depth", self.chamber_depth.value())
        s.setValue("sq_area_manual", self.sq_area_manual.isChecked())
        s.setValue("small_area_manual", self.small_area_manual.isChecked())
        s.setValue("sq_area", self.sq_area.value())
        s.setValue("small_side", self.small_side.value())
        s.setValue("small_area", self.small_area.value())
        self._capture_dir.cleanup()
        super().closeEvent(ev)

    # =============================================================== state
    @property
    def cur(self) -> ImageAnalysis | None:
        i = self.list.currentRow()
        return self.analyses[i] if 0 <= i < len(self.analyses) else None

    def _refresh(self):
        self._update_size_info()
        self._update_available_cells()
        mode = self.mode.currentData()
        self.effective_label.setText(f"{self.effective_dilution():.8g} (×{self.dilution_metadata()['trypan_correction']:.8g} dye correction)")
        a = self.cur
        if a is not None:
            counts, assign = a.counts()
            self.view.set_overlay(a.grid, a.cells, assign, counts, mode)
            s = a.summary(mode, self.effective_dilution(), self.chamber())
            title = f"This image ({a.name})"
            extra = ""
            if not a.grid_found and not (a.grid and a.grid.squares):
                extra = ("<br><span style='color:#c00'>Grid uncertain: no verified complete squares. "
                         "Concentration unavailable. Use <b>Draw square</b> to confirm one "
                         "known full square; uniform or partial patterns alone do not establish scale.</span>")
            elif a.grid and a.grid.px_per_mm:
                source = ("Manual, user-confirmed" if a.grid.calibration_source == "manual"
                          else "Automatic, square/strip pattern supported")
                side = a.grid.calibration_side_mm or self.sq_side.value()
                extra = (f"<br><span style='color:gray'>{source}: "
                         f"{a.grid.px_per_mm/1000:.4f} px/µm; "
                         f"side {a.grid.px_per_mm*side:.1f} px; "
                         f"{len(a.grid.squares)} full squares ({s.n_squares} selected); "
                         f"angle {a.grid.angle_deg:.2f}°.</span>")
                if not np.isclose(side, self.sq_side.value()):
                    extra += ("<br><span style='color:#B45309'>Physical side changed: "
                              "re-analyse or redraw to update the calibration.</span>")
            self.res_img.setText(summary_html(title, s, mode) + extra)
            big = s.live_per_ml if mode == Mode.TRYPAN and s.live_per_ml is not None else s.concentration_per_ml
            self.res_big.setText(_sup(format_conc(big)) if s.n_squares else "–")
            self.res_big_sub.setText(("live cells/mL" if mode == Mode.TRYPAN else "cells/mL")
                                     + (f" · {s.viability_percent:.2f} % viable" if mode == Mode.TRYPAN and s.viability_percent is not None else "")
                                     + " · this image")
        else:
            self.view.set_overlay(None, [], [], [], mode)
            self.res_big.setText("–")
            self.res_img.setText("<span style='color:#6B7280'>Open microscope photos of a Bürker chamber to start.</span>")
        if len(self.analyses) > 1:
            excluded = sum(not an.counts()[0] for an in self.analyses)
            note = (f"<br><span style='color:#B45309'>{excluded} image(s) have no selected "
                    "complete squares and are excluded from the pooled count.</span>" if excluded else "")
            self.res_sample.setText("<hr>" + summary_html(
                f"Sample ({len(self.analyses)-excluded} of {len(self.analyses)} images pooled)",
                self.sample_summary(), mode) + note)
        else:
            self.res_sample.setText("")
        self._fit_labels()
        for i, an in enumerate(self.analyses):
            c, _ = an.counts()
            it = self.list.item(i)
            if it is not None:
                tot = sum(x.total for x in c)
                it.setText(f"{an.name}  —  {len(c)} sq, {tot} cells" if an.grid and an.grid.squares
                           else f"{an.name}  —  no grid")

    def _fit_labels(self):
        """Wrapped rich-text labels do not report their height reliably to the
        layout; size them for the current panel width."""
        w = self.side_scroll.viewport().width() - 64
        if w < 100:
            w = self.side_scroll.minimumWidth() - 64
        for lab in (self.res_img, self.res_sample):
            lab.setFixedHeight(lab.heightForWidth(w) if lab.text() else 0)

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        if hasattr(self, "res_img"):
            self._fit_labels()

    def sample_counts(self):
        out = []
        for a in self.analyses:
            out.extend(a.counts()[0])
        return out

    def sample_summary(self):
        return summarize(CountResult(self.mode.currentData(), self.sample_counts(),
                                     self.effective_dilution(), self.chamber()))

    # =========================================================== loading
    def open_images(self):
        start = self.settings.value("last_dir", os.path.expanduser("~"))
        files, _ = QFileDialog.getOpenFileNames(self, "Open microscope images", str(start), IMAGE_FILTER)
        if files:
            self.settings.setValue("last_dir", os.path.dirname(files[0]))
            self.add_images(files)

    def add_images(self, files: list[str]):
        prog = QProgressDialog("Analysing images…", "Cancel", 0, len(files), self)
        prog.setWindowModality(Qt.WindowModality.WindowModal)
        prog.setMinimumDuration(300)
        first_new = len(self.analyses)
        errors = []
        for i, f in enumerate(files):
            prog.setValue(i)
            prog.setLabelText(f"Analysing {os.path.basename(f)}…")
            QApplication.processEvents()
            if prog.wasCanceled():
                break
            try:
                a = ImageAnalysis.load(f)
                a.run(self.params(), self.chamber())
            except Exception as e:
                errors.append(f"{os.path.basename(f)}: {e}")
                continue
            self.analyses.append(a)
            self.list.addItem(a.name)
        prog.setValue(len(files))
        if errors:
            QMessageBox.warning(self, "Open images", "Some images could not be read:\n" + "\n".join(errors))
        if len(self.analyses) > first_new:
            self.list.setCurrentRow(first_new)
        self._refresh()

    def dragEnterEvent(self, ev):
        if ev.mimeData().hasUrls():
            ev.acceptProposedAction()

    def dropEvent(self, ev):
        files = [u.toLocalFile() for u in ev.mimeData().urls() if u.isLocalFile()]
        files = [f for f in files if os.path.splitext(f)[1].lower()
                 in {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp"}]
        if files:
            self.add_images(files)

    def _remove_current(self):
        i = self.list.currentRow()
        if i < 0:
            return
        self.analyses.pop(i)
        self.list.takeItem(i)
        if not self.analyses:
            self.view.set_image(None)
        self._refresh()

    def _show_current(self, _row: int):
        a = self.cur
        self.view.set_image(a.image if a else None)
        self._refresh()

    # ========================================================= analysis
    def analyse_current(self):
        a = self.cur
        if a is None:
            return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            a.run(self.params(), self.chamber())
        finally:
            QApplication.restoreOverrideCursor()
        self.statusBar().showMessage(
            "Grid found." if a.grid_found else
            "Counting grid NOT found - draw the squares by hand (Draw square tool).", 8000)
        self._refresh()

    def redetect_current(self):
        a = self.cur
        if a is None:
            return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            a.detect_cells(self.params())
        finally:
            QApplication.restoreOverrideCursor()
        self._refresh()

    def analyse_all(self):
        if not self.analyses:
            return
        if any(any(c.manual for c in a.cells) for a in self.analyses):
            if QMessageBox.question(self, "Re-analyse", "Manual corrections will be lost. Continue?") \
                    != QMessageBox.StandardButton.Yes:
                return
        prog = QProgressDialog("Analysing…", "Cancel", 0, len(self.analyses), self)
        prog.setWindowModality(Qt.WindowModality.WindowModal)
        for i, a in enumerate(self.analyses):
            prog.setValue(i)
            QApplication.processEvents()
            if prog.wasCanceled():
                break
            a.run(self.params(), self.chamber())
        prog.setValue(len(self.analyses))
        self._refresh()

    def _params_changed(self, *_):
        self._update_size_info()
        a = self.cur
        if a is None:
            return
        if any(c.manual for c in a.cells):
            self.statusBar().showMessage(
                "Detection settings changed. Click 'Re-detect cells only' to apply "
                "(your manual corrections on this image will be lost).", 10000)
        else:
            self._redetect.start()

    def _auto_redetect(self):
        a = self.cur
        if a is not None and not any(c.manual for c in a.cells):
            self.redetect_current()
            self.statusBar().showMessage(
                "Cells re-detected on this image. Use 'Re-analyse all images' to apply to all.", 6000)

    def _mode_changed(self, *_):
        trypan = self.mode.currentData() == Mode.TRYPAN
        self.suspension_ul.setEnabled(trypan)
        self.dye_ul.setEnabled(trypan)
        self.dead_thr.setEnabled(trypan)
        self.dead_row_lbl.setEnabled(trypan)
        for a in self.analyses:
            a.set_mode(self.mode.currentData(), float(self.dead_thr.value()))
        self.manual.settings_changed()
        self._refresh()

    def _dead_changed(self, v: int):
        self.dead_lbl.setText(str(v))
        if self.mode.currentData() == Mode.TRYPAN:
            for a in self.analyses:
                a.set_mode(Mode.TRYPAN, float(v))
            self._refresh()

    def _show_unc(self, on: bool):
        self.view.show_uncounted = on
        self._refresh()

    # ============================================================ editing
    def _cell_at(self, a: ImageAnalysis, x: float, y: float) -> int:
        best, bd = -1, 1e18
        for i, c in enumerate(a.cells):
            d = (c.x - x) ** 2 + (c.y - y) ** 2
            if d <= max(c.radius, 4) ** 2 and d < bd:
                best, bd = i, d
        return best

    def _on_click(self, x, y, button, mods):
        a = self.cur
        if a is None:
            return
        if self.view.tool == Tool.CELLS:
            i = self._cell_at(a, x, y)
            trypan = self.mode.currentData() == Mode.TRYPAN
            if button == Qt.MouseButton.RightButton:
                if i >= 0:
                    a.cells.pop(i)
            elif button == Qt.MouseButton.LeftButton:
                if i >= 0:
                    if trypan:
                        c = a.cells[i]
                        c.state = CellState.LIVE if c.state == CellState.DEAD else CellState.DEAD
                        c.manual = True
                else:
                    d = a.detection_params(self.params()).diameter_px(a.grid if a.grid_found else None)
                    dead = bool(mods & Qt.KeyboardModifier.ShiftModifier)
                    c = Cell(x, y, d / 2, manual=True)
                    score_single_cell(a.image, c, d)
                    if trypan:
                        c.state = CellState.DEAD if dead else CellState.LIVE
                    a.cells.append(c)
        elif self.view.tool == Tool.SQUARES and a.grid is not None:
            gx, gy = to_grid_frame(a.grid, np.array([[x, y]]))[0]
            for sq in a.grid.squares:
                if sq.x0 <= gx <= sq.x1 and sq.y0 <= gy <= sq.y1:
                    sq.selected = not sq.selected
                    break
        self._refresh()

    def _on_rect(self, x0, y0, x1, y1):
        a = self.cur
        if a is None:
            return
        if a.grid is None:
            a.grid = empty_grid(a.image.shape)
        # A new scale must be explicitly confirmed, never silently inherited
        # from a different image or from the counting area override.
        side = self.sq_side.value()
        first = not a.grid.px_per_mm
        if first and QMessageBox.question(
                self, "Confirm manual calibration",
                f"Is the drawn region one complete {side:g} × {side:g} mm counting square? "
                "Check the actual chamber geometry. This scale applies only to this image. "
                "If the physical side is different, cancel and change the Chamber side first."
                ) != QMessageBox.StandardButton.Yes:
            return
        try:
            add_manual_square(a.grid, a.image, (x0, y0, x1, y1), side)
        except ValueError as exc:
            QMessageBox.warning(self, "Draw square", str(exc))
            return
        a.grid_found = True
        self.statusBar().showMessage(
            "Complete square added. Re-detect cells only to apply the confirmed scale "
            "(existing cell edits will be replaced)." if first else "Complete square added.", 10000)
        self._refresh()

    def _select_all(self, on: bool):
        a = self.cur
        if a and a.grid:
            for sq in a.grid.squares:
                sq.selected = on
        self._refresh()

    def _clear_squares(self):
        a = self.cur
        if a and a.grid:
            a.grid.squares.clear()
        self._refresh()

    # ============================================================= export
    def _rows(self) -> list[dict]:
        mode, dil, ch = self.mode.currentData(), self.effective_dilution(), self.chamber()
        sample = self.sample.text().strip() or "sample"
        rows = []
        for a in self.analyses:
            counts, _ = a.counts()
            s = summarize(CountResult(mode, counts, dil, ch))
            manual = any(c.manual for c in a.cells)
            rows.append(make_row(sample, a.name, mode, dil, ch, counts, s,
                                 "auto + manual corrections" if manual else "auto", self.dilution_metadata()))
        if len(self.analyses) > 1:
            rows.append(make_row(sample, "ALL", mode, dil, ch, self.sample_counts(),
                                 self.sample_summary(), "pooled", self.dilution_metadata()))
        return rows

    def _save_dialog(self, title: str, default: str) -> str | None:
        start = os.path.join(str(self.settings.value("last_dir", os.path.expanduser("~"))), default)
        path, flt = QFileDialog.getSaveFileName(self, title, start,
                                                "Excel (*.xlsx);;CSV (*.csv);;PDF (*.pdf)")
        if not path:
            return None
        if not os.path.splitext(path)[1]:
            path += ".pdf" if "pdf" in flt.lower() else ".csv" if "csv" in flt.lower() else ".xlsx"
        return path

    def export_results(self):
        if self.tabs.currentIndex() == 1:
            self.export_manual()
            return
        if not self.analyses:
            QMessageBox.information(self, "Export", "No images analysed yet.")
            return
        path = self._save_dialog("Export results", "foscount_results.xlsx")
        if path:
            try:
                rows = self._rows()
                images = {}
                if path.lower().endswith(".pdf"):
                    for a in self.analyses:
                        ok, png = cv2.imencode(".png", a.annotated(self.mode.currentData()))
                        if ok:
                            images[(rows[0]["sample"], a.name)] = png.tobytes()
                write_rows(rows, path, images=images)
                self.statusBar().showMessage(f"Saved {path}", 8000)
            except Exception as e:
                QMessageBox.critical(self, "Export", f"Could not save:\n{e}")

    def export_manual(self):
        m = self.manual
        s = m.summary()
        if s.n_squares == 0:
            QMessageBox.information(self, "Export", "Count at least one square first.")
            return
        path = self._save_dialog("Export manual count", "foscount_manual.xlsx")
        if path:
            row = make_row(self.sample.text().strip() or "sample", "-", m.current_mode,
                           self.effective_dilution(), self.chamber(), m.per_square(), s, "manual", self.dilution_metadata())
            try:
                write_rows([row], path)
                self.statusBar().showMessage(f"Saved {path}", 8000)
            except Exception as e:
                QMessageBox.critical(self, "Export", f"Could not save:\n{e}")

    def export_annotated(self):
        if not self.analyses:
            return
        d = QFileDialog.getExistingDirectory(self, "Folder for annotated images",
                                             str(self.settings.value("last_dir", "")))
        if not d:
            return
        mode = self.mode.currentData()
        for a in self.analyses:
            base = os.path.splitext(a.name)[0]
            write_image(os.path.join(d, base + "_annotated.png"), a.annotated(mode))
        self.statusBar().showMessage(f"Saved {len(self.analyses)} annotated images to {d}", 8000)

    def batch(self):
        BatchDialog(self.params(), self.chamber(), self.effective_dilution(), self,
                    dilution_details=self.dilution_metadata()).exec()

    def _help(self):
        box = QMessageBox(self)
        box.setWindowTitle("How to use")
        box.setTextFormat(Qt.TextFormat.RichText)
        box.setText(HELP)
        box.exec()
