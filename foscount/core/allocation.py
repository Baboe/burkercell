"""Stock allocation. Concentrations are already corrected by counting."""
from dataclasses import dataclass
import math
from .dilution import working_dilution

def positive(v, name, zero=False):
    if not math.isfinite(v) or v < 0 or (v == 0 and not zero):
        raise ValueError(f"{name} must be finite and {'nonnegative' if zero else 'positive'}.")
    return v

@dataclass(frozen=True)
class Stock:
    total: float
    live: float | None
    volume: float
    basis: str = "live"

    def __post_init__(self):
        positive(self.total, "Total concentration", True)
        positive(self.volume, "Stock volume")
        if self.live is not None:
            positive(self.live, "Viable concentration", True)
            if self.live > self.total:
                raise ValueError("Viable concentration cannot exceed total.")
        if self.basis not in ("live", "total") or (self.basis == "live" and self.live is None):
            raise ValueError("Choose an available concentration basis.")

    @property
    def concentration(self):
        return self.live if self.basis == "live" else self.total

@dataclass(frozen=True)
class Destination:
    kind: str
    number: int
    cells_each: float
    volume_each_ml: float
    overage: float = 0

    def __post_init__(self):
        if self.kind not in ("plate", "flask", "cryo"):
            raise ValueError("Unknown destination.")
        if not isinstance(self.number, int) or self.number < 0:
            raise ValueError("Number must be a nonnegative integer.")
        positive(self.cells_each, "Cells per destination")
        positive(self.volume_each_ml, "Volume per destination")
        positive(self.overage, "Overage", True)
        if self.kind == "cryo" and self.overage:
            raise ValueError("Cryovials do not use pipetting overage.")

@dataclass(frozen=True)
class Allocation:
    destination: Destination
    basis: str
    dispensed_cells: float
    prepared_cells: float
    dispensed_ml: float
    prepared_ml: float
    stock_ml: float
    medium_ml: float
    freezing_ml: float
    concentration: float
    warning: str = ""

def allocate(stock, destination):
    d = destination
    cryo = d.kind == "cryo"
    basis = "live" if cryo else stock.basis
    c = stock.live if cryo else stock.concentration
    n = d.number
    cells = n * d.cells_each
    final = n * d.volume_each_ml
    factor = 1 + d.overage / 100
    prepared_cells = cells * factor
    prepared_ml = final * factor
    target = d.cells_each / d.volume_each_ml
    if n == 0:
        return Allocation(d, basis, 0, 0, 0, 0, 0, 0, 0, target)
    if c is None or c <= 0:
        return Allocation(d, basis, cells, prepared_cells, final, prepared_ml,
                          math.inf, 0, final if cryo else 0, target,
                          "No positive viable concentration." if cryo else "No positive starting concentration.")
    required = prepared_cells / c
    warning = ""
    medium = 0.0
    if not cryo:
        try:
            required, medium = working_dilution(c, target, prepared_ml)
        except ValueError:
            warning = "Invalid dilution: target exceeds stock concentration."
            medium = prepared_ml - required
    return Allocation(d, basis, cells, prepared_cells, final, prepared_ml,
                      required, medium, final if cryo else 0, target, warning)

@dataclass(frozen=True)
class Plan:
    stock: Stock
    allocations: tuple
    reserve_live: float
    reserve_ml: float
    required_ml: float
    remaining_ml: float
    volume_deficit: float
    cell_deficit: float
    warnings: tuple
    status: str

    @property
    def feasible(self):
        return self.status == "Feasible"

    @property
    def remaining_live(self):
        return None if self.stock.live is None else self.remaining_ml * self.stock.live

    @property
    def remaining_total(self):
        return self.remaining_ml * self.stock.total

    @property
    def requested_cells(self):
        # Express mixed-basis requirements in the selected basis via stock volume.
        return self.required_ml * self.stock.concentration if math.isfinite(self.required_ml) else math.inf

def plan(stock, destinations, reserve_live=0):
    positive(reserve_live, "Viable reserve", True)
    allocations = tuple(allocate(stock, d) for d in destinations)
    warnings = [a.warning for a in allocations if a.warning]
    reserve_ml = 0.0
    if reserve_live:
        if not stock.live:
            warnings.append("Viable reserve requires a positive measured viable concentration.")
            reserve_ml = math.inf
        else:
            reserve_ml = reserve_live / stock.live
    required = math.fsum(a.stock_ml for a in allocations)
    remaining = stock.volume - required
    deficit = max(0.0, required + reserve_ml - stock.volume)
    tolerance = 8 * math.ulp(stock.volume)
    if deficit <= tolerance:
        deficit = 0.0
    if abs(remaining) <= tolerance:
        remaining = 0.0
    if any("Invalid dilution" in w for w in warnings):
        status = "Invalid dilution"
    elif warnings or deficit > 0:
        status = "Insufficient cells"
    else:
        status = "Feasible"
    if deficit > 0:
        warnings.append("Stock demand plus viable reserve exceeds available stock.")
    return Plan(stock, allocations, reserve_live, reserve_ml, required, remaining,
                deficit, deficit * stock.concentration if math.isfinite(deficit) else math.inf,
                tuple(warnings), status)

@dataclass(frozen=True)
class Compromise:
    requested: int
    maximum: int
    recommended: int
    revised: Plan | None
    warning: str = ""

def optimize(stock, destinations, selected, reserve_live=0):
    from dataclasses import replace
    ds = list(destinations)
    d = ds[selected]
    if d.kind != "plate":
        raise ValueError("Select a plate allocation to optimize.")
    one = allocate(stock, replace(d, number=1))
    fixed = plan(stock, [x for i,x in enumerate(ds) if i != selected], reserve_live)
    if one.warning or not fixed.feasible:
        return Compromise(d.number, 0, 0, None, one.warning or "Fixed allocations or reserve are infeasible.")
    available = max(0.0, fixed.remaining_ml - fixed.reserve_ml)
    ratio = available / one.stock_ml
    maximum = math.floor(ratio)
    # Compensate only for floating-point roundoff at an exact integer boundary.
    nearest = round(ratio)
    if abs(ratio-nearest) <= 8 * math.ulp(ratio):
        maximum = nearest
    recommended = min(d.number, maximum)
    ds[selected] = replace(d, number=recommended)
    revised = plan(stock, ds, reserve_live)
    if not revised.feasible and recommended:
        maximum = min(maximum, recommended-1)
        recommended = min(d.number, maximum)
        ds[selected] = replace(d, number=recommended)
        revised = plan(stock, ds, reserve_live)
    return Compromise(d.number, maximum, recommended, revised)
