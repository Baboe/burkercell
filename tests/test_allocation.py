import math
import pytest
from foscount.core.allocation import Stock,Destination,plan,optimize
from foscount.core.allocation_export import records,write_allocation
from foscount.core.models import Chamber,CountResult,Mode,SquareCount
from foscount.core.concentration import summarize
from foscount.core.dilution import Dilution

def reference():
    counts=[SquareCount(103,101,2)]+[SquareCount() for _ in range(15)]
    d=Dilution(1,10,10)
    s=summarize(CountResult(Mode.TRYPAN,counts,d.effective(Mode.TRYPAN),Chamber()))
    assert s.counted_volume_ml==pytest.approx(.000064)
    assert s.live_per_ml==pytest.approx(3156250)
    return Stock(s.concentration_per_ml,s.live_per_ml,5),d

def test_reference_scenarios():
    s,d=reference()
    assert s.live*s.volume==pytest.approx(15781250)
    cryo=Destination("cryo",1,6750000,1)
    plate=Destination("plate",48,250000,.2)
    a=plan(s,[plate,cryo])
    assert not a.feasible
    assert a.requested_cells==pytest.approx(18750000)
    assert a.cell_deficit==pytest.approx(2968750)
    assert a.volume_deficit==pytest.approx(.9405940594)
    b=plan(s,[Destination("plate",30,250000,.2),cryo])
    assert b.feasible
    assert b.allocations[0].stock_ml==pytest.approx(2.3762376238)
    assert b.allocations[1].stock_ml==pytest.approx(2.1386138614)
    assert b.remaining_ml==pytest.approx(.48514851485)
    assert b.allocations[0].prepared_ml==6
    assert b.allocations[0].medium_ml==pytest.approx(3.6237623762)
    assert b.remaining_live==pytest.approx(1531250)
    assert optimize(s,[plate,cryo],0).maximum==36
    r=optimize(s,[plate,cryo],0,1500000)
    assert r.maximum==30 and r.revised.feasible
    assert r.revised.remaining_live>=1500000
    assert plate.number==48

def test_mixed_basis_overage_flasks_and_cryo():
    s=Stock(2e6,1e6,10,"total")
    ds=[Destination("plate",10,1e5,.1,10),Destination("flask",2,1e6,2,20),
        Destination("cryo",1,2e6,1)]
    p=plan(s,ds,1e6)
    assert p.feasible
    assert [a.stock_ml for a in p.allocations]==pytest.approx([.55,1.2,2])
    assert p.allocations[0].prepared_cells==pytest.approx(1.1e6)
    assert p.allocations[0].dispensed_cells==1e6
    assert p.allocations[0].medium_ml==pytest.approx(.55)
    assert p.allocations[2].freezing_ml==1
    assert p.allocations[2].medium_ml==0
    assert p.remaining_live==pytest.approx(6.25e6)
    assert p.requested_cells==pytest.approx(7.5e6)

def test_invalid_and_zero_inputs():
    for args in [(1,None,0,"total"),(1,2,1,"live"),(1,None,1,"live")]:
        with pytest.raises(ValueError):
            Stock(*args)
    for args in [("plate",-1,1,1),("plate",1,1,0),("plate",1,float("nan"),1)]:
        with pytest.raises(ValueError):
            Destination(*args)
    s=Stock(100,None,1,"total")
    p=plan(s,[Destination("plate",1,101,1)])
    assert p.status=="Invalid dilution" and not p.feasible
    assert optimize(s,[Destination("plate",1,101,1)],0).revised is None
    assert not plan(s,[Destination("cryo",1,1,1)]).feasible
    assert not plan(s,[],1).feasible
    assert plan(s,[Destination("plate",0,1,1)]).feasible
    assert not plan(Stock(0,0,1),[Destination("plate",1,1,1)]).feasible

def test_rounding_and_fixed_priorities():
    s=Stock(100,100,.3)
    d=Destination("plate",10,10,.1)
    r=optimize(s,[d],0)
    assert r.maximum==3 and r.revised.feasible
    s=Stock(100,100,.299999)
    assert optimize(s,[d],0).maximum==2
    s=Stock(100,100,1)
    assert optimize(s,[d,Destination("cryo",1,200,1)],0).revised is None
    assert optimize(s,[d,Destination("plate",2,10,.1)],0,20).maximum==6

@pytest.mark.parametrize("ext",["csv","xlsx","pdf"])
def test_exports(tmp_path,ext):
    s,d=reference()
    ds=[Destination("plate",48,250000,.2),Destination("cryo",1,6750000,1)]
    p=plan(s,ds)
    rows=records(p,d.metadata(Mode.TRYPAN),optimize(s,ds,0))
    path=tmp_path/f"allocation.{ext}"
    write_allocation(rows,path)
    assert path.stat().st_size>100
    assert dict((k,v) for k,v,u in rows)["Effective dilution"]==2
    if ext=="pdf":
        assert path.read_bytes().startswith(b"%PDF")
    if ext=="xlsx":
        from openpyxl import load_workbook
        assert load_workbook(path).active.title=="Allocation"
    if ext=="csv":
        assert "Insufficient cells" in path.read_text(encoding="utf-8-sig")
