"""Reports R1–R8 generator (Jinja2 HTML -> WeasyPrint PDF when available, CSV + HTML fallback)."""
from __future__ import annotations

import csv
import io
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from jinja2 import Environment, FileSystemLoader, select_autoescape
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..core.config import settings
from ..core.security import sha256_bytes, sha256_hex
from ..models.dynamic import (
    Assignment,
    Attendance,
    LeaveRequest,
    Override,
    ReportJob,
    Roster,
    RosterSlot,
    StrainLedger,
    UnfilledSlot,
)
from ..models.incidents import Incident
from ..models.static import DutyTemplate, Personnel, Station, StationSanction

TEMPLATES_DIR = Path(__file__).resolve().parents[1] / "reports" / "templates"

REPORT_CATALOG = {
    "R1": ("Strength Report (Sanctioned / Actual / Vacant)", "ಸಿಬ್ಬಂದಿ ಬಲ ವರದಿ"),
    "R2": ("Rosters (Daily / Weekly / Monthly)", "ಕರ್ತವ್ಯ ಪಟ್ಟಿ ವರದಿ"),
    "R3": ("Duty History", "ಕರ್ತವ್ಯ ಇತಿಹಾಸ"),
    "R4": ("Leave & Attendance", "ರಜೆ ಮತ್ತು ಹಾಜರಾತಿ"),
    "R5": ("Workload & Strain Ledger", "ಕೆಲಸದ ಒತ್ತಡ ವರದಿ"),
    "R6": ("Repeated Assignments", "ಪುನರಾವರ್ತಿತ ಕರ್ತವ್ಯಗಳು"),
    "R7": ("Shortages & Unfilled Slots", "ಕೊರತೆ ಮತ್ತು ಭರ್ತಿಯಾಗದ ಹುದ್ದೆಗಳು"),
    "R8": ("Manual Changes & Override Reasons", "ಕೈಪಿಡಿ ಬದಲಾವಣೆಗಳು ಮತ್ತು ಕಾರಣಗಳು"),
    "R9": ("Emergency Deployments & Incidents", "ತುರ್ತು ನಿಯೋಜನೆ ಮತ್ತು ಘಟನೆಗಳು"),
}

try:
    import weasyprint  # type: ignore

    _HAS_WEASYPRINT = True
except Exception:
    _HAS_WEASYPRINT = False
    weasyprint = None

try:
    from fpdf import FPDF  # type: ignore

    _HAS_FPDF = True
except Exception:
    _HAS_FPDF = False
    FPDF = None  # type: ignore


def _ascii_safe(val: Any, max_len: int = 44) -> str:
    s = str(val if val is not None else "").encode("latin-1", "replace").decode("latin-1")
    s = " ".join(s.split())
    return s if len(s) <= max_len else s[: max_len - 3] + "..."


def _render_fpdf_a4(
    *,
    code: str,
    title_en: str,
    generated_at: str,
    period_key: Optional[str],
    headers: List[str],
    rows: List[List[Any]],
    sha_hex: str,
) -> bytes:
    """Render a crisp single-page A4 PDF using pure-Python fpdf2 (no GTK/Cairo needed)."""
    pdf = FPDF(orientation="L" if len(headers) >= 7 else "P", unit="mm", format="A4")
    pdf.set_auto_page_break(auto=True, margin=12)
    pdf.add_page()
    pdf.set_margins(10, 10, 10)

    # Civic Header Banner
    pdf.set_fill_color(15, 23, 42)
    pdf.set_text_color(255, 255, 255)
    pdf.set_font("Helvetica", "B", 13)
    pdf.cell(0, 9, _ascii_safe(f"Duty Forge - Shivamogga District Police | {code}: {title_en}", 95), ln=True, fill=True)
    pdf.set_text_color(51, 65, 85)
    pdf.set_font("Helvetica", "", 8.5)
    pdf.cell(
        0,
        6,
        _ascii_safe(f"Generated: {generated_at[:19].replace('T', ' ')} UTC  |  Period: {period_key or 'All'}  |  Rows: {len(rows)}", 120),
        ln=True,
    )
    pdf.ln(2)

    usable_w = pdf.w - 20
    col_count = max(1, len(headers))
    col_w = usable_w / col_count

    # Table Header
    pdf.set_fill_color(241, 245, 249)
    pdf.set_text_color(15, 23, 42)
    pdf.set_font("Helvetica", "B", 8)
    for h in headers:
        pdf.cell(col_w, 6.5, _ascii_safe(h, 24), border=1, fill=True)
    pdf.ln()

    # Table Body (cap rows to keep single-page A4 crisp if massive, or flow cleanly)
    pdf.set_font("Helvetica", "", 7.5)
    pdf.set_text_color(30, 41, 59)
    for r in rows[:250]:
        for val in r:
            pdf.cell(col_w, 5.5, _ascii_safe(val, max(12, int(col_w / 1.9))), border=1)
        pdf.ln()

    if not rows:
        pdf.cell(usable_w, 8, "No matching records for the selected filters.", border=1, align="C")
        pdf.ln()

    pdf.ln(3)
    pdf.set_font("Helvetica", "I", 7.5)
    pdf.set_text_color(100, 116, 139)
    pdf.cell(0, 5, _ascii_safe(f"SHA-256 Content Digest: {sha_hex[:48]}", 110), ln=True)
    raw = pdf.output()
    return bytes(raw) if isinstance(raw, (bytes, bytearray)) else raw.encode("latin-1")


def _get_jinja_env() -> Environment:
    TEMPLATES_DIR.mkdir(parents=True, exist_ok=True)
    return Environment(
        loader=FileSystemLoader(str(TEMPLATES_DIR)),
        autoescape=select_autoescape(["html", "xml"]),
    )


async def _collect_report_rows(
    db: AsyncSession,
    code: str,
    station_id: Optional[int] = None,
    allowed_stations: Optional[Sequence[int]] = None,
    from_date: Optional[date] = None,
    to_date: Optional[date] = None,
) -> Tuple[List[str], List[List[Any]]]:
    st_map = {s.id: s for s in (await db.execute(select(Station))).scalars().all()}
    p_map = {p.id: p for p in (await db.execute(select(Personnel))).scalars().all()}
    scope_set = {station_id} if station_id is not None else (set(allowed_stations) if allowed_stations is not None else None)

    def _in_scope(sid: Optional[int]) -> bool:
        if scope_set is None:
            return True
        return sid in scope_set

    def _in_date_range(d: Optional[date]) -> bool:
        if d is None:
            return True
        if from_date is not None and d < from_date:
            return False
        if to_date is not None and d > to_date:
            return False
        return True

    if code == "R1":
        headers = ["Station", "Rank", "Sanctioned", "Actual", "Vacant"]
        q = select(StationSanction)
        if scope_set is not None:
            if not scope_set:
                return headers, []
            q = q.where(StationSanction.station_id.in_(scope_set))
        rows = []
        for ss in (await db.execute(q)).scalars().all():
            act = sum(
                1
                for p in p_map.values()
                if p.station_id == ss.station_id and p.rank == ss.rank and p.active and not p.is_auxiliary
            )
            st = st_map.get(ss.station_id)
            rows.append([st.name_en if st else ss.station_id, ss.rank, ss.sanctioned, act, ss.sanctioned - act])
        return headers, rows

    if code == "R2":
        headers = ["Roster ID", "Station", "Period", "Start", "End", "State", "Version", "Proposal Hash"]
        q = select(Roster).order_by(Roster.id.desc())
        if scope_set is not None:
            if not scope_set:
                return headers, []
            q = q.where(Roster.station_id.in_(scope_set))
        if from_date is not None:
            q = q.where(Roster.end_date >= from_date)
        if to_date is not None:
            q = q.where(Roster.start_date <= to_date)
        rows = [
            [
                r.id,
                st_map[r.station_id].name_en if r.station_id in st_map else r.station_id,
                r.period,
                r.start_date.isoformat(),
                r.end_date.isoformat(),
                r.state,
                r.version,
                (r.proposal_hash or "")[:12],
            ]
            for r in (await db.execute(q)).scalars().all()
        ]
        return headers, rows

    if code == "R3":
        headers = ["Assignment ID", "Officer", "Rank", "Template", "Start", "End", "Status", "Actual Hours", "Source"]
        tpl_map = {t.id: t for t in (await db.execute(select(DutyTemplate))).scalars().all()}
        q = (
            select(Assignment, RosterSlot, Roster)
            .join(RosterSlot, RosterSlot.id == Assignment.slot_id)
            .join(Roster, Roster.id == RosterSlot.roster_id)
            .where(Roster.state == "PUBLISHED", Assignment.voided.is_(False))
            .order_by(Assignment.during_start.desc())
            .limit(300)
        )
        rows = []
        for a, rs, r in (await db.execute(q)).all():
            if not _in_scope(r.station_id):
                continue
            if a.during_start and not _in_date_range(a.during_start.date()):
                continue
            p = p_map.get(a.personnel_id)
            tpl = tpl_map.get(rs.template_id)
            rows.append(
                [
                    a.id,
                    p.label if p else a.personnel_id,
                    p.rank if p else "",
                    tpl.code if tpl else rs.template_id,
                    a.during_start.isoformat() if a.during_start else "",
                    a.during_end.isoformat() if a.during_end else "",
                    a.duty_status or "SCHEDULED",
                    float(a.actual_hours) if a.actual_hours is not None else "",
                    a.source,
                ]
            )
        return headers, rows

    if code == "R4":
        headers = ["Record Type", "Ref ID", "Officer", "Station", "Kind", "Start", "End", "State", "Notes"]
        rows = []
        for lv in (await db.execute(select(LeaveRequest).order_by(LeaveRequest.id.desc()))).scalars().all():
            p = p_map.get(lv.personnel_id)
            if not p or not _in_scope(p.station_id):
                continue
            if from_date is not None and lv.end_date < from_date:
                continue
            if to_date is not None and lv.start_date > to_date:
                continue
            st = st_map.get(p.station_id)
            rows.append(
                ["LEAVE", lv.id, p.label, st.name_en if st else "", lv.kind, lv.start_date.isoformat(), lv.end_date.isoformat(), lv.state, lv.reason or ""]
            )
        for att in (await db.execute(select(Attendance).order_by(Attendance.on_date.desc()).limit(250))).scalars().all():
            p = p_map.get(att.personnel_id)
            if not p or not _in_scope(p.station_id):
                continue
            if not _in_date_range(att.on_date):
                continue
            st = st_map.get(p.station_id)
            rows.append(
                ["ATTENDANCE", f"ATT-{att.on_date.isoformat()}", p.label, st.name_en if st else "", "ROLLCALL", att.on_date.isoformat(), att.on_date.isoformat(), "PRESENT" if att.present else "ABSENT", att.reported_from or ""]
            )
        return headers, rows

    if code == "R5":
        headers = ["Officer", "Station", "Rank", "Date", "SU", "Nights", "Decayed SU"]
        rows = []
        for sl in (await db.execute(select(StrainLedger).order_by(StrainLedger.on_date.desc()).limit(300))).scalars().all():
            p = p_map.get(sl.personnel_id)
            if not p or not _in_scope(p.station_id):
                continue
            if not _in_date_range(sl.on_date):
                continue
            st = st_map.get(p.station_id)
            rows.append([p.label, st.name_en if st else "", p.rank, sl.on_date.isoformat(), float(sl.su), int(sl.nights), float(sl.decayed)])
        return headers, rows

    if code == "R6":
        headers = ["Officer", "Station", "Template", "Repeat Count"]
        tpl_map = {t.id: t for t in (await db.execute(select(DutyTemplate))).scalars().all()}
        counts: Dict[Tuple[str, str, str], int] = {}
        for a, rs, r in (
            await db.execute(
                select(Assignment, RosterSlot, Roster)
                .join(RosterSlot, RosterSlot.id == Assignment.slot_id)
                .join(Roster, Roster.id == RosterSlot.roster_id)
                .where(Roster.state == "PUBLISHED", Assignment.voided.is_(False))
            )
        ).all():
            if not _in_scope(r.station_id):
                continue
            if a.during_start and not _in_date_range(a.during_start.date()):
                continue
            p = p_map.get(a.personnel_id)
            tpl = tpl_map.get(rs.template_id)
            st = st_map.get(r.station_id)
            key = (p.label if p else a.personnel_id, st.name_en if st else str(r.station_id), tpl.code if tpl else str(rs.template_id))
            counts[key] = counts.get(key, 0) + 1
        repeated = [(k, v) for k, v in counts.items() if v >= 2]
        selected = repeated if repeated else list(counts.items())
        rows = [[k[0], k[1], k[2], v] for k, v in sorted(selected, key=lambda x: -x[1])[:100]]
        return headers, rows

    if code == "R7":
        headers = ["Station", "Slot Key", "Template", "Dominant Gate", "Suggestions"]
        rows = []
        for us, rs, r in (
            await db.execute(
                select(UnfilledSlot, RosterSlot, Roster)
                .join(RosterSlot, RosterSlot.id == UnfilledSlot.slot_id)
                .join(Roster, Roster.id == RosterSlot.roster_id)
                .where(Roster.state != "SUPERSEDED")
            )
        ).all():
            if not _in_scope(r.station_id):
                continue
            if rs.during_start and not _in_date_range(rs.during_start.date()):
                continue
            st = st_map.get(r.station_id)
            rc = us.root_cause or {}
            rows.append(
                [
                    st.name_en if st else r.station_id,
                    rs.slot_key,
                    rc.get("tpl_code", ""),
                    rc.get("dominant_gate", ""),
                    "; ".join(rc.get("suggestions", [])),
                ]
            )
        return headers, rows

    if code == "R9":
        headers = ["Incident ID", "Station", "Category", "Priority", "Status", "Responder", "Location", "Created At"]
        q = select(Incident).order_by(Incident.created_at.desc()).limit(200)
        if scope_set is not None:
            if not scope_set:
                return headers, []
            q = q.where(Incident.station_id.in_(scope_set))
        rows = []
        for inc in (await db.execute(q)).scalars().all():
            if inc.created_at and not _in_date_range(inc.created_at.date()):
                continue
            st = st_map.get(inc.station_id)
            rows.append(
                [
                    inc.id[:8],
                    st.name_en if st else inc.station_id,
                    inc.category,
                    inc.priority,
                    inc.status,
                    inc.owner or "Unassigned",
                    inc.location or "",
                    inc.created_at.isoformat() if inc.created_at else "",
                ]
            )
        return headers, rows

    # R8: Manual changes & override reasons
    headers = ["ID", "Station", "Action", "Removed", "Added", "SU Added", "SU Removed", "Reason Code", "Reason Text", "At"]
    q = select(Override).order_by(Override.id.desc())
    if scope_set is not None:
        if not scope_set:
            return headers, []
        q = q.where(Override.station_id.in_(scope_set))
    rows = []
    for ov in (await db.execute(q)).scalars().all():
        if ov.at and not _in_date_range(ov.at.date()):
            continue
        st = st_map.get(ov.station_id) if ov.station_id else None
        rem_p = p_map.get(ov.removed_personnel) if ov.removed_personnel else None
        add_p = p_map.get(ov.added_personnel) if ov.added_personnel else None
        rows.append(
            [
                ov.id,
                st.name_en if st else ov.station_id,
                ov.action,
                rem_p.label if rem_p else (ov.removed_personnel or ""),
                add_p.label if add_p else (ov.added_personnel or ""),
                float(ov.burden_su_added or 0),
                float(ov.burden_su_removed or 0),
                ov.reason_code,
                ov.reason_text,
                ov.at.isoformat() if ov.at else "",
            ]
        )
    return headers, rows


async def generate_report(
    db: AsyncSession,
    *,
    code: str,
    fmt: str,
    by_user: str,
    station_id: Optional[int] = None,
    allowed_stations: Optional[Sequence[int]] = None,
    period_key: Optional[str] = None,
    from_date: Optional[date] = None,
    to_date: Optional[date] = None,
) -> ReportJob:
    """Render report R1-R9 to disk (PDF/HTML or CSV) with SHA-256 footer."""
    code = code.upper()
    if code not in REPORT_CATALOG:
        raise ValueError(f"Unknown report code {code}")
    fmt = fmt.lower()
    if fmt not in {"pdf", "csv", "html"}:
        fmt = "csv"

    title_en, title_kn = REPORT_CATALOG[code]
    headers, rows = await _collect_report_rows(
        db,
        code,
        station_id=station_id,
        allowed_stations=allowed_stations,
        from_date=from_date,
        to_date=to_date,
    )
    generated_at = datetime.now(timezone.utc).isoformat()

    out_dir = settings.reports_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")

    if fmt == "csv":
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(headers)
        writer.writerows(rows)
        body_bytes = buf.getvalue().encode("utf-8")
        digest = sha256_hex(body_bytes)
        footer = f"\n# Report={code} GeneratedBy={by_user} At={generated_at} SHA256={digest}\n".encode("utf-8")
        final_bytes = body_bytes + footer
        file_path = out_dir / f"{code}_{stamp}.csv"
        file_path.write_bytes(final_bytes)
        stored_fmt = "csv"
    else:
        env = _get_jinja_env()
        tpl = env.get_template("report.html")
        pre_html = tpl.render(
            code=code,
            title_en=title_en,
            title_kn=title_kn,
            headers=headers,
            rows=rows,
            generated_at=generated_at,
            generated_by=by_user,
            sha256="PENDING",
            station_id=station_id,
        )
        digest = sha256_hex(pre_html)
        final_html = tpl.render(
            code=code,
            title_en=title_en,
            title_kn=title_kn,
            headers=headers,
            rows=rows,
            generated_at=generated_at,
            generated_by=by_user,
            sha256=digest,
            station_id=station_id,
        )
        if fmt == "pdf" and _HAS_WEASYPRINT and weasyprint is not None:
            file_path = out_dir / f"{code}_{stamp}.pdf"
            weasyprint.HTML(string=final_html).write_pdf(str(file_path))
            final_bytes = file_path.read_bytes()
            stored_fmt = "pdf"
        elif fmt == "pdf" and _HAS_FPDF and FPDF is not None:
            file_path = out_dir / f"{code}_{stamp}.pdf"
            final_bytes = _render_fpdf_a4(
                code=code,
                title_en=title_en,
                generated_at=generated_at,
                period_key=period_key,
                headers=headers,
                rows=rows,
                sha_hex=digest,
            )
            file_path.write_bytes(final_bytes)
            stored_fmt = "pdf"
        else:
            # Clean HTML fallback only when neither WeasyPrint nor fpdf2 is installed
            file_path = out_dir / f"{code}_{stamp}.html"
            final_bytes = final_html.encode("utf-8")
            file_path.write_bytes(final_bytes)
            stored_fmt = "html"

    final_sha_hex = sha256_hex(final_bytes)
    fallback_notice = (
        "HTML printable fallback generated because native WeasyPrint PDF libraries are unavailable in this environment."
        if fmt == "pdf" and stored_fmt == "html"
        else None
    )
    job = ReportJob(
        code=code,
        params={
            "station_id": station_id,
            "allowed_stations": sorted(allowed_stations) if allowed_stations is not None else None,
            "requested_fmt": fmt,
            "fallback_notice": fallback_notice,
            "period_key": period_key,
            "row_count": len(rows),
        },
        fmt=stored_fmt,
        file_path=str(file_path),
        sha256=sha256_bytes(final_bytes),
        sha256_hex=final_sha_hex,
        by_user=by_user,
        status="COMPLETED",
        at=datetime.now(timezone.utc),
    )
    db.add(job)
    await db.flush()
    return job
