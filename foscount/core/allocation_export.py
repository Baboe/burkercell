"""Optional standalone allocation reports; counting exports remain unchanged."""
import csv
from datetime import datetime
import math
from pathlib import Path
from xml.sax.saxutils import escape

def records(p, metadata, recommendation=None):
    s = p.stock
    rows = [("Sample", metadata.get("sample", ""), ""),
            ("Analysis source", metadata.get("source", ""), ""),
            ("Report date", datetime.now().isoformat(timespec="minutes"), ""),
            ("Basis", s.basis, ""), ("Total concentration", s.total, "cells/mL"),
            ("Viable concentration", s.live, "cells/mL"),
            ("Selected concentration", s.concentration, "cells/mL"),
            ("Stock available", s.volume, "mL"),
            ("Total cells available", s.total*s.volume, "cells"),
            ("Viable cells available", None if s.live is None else s.live*s.volume, "cells")]
    for k in ("original_dilution", "suspension_ul", "trypan_blue_ul", "trypan_correction", "effective_dilution"):
        rows.append((k.replace("_"," ").capitalize(), metadata.get(k), "µL" if k.endswith("_ul") else ""))
    rows.extend([("Feasibility", p.status, ""), ("Stock required", p.required_ml, "mL"),
                 ("Cells requested (selected basis equivalent)", p.requested_cells, "cells"),
                 ("Stock deficit including reserve", p.volume_deficit, "mL"),
                 ("Cell deficit including reserve (selected basis)", p.cell_deficit, "cells"),
                 ("Remaining for original flask", p.remaining_ml, "mL"),
                 ("Remaining total cells (negative = deficit)", p.remaining_total, "cells"),
                 ("Remaining viable cells (negative = deficit)", p.remaining_live, "cells"),
                 ("Remaining stock", 100*p.remaining_ml/s.volume, "%"),
                 ("Minimum viable reserve", p.reserve_live, "cells")])
    for i,a in enumerate(p.allocations, 1):
        d = a.destination
        prefix = f"{i}. {d.kind.capitalize()}: "
        fields = [("Number",d.number,""),("Basis",a.basis,""),("Cells each",d.cells_each,"cells"),
                  ("Volume each",d.volume_each_ml,"mL"),("Overage",d.overage,"%"),
                  ("Cells dispensed",a.dispensed_cells,"cells"),("Cells prepared",a.prepared_cells,"cells"),
                  ("Stock to collect" if d.kind=="cryo" else "Stock",a.stock_ml,"mL"),
                  ("Stock (µL)",a.stock_ml*1000,"µL"),
                  ("Final dispensed volume",a.dispensed_ml,"mL"),("Prepared volume",a.prepared_ml,"mL"),
                  ("Extra volume",a.prepared_ml-a.dispensed_ml,"mL"),
                  ("Fresh medium",a.medium_ml,"mL"),("Fresh medium (µL)",a.medium_ml*1000,"µL"),
                  ("Freezing medium after centrifugation",a.freezing_ml,"mL"),
                  ("Working concentration",a.concentration,"cells/mL"),("Warning",a.warning,"")]
        rows.extend((prefix+k,v,u) for k,v,u in fields)
    rows.extend(("Warning", w, "") for w in p.warnings)
    if recommendation:
        r = recommendation
        rows.extend([("Requested wells",r.requested,""),("Maximum feasible wells",r.maximum,""),
                     ("Recommended wells",r.recommended,""),("Optimization warning",r.warning,"")])
        if r.revised:
            rows.append(("Recommended remaining stock",r.revised.remaining_ml,"mL"))
            rows.append(("Recommended total stock required",r.revised.required_ml,"mL"))
            rows.append(("Recommended total fresh medium",sum(a.medium_ml for a in r.revised.allocations),"mL"))
    rows.append(("Cryopreservation note","Collect stock, centrifuge, remove supernatant, then resuspend pellet in freezing medium. Recovery losses are not modeled.",""))
    return rows

def show(v):
    if v is None or v == "":
        return "—"
    if isinstance(v,float):
        return f"{v:.8g}" if math.isfinite(v) else "Unavailable"
    return str(v)

def copy_text(rows):
    return "\n".join(f"{k}: {show(v)} {u}".rstrip() for k,v,u in rows)

def write_allocation(rows,path):
    ext = Path(path).suffix.lower()
    rows = [(k, "Unavailable" if isinstance(v,float) and not math.isfinite(v) else v,u) for k,v,u in rows]
    if ext == ".csv":
        with open(path,"w",newline="",encoding="utf-8-sig") as f:
            w=csv.writer(f)
            w.writerow(["Item","Value","Unit"])
            w.writerows(rows)
    elif ext == ".xlsx":
        from openpyxl import Workbook
        from openpyxl.styles import Font, PatternFill, Alignment
        wb=Workbook()
        ws=wb.active
        ws.title="Allocation"
        ws.append(["Item","Value","Unit"])
        for row in rows:
            ws.append(row)
        for c in ws[1]:
            c.font=Font(bold=True,color="FFFFFF")
            c.fill=PatternFill("solid",fgColor="24566B")
        ws.column_dimensions["A"].width=60
        ws.column_dimensions["B"].width=65
        ws.column_dimensions["C"].width=15
        ws.freeze_panes="A2"
        for cell in ws["B"][1:]:
            cell.alignment=Alignment(wrap_text=True,vertical="top")
            if isinstance(cell.value,float):
                cell.number_format="0.00000E+00" if abs(cell.value)>=1e5 else "0.00000"
        wb.save(path)
    elif ext == ".pdf":
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import getSampleStyleSheet
        from reportlab.platypus import SimpleDocTemplate, Paragraph, Table, TableStyle
        styles=getSampleStyleSheet()
        p=lambda x: Paragraph(escape(str(x)),styles["BodyText"])
        data=[[p("Item"),p("Value"),p("Unit")]]+[[p(k),p(show(v)),p(u)] for k,v,u in rows]
        table=Table(data,colWidths=[220,210,65],repeatRows=1)
        table.setStyle(TableStyle([("BACKGROUND",(0,0),(-1,0),colors.HexColor("#D7E6EB")),
                                   ("ROWBACKGROUNDS",(0,1),(-1,-1),[colors.white,colors.HexColor("#F0F4F6")]),
                                   ("VALIGN",(0,0),(-1,-1),"TOP")]))
        SimpleDocTemplate(str(path),pagesize=A4,leftMargin=50,rightMargin=50,title="Foscount allocation plan").build(
            [Paragraph("Foscount | Cell culture allocation",styles["Title"]),table])
    else:
        raise ValueError("Choose CSV, Excel or PDF.")
