"""CSV / Excel export of counting results."""

from __future__ import annotations

import csv
import os
from datetime import datetime

from .concentration import Summary
from .models import Chamber, Mode, SquareCount, CountResult


COLUMNS = [
    "sample", "image", "date", "mode", "dilution", "squares", "per_square_counts",
    "total_cells", "live_cells", "dead_cells", "mean_per_square", "cv_percent",
    "cells_per_ml", "live_cells_per_ml", "viability_percent",
    "poisson_95ci_percent", "chamber_square_mm", "chamber_depth_mm", "source", "warnings",
    "large_squares", "small_squares", "large_square_area_mm2", "small_square_area_mm2",
    "small_square_side_mm", "counted_area_mm2", "counted_volume_ml",
    "large_area_source", "small_area_source", "large_square_counts", "small_square_counts",
    "original_dilution", "suspension_ul", "trypan_blue_ul", "trypan_correction", "effective_dilution",
]


def make_row(sample: str, image: str, mode: Mode, dilution: float, chamber: Chamber,
             per_square: list[SquareCount], s: Summary, source: str, dilution_details=None) -> dict:
    if mode == Mode.TRYPAN:
        sq = "; ".join(f"{c.live}/{c.dead}" for c in per_square)
    else:
        sq = "; ".join(str(c.total) for c in per_square)
    result = CountResult(mode, per_square, dilution, chamber)
    def counts(small):
        return "; ".join((f"{c.live}/{c.dead}" if mode == Mode.TRYPAN else str(c.total))
                         for c in per_square if c.small == small)
    return {
        "sample": sample,
        "image": image,
        "date": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "mode": "trypan blue (live/dead)" if mode == Mode.TRYPAN else "unstained",
        "dilution": dilution,
        **(dilution_details or {"original_dilution": dilution, "effective_dilution": dilution, "trypan_correction": 1.0}),
        "squares": s.n_squares,
        "per_square_counts": sq,
        "total_cells": s.total,
        "live_cells": s.live if s.live is not None else "",
        "dead_cells": s.dead if s.dead is not None else "",
        "mean_per_square": s.mean_per_square if s.mean_per_square is not None else "",
        "cv_percent": s.cv_percent if s.cv_percent is not None else "",
        "cells_per_ml": s.concentration_per_ml if s.n_squares else "",
        "live_cells_per_ml": s.live_per_ml if s.live_per_ml is not None else "",
        "viability_percent": s.viability_percent if s.viability_percent is not None else "",
        "poisson_95ci_percent": s.poisson_rel_error_percent if s.poisson_rel_error_percent else "",
        "chamber_square_mm": chamber.square_side_mm,
        "chamber_depth_mm": chamber.depth_mm,
        "large_squares": result.n_large,
        "small_squares": result.n_small,
        "large_square_area_mm2": chamber.square_area_mm2,
        "small_square_area_mm2": chamber.small_square_area_mm2,
        "small_square_side_mm": chamber.small_square_side_mm,
        "counted_area_mm2": result.counted_area_mm2,
        "counted_volume_ml": result.counted_volume_ml,
        "large_area_source": "calculated" if chamber.square_area_override_mm2 is None else "manual",
        "small_area_source": "calculated" if chamber.small_square_area_override_mm2 is None else "manual",
        "large_square_counts": counts(False),
        "small_square_counts": counts(True),
        "source": source,
        "warnings": " | ".join(s.warnings),
    }


def write_rows(rows: list[dict], path: str, *, images=None) -> None:
    ext = os.path.splitext(path)[1].lower()
    if ext == ".pdf":
        from .pdf_report import write_pdf
        write_pdf(rows, path, images)
    elif ext == ".xlsx":
        _write_xlsx(rows, path)
    else:
        with open(path, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.DictWriter(f, fieldnames=COLUMNS, extrasaction="ignore")
            w.writeheader()
            w.writerows(rows)


def _write_xlsx(rows: list[dict], path: str) -> None:
    from openpyxl import Workbook
    from openpyxl.styles import Font

    wb = Workbook()
    ws = wb.active
    ws.title = "Counts"
    ws.append(COLUMNS)
    for c in ws[1]:
        c.font = Font(bold=True)
    for r in rows:
        ws.append([r.get(k, "") for k in COLUMNS])
    formats = {"cells_per_ml": "0.0000E+00", "live_cells_per_ml": "0.0000E+00",
               "mean_per_square": "0.00000", "cv_percent": "0.000",
               "viability_percent": "0.000", "poisson_95ci_percent": "0.000",
               "counted_volume_ml": "0.0000E+00"}
    for key, fmt in formats.items():
        for cell in list(ws.columns)[COLUMNS.index(key)][1:]:
            cell.number_format = fmt
    for i, k in enumerate(COLUMNS, start=1):
        width = max(len(k), *(len(str(r.get(k, ""))) for r in rows)) if rows else len(k)
        ws.column_dimensions[ws.cell(1, i).column_letter].width = min(60, width + 2)
    ws.freeze_panes = "A2"
    wb.save(path)
