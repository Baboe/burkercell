"""Printable A4 reports from the same numeric rows used in CSV/Excel."""
from io import BytesIO
from xml.sax.saxutils import escape
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import SimpleDocTemplate, Paragraph, Table, TableStyle, Spacer, Image, PageBreak

FIELDS = [
    ("Sample", "sample"), ("Analysis date", "date"), ("Image / result", "image"),
    ("Mode", "mode"), ("Source", "source"),
    ("Original dilution", "original_dilution"), ("Suspension mixed (µL)", "suspension_ul"),
    ("Trypan blue (µL)", "trypan_blue_ul"), ("Dye correction", "trypan_correction"),
    ("Effective dilution", "dilution"), ("Chamber depth (mm)", "chamber_depth_mm"),
    ("Large side (mm)", "chamber_square_mm"), ("Large area (mm²)", "large_square_area_mm2"),
    ("Large area source", "large_area_source"), ("Small side (mm)", "small_square_side_mm"),
    ("Small area (mm²)", "small_square_area_mm2"), ("Small area source", "small_area_source"),
    ("Large squares", "large_squares"), ("Small squares", "small_squares"),
    ("Counted area (mm²)", "counted_area_mm2"), ("Counted volume (mL)", "counted_volume_ml"),
    ("Total cells", "total_cells"), ("Live cells", "live_cells"), ("Dead cells", "dead_cells"),
    ("Total cells/mL", "cells_per_ml"), ("Live cells/mL", "live_cells_per_ml"),
    ("Viability (%)", "viability_percent"), ("Mean per square", "mean_per_square"),
    ("CV (%)", "cv_percent"), ("Counting error (95%, ±%)", "poisson_95ci_percent"),
    ("Warnings", "warnings"),
]

def display(key, value):
    if value is None or value == "":
        return "—"
    if isinstance(value, float):
        if key in ("cells_per_ml", "live_cells_per_ml", "counted_volume_ml"):
            return f"{value:.4e}"
        if key == "mean_per_square":
            return f"{value:.4f}"
        if key in ("viability_percent", "cv_percent", "poisson_95ci_percent"):
            return f"{value:.3f}"
        return f"{value:.10g}"
    return str(value)

def write_pdf(rows, path, images=None):
    # images maps (sample, image name) to encoded annotated PNG bytes
    styles = getSampleStyleSheet()
    normal = styles["BodyText"]
    normal.fontSize = 9
    normal.leading = 12
    story = []
    def p(text):
        return Paragraph(escape(str(text)), normal)
    for i, row in enumerate(rows):
        if i:
            story.append(PageBreak())
        story.append(Paragraph("Foscount | Cell counting report", styles["Title"]))
        story.append(Paragraph(escape("Pooled sample" if row.get("image") == "ALL" else
                                      "Manual count" if row.get("source") == "manual" else "Image result"),
                               styles["Heading2"]))
        data = [[p(label), p(display(key, row.get(key)))] for label, key in FIELDS]
        table = Table(data, colWidths=[170, 325], hAlign="LEFT")
        table.setStyle(TableStyle([("VALIGN", (0,0), (-1,-1), "TOP"),
                                   ("ROWBACKGROUNDS", (0,0), (-1,-1), [colors.HexColor("#F0F4F6"), colors.white]),
                                   ("BOTTOMPADDING", (0,0), (-1,-1), 3),
                                   ("TOPPADDING", (0,0), (-1,-1), 3)]))
        story.append(table)
        png = (images or {}).get((row.get("sample"), row.get("image")))
        if png:
            story.append(Spacer(1, 12))
            story.append(Paragraph("Annotated microscope image", styles["Heading2"]))
            img = Image(BytesIO(png))
            scale = min(495 / img.imageWidth, 330 / img.imageHeight)
            img.drawWidth, img.drawHeight = img.imageWidth * scale, img.imageHeight * scale
            story.append(img)
    if not story:
        story.append(p("Foscount — No results"))
    def footer(canvas, doc):
        canvas.setFont("Helvetica", 8)
        canvas.setFillColor(colors.HexColor("#52616B"))
        canvas.drawString(50, 25, "Foscount | Review automated counts visually")
        canvas.drawRightString(A4[0]-50, 25, f"Page {doc.page}")
    SimpleDocTemplate(path, pagesize=A4, leftMargin=50, rightMargin=50,
                      topMargin=40, bottomMargin=40, title="Foscount cell counting report").build(
                          story, onFirstPage=footer, onLaterPages=footer)
