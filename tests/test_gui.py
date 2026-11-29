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
