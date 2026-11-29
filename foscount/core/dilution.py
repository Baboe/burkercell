"""Dilution math independent of the GUI."""
import math
from dataclasses import dataclass
from .models import Mode

@dataclass(frozen=True)
class Dilution:
    original: float = 1.0
    suspension_ul: float = 100.0
    dye_ul: float = 0.0

    def __post_init__(self):
        if not all(math.isfinite(v) for v in (self.original, self.suspension_ul, self.dye_ul)):
            raise ValueError("Dilution values must be finite.")
        if self.original <= 0 or self.suspension_ul <= 0 or self.dye_ul < 0:
            raise ValueError("Dilution and suspension volume must be positive; dye cannot be negative.")

    def effective(self, mode):
        return self.original * (1 + self.dye_ul / self.suspension_ul) if mode == Mode.TRYPAN else self.original

    def metadata(self, mode):
        return dict(original_dilution=self.original,
                    suspension_ul=self.suspension_ul if mode == Mode.TRYPAN else "",
                    trypan_blue_ul=self.dye_ul if mode == Mode.TRYPAN else "",
                    trypan_correction=self.effective(mode) / self.original,
                    effective_dilution=self.effective(mode))

def working_dilution(start, target, final_ml):
    if not all(math.isfinite(v) and v > 0 for v in (start, target, final_ml)):
        raise ValueError("Starting concentration, target and final volume must be positive and finite.")
    if target > start:
        raise ValueError("Target exceeds starting concentration. Dilution cannot concentrate cells.")
    suspension = target / start * final_ml
    return suspension, final_ml - suspension
