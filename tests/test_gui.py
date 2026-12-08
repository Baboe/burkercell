import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QtWidgets = pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtCore import Qt  # noqa: E402

from foscount.core.analysis import write_image  # noqa: E402
from foscount.core.synthetic import make_burker_image  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def test_main_window_flow(app, tmp_path):
    from foscount.gui.main_window import MainWindow
    img, _ = make_burker_image(seed=2, n_cells=80, dead_fraction=0.3)
    p = str(tmp_path / "a.png")
    write_image(p, img)
    w = MainWindow()
    w.add_images([p])
    a = w.cur
    assert a is not None and a.grid_found
    n = len(a.cells)
    w._on_click(20, 20, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    assert len(a.cells) == n + 1 and a.cells[-1].manual
    w._on_click(20, 20, Qt.MouseButton.RightButton, Qt.KeyboardModifier.NoModifier)
    assert len(a.cells) == n
    w.mode.setCurrentIndex(1)  # trypan
    assert any(c.state.value == "dead" for c in a.cells)
    rows = w._rows()
    assert rows[0]["squares"] >= 1
    m = w.manual
    for _ in range(3):
        m._tally(0)
    m._tally(1)
    assert m.summary().total == 4 and m.summary().dead == 1
    w.close()


def test_manual_small_and_mixed(app):
    from foscount.gui.manual_entry import ManualEntry
    from foscount.core.models import Chamber, Mode
    mode = Mode.UNSTAINED
    m = ManualEntry(lambda: mode, lambda: 2.0, Chamber)
    m.n_small.setValue(2)
    m.n_squares.setValue(0)
    m.table.setCurrentCell(0, 0)
    m._tally(0)
    m._next()
    m._tally(0)
    assert m.summary().n_small == 2
    assert m.summary().concentration_per_ml == pytest.approx(8e6)
    m.n_squares.setValue(1)
    m.table.setCurrentCell(0, 0)
    m._tally(0)
    assert m.summary().total == 3
    assert m.summary().mean_per_square is None
    mode = Mode.TRYPAN
    m.settings_changed()
    m.table.setCurrentCell(1, 0)
    m._tally(1)
    assert m.summary().dead == 1
    m._undo_last()
    assert m.summary().dead == 0
    m.n_squares.setValue(0)
    m.n_small.setValue(0)
    m._tally(0)
    assert m.summary().n_squares == 0
    m.close()


def test_working_dilution_uses_active_corrected_result(app):
    from foscount.gui.main_window import MainWindow
    from foscount.gui.dilution_dialog import DilutionDialog
    from foscount.core.models import Mode
    w = MainWindow()
    w.mode.setCurrentIndex(1)
    w.dilution.setValue(2)
    w.suspension_ul.setValue(100)
    w.dye_ul.setValue(100)
    w.tabs.setCurrentIndex(1)
    w.manual.n_squares.setValue(1)
    w.manual.n_small.setValue(0)
    w.manual._clear()
    w.manual._tally(0)
    w.manual._tally(1)
    summary = w.active_summary()
    assert summary.live_per_ml == pytest.approx(4 / w.chamber().square_volume_ml)
    dialog = DilutionDialog(summary, w)
    assert dialog.basis.currentText() == "Live cells"
    dialog.target.setText(str(summary.live_per_ml / 2))
    dialog.volume.setText("2")
    assert dialog.copy.isEnabled()
    assert "1 mL" in dialog.result.text()
    dialog.basis.setCurrentIndex(1)
    assert dialog.basis.currentData() == summary.concentration_per_ml
    dialog.close()
    w.dye_ul.setValue(0)
    w.dilution.setValue(1)
    w.close()


def test_allocation_dialog_and_independent_volume(app):
    from foscount.gui.main_window import MainWindow
    from foscount.gui.allocation_dialog import AllocationDialog
    w=MainWindow()
    w.tabs.setCurrentIndex(1)
    w.mode.setCurrentIndex(1)
    w.dilution.setValue(1)
    w.suspension_ul.setValue(10)
    w.dye_ul.setValue(10)
    w.manual.n_squares.setValue(16)
    w.manual.n_small.setValue(0)
    w.manual._clear()
    w.manual.table.item(0,0).setText("101")
    w.manual.table.item(0,1).setText("2")
    before=w.active_summary().live_per_ml
    assert before==pytest.approx(3156250)
    w.stock_volume.setValue(5)
    assert w.active_summary().live_per_ml==before
    dialog=AllocationDialog(w.active_summary(),5,w.dilution_metadata(),w)
    assert dialog.basis.currentData()=="live"
    dialog.add_row("cryo")
    dialog.table.selectRow(0)
    assert dialog.current_plan.status=="Insufficient cells"
    assert dialog.current_recommendation.maximum==36
    dialog.reserve.setText("1500000")
    assert dialog.current_recommendation.maximum==30
    dialog.apply_recommendation()
    assert dialog.current_plan.feasible
    assert dialog.current_plan.remaining_live==pytest.approx(1531250)
    dialog.volume.setText("0")
    assert not dialog.export.isEnabled()
    dialog.close()
    w.dye_ul.setValue(0)
    w.close()
