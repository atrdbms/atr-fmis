"""Creates a small set of SAMPLE files in ./sample_files so the site can be tried
without the real server. Safe to delete afterwards."""
import random
import zipfile
from pathlib import Path

from PIL import Image, ImageDraw

OUT = Path(__file__).resolve().parent / "sample_files"
random.seed(7)


def photo(path, title, color):
    path.parent.mkdir(parents=True, exist_ok=True)
    w, h = 1200, 800
    im = Image.new("RGB", (w, h), color)
    d = ImageDraw.Draw(im)
    for i in range(0, h, 4):  # simple gradient
        shade = tuple(max(0, c - i // 12) for c in color)
        d.line([(0, i), (w, i)], fill=shade)
    for _ in range(40):  # "trees"
        x = random.randint(0, w); y = random.randint(h // 2, h)
        d.polygon([(x, y - random.randint(80, 220)), (x - 40, y), (x + 40, y)],
                  fill=(20, random.randint(60, 100), 30))
    d.rectangle([0, h - 70, w, h], fill=(0, 0, 0))
    d.text((24, h - 50), f"SAMPLE  |  {title}", fill=(255, 200, 80))
    im.save(path, quality=85)


def docx(path, paragraphs):
    path.parent.mkdir(parents=True, exist_ok=True)
    body = "".join(f"<w:p><w:r><w:t xml:space=\"preserve\">{p}</w:t></w:r></w:p>" for p in paragraphs)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml",
                   '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                   '<Default Extension="xml" ContentType="application/xml"/>'
                   '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
        z.writestr("_rels/.rels",
                   '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')
        z.writestr("word/document.xml",
                   '<?xml version="1.0" encoding="UTF-8"?><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                   f"<w:body>{body}</w:body></w:document>")


def pdf(path, title, lines):
    """Minimal single-page PDF with real (searchable) text."""
    path.parent.mkdir(parents=True, exist_ok=True)
    esc = lambda s: s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    ops = ["BT /F1 18 Tf 60 780 Td (" + esc(title) + ") Tj ET"]
    y = 740
    for ln in lines:
        ops.append(f"BT /F1 11 Tf 60 {y} Td ({esc(ln)}) Tj ET"); y -= 18
    stream = "\n".join(ops).encode("latin-1")
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
            b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out = bytearray(b"%PDF-1.4\n"); offs = []
    for i, o in enumerate(objs, 1):
        offs.append(len(out)); out += b"%d 0 obj\n" % i + o + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    out += b"".join(b"%010d 00000 n \n" % o for o in offs)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)
    path.write_bytes(bytes(out))


def pptx(path, slides):
    from pptx import Presentation
    path.parent.mkdir(parents=True, exist_ok=True)
    prs = Presentation()
    for title, bullets in slides:
        s = prs.slides.add_slide(prs.slide_layouts[1])
        s.shapes.title.text = title
        tf = s.placeholders[1].text_frame
        tf.text = bullets[0]
        for b in bullets[1:]:
            tf.add_paragraph().text = b
    prs.save(path)


def main():
    P = OUT / "Photos"
    photo(P / "2024" / "Camera Traps" / "CT-Mannanur-Tiger-T12-2024-03-14.jpg", "Camera trap - Mannanur range", (70, 90, 50))
    photo(P / "2024" / "Camera Traps" / "CT-Domalapenta-Leopard-2024-05-02.jpg", "Camera trap - Domalapenta", (60, 80, 60))
    photo(P / "2024" / "Field Visits" / "Waterhole-Inspection-Achampet-2024-04.jpg", "Waterhole inspection", (90, 120, 150))
    photo(P / "2025" / "Events" / "Global-Tiger-Day-2025-Celebration.jpg", "Global Tiger Day 2025", (150, 110, 60))
    photo(P / "2025" / "Habitat" / "Grassland-Restoration-Farahabad-2025.jpg", "Grassland restoration", (110, 140, 70))
    photo(P / "2025" / "Habitat" / "Krishna-River-Backwaters-2025.jpg", "Krishna backwaters", (60, 110, 150))
    photo(P / "2026" / "Anti-Poaching" / "Patrol-Team-Lingal-Range-2026.jpg", "Patrol team - Lingal", (80, 70, 50))
    photo(P / "2026" / "Wildlife" / "Gaur-Herd-Amrabad-2026.jpg", "Gaur herd", (100, 85, 55))

    L = OUT / "Plans"
    pdf(L / "Tiger Conservation Plan" / "ATR-Tiger-Conservation-Plan-2024-2034.pdf",
        "SAMPLE - Tiger Conservation Plan 2024-2034",
        ["Core and buffer zone management prescriptions.", "Prey augmentation in Mannanur and Domalapenta ranges.",
         "Water source development and fire management.", "Village relocation and eco-development committees."])
    pdf(L / "Annual Plan of Operations" / "APO-2025-26-Amrabad.pdf", "SAMPLE - Annual Plan of Operations 2025-26",
        ["Budget heads: protection, habitat, eco-tourism.", "Fire line clearing 420 km.", "Solar pumps at 18 waterholes."])
    pdf(L / "Maps" / "ATR-Range-Boundaries-Map-2025.pdf", "SAMPLE - Range boundaries map",
        ["Ranges: Amrabad, Mannanur, Domalapenta, Achampet, Lingal, Maddimadugu."])
    (L / "Maps").mkdir(parents=True, exist_ok=True)
    (L / "Maps" / "Waterholes-2025.kml").write_text(
        '<?xml version="1.0"?><kml xmlns="http://www.opengis.net/kml/2.2"><Document><name>SAMPLE waterholes</name>'
        '<Placemark><name>Waterhole Mannanur 1</name><Point><coordinates>78.82,16.36</coordinates></Point></Placemark>'
        '</Document></kml>', encoding="utf-8")

    T = OUT / "PPTs"
    pptx(T / "2025" / "Tiger-Census-Results-2025.pptx", [
        ("SAMPLE - Tiger Census 2025", ["All India Tiger Estimation, Amrabad Tiger Reserve", "Camera trap phase IV"]),
        ("Methodology", ["Paired camera traps in 2 sq km grids", "Line transects for prey density"]),
        ("Results", ["Tiger presence recorded in 5 ranges", "Increase in sambar and chital sightings"])])
    pptx(T / "2025" / "Fire-Management-Review-2025.pptx", [
        ("SAMPLE - Fire Season Review", ["Fire lines, watchers and response time"]),
        ("Key numbers", ["Fire watchers deployed: 150", "Average response under 2 hours"])])
    pptx(T / "2026" / "Eco-Tourism-Proposal-Farahabad-2026.pptx", [
        ("SAMPLE - Eco-tourism at Farahabad", ["Safari routes and visitor centre"]),
        ("Community benefits", ["Chenchu tribal guides", "Eco-development committee revenue share"])])

    N = OUT / "Brief Notes"
    docx(N / "2025" / "Brief-Note-Human-Wildlife-Conflict-2025.docx", [
        "SAMPLE - Brief note on human-wildlife conflict",
        "Cattle kills reported near Lingal and Achampet villages.",
        "Ex-gratia compensation paid within 30 days in most cases.",
        "Recommendation: strengthen rapid response teams."])
    docx(N / "2025" / "Brief-Note-Waterhole-Status-Summer-2025.docx", [
        "SAMPLE - Waterhole status before summer",
        "Solar pumps working at 16 of 18 waterholes in Mannanur range.",
        "Two saucer pits to be refilled by tanker."])
    docx(N / "2026" / "Brief-Note-Chenchu-Livelihood-2026.docx", [
        "SAMPLE - Chenchu livelihood support",
        "NTFP collection, honey processing unit, guide training under eco-development committees."])
    (N / "2026").mkdir(parents=True, exist_ok=True)
    (N / "2026" / "Notes-Field-Director-Meeting-2026-01.txt").write_text(
        "SAMPLE - Meeting notes, Field Director, January 2026\n"
        "1. Review of anti-poaching camps.\n2. Tiger census preparations.\n3. Budget for fire season.\n",
        encoding="utf-8")
    import openpyxl
    wb = openpyxl.Workbook(); ws = wb.active; ws.title = "Mannanur"
    ws.append(["SAMPLE - Waterhole register", "", "", ""])
    ws.append(["Waterhole", "Type", "Status", "Checked on"])
    for i in range(1, 19):
        ws.append([f"WH-{i:02d}", "Solar pump" if i % 3 else "Saucer pit", "Working" if i not in (7, 12) else "Needs repair",
                   f"2025-04-{i:02d}"])
    ws2 = wb.create_sheet("Domalapenta"); ws2.append(["Waterhole", "Status"]); ws2.append(["WH-D1", "Working"])
    (N / "2025").mkdir(parents=True, exist_ok=True)
    wb.save(N / "2025" / "Waterhole-Register-2025.xlsx")
    print("Sample files written to", OUT)


if __name__ == "__main__":
    main()
