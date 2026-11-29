import csv
import pytest
from foscount.core.models import Chamber, CountResult, Mode, SquareCount
from foscount.core.concentration import summarize, format_conc
from foscount.core.export import make_row, write_rows

@pytest.mark.parametrize("mode", [Mode.UNSTAINED, Mode.TRYPAN])
@pytest.mark.parametrize("large,small", [(2,0),(0,4),(2,4)])
def test_counts(mode, large, small, tmp_path):
    chamber = Chamber()
    counts = [SquareCount(16,12,4)] * large + [SquareCount(4,3,1,True)] * small
    result = CountResult(mode, counts, 2, chamber)
    area = large * .04 + small * .0025
    volume = area * .1 * .001
    summary = summarize(result)
    assert result.counted_area_mm2 == pytest.approx(area)
    assert summary.concentration_per_ml == pytest.approx((16*large+4*small)*2/volume)
    if mode == Mode.TRYPAN:
        assert summary.live_per_ml == pytest.approx((12*large+3*small)*2/volume)
        assert summary.viability_percent == 75
    if large and small:
        assert summary.mean_per_square is None and summary.cv_percent is None
    row = make_row("sample", "-", mode, 2, chamber, counts, summary, "manual")
    csv_path = tmp_path / "r.csv"
    write_rows([row], str(csv_path))
    with csv_path.open(encoding="utf-8-sig") as f:
        exported = next(csv.DictReader(f))
    assert int(exported["large_squares"]) == large
    assert int(exported["small_squares"]) == small
    assert float(exported["counted_area_mm2"]) == pytest.approx(area)
    from openpyxl import load_workbook
    xlsx = tmp_path / "r.xlsx"
    write_rows([row], str(xlsx))
    ws = load_workbook(xlsx).active
    headers = {c.value: c.column for c in ws[1]}
    assert ws.cell(2, headers["cells_per_ml"]).number_format == "0.0000E+00"
    assert ws.cell(2, headers["counted_volume_ml"]).value == pytest.approx(volume)

@pytest.mark.parametrize("area", [0,-1,float("nan"),float("inf")])
def test_invalid_area(area):
    with pytest.raises(ValueError):
        Chamber(square_area_override_mm2=area)
    with pytest.raises(ValueError):
        Chamber(small_square_area_override_mm2=area)

def test_override_and_precision():
    chamber = Chamber(square_area_override_mm2=.05, small_square_area_override_mm2=.003)
    assert chamber.square_side_mm == .2
    assert chamber.square_area_mm2 == .05
    assert chamber.small_square_area_mm2 == .003
    assert format_conc(1234500) == "1.2345 × 10^6"
