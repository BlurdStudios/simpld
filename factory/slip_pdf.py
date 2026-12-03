"""A4 packing-slip printing. Matches the old paper slip (see floor photos).

Layout (portrait A4):
  PACKING SLIP (centered)
  Jobno: X   C.Name.: Y   DATE:        (DATE stays blank — handwritten on paper)
  Job Name: ...   No of Pieces: N | blank row (job snapshot only, never invented)
  Reels section: one row per recorded reel.
  Boxes section: one row per EVERY carton.
  Separate reel totals, box totals and legacy box totals on the last page.
  Page Nos.: 1 \\2  (bottom right, old format with backslash)

One paint routine draws to any QPainter: the same code prints to a normal
office printer (QPrintDialog), saves a PDF (QPrinter PdfFormat — used for
local testing without a printer), and renders the on-screen preview images.
~40 rows per page like the old slips. Stdlib + PySide6 only.
"""
from __future__ import annotations
import os

from factory.db import get_conn, fmt_date_ddmmyy, bare_carton_no, floor_box_no  # noqa: F401  (date fmt kept for parity)

ROWS_PER_PAGE = 40  # historic approx. capacity; paginate() now fits by height.

# ---------- printable geometry (millimetres, dpi-independent) ----------
# A4 210x297 with 14mm margins -> printable 182 x 269.
PRINTABLE_W_MM = 210.0 - 2 * 14.0
PRINTABLE_H_MM = 297.0 - 2 * 14.0
TOP_H_MM = 12.0 + 6.0 + 6.0 + 8.0  # title + job/customer + job name + wrappers
RH_MM = 5.3  # one body row
SECTION_H_MM = 2 * RH_MM  # section bar + column header
FOOTER_RESERVE_MM = 12.0  # footer line lives in the bottom 8mm + gap
TOTALS_GAP_MM = 3.0
TOTALS_LINE_MM = 6.0
TOTALS_LINES = 3  # header and two count rows
# Order packing summary totals: grand totals + batches (2 lines).
ORDER_TOTALS_LINES = 2
_BODY_USABLE_MM = PRINTABLE_H_MM - TOP_H_MM - FOOTER_RESERVE_MM

# Table column fractions of the printable width. Must sum to 1.0.
COL_FR = [0.30, 0.15, 0.13, 0.12, 0.30]

# Packing-slip tables carry a batch-code column (6 columns): the day
# report keeps the 5-column COL_FR above.
SLIP_COL_FR = [0.11, 0.27, 0.14, 0.12, 0.12, 0.24]

# Order packing summary (7 columns, mirrors the old slip + Code + Rolls).
ORDER_COL_FR = [0.10, 0.10, 0.22, 0.10, 0.16, 0.14, 0.18]


def _row_kind(r: dict) -> str:
    return r.get("kind", "Box" if r.get("weight_only") else "Reel")


def batch_totals(rows: list[dict]) -> list[dict]:
    """Per-batch subtotals in first-seen order: how much came from each
    job code (12DEC vs 14DEC stock).

    Job-slip rows carry kind (Reel/Box); order-summary rows are all Box.
    Returns [{label, job_code, reels, boxes, rolls, gross, net}]: reels
    counts reel rows, boxes counts box rows, rolls sums box num_reels.
    """
    groups: dict[str, dict] = {}
    for r in rows:
        try:
            code = str(r.get("job_code") or "").strip().upper()
        except Exception:
            code = ""
        key = code or f"J:{r.get('box_job_no') or r.get('job_no') or '?'}"
        g = groups.get(key)
        if g is None:
            g = {"label": code or key, "job_code": code, "reels": 0,
                 "boxes": 0, "rolls": 0, "gross": 0.0, "net": 0.0}
            groups[key] = g
        if _row_kind(r) == "Reel":
            g["reels"] += 1
        else:
            g["boxes"] += 1
            try:
                g["rolls"] += int(r.get("num_reels") or 0)
            except (TypeError, ValueError):
                pass
        try:
            g["gross"] = round(g["gross"] + float(r.get("gross") or 0), 3)
            g["net"] = round(g["net"] + float(r.get("net") or 0), 3)
        except (TypeError, ValueError):
            pass
    return list(groups.values())


def job_batch_line(slip: dict) -> str:
    """One-line batch summary for the job slip: rolls weighed + boxes
    packed per code. Paint ellipsizes when many batches share a job."""
    parts = []
    for b in slip.get("batches") or []:
        parts.append(f"{b.get('label') or '?'}"
                     f" ({int(b.get('reels') or 0)} reels"
                     f" · {int(b.get('boxes') or 0)} boxes)")
    return "Batches: " + ("; ".join(parts) if parts else "—")


def order_batch_line(summary: dict) -> str:
    """One-line batch summary for the order packing summary: boxes,
    rolls inside and net weight per code."""
    parts = []
    for b in summary.get("batches") or []:
        parts.append(f"{b.get('label') or '?'}"
                     f" ({int(b.get('boxes') or 0)} boxes"
                     f" · {int(b.get('rolls') or 0)} rolls"
                     f" · {float(b.get('net') or 0):.3f} Kg)")
    return "Batches: " + ("; ".join(parts) if parts else "—")


def totals_height_mm() -> float:
    return TOTALS_GAP_MM + TOTALS_LINES * TOTALS_LINE_MM


def _body_height_mm(page_rows: list[dict], start_sec: str | None = None) -> float:
    """Body height (section headers + rows) for the given rows in order."""
    used = 0.0
    cur_sec = start_sec
    for r in page_rows:
        kind = _row_kind(r)
        if kind != cur_sec:
            used += SECTION_H_MM
            cur_sec = kind
        used += RH_MM
    return used


def _is_section_end(slip: dict, page_rows: list[dict], kind: str) -> bool:
    section_rows = [r for r in slip.get("rows", []) if _row_kind(r) == kind]
    if not section_rows:
        return False
    kind_rows = [r for r in page_rows if _row_kind(r) == kind]
    if not kind_rows:
        return False
    last_sec = section_rows[-1]
    return kind_rows[-1] is last_sec or kind_rows[-1] == last_sec


def page_fits_mm(slip: dict, page_rows: list[dict], is_last: bool) -> bool:
    """Numeric fit check: body (+ section total rows + totals on the last
    page) stays above the reserved footer area. Tests assert this for every
    paginated page."""
    used = _body_height_mm(page_rows)
    for kind in ("Reel", "Box"):
        if _is_section_end(slip, page_rows, kind):
            used += RH_MM
    if is_last:
        used += totals_height_mm()
    return used <= _BODY_USABLE_MM + 1e-9


def _roll_label(reel: dict, job_no) -> str:
    """Reel identity for display: the same number the roll sticker shows.

    Stickers print the per-product sequence (prod_seq); the slip must match
    them. The global monthly roll_no is shared by every job, so showing it
    made slips start at 2/3 and skip numbers taken by other jobs.
    """
    for key in ("prod_seq", "roll_no"):
        try:
            return str(int(reel.get(key)))
        except (TypeError, ValueError):
            continue
    return str(reel.get("roll_no") or "").strip()


def get_slip(job_id: int, path: str | None = None) -> dict:
    """Assemble full-evidence slip data. Read-only. Raises ValueError for unknown job.

    Every recorded reel appears once (from the reels table) with a
    month-qualified identity (roll_code when stored, else period + roll
    number). Every carton appears as a box row: independent weighed boxes
    and legacy reel-linked cartons are flagged via the factual
    carton_items membership — nothing inferred, nothing renumbered, no
    data modified. Box weights never merge into reel weights: reel totals
    come from the reels table once; the independent-box total and the
    legacy aggregate (stored carton weights) are reported separately and
    clearly distinct.
    Snapshot records only: identities/weights/roll/carton numbers come
    straight from the DB; nothing is invented. Pieces show only the
    job's snapshot value, else the row stays blank.
    """
    c = get_conn(path)
    try:
        job = c.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
        if not job:
            raise ValueError("Job not found")
        job = dict(job)
        reels = [dict(r) for r in c.execute(
            "SELECT * FROM reels WHERE job_id=? ORDER BY roll_no", (job_id,)).fetchall()]
        cartons = [dict(r) for r in c.execute(
            "SELECT * FROM cartons WHERE job_id=? ORDER BY bundle_no", (job_id,)).fetchall()]
        # Factual legacy links only (what carton_items actually stores).
        # Labels are month-qualified so a bare roll_no is never displayed
        # alone. No membership is inferred: only stored rows are read.
        reel_to_carton: dict[int, str] = {}
        carton_to_rolls: dict[int, list[int]] = {}
        carton_to_labels: dict[int, list[str]] = {}
        for ci in c.execute(
                "SELECT ci.reel_id, ci.carton_id, ct.carton_no, ct.prod_seq AS box_seq,"
                " r.roll_no, r.prod_seq, r.roll_period, r.roll_code"
                " FROM carton_items ci JOIN cartons ct ON ct.id=ci.carton_id"
                " JOIN reels r ON r.id=ci.reel_id WHERE ct.job_id=?",
                (job_id,)).fetchall():
            reel_to_carton[int(ci["reel_id"])] = (
                str(ci["box_seq"]) if ci["box_seq"] is not None else ci["carton_no"])
            carton_to_rolls.setdefault(int(ci["carton_id"]), []).append(
                int(ci["prod_seq"] if ci["prod_seq"] is not None else ci["roll_no"]))
            carton_to_labels.setdefault(int(ci["carton_id"]), []).append(
                _roll_label(dict(ci), job["job_no"]))
        for v in carton_to_rolls.values():
            v.sort()
    finally:
        c.close()

    reel_rows: list[dict] = []
    custs = set()
    code = str(job.get("job_code") or "").strip().upper()
    for r in reels:
        cust = (r.get("customer", "") or "").strip().upper()
        if cust:
            custs.add(cust)
        reel_rows.append({
            "kind": "Reel",
            "roll_no": int(r["roll_no"]),
            "roll_period": (r.get("roll_period") or ""),
            "roll_code": (r.get("roll_code") or ""),
            "roll_label": _roll_label(r, job["job_no"]),
            "job_no": job["job_no"],
            "job_code": code,
            "num_reels": 1,
            "weight_only": False,
            "gross": round(float(r["gross"]), 3),
            "core": round(float(r["core"]), 3),
            "net": round(float(r["net"]), 3),
            "status": r.get("status", ""),
            "carton_no": reel_to_carton.get(int(r["id"]), ""),
        })

    # Every carton appears as a box row. Independent weighed boxes link no
    # reels; legacy reel-linked cartons keep their factual carton_items
    # membership (rolls + stored weight shown, never re-added to reels).
    box_rows: list[dict] = []
    legacy_linked: list[dict] = []
    for ct in cartons:
        cust = (ct.get("customer", "") or "").strip().upper()
        if cust:
            custs.add(cust)
        linked_roll_nos = carton_to_rolls.get(int(ct["id"]), [])
        linked = bool(linked_roll_nos) or int(ct.get("num_reels") or 0) != 0
        stored_gross = round(float(ct["total_gross"]), 3)
        row = {
            "kind": "Box",
            "carton_no": ct["carton_no"],
            "box_no": floor_box_no(ct),
            "bundle_no": int(ct["bundle_no"]),
            "box_period": (ct.get("box_period") or ""),
            "job_no": job["job_no"],
            "job_code": code,
            "num_reels": int(ct.get("num_reels") or 0),
            "weight_only": not linked,
            "linked": linked,
            "rolls": ",".join(str(n) for n in linked_roll_nos),
            "roll_refs": ", ".join(carton_to_labels.get(int(ct["id"]), [])),
            "gross": stored_gross,
            "core": 0.0,
            "net": 0.0,
            "status": ct.get("status", ""),
            "note": ("legacy reel-linked box" if linked
                     else "independent weighed box"),
        }
        box_rows.append(row)
        if linked:
            legacy_linked.append({
                "carton_no": ct["carton_no"],
                "bundle_no": int(ct["bundle_no"]),
                "rolls": ",".join(str(n) for n in linked_roll_nos),
                "roll_refs": ", ".join(carton_to_labels.get(int(ct["id"]), [])),
                "gross": stored_gross,
            })

    # Totals stay separate and are never mixed: reels counted once from the
    # reels table; independent boxes summed from weight-only cartons;
    # legacy aggregate is the stored carton weights, display-only.
    rg = round(sum(r["gross"] for r in reel_rows), 3)
    rc = round(sum(r["core"] for r in reel_rows), 3)
    rn = round(sum(r["net"] for r in reel_rows), 3)
    indep = [b for b in box_rows if not b["linked"]]
    leg = [b for b in box_rows if b["linked"]]
    bw = round(sum(b["gross"] for b in indep), 3)
    lw = round(sum(b["gross"] for b in leg), 3)
    totals = {"bundles": len(cartons), "reels": len(reel_rows),
              "gross": rg, "core": rc, "net": rn,
              "boxes": len(indep), "box_wt": bw,
              "legacy_cartons": len(leg), "legacy_box_wt": lw}
    out_rows = reel_rows + box_rows
    return {
        "job_no": job["job_no"],
        "job_name": job["job_name"],
        "job_code": code,
        "customer": next(iter(custs)) if len(custs) == 1 else "",
        "supervisor": (job.get("supervisor") or "").strip().upper(),
        "wrappers_per_reel": job.get("wrappers_per_reel"),
        "product_name": job.get("product_name", "") or "",
        "reel_rows": reel_rows,
        "box_rows": box_rows,
        "legacy_linked": legacy_linked,
        "rows": out_rows,
        "batches": batch_totals(out_rows),
        "totals": totals,
    }


def paginate(slip: dict) -> list[list[dict]]:
    """Fit reels and boxes on separate pages, reserving the final summary."""
    sections = [[row for row in slip["rows"] if _row_kind(row) == kind]
                for kind in ("Reel", "Box")]
    sections = [rows for rows in sections if rows]
    if not sections:
        return [[]]

    capacity = int((_BODY_USABLE_MM - SECTION_H_MM) / RH_MM)
    sec_end_capacity = int((_BODY_USABLE_MM - SECTION_H_MM - RH_MM) / RH_MM)
    final_capacity = int((_BODY_USABLE_MM - SECTION_H_MM - RH_MM - totals_height_mm()) / RH_MM)
    pages = []
    for index, rows in enumerate(sections):
        last_section = index == len(sections) - 1
        end_cap = final_capacity if last_section else sec_end_capacity
        start = 0
        while start < len(rows):
            remaining = len(rows) - start
            count = min(capacity, remaining)
            if end_cap < remaining <= capacity:
                count -= 1  # Keep a detail row with the section total / final summary.
            pages.append(rows[start:start + count])
            start += count
    return pages


# ---------- QPainter rendering (device pixels; pixel fonts stay exact) ----------
#
# NOTE: QPainter scales point-size fonts by the world transform, so drawing
# in millimetres with a scaled painter blows text up. Everything here is
# therefore computed in device pixels from the device dpi, with pixel-size
# fonts — identical output on a 600dpi printer and a 100dpi preview image.

def _font(dpi: int, pt: float, bold: bool = False):
    from PySide6.QtGui import QFont
    px = max(6, round(pt / 72 * dpi))
    for family in ("Arial", "Liberation Sans", "DejaVu Sans", "Noto Sans"):
        f = QFont(family)
        f.setPixelSize(px)
        f.setBold(bold)
        return f
    f = QFont()
    f.setPixelSize(px)
    f.setBold(bold)
    return f


def paint_page(p, area, dpi: int, slip: dict, page_rows: list[dict],
               page_no: int, page_count: int):
    """Draw one A4 page.

    area = printable rectangle in the painter's OWN device pixels: for a
    QPrinter (fullPage False) the painter origin is already the printable
    top-left, so callers pass QRectF(0, 0, w, h); for a QImage preview the
    origin is the paper top-left, so callers pass the inset rect. Either
    way paint_page insets the table by half a grid stroke to avoid clipping.
    """
    from PySide6.QtCore import QLineF, Qt, QRectF
    from PySide6.QtGui import QFontMetrics, QPen
    mm = dpi / 25.4
    x, y, W, H = area.x(), area.y(), area.width(), area.height()
    # One device pixel is visible in the preview but almost invisible in
    # a high-resolution PDF or print. Keep the grid a fixed physical width.
    grid_pen = QPen(Qt.GlobalColor.black)
    grid_pen.setWidthF(0.24 * mm)
    p.setPen(grid_pen)
    x += grid_pen.widthF() / 2
    W -= grid_pen.widthF()
    right = x + W

    def text(r, s, font, align=Qt.AlignLeft | Qt.AlignVCenter):
        p.setFont(font)
        s = "" if s is None else str(s)
        try:
            fm = QFontMetrics(font)
            avail = int(r.width() - 2)
            if avail > 10 and fm.horizontalAdvance(s) > avail:
                s = fm.elidedText(s, Qt.ElideRight, avail)
        except Exception:
            pass
        p.save()
        try:
            p.setClipRect(r)
            p.drawText(r, align | Qt.TextSingleLine, s)
        finally:
            p.restore()

    # title
    text(QRectF(x, y, W, 10 * mm), "PACKING SLIP", _font(dpi, 15, True),
         Qt.AlignHCenter | Qt.AlignVCenter)
    y += 12 * mm
    f_head, f_row, f_bold = _font(dpi, 10), _font(dpi, 9), _font(dpi, 9, True)
    # header bands (match old captions; DATE blank for handwriting).
    # Long customer / job names are ellipsized, never overflow the border.
    _code = str(slip.get("job_code") or "").strip().upper()
    _head = f"Jobno: {slip['job_no']}" + (f" [{_code}]" if _code else "")
    _sup = str(slip.get("supervisor") or "").strip().upper()
    text(QRectF(x, y, W, 6 * mm),
         f"{_head}     C.Name.: {slip['customer']}     Supv.: {_sup}     DATE:", f_head)
    y += 6 * mm
    text(QRectF(x, y, W, 6 * mm), f"Job Name: {slip['job_name']}", f_head)
    y += 6 * mm
    wpr = slip.get("wrappers_per_reel")
    # No piece count (kg products, legacy unknown): blank row — no caption,
    # no "unknown" text. The geometry (TOP_H_MM) keeps the spacing so all
    # slips align.
    wline = f"No of Pieces: {int(wpr)}" if wpr is not None else ""
    text(QRectF(x, y, W, 6 * mm), wline, f_head)
    y += 8 * mm

    # table columns (fractions of printable width; sum == 1.0 — the
    # batch-code column first, then the old five).
    fr = list(SLIP_COL_FR)
    xs = [x]
    for w_ in fr[:-1]:
        xs.append(xs[-1] + W * w_)
    xs.append(x + W)
    rh = RH_MM * mm
    f_sec = _font(dpi, 9, True)

    def hline(y0, x0=None, x1=None):
        p.drawLine(QLineF(x if x0 is None else x0, y0,
                         right if x1 is None else x1, y0))

    def vline(x0, y0, y1):
        p.drawLine(QLineF(x0, y0, x0, y1))

    def section_bar(title: str):
        nonlocal y
        text(QRectF(x, y, W, rh), title, f_sec,
             Qt.AlignLeft | Qt.AlignVCenter)
        y += rh
        hline(y)

    def col_header(cells):
        nonlocal y
        top = y
        for j, h in enumerate(cells):
            text(QRectF(xs[j] + 1, y, xs[j + 1] - xs[j] - 2, rh), h, f_bold,
                 Qt.AlignHCenter | Qt.AlignVCenter)
        y += rh
        hline(top)
        hline(y)
        return top

    REEL_HEAD = ("Code", "Roll identity", "GROSS WT", "CORE WT", "NET WT", "In Box")
    BOX_HEAD = ("Code", "Box No.", "Bundle", "BOX WT", "Type", "Rolls")
    top = y
    cur_sec: str | None = None
    # Grid segments: vertical rules run through each section's column
    # header + body only (never through section-bar titles), and repeat
    # with the section header on every page.
    segments: list[tuple[float, float]] = []
    seg_top: float | None = None
    # Section continuity across pages: "cont'd" only when the SAME section
    # appeared on an earlier page (a brand-new section gets no suffix).
    all_rows: list[dict] = slip.get("rows", [])
    if page_rows:
        try:
            first_idx = all_rows.index(page_rows[0])
        except ValueError:
            first_idx = 0
    else:
        first_idx = 0
    prior_kinds = {_row_kind(r) for r in all_rows[:first_idx]}

    def draw_section_total(kind: str):
        nonlocal y
        totals = slip.get("totals") or {}
        if kind == "Reel":
            total_cells = [
                "",
                "Total",
                f"{float(totals.get('gross') or 0):.3f}",
                f"{float(totals.get('core') or 0):.2f}",
                f"{float(totals.get('net') or 0):.3f}",
                "",
            ]
        else:
            box_rows = slip.get("box_rows") or []
            if box_rows:
                box_wt = round(sum(float(b.get("gross") or 0) for b in box_rows), 3)
            else:
                box_wt = round(
                    float(totals.get("box_wt") or 0) + float(totals.get("legacy_box_wt") or 0),
                    3,
                )
            total_cells = ["", "Total", "", f"{box_wt:.3f}", "", ""]
        for j, val in enumerate(total_cells):
            a = Qt.AlignHCenter | Qt.AlignVCenter if j in (0, 1, 2, 4, 5) else Qt.AlignRight | Qt.AlignVCenter
            text(QRectF(xs[j] + 1, y, xs[j + 1] - xs[j] - 2, rh), val, f_bold, a)
        y += rh
        hline(y)

    def open_section(kind: str):
        nonlocal y, top, cur_sec, seg_top
        if cur_sec == kind:
            return
        if cur_sec is not None:
            if _is_section_end(slip, page_rows, cur_sec):
                draw_section_total(cur_sec)
            if seg_top is not None:
                segments.append((seg_top, y))
        cur_sec = kind
        suffix = "  (cont'd)" if kind in prior_kinds else ""
        if kind == "Reel":
            section_bar("Reels" + suffix)
            top = col_header(list(REEL_HEAD))
        else:
            section_bar("Boxes" + suffix)
            top = col_header(list(BOX_HEAD))
        seg_top = top

    if not page_rows:
        text(QRectF(x, y, W, 8 * mm),
             "No reels or boxes recorded for this job yet.", f_row)
        y += 8 * mm
        hline(y)

    for r in page_rows:
        kind = _row_kind(r)
        open_section(kind)
        code = str(r.get("job_code") or "").strip().upper()
        if kind == "Reel":
            in_box = bare_carton_no(r.get("carton_no")) or "loose"
            cells = [code, str(r.get("roll_label") or r.get("roll_no")),
                     f"{r['gross']:.3f}",
                     f"{r['core']:.2f}", f"{r['net']:.3f}", str(in_box)]
        else:
            bare_rolls = str(r.get("rolls") or "").replace(",", ", ").strip()
            cells = [code, r.get("box_no") or bare_carton_no(r.get("carton_no", "")), str(r.get("bundle_no", "")),
                     f"{r['gross']:.3f}",
                     "legacy" if r.get("linked") else "indep.",
                     bare_rolls if r.get("linked") else "weighed box"]
        for j, val in enumerate(cells):
            a = Qt.AlignHCenter | Qt.AlignVCenter if j in (0, 1, 2, 4, 5) else Qt.AlignRight | Qt.AlignVCenter
            text(QRectF(xs[j] + 1, y, xs[j + 1] - xs[j] - 2, rh), val, f_row, a)
        y += rh
        hline(y)
    if page_rows:
        if cur_sec is not None and _is_section_end(slip, page_rows, cur_sec):
            draw_section_total(cur_sec)
        if seg_top is not None:
            segments.append((seg_top, y))
        for (y0, y1) in segments:
            for j in range(1, 6):
                vline(xs[j], y0, y1)
            vline(x, y0, y1)
            vline(right, y0, y1)

    if page_no == page_count:
        totals = slip["totals"]
        summary_right = x + min(W, 60 * mm) - 1
        divider = x + (summary_right - x) * 0.7
        y += TOTALS_GAP_MM * mm
        summary_top = y
        row_height = TOTALS_LINE_MM * mm
        hline(y, x, summary_right)
        for label, count in (("Summary", "Count"),
                             ("Total reels", totals["reels"]),
                             ("Total boxes", totals["bundles"])):
            text(QRectF(x + 2 * mm, y, divider - x - 4 * mm, row_height), label, f_bold)
            text(QRectF(divider + 1, y, summary_right - divider - 2, row_height),
                 count, f_bold, Qt.AlignCenter)
            y += row_height
            hline(y, x, summary_right)
        for edge in (x, divider, summary_right):
            vline(edge, summary_top, y)

    # footer, old format with backslash; the body (+ totals) always ends
    # above footer_top because paginate() reserves FOOTER_RESERVE_MM.
    text(QRectF(x, area.y() + H - 8 * mm, W, 6 * mm),
         f"Page Nos.: {page_no} \\{page_count}", _font(dpi, 9, True),
         Qt.AlignRight | Qt.AlignVCenter)


# ---------- outputs ----------

def _printer(a4_margins_mm: float = 14):
    from PySide6.QtPrintSupport import QPrinter
    from PySide6.QtCore import QMarginsF
    from PySide6.QtGui import QPageSize, QPageLayout
    pr = QPrinter(QPrinter.PrinterMode.HighResolution)
    pr.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
    pr.setPageOrientation(QPageLayout.Orientation.Portrait)
    m = QMarginsF(a4_margins_mm, a4_margins_mm, a4_margins_mm, a4_margins_mm)
    pr.setPageMargins(m, QPageLayout.Unit.Millimeter)
    return pr


def save_pdf(job_id: int, path: str, db_path: str | None = None,
             slip: dict | None = None) -> str:
    """Render the slip to an A4 PDF file. Returns the path.

    Pass a pre-fetched slip dict (e.g. data_access.slip_data(job_id) over
    LAN) to render without touching local SQLite; when omitted the slip is
    assembled from the local DB via get_slip(job_id, db_path).

    Raises RuntimeError when the painter/printer fails, so callers never
    report a successful save that did not happen.
    """
    from PySide6.QtPrintSupport import QPrinter
    from PySide6.QtGui import QPainter
    from PySide6.QtCore import QRectF
    if slip is None:
        slip = get_slip(job_id, db_path)
    pages = paginate(slip)
    pr = _printer()
    pr.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
    pr.setOutputFileName(path)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    p = QPainter(pr)
    try:
        if not p.isActive():
            raise RuntimeError("Could not start PDF painter (QPainter not active).")
        dpi = pr.resolution()
        # QPrinter with fullPage False paints in printable-local coords:
        # the painter origin is already the printable top-left, so the
        # drawable rect starts at (0, 0) — NOT at pageRect().x/y (using
        # those would shift everything right/down by the margin and clip
        # the right border). paint_page draws strictly inside `area`, so a
        # zero-origin rect keeps PDF output and preview aligned.
        raw = pr.pageRect(QPrinter.Unit.DevicePixel)
        area = QRectF(0, 0, raw.width(), raw.height())
        for i, rows in enumerate(pages):
            if i and not pr.newPage():
                raise RuntimeError("Printer rejected a new PDF page.")
            paint_page(p, area, dpi, slip, rows, i + 1, len(pages))
        if getattr(p, "hasError", None) is not None:
            try:
                if p.hasError():
                    raise RuntimeError("PDF paint device reported an error.")
            except RuntimeError:
                raise
            except Exception:
                pass
    finally:
        p.end()
    if (not os.path.exists(path)) or os.path.getsize(path) == 0:
        raise RuntimeError("PDF was not written (empty or missing file).")
    return path


def print_slip(parent, job_id: int, printer_name: str | None = None,
               db_path: str | None = None, slip: dict | None = None) -> bool:
    """Print on a normal office printer. Returns True if a job was sent.

    Pass a pre-fetched slip dict (e.g. data_access.slip_data(job_id) over
    LAN) to print without touching local SQLite; when omitted the slip is
    assembled from the local DB via get_slip(job_id, db_path).

    Raises RuntimeError on painter/printer failure instead of claiming a
    successful print.
    """
    from PySide6.QtPrintSupport import QPrinter, QPrinterInfo
    from PySide6.QtGui import QPainter
    from PySide6.QtCore import QRectF
    if slip is None:
        slip = get_slip(job_id, db_path)
    pages = paginate(slip)
    pr = _printer()
    if printer_name:
        for info in QPrinterInfo.availablePrinters():
            if info.printerName() == printer_name:
                pr.setPrinterName(printer_name)
                break
    p = QPainter(pr)
    try:
        if not p.isActive():
            raise RuntimeError("Could not start the print job (QPainter not active).")
        dpi = pr.resolution()
        # Same printable-local origin as save_pdf (see above).
        raw = pr.pageRect(QPrinter.Unit.DevicePixel)
        area = QRectF(0, 0, raw.width(), raw.height())
        for i, rows in enumerate(pages):
            if i and not pr.newPage():
                raise RuntimeError("Printer rejected a new page.")
            paint_page(p, area, dpi, slip, rows, i + 1, len(pages))
        if getattr(p, "hasError", None) is not None:
            try:
                if p.hasError():
                    raise RuntimeError("Print device reported an error.")
            except RuntimeError:
                raise
            except Exception:
                pass
    finally:
        p.end()
    try:
        if pr.printerState() == QPrinter.PrinterState.Error:
            raise RuntimeError("Printer reports an error state.")
    except RuntimeError:
        raise
    except Exception:
        pass
    return True


def preview_images(job_id: int, db_path: str | None = None, dpi: int = 100,
                   slip: dict | None = None):
    """Render A4 pages to QImages for the on-screen preview (same paint code).

    Pass a pre-fetched slip dict (e.g. data_access.slip_data(job_id) over
    LAN) to render without touching local SQLite; when omitted the slip is
    assembled from the local DB via get_slip(job_id, db_path).
    """
    from PySide6.QtGui import QImage, QPainter
    from PySide6.QtCore import QRectF, Qt
    if slip is None:
        slip = get_slip(job_id, db_path)
    pages = paginate(slip)
    out = []
    w = int(210 / 25.4 * dpi)
    h = int(297 / 25.4 * dpi)
    m = 14 / 25.4 * dpi
    for i, rows in enumerate(pages):
        img = QImage(w, h, QImage.Format.Format_RGB32)
        img.fill(Qt.white)
        p = QPainter(img)
        try:
            paint_page(p, QRectF(m, m, w - 2 * m, h - 2 * m), dpi,
                       slip, rows, i + 1, len(pages))
        finally:
            p.end()
        out.append(img)
    return slip, out


# ---------------------------------------------------------------------------
# Daily report (day-scoped line items). Reuses the slip's geometry constants
# (column fractions, row/section heights, `_font`) and the QPainter/PDF path
# of save_pdf, but paints a day header + separate reel/box totals. The
# sticker/slip layouts above are untouched.
# ---------------------------------------------------------------------------

DAY_TOTALS_LINES = 2  # reel line + box line on the last page


def day_report_to_csv_rows(report: dict) -> list[list[str]]:
    """Flat CSV: one header row + one row per reel + one row per box.

    Columns mirror the slip evidence table (plus Job), so a day's line items
    export to the same shape the operator already reads. Read-only.
    """
    header = ["Type", "Job", "Roll / Box No.", "Gross / Box Wt",
              "Core Wt", "Net Wt", "Packed In / Note"]
    rows: list[list[str]] = [header]
    for r in report.get("reel_rows") or []:
        rows.append([
            "Reel",
            f"J:{r.get('job_no', '')}",
            str(r.get("roll_label") or f"Roll #{r.get('roll_no')}"),
            f"{float(r.get('gross', 0.0) or 0.0):.3f}",
            f"{float(r.get('core', 0.0) or 0.0):.2f}",
            f"{float(r.get('net', 0.0) or 0.0):.3f}",
            bare_carton_no(r.get("carton_no")) or "loose",
        ])
    for b in report.get("box_rows") or []:
        note = f"Bundle {b.get('bundle_no', '')} · {b.get('note', '')}"
        if b.get("linked"):
            note += f" · rolls {b.get('rolls', '')}"
        rows.append([
            "Box",
            f"J:{b.get('job_no', '')}",
            b.get("box_no") or bare_carton_no(b.get("carton_no", "")),
            f"{float(b.get('gross', 0.0) or 0.0):.3f}",
            "—",
            "—",
            note,
        ])
    return rows


def _day_report_rows(report: dict) -> list[dict]:
    return list(report.get("rows") or []) or (
        list(report.get("reel_rows") or []) + list(report.get("box_rows") or []))


def _day_report_totals_height_mm() -> float:
    return TOTALS_GAP_MM + DAY_TOTALS_LINES * TOTALS_LINE_MM


def _day_report_paginate(report: dict) -> list[list[dict]]:
    """Split day rows into pages that physically fit (same geometry math as
    paginate, with a two-line day-totals block on the last page)."""
    rows = _day_report_rows(report)
    if not rows:
        return [[]]
    totals_h = _day_report_totals_height_mm()
    pages: list[list[dict]] = []
    i, n = 0, len(rows)
    while i < n:
        rest_h = _body_height_mm(rows[i:], None)
        if rest_h + totals_h <= _BODY_USABLE_MM:
            pages.append(rows[i:])
            break
        cur: list[dict] = []
        used = 0.0
        cur_sec: str | None = None
        while i < n:
            kind = _row_kind(rows[i])
            need = RH_MM + (SECTION_H_MM if kind != cur_sec else 0.0)
            if cur and used + need > _BODY_USABLE_MM + 1e-9:
                break
            cur.append(rows[i])
            used += need
            cur_sec = kind
            i += 1
        if not cur:
            cur.append(rows[i])
            i += 1
        pages.append(cur)
    return pages


def _paint_day_report_page(p, area, dpi: int, report: dict,
                           page_rows: list[dict], page_no: int,
                           page_count: int):
    """Draw one A4 day-report page (same device-pixel/geometry model as
    paint_page, self-contained so the slip layout is never touched)."""
    from PySide6.QtCore import Qt, QRectF
    from PySide6.QtGui import QFontMetrics
    mm = dpi / 25.4
    x, y, W, H = area.x(), area.y(), area.width(), area.height()
    right = x + W - 1

    def text(r, s, font, align=Qt.AlignLeft | Qt.AlignVCenter):
        p.setFont(font)
        s = "" if s is None else str(s)
        try:
            fm = QFontMetrics(font)
            avail = int(r.width() - 2)
            if avail > 10 and fm.horizontalAdvance(s) > avail:
                s = fm.elidedText(s, Qt.ElideRight, avail)
        except Exception:
            pass
        p.save()
        try:
            p.setClipRect(r)
            p.drawText(r, align | Qt.TextSingleLine, s)
        finally:
            p.restore()

    # title + day header
    text(QRectF(x, y, W, 10 * mm), "DAILY REPORT", _font(dpi, 15, True),
         Qt.AlignHCenter | Qt.AlignVCenter)
    y += 12 * mm
    f_head, f_row, f_bold = _font(dpi, 10), _font(dpi, 9), _font(dpi, 9, True)
    t = report.get("totals") or {}
    text(QRectF(x, y, W, 6 * mm),
         f"Date: {report.get('day', '')}     Reels: {t.get('reels', 0)}"
         f"     Boxes: {t.get('boxes', 0)}", f_head)
    y += 6 * mm
    text(QRectF(x, y, W, 6 * mm),
         f"Reel Net: {float(t.get('reel_net', 0.0) or 0.0):.3f}Kgs"
         f"     Box Wt: {float(t.get('box_gross', 0.0) or 0.0):.3f}Kgs"
         f"     (kept separate)", f_head)
    y += 8 * mm

    fr = list(COL_FR)
    xs = [x]
    for w_ in fr[:-1]:
        xs.append(xs[-1] + W * w_)
    xs.append(x + W)
    rh = RH_MM * mm
    f_sec = _font(dpi, 9, True)

    def hline(y0, x0=None, x1=None):
        p.drawLine(int(x0 if x0 is not None else x), int(y0),
                   int(x1 if x1 is not None else right), int(y0))

    def vline(x0, y0, y1):
        p.drawLine(int(x0), int(y0), int(x0), int(y1))

    def section_bar(title: str):
        nonlocal y
        text(QRectF(x, y, W, rh), title, f_sec,
             Qt.AlignLeft | Qt.AlignVCenter)
        y += rh
        hline(y)

    def col_header(cells):
        nonlocal y
        top = y
        for j, h in enumerate(cells):
            text(QRectF(xs[j] + 1, y, xs[j + 1] - xs[j] - 2, rh), h, f_bold,
                 Qt.AlignHCenter | Qt.AlignVCenter)
        y += rh
        hline(top)
        hline(y)
        return top

    REEL_HEAD = ("Roll identity", "GROSS WT", "CORE WT", "NET WT", "Job / In Box")
    BOX_HEAD = ("Box No.", "Bundle", "BOX WT", "Type", "Job / Rolls")
    top = y
    cur_sec: str | None = None
    segments: list[tuple[float, float]] = []
    seg_top: float | None = None

    def open_section(kind: str):
        nonlocal y, top, cur_sec, seg_top
        if cur_sec == kind:
            return
        if cur_sec is not None and seg_top is not None:
            segments.append((seg_top, y))
        cur_sec = kind
        if kind == "Reel":
            section_bar("Reels")
            top = col_header(list(REEL_HEAD))
        else:
            section_bar("Boxes")
            top = col_header(list(BOX_HEAD))
        seg_top = top

    if not page_rows:
        text(QRectF(x, y, W, 8 * mm),
             "No reels or boxes recorded for this day.", f_row)
        y += 8 * mm
        hline(y)

    for r in page_rows:
        kind = _row_kind(r)
        open_section(kind)
        if kind == "Reel":
            in_box = bare_carton_no(r.get("carton_no")) or "loose"
            cells = [str(r.get("roll_label") or r.get("roll_no")),
                     f"{float(r.get('gross', 0.0) or 0.0):.3f}",
                     f"{float(r.get('core', 0.0) or 0.0):.2f}",
                     f"{float(r.get('net', 0.0) or 0.0):.3f}",
                     f"J:{r.get('job_no', '')} {in_box}"]
        else:
            refs = r.get("roll_refs") or r.get("rolls") or ""
            cells = [r.get("box_no") or bare_carton_no(r.get("carton_no", "")),
                     str(r.get("bundle_no", "")),
                     f"{float(r.get('gross', 0.0) or 0.0):.3f}",
                     "legacy" if r.get("linked") else "indep.",
                     f"J:{r.get('job_no', '')} " + (
                         refs if r.get("linked") else "weighed box")]
        for j, val in enumerate(cells):
            a = Qt.AlignHCenter | Qt.AlignVCenter if j in (0, 1, 3, 4) \
                else Qt.AlignRight | Qt.AlignVCenter
            text(QRectF(xs[j] + 1, y, xs[j + 1] - xs[j] - 2, rh), val, f_row, a)
        y += rh
        hline(y)
    if page_rows:
        if seg_top is not None:
            segments.append((seg_top, y))
        for (y0, y1) in segments:
            for j in range(1, 5):
                vline(xs[j], y0, y1)
            vline(x, y0, y1)
            vline(right, y0, y1)

    if page_no == page_count:
        t = report.get("totals") or {}
        y += TOTALS_GAP_MM * mm
        lines = [
            f"Reels: {t.get('reels', 0)}  ·  Gross "
            f"{float(t.get('reel_gross', 0.0) or 0.0):.3f}Kgs  ·  Core "
            f"{float(t.get('reel_core', 0.0) or 0.0):.3f}Kgs  ·  Net "
            f"{float(t.get('reel_net', 0.0) or 0.0):.3f}Kgs",
            f"Boxes: {t.get('boxes', 0)}  ·  Box Wt "
            f"{float(t.get('box_gross', 0.0) or 0.0):.3f}Kgs"
            "  (kept separate, not added)",
        ]
        for line in lines:
            text(QRectF(x, y, W, TOTALS_LINE_MM * mm), line, f_bold)
            y += TOTALS_LINE_MM * mm

    text(QRectF(x, area.y() + H - 8 * mm, W, 6 * mm),
         f"Page Nos.: {page_no} \\{page_count}", _font(dpi, 9, True),
         Qt.AlignRight | Qt.AlignVCenter)


def save_day_report_pdf(report: dict, path: str) -> str:
    """Render a day report to an A4 PDF (same QPainter/PDF path as save_pdf).

    Takes the already-assembled report dict (local or LAN); never opens
    SQLite. Raises RuntimeError when the painter/printer fails.
    """
    from PySide6.QtPrintSupport import QPrinter
    from PySide6.QtGui import QPainter
    from PySide6.QtCore import QRectF
    pages = _day_report_paginate(report)
    pr = _printer()
    pr.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
    pr.setOutputFileName(path)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    p = QPainter(pr)
    try:
        if not p.isActive():
            raise RuntimeError("Could not start PDF painter (QPainter not active).")
        dpi = pr.resolution()
        raw = pr.pageRect(QPrinter.Unit.DevicePixel)
        area = QRectF(0, 0, raw.width(), raw.height())
        for i, rows in enumerate(pages):
            if i and not pr.newPage():
                raise RuntimeError("Printer rejected a new PDF page.")
            _paint_day_report_page(p, area, dpi, report, rows, i + 1, len(pages))
        if getattr(p, "hasError", None) is not None:
            try:
                if p.hasError():
                    raise RuntimeError("PDF paint device reported an error.")
            except RuntimeError:
                raise
            except Exception:
                pass
    finally:
        p.end()
    if (not os.path.exists(path)) or os.path.getsize(path) == 0:
        raise RuntimeError("PDF was not written (empty or missing file).")
    return path


def print_day_report(parent, report: dict, printer_name: str | None = None) -> bool:
    """Print a day report on a normal office printer (same QPainter path as
    print_slip). Returns True when a job was sent; raises on painter/printer
    failure instead of claiming a false success."""
    from PySide6.QtPrintSupport import QPrinter, QPrinterInfo
    from PySide6.QtGui import QPainter
    from PySide6.QtCore import QRectF
    pages = _day_report_paginate(report)
    pr = _printer()
    if printer_name:
        for info in QPrinterInfo.availablePrinters():
            if info.printerName() == printer_name:
                pr.setPrinterName(printer_name)
                break
    p = QPainter(pr)
    try:
        if not p.isActive():
            raise RuntimeError("Could not start the print job (QPainter not active).")
        dpi = pr.resolution()
        raw = pr.pageRect(QPrinter.Unit.DevicePixel)
        area = QRectF(0, 0, raw.width(), raw.height())
        for i, rows in enumerate(pages):
            if i and not pr.newPage():
                raise RuntimeError("Printer rejected a new page.")
            _paint_day_report_page(p, area, dpi, report, rows, i + 1, len(pages))
        if getattr(p, "hasError", None) is not None:
            try:
                if p.hasError():
                    raise RuntimeError("Print device reported an error.")
            except RuntimeError:
                raise
            except Exception:
                pass
    finally:
        p.end()
    try:
        if pr.printerState() == QPrinter.PrinterState.Error:
            raise RuntimeError("Printer reports an error state.")
    except RuntimeError:
        raise
    except Exception:
        pass
    return True


# ---------------------------------------------------------------------------
# Order packing summary (one dispatch order across batches). Same A4
# geometry model as paint_page (own 7-column grid mirroring the old slip +
# Code + Rolls), self-contained so the job-slip layout is never touched.
# ---------------------------------------------------------------------------

ORDER_HEAD = ("Code", "Box No.", "Rolls", "No of Reels",
              "GROSS WT", "CORE WT", "NET WT")


def _order_totals_height_mm(summary: dict) -> float:
    return TOTALS_GAP_MM + ORDER_TOTALS_LINES * TOTALS_LINE_MM


def _order_body_height_mm(page_rows: list[dict]) -> float:
    # One Boxes section header + column header per page + one row each.
    if not page_rows:
        return 0.0
    return SECTION_H_MM + len(page_rows) * RH_MM


def order_page_fits_mm(summary: dict, page_rows: list[dict]) -> bool:
    """Numeric fit check for the order summary's last page."""
    return (_order_body_height_mm(page_rows) + _order_totals_height_mm(summary)
            <= _BODY_USABLE_MM + 1e-9)


def order_paginate(summary: dict) -> list[list[dict]]:
    """Split order boxes into pages that physically fit (same height math
    as paginate, with the two-line order-totals block on the last page)."""
    rows = list(summary.get("rows") or [])
    if not rows:
        return [[]]
    totals_h = _order_totals_height_mm(summary)
    pages: list[list[dict]] = []
    i, n = 0, len(rows)
    while i < n:
        rest_h = _order_body_height_mm(rows[i:])
        if rest_h + totals_h <= _BODY_USABLE_MM:
            pages.append(rows[i:])
            break
        cur: list[dict] = []
        used = SECTION_H_MM
        while i < n:
            need = RH_MM
            if cur and used + need > _BODY_USABLE_MM + 1e-9:
                break
            cur.append(rows[i])
            used += need
            i += 1
        if not cur:  # single row never overflows (guard against no progress)
            cur.append(rows[i])
            i += 1
        pages.append(cur)
    return pages


def paint_order_page(p, area, dpi: int, summary: dict,
                     page_rows: list[dict], page_no: int, page_count: int):
    """Draw one A4 order-packing-summary page (same device-pixel model as
    paint_page, self-contained)."""
    from PySide6.QtCore import Qt, QRectF
    from PySide6.QtGui import QFontMetrics
    mm = dpi / 25.4
    x, y, W, H = area.x(), area.y(), area.width(), area.height()
    right = x + W - 1

    def text(r, s, font, align=Qt.AlignLeft | Qt.AlignVCenter):
        p.setFont(font)
        s = "" if s is None else str(s)
        try:
            fm = QFontMetrics(font)
            avail = int(r.width() - 2)
            if avail > 10 and fm.horizontalAdvance(s) > avail:
                s = fm.elidedText(s, Qt.ElideRight, avail)
        except Exception:
            pass
        p.save()
        try:
            p.setClipRect(r)
            p.drawText(r, align | Qt.TextSingleLine, s)
        finally:
            p.restore()

    text(QRectF(x, y, W, 10 * mm), "PACKING SUMMARY", _font(dpi, 15, True),
         Qt.AlignHCenter | Qt.AlignVCenter)
    y += 12 * mm
    f_head, f_row, f_bold = _font(dpi, 10), _font(dpi, 9), _font(dpi, 9, True)
    _code = str(summary.get("job_code") or "").strip().upper()
    _ahead = f"Job: J:{summary.get('job_no')}" + (f" [{_code}]" if _code else "")
    text(QRectF(x, y, W, 6 * mm),
         f"Order: {summary.get('order_no')}     Customer: {summary.get('customer')}", f_head)
    y += 6 * mm
    _sup = str(summary.get("supervisor") or "").strip().upper()
    text(QRectF(x, y, W, 6 * mm),
         f"{_ahead} {summary.get('job_name')}     Batch: {summary.get('batch_no') or '—'}     Supv.: {_sup}", f_head)
    y += 6 * mm
    text(QRectF(x, y, W, 6 * mm),
         f"PO: {summary.get('customer_po') or '—'}     Date: {summary.get('order_date') or ''}", f_head)
    y += 8 * mm

    fr = list(ORDER_COL_FR)
    xs = [x]
    for w_ in fr[:-1]:
        xs.append(xs[-1] + W * w_)
    xs.append(x + W)
    rh = RH_MM * mm
    f_sec = _font(dpi, 9, True)

    def hline(y0, x0=None, x1=None):
        p.drawLine(int(x0 if x0 is not None else x), int(y0),
                   int(x1 if x1 is not None else right), int(y0))

    def vline(x0, y0, y1):
        p.drawLine(int(x0), int(y0), int(x0), int(y1))

    suffix = "  (cont'd)" if page_no > 1 else ""
    text(QRectF(x, y, W, rh), "Boxes" + suffix, f_sec,
         Qt.AlignLeft | Qt.AlignVCenter)
    y += rh
    hline(y)
    top = y
    for j, h in enumerate(ORDER_HEAD):
        text(QRectF(xs[j] + 1, y, xs[j + 1] - xs[j] - 2, rh), h, f_bold,
             Qt.AlignHCenter | Qt.AlignVCenter)
    y += rh
    hline(top)
    hline(y)
    seg_top = top

    if not page_rows:
        text(QRectF(x, y, W, 8 * mm),
             "No boxes loaded on this order yet.", f_row)
        y += 8 * mm
        hline(y)

    for r in page_rows:
        # Box No. is the bare floor number (1..N per product/month), never
        # the full scanned carton code. Code/Rolls are each box's own batch
        # identity for traceability.
        code = str(r.get("job_code") or "").strip().upper()
        cells = [code, bare_carton_no(r.get("carton_no") or ""),
                 str(r.get("rolls") or ""), str(int(r.get("num_reels") or 0)),
                 f"{float(r.get('gross') or 0):.3f}",
                 f"{float(r.get('core') or 0):.2f}",
                 f"{float(r.get('net') or 0):.3f}"]
        for j, val in enumerate(cells):
            a = Qt.AlignHCenter | Qt.AlignVCenter if j in (0, 1, 2, 3) \
                else Qt.AlignRight | Qt.AlignVCenter
            text(QRectF(xs[j] + 1, y, xs[j + 1] - xs[j] - 2, rh), val, f_row, a)
        y += rh
        hline(y)
    for j in range(1, 7):
        vline(xs[j], seg_top, y)
    vline(x, seg_top, y)
    vline(right, seg_top, y)

    if page_no == page_count:
        t = summary.get("totals") or {}
        y += TOTALS_GAP_MM * mm
        lines = [
            f"TOTAL Gross: {float(t.get('gross') or 0):.3f}Kgs"
            f"  ·  Core {float(t.get('core') or 0):.3f}Kgs"
            f"  ·  Net {float(t.get('net') or 0):.3f}Kgs"
            f"  ·  {int(t.get('boxes') or 0)} boxes"
            f"  ·  {int(t.get('rolls') or 0)} rolls",
            order_batch_line(summary),
        ]
        for line in lines:
            text(QRectF(x, y, W, TOTALS_LINE_MM * mm), line, f_bold)
            y += TOTALS_LINE_MM * mm

    text(QRectF(x, area.y() + H - 8 * mm, W, 6 * mm),
         f"Page Nos.: {page_no} \\{page_count}", _font(dpi, 9, True),
         Qt.AlignRight | Qt.AlignVCenter)


def preview_order_images(summary: dict, dpi: int = 100):
    """Render order-summary A4 pages to QImages (same paint code)."""
    from PySide6.QtGui import QImage, QPainter
    from PySide6.QtCore import QRectF, Qt
    pages = order_paginate(summary)
    out = []
    w = int(210 / 25.4 * dpi)
    h = int(297 / 25.4 * dpi)
    m = 14 / 25.4 * dpi
    for i, rows in enumerate(pages):
        img = QImage(w, h, QImage.Format.Format_RGB32)
        img.fill(Qt.white)
        p = QPainter(img)
        try:
            paint_order_page(p, QRectF(m, m, w - 2 * m, h - 2 * m), dpi,
                             summary, rows, i + 1, len(pages))
        finally:
            p.end()
        out.append(img)
    return out


def save_order_pdf(summary: dict, path: str) -> str:
    """Render an order packing summary to an A4 PDF. Raises on failure."""
    from PySide6.QtPrintSupport import QPrinter
    from PySide6.QtGui import QPainter
    from PySide6.QtCore import QRectF
    pages = order_paginate(summary)
    pr = _printer()
    pr.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
    pr.setOutputFileName(path)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    p = QPainter(pr)
    try:
        if not p.isActive():
            raise RuntimeError("Could not start PDF painter (QPainter not active).")
        dpi = pr.resolution()
        raw = pr.pageRect(QPrinter.Unit.DevicePixel)
        area = QRectF(0, 0, raw.width(), raw.height())
        for i, rows in enumerate(pages):
            if i and not pr.newPage():
                raise RuntimeError("Printer rejected a new PDF page.")
            paint_order_page(p, area, dpi, summary, rows, i + 1, len(pages))
        if getattr(p, "hasError", None) is not None:
            try:
                if p.hasError():
                    raise RuntimeError("PDF paint device reported an error.")
            except RuntimeError:
                raise
            except Exception:
                pass
    finally:
        p.end()
    if (not os.path.exists(path)) or os.path.getsize(path) == 0:
        raise RuntimeError("PDF was not written (empty or missing file).")
    return path


def print_order_summary(parent, summary: dict,
                        printer_name: str | None = None) -> bool:
    """Print an order packing summary on a normal office printer."""
    from PySide6.QtPrintSupport import QPrinter, QPrinterInfo
    from PySide6.QtGui import QPainter
    from PySide6.QtCore import QRectF
    pages = order_paginate(summary)
    pr = _printer()
    if printer_name:
        for info in QPrinterInfo.availablePrinters():
            if info.printerName() == printer_name:
                pr.setPrinterName(printer_name)
                break
    p = QPainter(pr)
    try:
        if not p.isActive():
            raise RuntimeError("Could not start the print job (QPainter not active).")
        dpi = pr.resolution()
        raw = pr.pageRect(QPrinter.Unit.DevicePixel)
        area = QRectF(0, 0, raw.width(), raw.height())
        for i, rows in enumerate(pages):
            if i and not pr.newPage():
                raise RuntimeError("Printer rejected a new page.")
            paint_order_page(p, area, dpi, summary, rows, i + 1, len(pages))
        if getattr(p, "hasError", None) is not None:
            try:
                if p.hasError():
                    raise RuntimeError("Print device reported an error.")
            except RuntimeError:
                raise
            except Exception:
                pass
    finally:
        p.end()
    try:
        if pr.printerState() == QPrinter.PrinterState.Error:
            raise RuntimeError("Printer reports an error state.")
    except RuntimeError:
        raise
    except Exception:
        pass
    return True
