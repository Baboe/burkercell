"""Geometry regressions and opt-in original microscope image validation.

Set FOSCOUNT_GRID_REFERENCE_DIR to the extracted raw_microscope directory.
The supplied originals remain external to the repository.
"""
import os
from pathlib import Path
import cv2
import numpy as np
import pytest
from foscount.core.grid import detect_grid, empty_grid, add_manual_square, square_is_visible
from foscount.core.grid_fit import fit_axis
from foscount.core.models import Chamber, Grid, Square
from foscount.core.analysis import ImageAnalysis
from foscount.core.detection import DetectParams


def test_missing_boundary_does_not_inflate_spacing():
    # 350 px squares, 87.5 px strips, with a missing boundary and a
    # misleading large gap. Only genuinely observed square pairs count.
    lines = np.array([100,450,537.5,887.5,975,1850,2200,2287.5])
    fits = fit_axis(lines, np.ones(len(lines)), 80, .25)
    best = fits[0]
    assert best[1] == pytest.approx(350)
    assert (975.,1850.) not in best[2]
    assert all(abs(b-a-350)<1 for a,b in best[2])
    assert (100.,450.) in best[2] and (1850.,2200.) in best[2]


def test_real_1543_directional_candidates():
    # Measured by the directional extractor on the original 1920x1080
    # 30-Nov 15:43 image, not previous overlays or hardcoded detector inputs.
    v = np.array([338,690,779,1136,1224,1623],float)
    vw = [.1328,3.0461,5.5674,2.8215,2.0988,.01651]
    h = np.array([70,163,509,598,948,979,992,1036],float)
    hw = [.06388,.16281,2.35119,3.30243,2.36676,.04241,2.22443,2.29170]
    x = fit_axis(v,vw,86,.25)[0]
    y = fit_axis(h,hw,86,.25)[0]
    assert x[1] == pytest.approx(354.5)
    assert y[1] == pytest.approx(348,abs=5)
    assert (338.,690.) in x[2] and (779.,1136.) in x[2]
    assert (598.,948.) in y[2]
    assert all(80<=d<=100 for d in x[4]+y[4])


def test_faint_grid_with_gradient_and_occluding_cells():
    h,w=900,1200
    yy,xx=np.mgrid[:h,:w]
    img=(160+20*xx/w+15*yy/h).astype(np.uint8)
    for x in [80,400,480,800,880]:
        cv2.line(img,(x,0),(x,h-1),143 if x==480 else 130,2)
    for y in [70,390,470,790]:
        cv2.line(img,(0,y),(w-1,y),132,2)
    for x,y in [(400,240),(480,520),(650,390),(800,700)]:
        cv2.circle(img,(x,y),12,205,-1)
        cv2.circle(img,(x,y),12,85,2)
    rot=cv2.getRotationMatrix2D((w/2,h/2),-1.0,1.0)
    img=cv2.warpAffine(img,rot,(w,h),borderMode=cv2.BORDER_REFLECT)
    g=detect_grid(img)
    assert g is not None and g.strips_found
    assert g.px_per_mm==pytest.approx(1600,rel=.04)
    assert abs(g.angle_deg-1.0)<.3
    assert all(.90<(q.x1-q.x0)/(q.y1-q.y0)<1.1 for q in g.squares)


def test_uniform_grid_is_not_assumed_to_be_burker():
    lines=np.array([100,400,700,1000],float)
    assert fit_axis(lines,np.ones(4),80,.25)==[]


def test_full_square_visibility_and_manual_calibration():
    img=np.full((500,600,3),170,np.uint8)
    g=empty_grid(img.shape)
    add_manual_square(g,img,(50,50,250,250),.2)
    assert g.px_per_mm==pytest.approx(1000)
    assert g.calibration_source=="manual" and not g.strips_found
    with pytest.raises(ValueError):
        add_manual_square(g,img,(55,55,255,255),.2)
    with pytest.raises(ValueError):
        add_manual_square(g,img,(450,350,650,550),.2)
    add_manual_square(g,img,(300,50,500,250),.2)
    assert len(g.squares)==2
    a=ImageAnalysis("example",img,grid=g,grid_found=True)
    p=DetectParams()
    assert a.detection_params(p).scale(g)[0]==pytest.approx(1000)
    assert p.calibration_px_per_mm is None
    assert ImageAnalysis("other",img).detection_params(p).calibration_px_per_mm is None
    mask=np.ones(img.shape[:2],bool)
    mask[100:120,100:120]=False
    assert not square_is_visible(g,g.squares[0],img.shape,mask)


def test_area_override_does_not_change_optical_scale():
    img=np.full((600,700),180,np.uint8)
    for x in [50,250,300,500,550]:
        cv2.line(img,(x,0),(x,599),40,3)
    for y in [50,250,300,500,550]:
        cv2.line(img,(0,y),(699,y),40,3)
    a=detect_grid(img,Chamber())
    b=detect_grid(img,Chamber(square_area_override_mm2=.03))
    assert a is not None and b is not None
    assert a.px_per_mm==pytest.approx(b.px_per_mm)
    assert len(a.squares)==len(b.squares)


@pytest.mark.skipif(not os.environ.get("FOSCOUNT_GRID_REFERENCE_DIR"),
                    reason="Supply the original microscope package locally")
def test_original_microscope_1543():
    path=Path(os.environ["FOSCOUNT_GRID_REFERENCE_DIR"])/"Screenshot Zeiss Axiovert 25 C 30-Nov-2026 15-43 PM.webp"
    img=cv2.imdecode(np.fromfile(path,dtype=np.uint8),cv2.IMREAD_COLOR)
    assert img is not None and img.shape[:2]==(1080,1920)
    d={}
    g=detect_grid(img,diagnostics=d)
    assert g is not None and g.strips_found
    assert g.px_per_mm==pytest.approx(1765,rel=.04)
    assert len(g.squares)>=2
    # Approximate independently supplied reference candidates; not a full
    # human-validated set of square annotations.
    assert any(abs(q.x0-338)<=12 and abs(q.x1-690)<=12 for q in g.squares)
    assert any(abs(q.y0-598)<=12 and abs(q.y1-949)<=12 for q in g.squares)
