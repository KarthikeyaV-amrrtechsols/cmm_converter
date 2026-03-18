"""
Schema-Driven CMM Report Converter  v3  — Format-Agnostic
==========================================================
Architecture:

  Any file → [Normaliser] → NormDoc (rows + raw_text) → [Template] → JSON

The Normaliser converts every supported file format into the same
intermediate structure.  Templates only describe CONTENT layout (which
rows/columns hold which data), never file-format specifics.

This means:
  • The same template works for XLS, XLSX, CSV, PDF, TXT — if the
    content layout is the same.
  • Adding a new file format = add one normaliser function.
  • Adding a new report template = add one JSON config (no code).

Supported input formats (normalised to the same NormDoc):
  .xls  .xlsx  .csv  .pdf  .txt  .docx

Usage:
  python convert_to_json_v3.py <file1> [file2 ...]
  python convert_to_json_v3.py --all <folder> [--outdir <dir>]
  python convert_to_json_v3.py --template <id> <file>
  python convert_to_json_v3.py --list-templates

Dependencies:
  pip install xlrd openpyxl pdfplumber python-docx
"""

import sys, os, re, json, argparse

# Force UTF-8 output on Windows (prevents charmap codec errors)
if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if sys.stderr.encoding and sys.stderr.encoding.lower() != "utf-8":
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
from pathlib import Path
from datetime import datetime, date, time as dtime
from typing import Any

import os as _os
TEMPLATES_DIR = Path(_os.environ.get("CMM_TMPL_DIR", "")) if _os.environ.get("CMM_TMPL_DIR") else Path(__file__).parent / "templates"
SUPPORTED_EXTS   = {".xls", ".xlsx", ".csv", ".pdf", ".txt", ".docx"}

# ─────────────────────────────────────────────────────────────────
# NORMALISED DOCUMENT
# ─────────────────────────────────────────────────────────────────

class NormDoc:
    """
    Format-agnostic representation of a document.

    rows      : list of lists — every row is a list of cell values (str/float/None)
    raw_text  : full plain-text of the document (for line-based templates)
    lines     : raw_text split into lines (stripped)
    source    : original file path
    """
    def __init__(self, rows: list[list], raw_text: str, source: Path):
        self.rows     = rows
        self.raw_text = raw_text
        self.lines    = [ln.strip() for ln in raw_text.splitlines() if ln.strip()]
        self.source   = source

    def cell(self, row: int, col: int) -> Any:
        """Safe cell access — returns None if out of bounds."""
        if row >= len(self.rows): return None
        r = self.rows[row]
        if col >= len(r):        return None
        return r[col]

    def find_row(self, keyword: str, start=0) -> int:
        """Return index of first row containing keyword (case-insensitive), or -1."""
        kl = keyword.lower()
        for i in range(start, len(self.rows)):
            if any(kl in str(v).lower() for v in self.rows[i] if v is not None):
                return i
        return -1

    def find_line(self, keyword: str, start=0) -> int:
        """Return index of first line containing keyword (case-insensitive), or -1."""
        kl = keyword.lower()
        for i in range(start, len(self.lines)):
            if kl in self.lines[i].lower():
                return i
        return -1

    def text_contains(self, keyword: str, limit: int = 20) -> bool:
        """Check if keyword appears in the first `limit` lines."""
        kl = keyword.lower()
        for ln in self.lines[:limit]:
            if kl in ln.lower():
                return True
        return False


# ─────────────────────────────────────────────────────────────────
# NORMALISERS  (one per file format → NormDoc)
# ─────────────────────────────────────────────────────────────────

def _clean(v) -> Any:
    """Normalise a cell value to float, date-string, time-string, str, or None."""
    if v is None or v == "": return None
    if isinstance(v, float):  return v
    if isinstance(v, int):    return float(v)
    if isinstance(v, date) and not isinstance(v, datetime):
        return v.strftime("%Y-%m-%d")
    if isinstance(v, datetime): return v.strftime("%Y-%m-%d")
    if isinstance(v, dtime):    return v.strftime("%H:%M:%S")
    s = str(v).strip()
    if not s: return None
    try:    return float(s.replace(",", "."))
    except: return s


def norm_xls(path: Path) -> NormDoc:
    import xlrd
    wb = xlrd.open_workbook(str(path))
    all_rows = []
    text_parts = []
    for sheet in wb.sheets():
        for r in range(sheet.nrows):
            raw = sheet.row_values(r)
            types = [sheet.cell_type(r, c) for c in range(sheet.ncols)]
            row = []
            for v, t in zip(raw, types):
                if t == 3 and v:          # XL_CELL_DATE
                    if 0 < v < 1:         # pure time fraction
                        ts = int(round(v * 86400))
                        h, rem = divmod(ts, 3600); mn, sc = divmod(rem, 60)
                        row.append(dtime(h, mn, sc).strftime("%H:%M:%S"))
                    else:
                        row.append(xlrd.xldate_as_datetime(v, wb.datemode).strftime("%Y-%m-%d"))
                else:
                    row.append(_clean(v))
            all_rows.append(row)
            text_parts.append("  ".join(str(c) for c in row if c is not None))
    return NormDoc(all_rows, "\n".join(text_parts), path)


def norm_xlsx(path: Path) -> NormDoc:
    import openpyxl
    wb = openpyxl.load_workbook(str(path), data_only=True)
    all_rows = []
    text_parts = []
    for sn in wb.sheetnames:
        ws = wb[sn]
        for row in ws.iter_rows(values_only=True):
            r = [_clean(v) for v in row]
            all_rows.append(r)
            text_parts.append("  ".join(str(c) for c in r if c is not None))
    return NormDoc(all_rows, "\n".join(text_parts), path)


def norm_csv(path: Path) -> NormDoc:
    with open(path, encoding="utf-8", errors="replace") as f:
        raw = f.read()
    lines = raw.splitlines()
    rows = []
    for ln in lines:
        if "," in ln:
            rows.append([_clean(c.strip()) for c in ln.split(",")])
        else:
            rows.append([_clean(ln.strip())] if ln.strip() else [None])
    return NormDoc(rows, raw, path)


def norm_pdf(path: Path) -> NormDoc:
    import pdfplumber
    all_rows   = []
    text_parts = []
    with pdfplumber.open(str(path)) as pdf:
        for page in pdf.pages:
            # 1. Try table extraction (gives clean rows for tabular PDFs)
            tables = page.extract_tables() or []
            for table in tables:
                for row in (table or []):
                    if row and any(c for c in row if c):
                        r = [_clean(c) for c in row]
                        all_rows.append(r)
                        text_parts.append("  ".join(str(c) for c in r if c is not None))

            # 2. Always also capture plain text lines (for block-format PDFs)
            text = page.extract_text() or ""
            text_parts.append(text)

    # If table extraction found nothing useful, fall back to line-by-line rows
    if len(all_rows) < 3:
        all_rows = []
        with pdfplumber.open(str(path)) as pdf:
            for page in pdf.pages:
                for ln in (page.extract_text() or "").splitlines():
                    s = ln.strip()
                    if s:
                        # split on 2+ spaces (common in fixed-width PDFs)
                        parts = re.split(r"\s{2,}", s)
                        all_rows.append([_clean(p) for p in parts])

    full_text = "\n".join(text_parts)
    return NormDoc(all_rows, full_text, path)


def norm_txt(path: Path) -> NormDoc:
    raw = path.read_text(encoding="utf-8", errors="replace")
    rows = []
    for ln in raw.splitlines():
        s = ln.strip()
        if not s:
            rows.append([None]); continue
        parts = re.split(r"\s{2,}|\t", s)
        rows.append([_clean(p) for p in parts])
    return NormDoc(rows, raw, path)


def norm_docx(path: Path) -> NormDoc:
    from docx import Document
    doc = Document(str(path))
    rows = []
    text_parts = []
    # paragraphs → single-cell rows
    for para in doc.paragraphs:
        s = para.text.strip()
        if s:
            rows.append([s])
            text_parts.append(s)
    # tables → multi-cell rows
    for table in doc.tables:
        for row in table.rows:
            r = [_clean(c.text.strip()) for c in row.cells]
            rows.append(r)
            text_parts.append("  ".join(str(c) for c in r if c))
    return NormDoc(rows, "\n".join(text_parts), path)


NORMALISERS = {
    ".xls":  norm_xls,
    ".xlsx": norm_xlsx,
    ".csv":  norm_csv,
    ".pdf":  norm_pdf,
    ".txt":  norm_txt,
    ".docx": norm_docx,
}

def normalise(path: Path) -> NormDoc:
    ext = path.suffix.lower()
    fn  = NORMALISERS.get(ext)
    if fn is None:
        raise ValueError(f"Unsupported format: {ext}. Supported: {list(NORMALISERS)}")
    return fn(path)


# ─────────────────────────────────────────────────────────────────
# UTILITIES
# ─────────────────────────────────────────────────────────────────

def load_template(tid: str) -> dict:
    p = TEMPLATES_DIR / f"{tid}.json"
    if not p.exists():
        raise FileNotFoundError(f"Template not found: {p}")
    return json.loads(p.read_text())

def load_all_templates() -> list[dict]:
    return [json.loads(p.read_text()) for p in sorted(TEMPLATES_DIR.glob("*.json"))]

def safe_float(v):
    if v is None:             return None
    if isinstance(v, float):  return v
    s = str(v).strip().replace(",", ".")
    try:    return float(s)
    except: return s if s else None

def compute_status(actual, nominal, lo_tol, hi_tol, deviation=None):
    """Core PASS/FAIL logic — always works on normalised float values."""
    dev = deviation if deviation is not None else (
        (actual - nominal) if isinstance(actual, float) and isinstance(nominal, float) else None
    )
    if not isinstance(dev, float): return "NO_DATA"
    if isinstance(lo_tol, float) and isinstance(hi_tol, float):
        lo, hi = min(lo_tol, hi_tol), max(lo_tol, hi_tol)
        return "PASS" if lo <= dev <= hi else "FAIL"
    if isinstance(hi_tol, float):
        return "PASS" if dev <= hi_tol else "FAIL"
    return "NO_DATA"


def resolve_status(rec: dict, tmpl: dict) -> str:
    """
    Compute PASS/FAIL/NO_DATA for a measurement record using the
    tol_columns mapping defined in the template JSON.

    The mapping translates standard names to the actual field names
    used in this template's output records:

        tol_columns = {
            "actual":    "<field name in rec>",
            "nominal":   "<field name in rec>",
            "upper_tol": "<field name in rec>",
            "lower_tol": "<field name in rec>",
            "deviation": "<field name in rec>"   (optional)
        }

    Falls back to a list of common aliases if tol_columns is absent,
    so old templates without the mapping still work.
    """
    col = tmpl.get("tol_columns", {})

    def get(standard_name: str, *fallback_aliases):
        # 1. Try the explicit mapping from the template
        mapped = col.get(standard_name)
        if mapped and rec.get(mapped) is not None:
            return safe_float(rec[mapped])
        # 2. Try the standard name itself
        v = rec.get(standard_name)
        if v is not None:
            return safe_float(v)
        # 3. Try common aliases
        for alias in fallback_aliases:
            v = rec.get(alias)
            if v is not None:
                return safe_float(v)
        return None

    actual   = get("actual",    "Actual",   "ACTUAL",  "A")
    nominal  = get("nominal",   "Nominal",  "NOMINAL", "N")
    upper    = get("upper_tol", "Upper Tol","UpperTol","hi_tol","pos_tol","UT/T","HI-TOL")
    lower    = get("lower_tol", "Lower Tol","LowerTol","lo_tol","neg_tol","LT",  "LO-TOL")
    deviation= get("deviation", "Deviation","DEVIATION","diff","Diff","D/B","DEV")

    return compute_status(actual, nominal, lower, upper, deviation)


# ─────────────────────────────────────────────────────────────────
# TEMPLATE AUTO-DETECTION  (content-based, format-agnostic)
# ─────────────────────────────────────────────────────────────────

def detect_template(doc: NormDoc, templates: list[dict]) -> dict | None:
    """
    Match doc against templates purely by content keywords.
    File extension is NOT used — the same template can match any format.
    """
    for tmpl in templates:
        det     = tmpl.get("detection", {})
        keyword = det.get("keyword", "")
        limit   = det.get("search_lines", 10)
        if keyword and doc.text_contains(keyword, limit=limit):
            return tmpl
    return None


# ─────────────────────────────────────────────────────────────────
# PARSERS  — all operate on NormDoc (format-agnostic)
# ─────────────────────────────────────────────────────────────────

# ── calypso_excel ────────────────────────────────────────────────
def parse_calypso(doc: NormDoc, tmpl: dict) -> dict:
    meta_cfg = tmpl["metadata"]
    meas_cfg = tmpl["measurements"]

    # Metadata — fixed row/col positions in the normalised grid
    meta = {}
    for key, cfg in meta_cfg.items():
        v = doc.cell(cfg["row"], cfg["col"])
        if v is None: continue
        meta[key] = str(v).strip()

    # Measurements — find "Characteristic" header row then read below it
    hdr_idx = doc.find_row(meas_cfg["header_keyword"])
    measurements = []
    if hdr_idx >= 0:
        headers = [str(v).strip() if v is not None else f"col_{j}"
                   for j, v in enumerate(doc.rows[hdr_idx])]
        for row in doc.rows[hdr_idx + 1:]:
            if not any(v is not None for v in row): continue
            rec = {}
            for h, v in zip(headers, row):
                rec[h] = str(v).strip() if h == "Characteristic" else safe_float(v)
            rec["status"] = resolve_status(rec, tmpl)
            measurements.append(rec)

    return {"source_file": doc.source.name, "template": tmpl["template_id"],
            "metadata": meta, "measurements": measurements}


# ── gs_engg_xlsx ─────────────────────────────────────────────────
def parse_gs_engg(doc: NormDoc, tmpl: dict) -> dict:
    MEAS_HDRS = {"name", "label", "charact.", "nominal", "actual", "actual "}
    meta = {}
    for row in doc.rows[:15]:
        if len(row) > 3 and row[3] is not None:
            s = str(row[3]).strip()
            if s.endswith(":"):
                key = s.rstrip(":").strip()
                for ci in range(4, len(row)):
                    if row[ci] is not None:
                        val = str(row[ci]).strip()
                        if not val.endswith(":"):
                            meta[key] = val
                        break

    measurements = []
    cur_hdr = None
    for row in doc.rows:
        cells = [str(v).strip().lower() if v is not None else "" for v in row]
        if any(h in cells for h in MEAS_HDRS) and "name" in cells:
            cur_hdr = [str(v).strip() if v is not None else None for v in row]
            continue
        if cur_hdr and any(v is not None for v in row):
            rec = {}
            for h, v in zip(cur_hdr, row):
                if h is None: continue
                rec[h] = safe_float(v) if isinstance(v, float) else (
                    str(v).strip() if v is not None else None)
            if any(rec.values()):
                rec["status"] = resolve_status(rec, tmpl)
                measurements.append(rec)

    return {"source_file": doc.source.name, "template": tmpl["template_id"],
            "metadata": meta, "measurements": measurements}


# ── equator_csv ──────────────────────────────────────────────────
_GRAPHIC_RE = re.compile(r"^[\*\+\-\>]+$")

def parse_equator(doc: NormDoc, tmpl: dict) -> dict:
    meas_cfg  = tmpl["measurements"]
    DATA_STARTS = {s.lower() for s in meas_cfg["data_line_starts"]}
    CTX_PFX     = [p.lower() for p in meas_cfg["context_prefixes"]]

    # Metadata from top lines
    meta = {
        "report_title": doc.lines[0] if doc.lines else "",
        "report_date":  doc.lines[1] if len(doc.lines) > 1 else "",
        "units":        str(doc.rows[2][0]).strip() if len(doc.rows) > 2 and doc.rows[2] else "",
    }
    prefix_map = {
        "Part Serial No:":  "Part Serial No",
        "Company Name  :":  "Company Name",
        "Company Name :":   "Company Name",
        "Product Name :":   "Product Name",
        "Product Name:":    "Product Name",
    }
    for ln in doc.lines[:25]:
        for prefix, key in prefix_map.items():
            if ln.startswith(prefix):
                meta[key] = ln[len(prefix):].strip()

    measurements = []
    cur_name = cur_obj = None

    for row in doc.rows:
        # flatten row to a single string for line-based parsing
        s = ",".join(str(v) if v is not None else "" for v in row).strip().strip(",")
        if not s: cur_name = cur_obj = None; continue

        sl = s.lower()
        if any(sl.startswith(p) for p in CTX_PFX):
            cur_obj = s.split(":", 1)[1].strip(); continue

        parts = s.split(",")
        first = parts[0].strip().lower()
        if first in DATA_STARTS:
            # strip (M=, value) tokens
            clean = []
            i = 1
            while i < len(parts):
                tok = parts[i].strip()
                if tok.startswith("(M="):
                    i += 2; continue
                clean.append(tok)
                i += 1
            # type-based assignment
            num_slots = ["actual", "nominal", "lo_tol", "hi_tol", "deviation"]
            rec = {"characteristic": cur_name, "object": cur_obj,
                   "type": parts[0].strip(), "graphic": None, "error": None}
            ni = 0; after_gfx = False
            for tok in clean:
                if not tok: continue
                fv = safe_float(tok)
                if isinstance(fv, float):
                    if not after_gfx and ni < len(num_slots):
                        rec[num_slots[ni]] = fv; ni += 1
                    elif after_gfx:
                        rec["error"] = fv
                elif _GRAPHIC_RE.match(tok):
                    rec["graphic"] = tok; after_gfx = True
            rec["status"] = resolve_status(rec, tmpl)
            measurements.append(rec); continue

        if "," not in s and s:
            cur_name = s; cur_obj = None

    return {"source_file": doc.source.name, "template": tmpl["template_id"],
            "metadata": meta, "measurements": measurements}


# ── zeiss_calypso_pdf ────────────────────────────────────────────
_CAL_ROW_RE = re.compile(
    r"^(.+?)\s+(Flat|Y\b|Z\b|X\b|CartDist|Length|Width|PosRec|Po2d|D\b|Cyl|Ang|Par|Run)\s+"
    r"(-?\d+\.\d+)\s*(-?\d+\.\d+)?\s*(-?\d+\.\d+)?\s*(-?\d+\.\d+)?\s*(-?\d+\.\d+)?"
)
_DATE_PAT = re.compile(
    r"(January|February|March|April|May|June|July|August|September|"
    r"October|November|December)\s+\d{1,2},\s+\d{4}"
)
_TIME_PAT = re.compile(r"\d{1,2}:\d{2}:\d{2}\s*(?:am|pm)", re.I)
_PN_PAT   = re.compile(r"^\d{8,}$")

def parse_zeiss_calypso(doc: NormDoc, tmpl: dict) -> dict:
    lines = doc.lines
    meta  = {}
    if len(lines) > 2:
        m = _DATE_PAT.search(lines[2])
        if m:
            meta["date"]      = m.group(0)
            meta["plan_name"] = lines[2][:m.start()].strip()
        else:
            meta["plan_name"] = lines[2].strip()
    if len(lines) > 4:
        m = _TIME_PAT.search(lines[4])
        if m:
            meta["drawing_no"] = lines[4][:m.start()].strip()
            rest  = lines[4][m.start():].strip().split(None, 2)
            meta["time"]  = " ".join(rest[:2]) if len(rest) >= 2 else rest[0]
            meta["order"] = rest[2].strip()    if len(rest) >= 3 else ""
    if len(lines) > 6:
        tokens = lines[6].split()
        pn     = [t for t in tokens if _PN_PAT.match(t)]
        rest   = [t for t in tokens if not _PN_PAT.match(t)]
        if rest:            meta["operator"]    = rest[0]
        if len(rest) > 1:   meta["cmm"]         = rest[1]
        if pn:              meta["part_number"] = pn[0]

    measurements = []
    for ln in lines:
        if ln.startswith("Name") and "Aktual" in ln: continue
        m = _CAL_ROW_RE.match(ln)
        if m:
            name, id_, actual, nominal, pos_tol, neg_tol, diff = m.groups()
            rec = {"characteristic": name.strip(), "id": id_.strip(),
                   "actual": safe_float(actual), "nominal": safe_float(nominal),
                   "pos_tol": safe_float(pos_tol), "neg_tol": safe_float(neg_tol),
                   "diff": safe_float(diff)}
            rec["status"] = resolve_status(rec, tmpl)
            measurements.append(rec)

    return {"source_file": doc.source.name, "template": tmpl["template_id"],
            "metadata": meta, "measurements": measurements}


# ── marathwada_mac_pdf ───────────────────────────────────────────
_MAC_TYPES = [
    "Surface profile tolerance", "Position of axis",
    "Flatness", "Diameter", "Distance", "Position",
    "Parallelism", "Perpendicularity", "Roundness",
    "Cylindricity", "Angularity", "Runout", "Profile",
]
_MAC_ROW_RE = re.compile(
    r"^([\w.\-\+\s/]+?)\s+(.+?)\s+(-?\d+\.\d+)\s+(-?\d+\.\d+)\s+"
    r"(-?\d+\.\d+)\s+(-?\d+\.\d+)\s+(-?\d+\.\d+)(?:\s+(-?\d+\.\d+))?"
)

def _split_elem(raw: str):
    for t in _MAC_TYPES:
        idx = raw.find(t)
        if idx > 0:
            return raw[:idx].strip(), t
    return raw.strip(), ""

def parse_marathwada(doc: NormDoc, tmpl: dict) -> dict:
    meta = {}
    measurements = []
    in_table = False

    lines = doc.lines
    for i, ln in enumerate(lines):
        # date
        dm = re.search(r"Date\s+(\d{2}\.\d{2}\.\d{4}\s+\d{2}:\d{2})", ln)
        if dm: meta["date"] = dm.group(1)

        # part info
        if "PART NAME" in ln and "PART NO." in ln and i + 1 < len(lines):
            info = lines[i + 1]
            m_pn = re.search(r'\d{9,}', info)
            if m_pn:
                raw_d = m_pn.group(0)
                meta["part_no"]        = raw_d[-11:] if len(raw_d) >= 11 else raw_d
                meta["part_name"]      = info[:m_pn.start()].rstrip('0123456789').strip().rstrip('_')
                meta["drawing_order"]  = info[m_pn.end():].strip()

        # inspector
        if ln == "INSPECTOR" and i + 1 < len(lines):
            meta["inspector"] = lines[i + 1]

        # table header
        if ln.startswith("B No") and "Element name" in ln:
            in_table = True; continue
        if ln.startswith("- Page"):
            in_table = False; continue

        if in_table:
            m = _MAC_ROW_RE.match(ln)
            if m:
                b_no, elem_raw, actual, nominal, upper_tol, lower_tol, deviation, oversize = m.groups()
                label, mtype = _split_elem(elem_raw)
                rec = {"b_no": b_no.strip(), "label": label, "type": mtype,
                       "actual": safe_float(actual), "nominal": safe_float(nominal),
                       "upper_tol": safe_float(upper_tol), "lower_tol": safe_float(lower_tol),
                       "deviation": safe_float(deviation), "oversize": safe_float(oversize)}
                rec["status"] = resolve_status(rec, tmpl)
                measurements.append(rec)
            elif "B No" in ln and "Element" in ln:
                in_table = True

    return {"source_file": doc.source.name, "template": tmpl["template_id"],
            "metadata": meta, "measurements": measurements}


# ── cast4_cmm_pdf ────────────────────────────────────────────────
_CAST4_META = {
    "Customer Name:": "customer_name", "Date:":         "date",
    "Part Name:":     "part_name",     "Time:":         "time",
    "Part No:":       "part_no",       "REV NO:":       "rev_no",
    "Inspected By:":  "inspected_by",  "Sr No. :":      "sr_no",
}
_CAST4_DATA_RE = re.compile(
    r"^(Dst|Dia|F|Wid|Len)\s+(-?\d+\.\d+)\s*(-?\d+\.\d+)?\s*(-?\d+\.\d+)?"
    r"\s*(-?\d+\.\d+)?\s*(-?\d+\.\d+)?\s*(-?\d+\.\d+)?"
)
_CAST4_LABEL_RE = re.compile(r"^([A-Z][A-Z0-9_]+.*?)\s*\[(.+?)\]")
_CAST4_COL_MAP  = {
    "Dst": ["actual","nominal","deviation","lower_tol","upper_tol","oot"],
    "Dia": ["actual","nominal","deviation","lower_tol","upper_tol","oot"],
    "F":   ["actual","upper_tol"],
    "Wid": ["actual","nominal","deviation","lower_tol","upper_tol","oot"],
    "Len": ["actual","nominal","deviation","lower_tol","upper_tol","oot"],
}

def parse_cast4(doc: NormDoc, tmpl: dict) -> dict:
    meta = {}
    measurements = []
    cur_label = None
    meta_done = False

    for ln in doc.lines:
        if not meta_done:
            for prefix, key in _CAST4_META.items():
                if prefix in ln:
                    after = ln.split(prefix, 1)[1].strip()
                    # trim at next key
                    nxt = len(after)
                    for op in _CAST4_META:
                        if op != prefix and op in after:
                            nxt = min(nxt, after.index(op))
                    meta[key] = after[:nxt].strip()
            if "Sr No. :" in ln:
                meta_done = True

        if re.match(r"^A\s+N\s+D\s*/\s*B", ln): continue

        m = _CAST4_LABEL_RE.match(ln)
        if m:
            cur_label = m.group(1).strip()
            continue

        dm = _CAST4_DATA_RE.match(ln)
        if dm:
            dtype = dm.group(1)
            vals  = [safe_float(x) for x in dm.groups()[1:]]
            cols  = _CAST4_COL_MAP.get(dtype, ["actual","nominal","deviation","lower_tol","upper_tol","oot"])
            rec   = {"characteristic": cur_label, "type": dtype}
            for col, val in zip(cols, vals):
                if val is not None: rec[col] = val
            rec["status"] = resolve_status(rec, tmpl)
            measurements.append(rec)

    return {"source_file": doc.source.name, "template": tmpl["template_id"],
            "metadata": meta, "measurements": measurements}


# ─────────────────────────────────────────────────────────────────
# PARSER REGISTRY
# ─────────────────────────────────────────────────────────────────

PARSERS = {
    "calypso_excel":      parse_calypso,
    "gs_engg_xlsx":       parse_gs_engg,
    "equator_csv":        parse_equator,
    "zeiss_calypso_pdf":  parse_zeiss_calypso,
    "marathwada_mac_pdf": parse_marathwada,
    "cast4_cmm_pdf":      parse_cast4,
}


# ─────────────────────────────────────────────────────────────────
# MAIN CONVERTER
# ─────────────────────────────────────────────────────────────────

def convert_file(filepath: Path, outdir: Path | None = None,
                 force_template: str | None = None) -> Path:
    # Step 1 — normalise (format → NormDoc)
    doc = normalise(filepath)

    # Step 2 — detect template (content-based, not format-based)
    if force_template:
        tmpl = load_template(force_template)
    else:
        tmpl = detect_template(doc, load_all_templates())
        if tmpl is None:
            raise ValueError(
                f"Could not detect template for '{filepath.name}'. "
                f"Use --template to specify one. Run --list-templates to see options."
            )

    # Step 3 — parse
    parser = PARSERS.get(tmpl["template_id"])
    if parser is None:
        raise ValueError(f"No parser registered for template '{tmpl['template_id']}'")
    data = parser(doc, tmpl)

    # Step 4 — write JSON
    dest = (outdir or filepath.parent) / (filepath.stem + ".json")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with open(dest, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False, default=str)
    return dest


# ─────────────────────────────────────────────────────────────────
# CLI
# ─────────────────────────────────────────────────────────────────

def main():
    ap = argparse.ArgumentParser(
        description="Format-agnostic CMM report → JSON converter (v3)",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__
    )
    ap.add_argument("files", nargs="*")
    ap.add_argument("--all",      metavar="FOLDER")
    ap.add_argument("--outdir",   metavar="DIR")
    ap.add_argument("--template", metavar="ID")
    ap.add_argument("--list-templates", action="store_true")
    args = ap.parse_args()

    if args.list_templates:
        print("\nRegistered templates:")
        for t in load_all_templates():
            print(f"  {t['template_id']:<25}  {t.get('description','')[:80]}")
        print()
        return

    outdir = Path(args.outdir) if args.outdir else None
    files  = []
    if args.all:
        for ext in SUPPORTED_EXTS:
            files.extend(Path(args.all).glob(f"*{ext}"))
            files.extend(Path(args.all).glob(f"*{ext.upper()}"))
    files += [Path(f) for f in args.files]

    if not files:
        ap.print_help(); sys.exit(1)

    ok = fail = 0
    for fp in files:
        if not fp.exists():
            print(f"[SKIP]  {fp}"); continue
        try:
            dest = convert_file(fp, outdir, args.template)
            print(f"[OK]    {fp.name}  ->  {dest.name}")
            ok += 1
        except Exception as e:
            print(f"[ERROR] {fp.name}  —  {e}")
            fail += 1

    print(f"\n{ok} converted, {fail} failed.")


if __name__ == "__main__":
    main()
