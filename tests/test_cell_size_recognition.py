import numpy as np
import pytest
import cv2
from foscount.core import detection as det
from foscount.core.models import Cell, Grid, Square, CellState, Mode

def calibrated_grid():
    return Grid(px_per_mm=1750, strips_found=True, squares=[Square(0,0,350,350)])

def test_scale_confidence_and_override():
    p = det.DetectParams(cell_diameter_um=12, cell_diameter_px=30,
                         min_diameter_um=8, max_diameter_um=32,
                         min_diameter_px=14, max_diameter_px=60)
    assert p.diameter_px(calibrated_grid()) == pytest.approx(21)
    assert p.diameter_bounds_px(calibrated_grid()) == pytest.approx((14,56))
    ambiguous = Grid(px_per_mm=5000, strips_found=False)
    assert p.diameter_px(ambiguous) == 30
    assert p.diameter_bounds_px(ambiguous) == (14,60)
    assert p.scale(None)[0] is None
    assert p.scale(Grid(px_per_mm=1750, strips_found=True, squares=[Square(0,0,350,250)]))[0] is None
    p.calibration_px_per_mm = 2000
    assert p.diameter_px(ambiguous) == 24
    assert p.diameter_bounds_px(None) == (16,64)
    p.force_pixel_scale = True
    assert p.diameter_bounds_px(calibrated_grid()) == (14,60)

@pytest.mark.parametrize("kwargs", [
    {"min_diameter_px":0}, {"max_diameter_um":float("inf")},
    {"min_diameter_px":30,"max_diameter_px":10}, {"calibration_px_per_mm":-1}])
def test_bad_limits(kwargs):
    with pytest.raises(ValueError):
        det.DetectParams(**kwargs)

@pytest.mark.parametrize("expected", [10,30])
def test_final_size_filter_and_upsampling(monkeypatch, expected):
    p = det.DetectParams(cell_diameter_px=expected, min_diameter_px=14, max_diameter_px=50)
    def fake(img, params, grid, *, sizes):
        d, lo, hi = sizes
        assert d / expected == pytest.approx(lo / 14)
        return [Cell(20,20,lo*.4), Cell(50,50,(lo+hi)/4,state=CellState.DEAD),
                Cell(80,80,hi*.6)]
    monkeypatch.setattr(det, "_detect_cells", fake)
    out = det.detect_cells(np.zeros((100,100,3), np.uint8), p)
    assert len(out) == 1 and out[0].state == CellState.DEAD
    assert 2*out[0].radius == pytest.approx(32)

def test_hough_filters_before_deduplication(monkeypatch):
    # A too-small and too-large circle are rejected before they can suppress
    # the in-range circle; use a high deviation band with clean surroundings.
    gray = np.full((120,120),100,np.float32)
    dev = np.zeros_like(gray)
    cv2.circle(dev,(60,60),15,100,5)
    monkeypatch.setattr(cv2,"HoughCircles",lambda *a,**kw: np.array([[[60.,60.,4.],[60.,60.,15.],[90.,90.,40.]]]))
    out = det._circle_pass(gray,dev,10,[],15,50,diameter_bounds=(14,50))
    assert len(out)==1 and out[0].radius==15

def test_blob_limits_with_oval_and_tiny_particles():
    img = np.full((180,180,3),180,np.uint8)
    cv2.circle(img,(30,30),3,(30,30,30),-1)
    cv2.ellipse(img,(90,90),(13,9),0,0,360,(40,40,40),-1)
    cv2.circle(img,(145,145),25,(30,30,30),-1)
    p = det.DetectParams(cell_diameter_px=24, min_diameter_px=14,
                         max_diameter_px=38, circle_pass=False, split_touching=False,
                         require_dark=False)
    out = det.detect_cells(img,p)
    assert all(14 <= 2*c.radius <= 38 for c in out)
    assert any((c.x-90)**2+(c.y-90)**2 < 64 for c in out)
    assert not any((c.x-30)**2+(c.y-30)**2 < 64 for c in out)
    assert not any((c.x-145)**2+(c.y-145)**2 < 64 for c in out)
    oval = next(c for c in out if (c.x-90)**2+(c.y-90)**2 < 64)
    assert 20 <= 2*oval.radius <= 26  # equivalent diameter, not the blurred halo
    assert len(out) == 1

def test_manual_classification_not_overwritten():
    c = Cell(20,20,2,CellState.DEAD,manual=True,stain_score=-10)
    det.set_mode([c],Mode.TRYPAN,20)
    assert c.state == CellState.DEAD


@pytest.mark.parametrize("background_level", [110, 180, 230])
@pytest.mark.parametrize("sensitivity", [25, 50, 90])
def test_flat_field_stained_oval_and_debris(background_level, sensitivity):
    """High-contrast dust, filled stained oval, and oversized debris."""
    img = np.full((220,220,3), background_level, np.uint8)
    cv2.circle(img, (30,30), 4, (5,5,5), -1)
    # Blue/purple-filled body, no bright interior or perfect circle required.
    cv2.ellipse(img, (105,100), (13,9), 22, 0, 360, (95,30,55), -1)
    cv2.circle(img, (178,178), 26, (20,20,20), -1)
    p = det.DetectParams(mode=Mode.TRYPAN, cell_diameter_px=24,
                         min_diameter_px=14, max_diameter_px=38,
                         sensitivity=sensitivity, circle_pass=False,
                         split_touching=False)
    out = det.detect_cells(img, p)
    assert len(out) == 1
    cell = out[0]
    assert (cell.x-105)**2+(cell.y-100)**2 < 25
    assert 20 <= 2*cell.radius <= 26
    assert cell.state == CellState.DEAD

@pytest.mark.parametrize("diameter", [12, 24])
def test_flat_field_size_limits_with_upsampling(diameter):
    img = np.full((200,200,3), 180, np.uint8)
    cv2.circle(img, (35,35), 3, (20,20,20), -1)
    cv2.ellipse(img, (100,100), (12,9), 0, 0, 360, (40,40,40), -1)
    cv2.circle(img, (165,165), 26, (20,20,20), -1)
    p = det.DetectParams(cell_diameter_px=diameter, min_diameter_px=14,
                         max_diameter_px=38, circle_pass=False, split_touching=False)
    out = det.detect_cells(img,p)
    assert len(out) == 1
    assert (out[0].x-100)**2+(out[0].y-100)**2 < 25
    assert 14 <= 2*out[0].radius <= 38
