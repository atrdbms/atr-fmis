"""
In-browser previews for Word and Excel files (no Microsoft Office needed).

  .docx                -> formatted HTML (headings, bold, lists, tables, pictures) via mammoth
  .xlsx / .xlsm        -> HTML tables, one per sheet, via openpyxl
  .xls                 -> HTML tables via xlrd
  .doc / .rtf / .ppt   -> PDF via LibreOffice if it is installed on the server (optional),
                          otherwise a plain-text preview of .doc
Also provides text for the search index (so words inside Excel/old Word files are searchable).
"""
import html
import os
import re
import shutil
import subprocess
import tempfile

MAX_ROWS = 1000      # per sheet shown in the browser
MAX_COLS = 60

# ------------------------------------------------------------------ helpers

def _cell(v):
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    if hasattr(v, "strftime"):
        try:
            return v.strftime("%d-%m-%Y") if not getattr(v, "hour", 0) and not getattr(v, "minute", 0) else v.strftime("%d-%m-%Y %H:%M")
        except ValueError:
            pass
    return str(v)


def _sheets_to_html(sheets):
    """sheets: list of (name, rows, total_rows)."""
    tabs, parts = [], []
    for i, (name, rows, total) in enumerate(sheets):
        tabs.append(f'<a href="#s{i}">{html.escape(name)}</a>')
        # drop fully-empty trailing columns
        width = 0
        for r in rows:
            for j in range(len(r) - 1, -1, -1):
                if r[j] not in (None, ""):
                    width = max(width, j + 1)
                    break
        body = []
        for n, r in enumerate(rows, 1):
            cells = "".join(f"<td>{html.escape(_cell(c))}</td>" for c in (list(r) + [None] * width)[:width])
            body.append(f"<tr><th>{n}</th>{cells}</tr>")
        head = "".join(f"<th>{_col_name(j)}</th>" for j in range(width))
        more = (f'<p class="more">Showing first {MAX_ROWS:,} of {total:,} rows. Download the file to see everything.</p>'
                if total > len(rows) else "")
        empty = "" if rows else '<p class="more">This sheet is empty.</p>'
        parts.append(f'<h2 id="s{i}">{html.escape(name)}</h2>{more}{empty}'
                     f'<div class="wrap"><table><thead><tr><th></th>{head}</tr></thead>'
                     f'<tbody>{"".join(body)}</tbody></table></div>')
    nav = f'<nav>{"".join(tabs)}</nav>' if len(sheets) > 1 else ""
    return nav + "".join(parts)


def _col_name(j):
    s = ""
    j += 1
    while j:
        j, r = divmod(j - 1, 26)
        s = chr(65 + r) + s
    return s


SHEET_CSS = """
body{font:13px/1.4 Segoe UI,Arial,sans-serif;margin:0;padding:14px;color:#1d2420;background:#fff}
nav{position:sticky;top:0;background:#fff;padding:6px 0 10px;display:flex;gap:6px;flex-wrap:wrap;border-bottom:1px solid #e4e0d6;margin-bottom:8px}
nav a{padding:4px 10px;border-radius:6px;background:#eef5f0;color:#1f4d2e;text-decoration:none;font-weight:600}
h2{font-size:15px;color:#1f4d2e;margin:18px 0 6px}
.wrap{overflow:auto;border:1px solid #d9d4c7;border-radius:6px}
table{border-collapse:collapse;white-space:nowrap}
td,th{border:1px solid #e4e0d6;padding:3px 8px;text-align:left;vertical-align:top}
thead th{background:#f3f0e8;position:sticky;top:0;font-weight:600;color:#555}
tbody th{background:#f8f6f0;color:#888;font-weight:400;text-align:right}
.more{color:#8a5a14;background:#fff4e3;padding:6px 10px;border-radius:6px;display:inline-block;margin:4px 0}
"""

DOC_CSS = """
body{font:15px/1.6 Calibri,Segoe UI,Arial,sans-serif;max-width:860px;margin:0 auto;padding:28px 36px;color:#1d2420;background:#fff}
h1,h2,h3{color:#1f4d2e;line-height:1.25} table{border-collapse:collapse;margin:10px 0}
td,th{border:1px solid #cfc9bb;padding:4px 8px;vertical-align:top} img{max-width:100%;height:auto}
p{margin:0 0 .6em}
"""


def _page(body, css):
    return (f'<!DOCTYPE html><html><head><meta charset="utf-8"><style>{css}</style></head>'
            f"<body>{body}</body></html>")

# ------------------------------------------------------------------ readers

def read_xlsx(path):
    import openpyxl
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    sheets = []
    try:
        for ws in wb.worksheets:
            rows, total = [], 0
            for r in ws.iter_rows(values_only=True, max_col=MAX_COLS):
                total += 1
                if total <= MAX_ROWS:
                    rows.append(r)
            while rows and all(c in (None, "") for c in rows[-1]):
                rows.pop()
            sheets.append((ws.title, rows, max(total, len(rows))))
    finally:
        wb.close()
    return sheets


def read_xls(path):
    import xlrd
    book = xlrd.open_workbook(path, on_demand=True)
    sheets = []
    for sh in book.sheets():
        rows = []
        for i in range(min(sh.nrows, MAX_ROWS)):
            row = []
            for j in range(min(sh.ncols, MAX_COLS)):
                c = sh.cell(i, j)
                if c.ctype == xlrd.XL_CELL_DATE:
                    try:
                        row.append(xlrd.xldate.xldate_as_datetime(c.value, book.datemode))
                        continue
                    except Exception:
                        pass
                row.append(c.value)
            rows.append(row)
        sheets.append((sh.name, rows, sh.nrows))
    return sheets


def docx_html(path):
    import mammoth
    with open(path, "rb") as f:
        result = mammoth.convert_to_html(f)
    return result.value


def doc_text(path):
    """Rough text from an old binary .doc (Word 97-2003) without Office."""
    with open(path, "rb") as f:
        data = f.read(30_000_000)
    utf16 = re.findall(rb"(?:[\x20-\x7e\r\n\t]\x00){6,}", data)
    t16 = "\n".join(s.decode("utf-16le", "ignore") for s in utf16)
    ascii_ = re.findall(rb"[\x20-\x7e\r\n\t]{12,}", data)
    t8 = "\n".join(s.decode("cp1252", "ignore") for s in ascii_)
    text = t16 if len(t16) > len(t8) * 0.6 else t8
    junk = re.compile(r"(Microsoft Office Word|Normal\.dot|Times New Roman|Root Entry|WordDocument|SummaryInformation|"
                      r"DocumentSummaryInformation|CompObj|MSWordDoc|Word\.Document|_PID_|Default Paragraph Font|Table Normal|Liberation |WenQuanYi|FreeSans|Body Text|Header and Footer)")
    lines = [ln.strip() for ln in text.replace("\r", "\n").split("\n")]
    # keep sentence-like lines; drops font names, style names and other internals
    lines = [ln for ln in lines if (ln.count(" ") >= 2 or len(ln) >= 30) and not junk.search(ln)
             and sum(ch.isalpha() for ch in ln) >= len(ln) * 0.5]
    return "\n".join(lines)


def sheets_text(sheets):
    out = []
    for name, rows, _ in sheets:
        out.append(name)
        for r in rows:
            out.append(" ".join(_cell(c) for c in r if c not in (None, "")))
    return "\n".join(out)

# ------------------------------------------------------------------ LibreOffice (optional)

def find_soffice(configured=""):
    if configured.lower() in ("off", "none", "no", "false"):
        return None
    cands = [configured] if configured else []
    cands += [shutil.which("soffice"), shutil.which("soffice.exe"),
              r"C:\Program Files\LibreOffice\program\soffice.exe",
              r"C:\Program Files (x86)\LibreOffice\program\soffice.exe"]
    for c in cands:
        if c and os.path.isfile(c):
            return c
    return None


def to_pdf(soffice, src, out_pdf, timeout=120):
    """Convert with LibreOffice; returns True on success."""
    with tempfile.TemporaryDirectory() as tmp:
        profile = "file:///" + os.path.join(tmp, "profile").replace("\\", "/").lstrip("/")
        try:
            subprocess.run([soffice, f"-env:UserInstallation={profile}", "--headless", "--norestore",
                            "--convert-to", "pdf", "--outdir", tmp, src],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=timeout, check=False)
        except (OSError, subprocess.TimeoutExpired):
            return False
        pdfs = [f for f in os.listdir(tmp) if f.lower().endswith(".pdf")]
        if not pdfs:
            return False
        shutil.move(os.path.join(tmp, pdfs[0]), out_pdf)
        return True

# ------------------------------------------------------------------ public API

WORD = {"docx", "docm"}
EXCEL = {"xlsx", "xlsm", "xls"}
OFFICE_PDF = {"doc", "rtf", "ppt", "pps", "odt", "ods", "odp", "dotx", "dot"}


def html_preview(path, ext):
    """Return a full HTML page for the browser, or None if this type isn't handled here."""
    if ext in WORD:
        return _page(docx_html(path), DOC_CSS)
    if ext in ("xlsx", "xlsm"):
        return _page(_sheets_to_html(read_xlsx(path)), SHEET_CSS)
    if ext == "xls":
        return _page(_sheets_to_html(read_xls(path)), SHEET_CSS)
    if ext == "doc":
        t = doc_text(path)
        return _page("<pre style='white-space:pre-wrap;font:14px/1.6 Calibri,Arial'>" + html.escape(t) + "</pre>"
                     if t.strip() else "<p>No text could be read from this file. Use Download to open it.</p>", DOC_CSS)
    return None


def index_text(path, ext):
    """Extra text for the search index (Excel and old Word)."""
    if ext in ("xlsx", "xlsm"):
        return sheets_text(read_xlsx(path))
    if ext == "xls":
        return sheets_text(read_xls(path))
    if ext in ("doc", "ppt", "pps"):
        return doc_text(path)   # same text-run reader works for old PowerPoint
    if ext == "rtf":
        with open(path, "rb") as f:
            raw = f.read(20_000_000).decode("latin-1", "ignore")
        raw = re.sub(r"\\'([0-9a-f]{2})", lambda m: bytes.fromhex(m.group(1)).decode("cp1252", "ignore"), raw)
        raw = re.sub(r"\\[a-z]+-?\d* ?|[{}]", " ", raw)
        return re.sub(r"[ \t]+", " ", raw)
    if ext == "ods":
        import zipfile
        with zipfile.ZipFile(path) as z:
            return re.sub(r"<[^>]+>", " ", z.read("content.xml").decode("utf-8", "ignore"))
    return ""
