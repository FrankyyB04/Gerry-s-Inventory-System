"""PDF and Excel exports for analytics and transaction records."""


from __future__ import annotations

import csv
from datetime import datetime, timedelta
from decimal import Decimal
import io
from io import BytesIO

from django.http import HttpResponse
from django.utils import timezone

EXPORT_MAX_TRANSACTIONS = 500
EXPORT_MAX_AUDIT_LOGS = 500

try:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    OPENPYXL_AVAILABLE = True
    BRAND_DARK = '512326'
    BRAND_ACCENT = 'C9972A'
    BRAND_SOFT = 'F5EFE8'
    HEADER_FILL = PatternFill('solid', fgColor=BRAND_DARK)
    HEADER_FONT = Font(color='FFFFFF', bold=True, size=11)
    TITLE_FONT = Font(color=BRAND_DARK, bold=True, size=14)
    SUB_FONT = Font(color='444444', size=10)
    LABEL_FONT = Font(color='666666', bold=True, size=10)
    BODY_FONT = Font(size=10)
    THIN = Side(style='thin', color='D8CEC4')
    BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
except Exception:  # pragma: no cover - depends on optional export dependency
    Workbook = None
    Alignment = Border = Font = PatternFill = Side = None
    get_column_letter = None
    OPENPYXL_AVAILABLE = False
    BRAND_DARK = '512326'
    BRAND_ACCENT = 'C9972A'
    BRAND_SOFT = 'F5EFE8'
    HEADER_FILL = HEADER_FONT = TITLE_FONT = SUB_FONT = LABEL_FONT = BODY_FONT = THIN = BORDER = None


def _money(value):
    try:
        return float(Decimal(value or 0))
    except Exception:
        return 0.0


def _autosize(ws, min_width=10, max_width=42):
    for col in ws.columns:
        max_len = 0
        col_letter = get_column_letter(col[0].column)
        for cell in col:
            val = '' if cell.value is None else str(cell.value)
            max_len = max(max_len, len(val))
        ws.column_dimensions[col_letter].width = min(max(max_len + 2, min_width), max_width)


def _style_header_row(ws, row=1):
    for cell in ws[row]:
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = Alignment(vertical='center', wrap_text=True)
        cell.border = BORDER
    ws.freeze_panes = ws.cell(row=row + 1, column=1)


def _style_data_rows(ws, start_row=2):
    for row in ws.iter_rows(min_row=start_row):
        for cell in row:
            cell.font = BODY_FONT
            cell.border = BORDER
            cell.alignment = Alignment(vertical='top', wrap_text=True)
            if isinstance(cell.value, float) and cell.number_format == 'General':
                pass


def _write_title_block(ws, title, subtitle, generated_at):
    ws['A1'] = title
    ws['A1'].font = TITLE_FONT
    ws['A2'] = subtitle
    ws['A2'].font = SUB_FONT
    ws['A3'] = f"Generated: {generated_at.strftime('%B %d, %Y %I:%M %p')}"
    ws['A3'].font = SUB_FONT
    ws.append([])


def _append_kv(ws, label, value, value_format=None):
    ws.append([label, value])
    row = ws.max_row
    ws.cell(row=row, column=1).font = LABEL_FONT
    ws.cell(row=row, column=1).fill = PatternFill('solid', fgColor=BRAND_SOFT)
    ws.cell(row=row, column=2).font = Font(size=11, bold=True, color=BRAND_DARK)
    if value_format:
        ws.cell(row=row, column=2).number_format = value_format
    for col in (1, 2):
        ws.cell(row=row, column=col).border = BORDER
        ws.cell(row=row, column=col).alignment = Alignment(vertical='center')


def build_analytics_workbook(*, kpis, daily_trend, top_consumed, employee_activity, transactions, departments, generated_at):
    if not OPENPYXL_AVAILABLE:
        raise RuntimeError('Excel export requires openpyxl. Install it with: pip install openpyxl')
    wb = Workbook()
    wb.remove(wb.active)

    ws = wb.create_sheet('Summary')
    _write_title_block(ws, "Gerry's Grill SM City Lucena — System Analytics", 'Branch valuation, deduction activity, and stock health snapshot.', generated_at)
    ws.append(['Metric', 'Value'])
    _style_header_row(ws, ws.max_row)
    metrics = [
        ('Total inventory value (on hand)', _money(kpis.get('total_value')), '₱#,##0.00'),
        ('Total ingredient records', kpis.get('total_items', 0), '0'),
        ('Healthy items', kpis.get('healthy_count', 0), '0'),
        ('Running out items', kpis.get('running_out_count', 0), '0'),
        ('Out of stock items', kpis.get('out_of_stock_count', 0), '0'),
        ('Deduction transactions', transactions.count(), '0'),
        ('Reversed transactions', transactions.filter(is_reversed=True).count(), '0'),
    ]
    for label, value, fmt in metrics:
        _append_kv(ws, label, value, fmt)
    ws.column_dimensions['A'].width = 38
    ws.column_dimensions['B'].width = 22

    ws = wb.create_sheet('Department Valuation')
    ws.append(['Department', 'Stock Value', 'Portfolio Share %', 'Low-Stock Alerts', 'Items'])
    _style_header_row(ws, 1)
    for d in departments:
        ws.append([d.get('name'), _money(d.get('value')), _money(d.get('share_pct')), d.get('alert_count', 0), d.get('count', 0)])
    for row in ws.iter_rows(min_row=2):
        row[1].number_format = '₱#,##0.00'
        row[2].number_format = '0.00'
    _style_data_rows(ws)
    _autosize(ws)

    ws = wb.create_sheet('Daily Trend')
    ws.append(['Date', 'Day', 'Deductions', 'Deducted Cost'])
    _style_header_row(ws, 1)
    for row in daily_trend:
        ws.append([row.get('date'), row.get('label'), row.get('count', 0), _money(row.get('cost'))])
    for row in ws.iter_rows(min_row=2):
        row[3].number_format = '₱#,##0.00'
    _style_data_rows(ws)
    _autosize(ws)

    ws = wb.create_sheet('Top Consumed')
    ws.append(['Ingredient', 'Unit', 'Qty Deducted', 'Total Cost'])
    _style_header_row(ws, 1)
    for row in top_consumed:
        ws.append([row.get('ingredient_name_snapshot'), row.get('unit_snapshot'), _money(row.get('total_qty')), _money(row.get('total_cost'))])
    for row in ws.iter_rows(min_row=2):
        row[2].number_format = '0.00'
        row[3].number_format = '₱#,##0.00'
    _style_data_rows(ws)
    _autosize(ws)

    ws = wb.create_sheet('Employee Activity')
    ws.append(['Employee', 'Account ID', 'Position', 'Deductions (30d)', 'Deducted Cost (30d)'])
    _style_header_row(ws, 1)
    for row in employee_activity:
        ws.append([
            row.get('performed_by__full_name'),
            row.get('performed_by__account_id'),
            row.get('performed_by__job_position'),
            row.get('deductions', 0),
            _money(row.get('cost')),
        ])
    for row in ws.iter_rows(min_row=2):
        row[4].number_format = '₱#,##0.00'
    _style_data_rows(ws)
    _autosize(ws)

    buf = BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf


def build_transactions_workbook(*, transactions, audit_logs, generated_at, filters_label):
    if not OPENPYXL_AVAILABLE:
        raise RuntimeError('Excel export requires openpyxl. Install it with: pip install openpyxl')
    wb = Workbook()
    wb.remove(wb.active)

    ws = wb.create_sheet('Deduction Ledger')
    _write_title_block(ws, "Gerry's Grill SM City Lucena — Deduction Records & History", filters_label, generated_at)
    ws.append(['Reference', 'Date/Time', 'Performed By', 'Account ID', 'Role', 'Position', 'Dishes', 'Ingredients Deducted', 'Total Cost', 'Status', 'Reversed By', 'Reversal Reason'])
    _style_header_row(ws, ws.max_row)
    for txn in transactions:
        dishes = '; '.join(
            f"{d.get('name', 'Dish')} x{d.get('orders') if d.get('orders') is not None else d.get('qty', 0)}"
            for d in (txn.dish_orders_snapshot or [])
        )
        ingredients = '; '.join(f"{i.ingredient_name_snapshot} -{i.quantity_deducted:g} {i.unit_snapshot}" for i in txn.items.all())
        ws.append([
            txn.reference_code,
            timezone.localtime(txn.created_at).strftime('%Y-%m-%d %I:%M %p'),
            txn.performed_by.full_name,
            txn.performed_by.account_id,
            txn.performed_by.role,
            txn.performed_by.job_position,
            dishes,
            ingredients,
            _money(txn.total_ingredient_cost),
            'Reversed' if txn.is_reversed else 'Completed',
            txn.reversed_by.full_name if txn.reversed_by else '',
            txn.reversal_note,
        ])
    for row in ws.iter_rows(min_row=6):
        row[8].number_format = '₱#,##0.00'
    _style_data_rows(ws, start_row=6)
    _autosize(ws)

    ws = wb.create_sheet('Audit Trail')
    _write_title_block(ws, "Gerry's Grill SM City Lucena — Inventory Audit Trail", filters_label, generated_at)
    ws.append(['Date/Time', 'Action', 'Actor', 'Account ID', 'Role', 'Position', 'Target', 'Details'])
    _style_header_row(ws, ws.max_row)
    for log in audit_logs:
        ws.append([
            timezone.localtime(log.created_at).strftime('%Y-%m-%d %I:%M %p'),
            log.get_action_type_display(),
            log.actor.full_name,
            log.actor.account_id,
            log.actor_role or log.actor.role,
            log.actor_job_position or log.actor.job_position,
            log.target_label,
            log.summary,
        ])
    _style_data_rows(ws, start_row=6)
    _autosize(ws)

    buf = BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf


def _pdf_response(filename, title, subtitle, sections):
    # Matplotlib PdfPages gives us a dependency-free (already installed) PDF export.
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from matplotlib.backends.backend_pdf import PdfPages

    buf = BytesIO()
    with PdfPages(buf) as pdf:
        for section in sections:
            fig, ax = plt.subplots(figsize=(11.69, 8.27))  # A4 landscape
            ax.axis('off')
            fig.patch.set_facecolor('white')
            ax.text(0.02, 0.96, title, fontsize=18, fontweight='bold', color='#512326', va='top')
            ax.text(0.02, 0.92, subtitle, fontsize=10, color='#444444', va='top')
            ax.text(0.02, 0.89, section.get('heading', ''), fontsize=13, fontweight='bold', color='#2b1c17', va='top')

            rows = section.get('rows', [])
            headers = section.get('headers', [])
            if headers:
                display_rows = rows[:28]
                table = ax.table(cellText=display_rows, colLabels=headers, loc='upper left', bbox=[0.02, 0.03, 0.96, 0.80], cellLoc='left')
                table.auto_set_font_size(False)
                table.set_fontsize(8)
                table.scale(1, 1.25)
                for (r, c), cell in table.get_celld().items():
                    cell.set_edgecolor('#d8cec4')
                    if r == 0:
                        cell.set_facecolor('#512326')
                        cell.set_text_props(color='white', fontweight='bold')
                    elif r % 2 == 0:
                        cell.set_facecolor('#f8f3ee')
                if len(rows) > len(display_rows):
                    ax.text(0.02, 0.015, f"Showing first {len(display_rows)} of {len(rows)} rows. Use Excel export for the full record.", fontsize=8, color='#7a1d1d')
            else:
                ax.text(0.02, 0.80, 'No data available.', fontsize=11, color='#444444', va='top')
            pdf.savefig(fig, bbox_inches='tight')
            plt.close(fig)
    buf.seek(0)
    resp = HttpResponse(buf.getvalue(), content_type='application/pdf')
    resp['Content-Disposition'] = f'attachment; filename="{filename}"'
    return resp


def excel_response(buf, filename):
    resp = HttpResponse(buf.getvalue(), content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    resp['Content-Disposition'] = f'attachment; filename="{filename}"'
    return resp

def get_filtered_transparency_data(request):
    """Shared period, date, and keyword filter logic for PDF and Excel transparency reports."""
    from decimal import InvalidOperation
    from django.utils.dateparse import parse_date
    from accounts.models import AccountUser
    from .models import DeductionTransaction, InventoryAuditLog

    date_str = request.GET.get('date', '').strip()
    period = request.GET.get('period', 'all').strip().lower()
    if not date_str or period not in ('day', 'week', 'month', 'year', 'all'):
        period = 'all'

    search_q = (request.GET.get('q') or request.GET.get('txn_q') or '').strip().lower()
    txn_status = request.GET.get('txn_status', '').strip()
    txn_role = request.GET.get('txn_role', '').strip()
    txn_position = request.GET.get('txn_position', '').strip()
    txn_from = request.GET.get('txn_from', '').strip()
    txn_to = request.GET.get('txn_to', '').strip()
    total_min = request.GET.get('total_min', '').strip()
    total_max = request.GET.get('total_max', '').strip()

    tz = timezone.get_current_timezone()
    now_local = timezone.localtime(timezone.now(), tz)

    target_date = now_local.date()
    if date_str:
        try:
            target_date = datetime.strptime(date_str, "%Y-%m-%d").date()
            if period == 'all':
                period = 'day'
        except ValueError:
            target_date = now_local.date()
            period = 'all'

    start_dt = None
    end_dt = None
    period_label = "All Recorded Dates"

    if period == 'day':
        start_dt = timezone.make_aware(datetime.combine(target_date, datetime.min.time()), tz)
        end_dt = timezone.make_aware(datetime.combine(target_date, datetime.max.time()), tz)
        period_label = f"Specific Day ({target_date.strftime('%b %d, %Y')})"
    elif period == 'week':
        week_start = target_date - timedelta(days=target_date.weekday())
        week_end = week_start + timedelta(days=6)
        start_dt = timezone.make_aware(datetime.combine(week_start, datetime.min.time()), tz)
        end_dt = timezone.make_aware(datetime.combine(week_end, datetime.max.time()), tz)
        period_label = f"Week ({week_start.strftime('%b %d, %Y')} - {week_end.strftime('%b %d, %Y')})"
    elif period == 'month':
        month_start = target_date.replace(day=1)
        if month_start.month == 12:
            next_month = month_start.replace(year=month_start.year + 1, month=1, day=1)
        else:
            next_month = month_start.replace(month=month_start.month + 1, day=1)
        start_dt = timezone.make_aware(datetime.combine(month_start, datetime.min.time()), tz)
        end_dt = timezone.make_aware(datetime.combine(next_month, datetime.min.time()), tz) - timedelta(microseconds=1)
        period_label = f"Month ({month_start.strftime('%B %Y')})"
    elif period == 'year':
        year_start = target_date.replace(month=1, day=1)
        year_end = target_date.replace(month=12, day=31)
        start_dt = timezone.make_aware(datetime.combine(year_start, datetime.min.time()), tz)
        end_dt = timezone.make_aware(datetime.combine(year_end, datetime.max.time()), tz)
        period_label = f"Year ({target_date.year})"

    txn_qs = DeductionTransaction.objects.select_related('performed_by', 'reversed_by').prefetch_related('items')
    audit_qs = InventoryAuditLog.objects.select_related('actor')

    if start_dt is not None and end_dt is not None:
        txn_qs = txn_qs.filter(created_at__range=(start_dt, end_dt))
        audit_qs = audit_qs.filter(created_at__range=(start_dt, end_dt))

    if txn_status == 'COMPLETED':
        txn_qs = txn_qs.filter(is_reversed=False)
    elif txn_status == 'REVERSED':
        txn_qs = txn_qs.filter(is_reversed=True)

    valid_roles = {choice for choice, _label in AccountUser.Role.choices}
    if txn_role in valid_roles:
        txn_qs = txn_qs.filter(performed_by__role=txn_role)
    if txn_position:
        txn_qs = txn_qs.filter(performed_by__job_position=txn_position)

    parsed_from = parse_date(txn_from) if txn_from else None
    parsed_to = parse_date(txn_to) if txn_to else None
    if parsed_from:
        txn_qs = txn_qs.filter(created_at__date__gte=parsed_from)
    if parsed_to:
        txn_qs = txn_qs.filter(created_at__date__lte=parsed_to)

    def _parse_dec(raw):
        if not raw:
            return None
        try:
            val = Decimal(raw)
        except (InvalidOperation, TypeError, ValueError):
            return None
        return val if val.is_finite() else None

    parsed_min = _parse_dec(total_min)
    parsed_max = _parse_dec(total_max)
    if parsed_min is not None:
        txn_qs = txn_qs.filter(total_ingredient_cost__gte=parsed_min)
    if parsed_max is not None:
        txn_qs = txn_qs.filter(total_ingredient_cost__lte=parsed_max)

    filtered_txns = []
    txns_truncated = False
    for txn in txn_qs:
        actor_name = getattr(txn.performed_by, 'full_name', '') or ''
        actor_id = getattr(txn.performed_by, 'account_id', '') or ''
        actor_pos = getattr(txn.performed_by, 'job_position', '') or ''
        dishes_txt = ", ".join(
            f"{d.get('orders') if d.get('orders') is not None else d.get('qty', 0)}x {d.get('name', '')}"
            for d in (txn.dish_orders_snapshot or [])
        )
        items_list = list(txn.items.all())
        items_txt = ", ".join(
            f"{it.ingredient_name_snapshot} ({it.quantity_deducted} {it.unit_snapshot} @ PHP {it.unit_price_snapshot:,.2f})"
            for it in items_list
        )
        status_label = 'Reversed' if txn.is_reversed else 'Completed'
        haystack = f"{txn.reference_code} {actor_name} {actor_id} {actor_pos} {dishes_txt} {items_txt} {status_label}".lower()
        if not search_q or search_q in haystack:
            if len(filtered_txns) >= EXPORT_MAX_TRANSACTIONS:
                txns_truncated = True
                break
            filtered_txns.append({
                'txn': txn,
                'actor_name': actor_name,
                'actor_id': actor_id,
                'actor_pos': actor_pos,
                'dishes_txt': dishes_txt,
                'items_list': items_list,
                'items_txt': items_txt,
            })

    filtered_audits = []
    audits_truncated = False
    for log in audit_qs:
        actor_name = getattr(log.actor, 'full_name', '') or ''
        actor_id = getattr(log.actor, 'account_id', '') or ''
        haystack = f"{log.get_action_type_display()} {actor_name} {actor_id} {log.target_label} {log.summary}".lower()
        if not search_q or search_q in haystack:
            if len(filtered_audits) >= EXPORT_MAX_AUDIT_LOGS:
                audits_truncated = True
                break
            filtered_audits.append({
                'log': log,
                'actor_name': actor_name,
                'actor_id': actor_id,
            })

    if txns_truncated or audits_truncated:
        period_label = f"{period_label} [Capped at {EXPORT_MAX_TRANSACTIONS} rows/section]"

    completed_count = sum(1 for row in filtered_txns if not row['txn'].is_reversed)
    reversed_count = sum(1 for row in filtered_txns if row['txn'].is_reversed)
    active_total = sum(
        (row['txn'].total_ingredient_cost for row in filtered_txns if not row['txn'].is_reversed),
        Decimal('0.00'),
    ).quantize(Decimal('0.01'))
    reversed_total = sum(
        (row['txn'].total_ingredient_cost for row in filtered_txns if row['txn'].is_reversed),
        Decimal('0.00'),
    ).quantize(Decimal('0.01'))
    gross_txn_total = (active_total + reversed_total).quantize(Decimal('0.01'))

    return {
        'period': period,
        'target_date': target_date,
        'period_label': period_label,
        'search_q': search_q,
        'tz': tz,
        'now_local': now_local,
        'filtered_txns': filtered_txns,
        'filtered_audits': filtered_audits,
        'txns_truncated': txns_truncated,
        'audits_truncated': audits_truncated,
        'completed_count': completed_count,
        'reversed_count': reversed_count,
        'active_total': active_total,
        'reversed_total': reversed_total,
        'gross_txn_total': gross_txn_total,
    }


def _pdf_escape(text: str) -> str:
    safe = (
        (text or "")
        .replace("₱", "PHP ")
        .replace("—", " - ")
        .replace("–", " - ")
        .replace("·", "-")
    )
    safe = safe.encode("latin-1", errors="replace").decode("latin-1")
    return safe.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _wrap_pdf_text(text: str, max_chars: int = 80) -> list[str]:
    words = (text or "").split()
    if not words:
        return [""]
    lines: list[str] = []
    cur = words[0]
    for w in words[1:]:
        if len(cur) + 1 + len(w) <= max_chars:
            cur += " " + w
        else:
            lines.append(cur)
            cur = w
    lines.append(cur)
    return lines


def _build_styled_pdf(page_streams: list[str]) -> bytes:
    """Compile styled PDF 1.4 vector + typography page streams into raw PDF bytes."""
    objects: list[bytes] = []

    def add_obj(data: bytes) -> int:
        objects.append(data)
        return len(objects)

    catalog_id = add_obj(b"")
    pages_id = add_obj(b"")
    font_reg_id = add_obj(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
    font_bold_id = add_obj(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>")

    page_ids: list[int] = []
    for stream_str in page_streams:
        stream_bytes = stream_str.encode("latin-1", errors="replace")
        content_id = add_obj(
            f"<< /Length {len(stream_bytes)} >>\nstream\n".encode("latin-1")
            + stream_bytes
            + b"\nendstream"
        )
        page_id = add_obj(
            f"<< /Type /Page /Parent {pages_id} 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 {font_reg_id} 0 R /F2 {font_bold_id} 0 R >> >> "
            f"/Contents {content_id} 0 R >>".encode("latin-1")
        )
        page_ids.append(page_id)

    kids_str = " ".join(f"{pid} 0 R" for pid in page_ids)
    objects[pages_id - 1] = f"<< /Type /Pages /Kids [ {kids_str} ] /Count {len(page_ids)} >>".encode("latin-1")
    objects[catalog_id - 1] = f"<< /Type /Catalog /Pages {pages_id} 0 R >>".encode("latin-1")

    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets: list[int] = [0]
    for idx, obj_bytes in enumerate(objects, start=1):
        offsets.append(len(out))
        out.extend(f"{idx} 0 obj\n".encode("latin-1"))
        out.extend(obj_bytes)
        out.extend(b"\nendobj\n")

    xref_pos = len(out)
    out.extend(f"xref\n0 {len(objects) + 1}\n".encode("latin-1"))
    out.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("latin-1"))

    out.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root {catalog_id} 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode(
            "latin-1"
        )
    )
    return bytes(out)


def build_styled_transparency_pdf(request) -> HttpResponse:
    """Generates a multi-page executive PDF transparency report."""
    data = get_filtered_transparency_data(request)
    tz = data['tz']
    now_local = data['now_local']
    period_label = data['period_label']
    search_q = data['search_q']
    filtered_txns = data['filtered_txns']
    filtered_audits = data['filtered_audits']

    C_MAROON = (0.43, 0.08, 0.11)
    C_GOLD = (0.83, 0.65, 0.22)
    C_DARK = (0.12, 0.14, 0.17)
    C_MUTED = (0.35, 0.39, 0.44)
    C_LIGHT_BG = (0.97, 0.97, 0.98)
    C_ZEBRA = (0.985, 0.985, 0.99)
    C_BORDER = (0.83, 0.85, 0.88)
    C_GREEN_BG = (0.88, 0.96, 0.90)
    C_GREEN_FG = (0.08, 0.42, 0.20)
    C_AMBER_BG = (0.99, 0.94, 0.85)
    C_AMBER_FG = (0.62, 0.33, 0.04)

    pages_ops: list[list[str]] = []
    ops: list[str] = []
    y = 756.0
    LEFT = 36.0
    RIGHT = 576.0
    WIDTH = RIGHT - LEFT

    COL_REF_X = LEFT + 6
    COL_STAFF_X = LEFT + 118
    COL_DETAIL_X = LEFT + 202
    COL_STATUS_X = LEFT + 392
    COL_COST_RIGHT = RIGHT - 6

    def fill_rect(x: float, y_bottom: float, w: float, h: float, rgb: tuple[float, float, float]):
        ops.append(f"{rgb[0]:.3f} {rgb[1]:.3f} {rgb[2]:.3f} rg {x:.1f} {y_bottom:.1f} {w:.1f} {h:.1f} re f")

    def stroke_rect(x: float, y_bottom: float, w: float, h: float, rgb: tuple[float, float, float], lw: float = 0.6):
        ops.append(f"{lw:.2f} w {rgb[0]:.3f} {rgb[1]:.3f} {rgb[2]:.3f} RG {x:.1f} {y_bottom:.1f} {w:.1f} {h:.1f} re S")

    def draw_line(x1: float, y1: float, x2: float, y2: float, rgb: tuple[float, float, float], lw: float = 0.6):
        ops.append(f"{lw:.2f} w {rgb[0]:.3f} {rgb[1]:.3f} {rgb[2]:.3f} RG {x1:.1f} {y1:.1f} m {x2:.1f} {y2:.1f} l S")

    def draw_text(x: float, y_pos: float, text: str, size: float = 9.0, bold: bool = False, rgb: tuple[float, float, float] = C_DARK):
        font = "/F2" if bold else "/F1"
        ops.append(
            f"BT {font} {size:.1f} Tf {rgb[0]:.3f} {rgb[1]:.3f} {rgb[2]:.3f} rg "
            f"1 0 0 1 {x:.1f} {y_pos:.1f} Tm ({_pdf_escape(text)}) Tj ET"
        )

    def draw_text_right(x_right: float, y_pos: float, text: str, size: float = 9.0, bold: bool = False, rgb: tuple[float, float, float] = C_DARK):
        approx_w = len(text) * size * (0.50 if bold else 0.46)
        draw_text(max(LEFT + 4, x_right - approx_w), y_pos, text, size=size, bold=bold, rgb=rgb)

    def draw_section_bar(title: str, subtitle_right: str = ""):
        nonlocal y
        fill_rect(LEFT, y - 20, WIDTH, 20, C_MAROON)
        draw_text(LEFT + 10, y - 13.5, title, size=9.2, bold=True, rgb=(1, 1, 1))
        if subtitle_right:
            draw_text_right(RIGHT - 10, y - 13.5, subtitle_right, size=7.8, bold=False, rgb=(0.98, 0.92, 0.85))
        y -= 22

    def draw_txn_table_header():
        nonlocal y
        fill_rect(LEFT, y - 18, WIDTH, 18, (0.93, 0.94, 0.96))
        stroke_rect(LEFT, y - 18, WIDTH, 18, C_BORDER, 0.6)
        draw_text(COL_REF_X, y - 12.5, "TRANSACTION REF / DATE", size=7.0, bold=True, rgb=C_MUTED)
        draw_text(COL_STAFF_X, y - 12.5, "STAFF & ROLE", size=7.0, bold=True, rgb=C_MUTED)
        draw_text(COL_DETAIL_X, y - 12.5, "DISHES & INGREDIENTS BREAKDOWN", size=7.0, bold=True, rgb=C_MUTED)
        draw_text(COL_STATUS_X, y - 12.5, "STATUS", size=7.0, bold=True, rgb=C_MUTED)
        draw_text_right(COL_COST_RIGHT, y - 12.5, "EST. COST", size=7.0, bold=True, rgb=C_MUTED)
        y -= 18

    def draw_audit_table_header():
        nonlocal y
        fill_rect(LEFT, y - 18, WIDTH, 18, (0.93, 0.94, 0.96))
        stroke_rect(LEFT, y - 18, WIDTH, 18, C_BORDER, 0.6)
        draw_text(LEFT + 6, y - 12.5, "TIMESTAMP", size=7.0, bold=True, rgb=C_MUTED)
        draw_text(LEFT + 96, y - 12.5, "ACTION", size=7.0, bold=True, rgb=C_MUTED)
        draw_text(LEFT + 190, y - 12.5, "PERFORMED BY", size=7.0, bold=True, rgb=C_MUTED)
        draw_text(LEFT + 305, y - 12.5, "TARGET & AUDIT SUMMARY", size=7.0, bold=True, rgb=C_MUTED)
        y -= 18

    def start_page(is_first: bool):
        nonlocal ops, y
        ops = []
        y = 756.0
        if is_first:
            fill_rect(LEFT, y - 58, WIDTH, 58, C_MAROON)
            fill_rect(LEFT, y - 61, WIDTH, 3, C_GOLD)
            draw_text(LEFT + 14, y - 22, "GERRY'S GRILL - SM CITY LUCENA", size=13.5, bold=True, rgb=(1, 1, 1))
            draw_text(LEFT + 14, y - 37, "INVENTORY & TRANSACTION TRANSPARENCY STATEMENT", size=9.2, bold=True, rgb=(0.98, 0.89, 0.68))
            draw_text(
                LEFT + 14,
                y - 50,
                f"Report Scope: {period_label}   |   Generated: {now_local.strftime('%b %d, %Y %I:%M %p')}",
                size=7.6,
                bold=False,
                rgb=(0.96, 0.94, 0.94),
            )
            draw_text_right(RIGHT - 14, y - 22, f"Prepared By: {request.user.full_name}", size=7.8, bold=True, rgb=(1, 1, 1))
            draw_text_right(RIGHT - 14, y - 35, f"Account ID: {request.user.account_id}", size=7.6, bold=False, rgb=(0.96, 0.94, 0.94))
            if search_q:
                draw_text_right(RIGHT - 14, y - 48, f"Keyword: {search_q}", size=7.4, bold=False, rgb=(0.98, 0.89, 0.68))

            y -= 72

            gap = 8.0
            card_w = (WIDTH - (3 * gap)) / 4.0
            card_h = 46.0
            cards = [
                ("NET DEDUCTED COST", f"PHP {data['active_total']:,.2f}", f"{data['completed_count']} completed batch(es)", C_GREEN_FG),
                ("REVERSED DEDUCTIONS", f"PHP {data['reversed_total']:,.2f}", f"{data['reversed_count']} reversed batch(es)", C_AMBER_FG),
                ("GROSS TXN VOLUME", f"PHP {data['gross_txn_total']:,.2f}", f"{len(filtered_txns)} total transaction(s)", C_MAROON),
                ("AUDIT TRAIL EVENTS", f"{len(filtered_audits)} Event(s)", "Stockroom & recipe logs", C_DARK),
            ]
            for idx, (lbl, val, sub, val_rgb) in enumerate(cards):
                cx = LEFT + idx * (card_w + gap)
                fill_rect(cx, y - card_h, card_w, card_h, C_LIGHT_BG)
                stroke_rect(cx, y - card_h, card_w, card_h, C_BORDER, 0.7)
                fill_rect(cx, y - 3, card_w, 3, val_rgb)
                draw_text(cx + 8, y - 13, lbl, size=6.5, bold=True, rgb=C_MUTED)
                draw_text(cx + 8, y - 26, val, size=9.5, bold=True, rgb=val_rgb)
                draw_text(cx + 8, y - 38, sub, size=6.9, bold=False, rgb=C_DARK)

            y -= (card_h + 14)
        else:
            fill_rect(LEFT, y - 24, WIDTH, 24, C_MAROON)
            draw_text(LEFT + 10, y - 15.5, "GERRY'S GRILL - SM CITY LUCENA  |  TRANSPARENCY REPORT", size=8.6, bold=True, rgb=(1, 1, 1))
            draw_text_right(RIGHT - 10, y - 15.5, period_label, size=7.8, bold=False, rgb=(0.98, 0.89, 0.68))
            y -= 34

    def new_page_if_needed(required_height: float, repeat_header_fn=None):
        nonlocal y
        if y - required_height < 48.0:
            pages_ops.append(ops)
            start_page(False)
            if repeat_header_fn:
                repeat_header_fn()

    start_page(True)

    draw_section_bar(
        "1. INGREDIENT DEDUCTION & REVERSAL LEDGER",
        f"{len(filtered_txns)} record(s)  |  Net Active: PHP {data['active_total']:,.2f}",
    )
    draw_txn_table_header()

    if not filtered_txns:
        stroke_rect(LEFT, y - 28, WIDTH, 28, C_BORDER, 0.6)
        draw_text(LEFT + 12, y - 17, "No deduction transactions matched the selected period or keyword filter.", size=8.5, rgb=C_MUTED)
        y -= 38
    else:
        for idx, row in enumerate(filtered_txns):
            txn = row['txn']
            ts_local = timezone.localtime(txn.created_at, tz).strftime('%b %d, %Y %I:%M %p')
            dishes_lines = _wrap_pdf_text(f"Dishes: {row['dishes_txt'] or 'N/A'}", 36)
            items_lines = _wrap_pdf_text(f"Items: {row['items_txt'] or 'N/A'}", 36)
            rev_lines = []
            if txn.is_reversed and txn.reversal_note:
                rev_by = getattr(txn.reversed_by, 'full_name', '') or ''
                rev_lines = _wrap_pdf_text(f"Reversed by {rev_by}: {txn.reversal_note}", 36)

            detail_lines = dishes_lines + items_lines + rev_lines
            row_h = max(34.0, 12.0 + len(detail_lines) * 9.5)

            new_page_if_needed(row_h + 6, repeat_header_fn=draw_txn_table_header)

            row_top = y
            row_bottom = y - row_h
            if idx % 2 == 1:
                fill_rect(LEFT, row_bottom, WIDTH, row_h, C_ZEBRA)
            stroke_rect(LEFT, row_bottom, WIDTH, row_h, C_BORDER, 0.5)

            draw_text(COL_REF_X, row_top - 12, txn.reference_code[:24], size=7.2, bold=True, rgb=C_DARK)
            draw_text(COL_REF_X, row_top - 22, ts_local, size=6.8, bold=False, rgb=C_MUTED)

            draw_text(COL_STAFF_X, row_top - 12, row['actor_name'][:17], size=7.2, bold=True, rgb=C_DARK)
            draw_text(COL_STAFF_X, row_top - 21, row['actor_id'][:17], size=6.7, bold=False, rgb=C_MUTED)
            if row['actor_pos']:
                draw_text(COL_STAFF_X, row_top - 30, row['actor_pos'][:17], size=6.5, bold=False, rgb=C_MUTED)

            ly = row_top - 11.5
            for d_idx, dl in enumerate(detail_lines):
                is_first_dish = d_idx < len(dishes_lines)
                draw_text(COL_DETAIL_X, ly, dl, size=6.9, bold=is_first_dish, rgb=C_DARK if is_first_dish else C_MUTED)
                ly -= 9.5

            if txn.is_reversed:
                fill_rect(COL_STATUS_X, row_top - 18, 46, 12, C_AMBER_BG)
                draw_text(COL_STATUS_X + 4, row_top - 14.5, "REVERSED", size=6.0, bold=True, rgb=C_AMBER_FG)
            else:
                fill_rect(COL_STATUS_X, row_top - 18, 48, 12, C_GREEN_BG)
                draw_text(COL_STATUS_X + 4, row_top - 14.5, "COMPLETED", size=6.0, bold=True, rgb=C_GREEN_FG)

            draw_text_right(
                COL_COST_RIGHT,
                row_top - 14,
                f"PHP {txn.total_ingredient_cost:,.2f}",
                size=7.6,
                bold=True,
                rgb=C_AMBER_FG if txn.is_reversed else C_DARK,
            )

            y = row_bottom

        new_page_if_needed(24)
        fill_rect(LEFT, y - 22, WIDTH, 22, (0.94, 0.95, 0.97))
        stroke_rect(LEFT, y - 22, WIDTH, 22, C_BORDER, 0.7)
        draw_text(
            LEFT + 10,
            y - 14.5,
            f"LEDGER TOTALS ({data['completed_count']} Completed, {data['reversed_count']} Reversed)",
            size=7.6,
            bold=True,
            rgb=C_DARK,
        )
        draw_text_right(
            RIGHT - 10,
            y - 14.5,
            f"Net Completed: PHP {data['active_total']:,.2f}   |   Gross: PHP {data['gross_txn_total']:,.2f}",
            size=7.8,
            bold=True,
            rgb=C_MAROON,
        )
        y -= 34

    new_page_if_needed(56)
    draw_section_bar(
        "2. BRANCH INVENTORY ACTIVITY AUDIT TRAIL",
        f"{len(filtered_audits)} immutable audit event(s)",
    )
    draw_audit_table_header()

    if not filtered_audits:
        stroke_rect(LEFT, y - 28, WIDTH, 28, C_BORDER, 0.6)
        draw_text(LEFT + 12, y - 17, "No inventory audit trail events matched the selected period or keyword filter.", size=8.5, rgb=C_MUTED)
        y -= 34
    else:
        for idx, arow in enumerate(filtered_audits):
            log = arow['log']
            ts_local = timezone.localtime(log.created_at, tz).strftime('%b %d, %Y %I:%M %p')
            summary_lines = _wrap_pdf_text(f"{log.target_label} - {log.summary}", 48)
            row_h = max(24.0, 10.0 + len(summary_lines) * 9.2)

            new_page_if_needed(row_h + 6, repeat_header_fn=draw_audit_table_header)

            row_top = y
            row_bottom = y - row_h
            if idx % 2 == 1:
                fill_rect(LEFT, row_bottom, WIDTH, row_h, C_ZEBRA)
            stroke_rect(LEFT, row_bottom, WIDTH, row_h, C_BORDER, 0.5)

            draw_text(LEFT + 6, row_top - 12, ts_local, size=6.8, bold=False, rgb=C_MUTED)
            draw_text(LEFT + 96, row_top - 12, log.get_action_type_display()[:18], size=7.0, bold=True, rgb=C_MAROON)
            draw_text(LEFT + 190, row_top - 12, arow['actor_name'][:19], size=7.0, bold=True, rgb=C_DARK)
            draw_text(LEFT + 190, row_top - 21, arow['actor_id'][:19], size=6.6, bold=False, rgb=C_MUTED)

            ly = row_top - 11.5
            for s_idx, sl in enumerate(summary_lines):
                draw_text(LEFT + 305, ly, sl, size=7.0, bold=(s_idx == 0), rgb=C_DARK if s_idx == 0 else C_MUTED)
                ly -= 9.2

            y = row_bottom

    pages_ops.append(ops)

    total_pages = len(pages_ops)
    final_streams: list[str] = []
    for p_idx, p_ops in enumerate(pages_ops, start=1):
        ops = p_ops
        draw_line(LEFT, 36.0, RIGHT, 36.0, C_BORDER, 0.6)
        draw_text(LEFT, 24.0, "Gerry's Grill SM City Lucena - Official Inventory & Financial Transparency Record", size=7.2, bold=False, rgb=C_MUTED)
        draw_text_right(RIGHT, 24.0, f"Page {p_idx} of {total_pages}", size=7.4, bold=True, rgb=C_MUTED)
        final_streams.append("\n".join(ops))

    pdf_bytes = _build_styled_pdf(final_streams)
    filename = f"Gerrys_Grill_Lucena_Transparency_{data['period']}_{data['target_date'].strftime('%Y%m%d')}.pdf"
    response = HttpResponse(pdf_bytes, content_type="application/pdf")
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response


def build_styled_transparency_excel(request) -> HttpResponse:
    """Exports a 4-sheet formatted Excel (.xlsx) workbook with CSV fallback."""
    data = get_filtered_transparency_data(request)
    tz = data['tz']
    now_local = data['now_local']
    filtered_txns = data['filtered_txns']
    filtered_audits = data['filtered_audits']

    if not OPENPYXL_AVAILABLE:
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(["Gerry's Grill - SM City Lucena Transparency Export", data['period_label']])
        writer.writerow(["Completed Total (PHP)", f"{data['active_total']:.2f}", "Reversed Total (PHP)", f"{data['reversed_total']:.2f}", "Gross Total (PHP)", f"{data['gross_txn_total']:.2f}"])
        writer.writerow([])
        writer.writerow(["Transaction Ref", "Date & Time", "Performed By", "Account ID", "Position", "Dishes Issued", "Ingredients & Unit Prices", "Est. Cost (PHP)", "Status", "Reversal Note"])
        for row in filtered_txns:
            txn = row['txn']
            writer.writerow([
                txn.reference_code,
                timezone.localtime(txn.created_at, tz).strftime('%Y-%m-%d %I:%M %p'),
                row['actor_name'],
                row['actor_id'],
                row['actor_pos'],
                row['dishes_txt'],
                row['items_txt'],
                f"{txn.total_ingredient_cost:.2f}",
                "Reversed" if txn.is_reversed else "Completed",
                txn.reversal_note or "",
            ])
        resp = HttpResponse(output.getvalue(), content_type="text/csv; charset=utf-8")
        resp["Content-Disposition"] = f'attachment; filename="Gerrys_Grill_Lucena_Transparency_{data["period"]}_{data["target_date"].strftime("%Y%m%d")}.csv"'
        return resp

    wb = Workbook()

    maroon_fill = PatternFill(start_color="6E141C", end_color="6E141C", fill_type="solid")
    subhdr_fill = PatternFill(start_color="F3F4F6", end_color="F3F4F6", fill_type="solid")
    zebra_fill = PatternFill(start_color="FAFAFB", end_color="FAFAFB", fill_type="solid")
    green_fill = PatternFill(start_color="E6F7EC", end_color="E6F7EC", fill_type="solid")
    amber_fill = PatternFill(start_color="FEF3E2", end_color="FEF3E2", fill_type="solid")

    title_font = Font(name="Calibri", size=14, bold=True, color="FFFFFF")
    subtitle_font = Font(name="Calibri", size=10, italic=True, color="FDE8B2")
    tbl_hdr_font = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
    bold_font = Font(name="Calibri", size=10, bold=True, color="1F2937")
    reg_font = Font(name="Calibri", size=10, bold=False, color="1F2937")
    green_font = Font(name="Calibri", size=10, bold=True, color="166534")
    amber_font = Font(name="Calibri", size=10, bold=True, color="9A3412")

    thin_side = Side(border_style="thin", color="D1D5DB")
    cell_border = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)
    peso_fmt = '₱#,##0.00'

    def style_banner(ws, max_col: int, title_text: str):
        ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=max_col)
        ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=max_col)
        c1 = ws.cell(row=1, column=1, value=title_text)
        c2 = ws.cell(row=2, column=1, value=f"SM City Lucena  |  Scope: {data['period_label']}  |  Generated: {now_local.strftime('%b %d, %Y %I:%M %p')}")
        c1.font = title_font
        c2.font = subtitle_font
        for r in (1, 2):
            for col in range(1, max_col + 1):
                ws.cell(row=r, column=col).fill = maroon_fill
                ws.cell(row=r, column=col).alignment = Alignment(horizontal="left", vertical="center", indent=1)
        ws.row_dimensions[1].height = 24
        ws.row_dimensions[2].height = 18

    def apply_column_widths(ws, fixed_widths: dict[int, int], default_min: int = 16, max_w: int = 58):
        for col in ws.columns:
            col_idx = col[0].column
            col_letter = get_column_letter(col_idx)
            longest = fixed_widths.get(col_idx, default_min)
            for cell in col:
                if cell.row in (1, 2):
                    continue
                val_len = len(str(cell.value or ""))
                if val_len + 4 > longest:
                    longest = min(max_w, val_len + 4)
            ws.column_dimensions[col_letter].width = longest

    # SHEET 1: EXECUTIVE SUMMARY
    ws_sum = wb.active
    ws_sum.title = "Transparency Summary"
    style_banner(ws_sum, 4, "GERRY'S GRILL - TRANSPARENCY REPORT SUMMARY")

    summary_rows = [
        ("Report Period", data['period_label'], "Prepared By", f"{request.user.full_name} ({request.user.account_id})"),
        ("Keyword Filter", data['search_q'] or "None (All records in scope)", "Generated At", now_local.strftime('%Y-%m-%d %I:%M %p')),
        ("", "", "", ""),
        ("Completed Transactions Count", data['completed_count'], "Completed Deductions Total", float(data['active_total'])),
        ("Reversed Transactions Count", data['reversed_count'], "Reversed Deductions Total", float(data['reversed_total'])),
        ("Total Transactions Recorded", len(filtered_txns), "Gross Transaction Volume", float(data['gross_txn_total'])),
        ("Total Audit Trail Events", len(filtered_audits), "Branch Location", "SM City Lucena"),
    ]
    for offset, (k1, v1, k2, v2) in enumerate(summary_rows, start=4):
        if not k1:
            continue
        ws_sum.cell(row=offset, column=1, value=k1).font = bold_font
        ws_sum.cell(row=offset, column=1).fill = subhdr_fill
        ws_sum.cell(row=offset, column=2, value=v1).font = reg_font

        ws_sum.cell(row=offset, column=3, value=k2).font = bold_font
        ws_sum.cell(row=offset, column=3).fill = subhdr_fill
        c_v2 = ws_sum.cell(row=offset, column=4, value=v2)
        c_v2.font = bold_font if isinstance(v2, float) else reg_font
        if isinstance(v2, float):
            c_v2.number_format = peso_fmt

        for col in range(1, 5):
            ws_sum.cell(row=offset, column=col).border = cell_border
            ws_sum.cell(row=offset, column=col).alignment = Alignment(vertical="center")
        ws_sum.row_dimensions[offset].height = 20

    apply_column_widths(ws_sum, {1: 30, 2: 34, 3: 28, 4: 34}, default_min=20, max_w=46)

    # SHEET 2: DEDUCTION TRANSACTIONS
    ws_txn = wb.create_sheet("Deduction Transactions")
    txn_headers = [
        "Transaction Ref", "Date & Time", "Performed By", "Account ID",
        "Job Position", "Dishes Issued", "Ingredients & Unit Prices",
        "Est. Cost (PHP)", "Status", "Reversal Details",
    ]
    style_banner(ws_txn, len(txn_headers), "GERRY'S GRILL - DEDUCTION & REVERSAL TRANSACTIONS")

    hdr_row = 4
    ws_txn.row_dimensions[hdr_row].height = 22
    for c_idx, h_text in enumerate(txn_headers, start=1):
        cell = ws_txn.cell(row=hdr_row, column=c_idx, value=h_text)
        cell.font = tbl_hdr_font
        cell.fill = maroon_fill
        cell.border = cell_border
        cell.alignment = Alignment(horizontal="right" if "Cost" in h_text else "left", vertical="center")

    r_idx = hdr_row + 1
    for idx, row in enumerate(filtered_txns):
        txn = row['txn']
        rev_detail = f"By {getattr(txn.reversed_by, 'full_name', '') or ''}: {txn.reversal_note}" if txn.is_reversed else ""
        vals = [
            txn.reference_code,
            timezone.localtime(txn.created_at, tz).strftime('%Y-%m-%d %I:%M %p'),
            row['actor_name'],
            row['actor_id'],
            row['actor_pos'],
            row['dishes_txt'],
            row['items_txt'],
            float(txn.total_ingredient_cost),
            "Reversed" if txn.is_reversed else "Completed",
            rev_detail,
        ]
        ws_txn.row_dimensions[r_idx].height = 26
        for c_idx, val in enumerate(vals, start=1):
            cell = ws_txn.cell(row=r_idx, column=c_idx, value=val)
            cell.border = cell_border
            cell.font = bold_font if c_idx in (1, 8) else reg_font
            cell.alignment = Alignment(vertical="center", wrap_text=(c_idx in (6, 7, 10)))
            if idx % 2 == 1:
                cell.fill = zebra_fill
            if c_idx == 8:
                cell.number_format = peso_fmt
                cell.alignment = Alignment(horizontal="right", vertical="center")
            if c_idx == 9:
                cell.fill = amber_fill if txn.is_reversed else green_fill
                cell.font = amber_font if txn.is_reversed else green_font
                cell.alignment = Alignment(horizontal="center", vertical="center")
        r_idx += 1

    ws_txn.row_dimensions[r_idx].height = 22
    ws_txn.cell(row=r_idx, column=1, value="NET COMPLETED TOTAL").font = bold_font
    ws_txn.cell(row=r_idx, column=7, value=f"Completed: {data['completed_count']} | Reversed: {data['reversed_count']} (PHP {data['reversed_total']:,.2f})").font = bold_font
    tot_cell = ws_txn.cell(row=r_idx, column=8, value=float(data['active_total']))
    tot_cell.font = bold_font
    tot_cell.number_format = peso_fmt
    tot_cell.alignment = Alignment(horizontal="right", vertical="center")
    for c_idx in range(1, len(txn_headers) + 1):
        ws_txn.cell(row=r_idx, column=c_idx).fill = subhdr_fill
        ws_txn.cell(row=r_idx, column=c_idx).border = cell_border

    ws_txn.freeze_panes = "A5"
    apply_column_widths(ws_txn, {1: 28, 2: 24, 3: 24, 4: 18, 5: 20, 6: 30, 7: 50, 8: 20, 9: 15, 10: 30}, default_min=16, max_w=60)

    # SHEET 3: ITEMIZED INGREDIENT BREAKDOWN
    ws_items = wb.create_sheet("Ingredient Cost Breakdown")
    item_headers = [
        "Transaction Ref", "Date & Time", "Staff Name", "Ingredient",
        "Qty Deducted", "Unit", "Unit Price (PHP)", "Line Cost (PHP)", "Txn Status",
    ]
    style_banner(ws_items, len(item_headers), "GERRY'S GRILL - ITEMIZED INGREDIENT DEDUCTION BREAKDOWN")
    ws_items.row_dimensions[4].height = 22
    for c_idx, h_text in enumerate(item_headers, start=1):
        cell = ws_items.cell(row=4, column=c_idx, value=h_text)
        cell.font = tbl_hdr_font
        cell.fill = maroon_fill
        cell.border = cell_border
        cell.alignment = Alignment(horizontal="right" if any(k in h_text for k in ("Qty", "Price", "Cost")) else "left", vertical="center")

    ir_idx = 5
    for row in filtered_txns:
        txn = row['txn']
        ts_str = timezone.localtime(txn.created_at, tz).strftime('%Y-%m-%d %I:%M %p')
        for it in row['items_list']:
            line_cost = (Decimal(str(it.quantity_deducted)) * Decimal(str(it.unit_price_snapshot))).quantize(Decimal('0.01'))
            vals = [
                txn.reference_code,
                ts_str,
                f"{row['actor_name']} ({row['actor_id']})",
                it.ingredient_name_snapshot,
                float(it.quantity_deducted),
                it.unit_snapshot,
                float(it.unit_price_snapshot),
                float(line_cost),
                "Reversed" if txn.is_reversed else "Completed",
            ]
            ws_items.row_dimensions[ir_idx].height = 20
            for c_idx, val in enumerate(vals, start=1):
                cell = ws_items.cell(row=ir_idx, column=c_idx, value=val)
                cell.border = cell_border
                cell.font = reg_font
                if c_idx == 5:
                    cell.number_format = "0.000"
                    cell.alignment = Alignment(horizontal="right", vertical="center")
                elif c_idx in (7, 8):
                    cell.number_format = peso_fmt
                    cell.alignment = Alignment(horizontal="right", vertical="center")
            ir_idx += 1

    ws_items.freeze_panes = "A5"
    apply_column_widths(ws_items, {1: 28, 2: 24, 3: 28, 4: 36, 5: 16, 6: 14, 7: 18, 8: 18, 9: 15}, default_min=15, max_w=48)

    # SHEET 4: INVENTORY AUDIT TRAIL
    ws_aud = wb.create_sheet("Inventory Audit Trail")
    aud_headers = ["Timestamp", "Action Type", "Performed By", "Account ID", "Target", "Details"]
    style_banner(ws_aud, len(aud_headers), "GERRY'S GRILL - BRANCH INVENTORY ACTIVITY AUDIT TRAIL")
    ws_aud.row_dimensions[4].height = 22
    for c_idx, h_text in enumerate(aud_headers, start=1):
        cell = ws_aud.cell(row=4, column=c_idx, value=h_text)
        cell.font = tbl_hdr_font
        cell.fill = maroon_fill
        cell.border = cell_border
        cell.alignment = Alignment(horizontal="left", vertical="center")

    ar_idx = 5
    for idx, arow in enumerate(filtered_audits):
        log = arow['log']
        vals = [
            timezone.localtime(log.created_at, tz).strftime('%Y-%m-%d %I:%M %p'),
            log.get_action_type_display(),
            arow['actor_name'],
            arow['actor_id'],
            log.target_label,
            log.summary,
        ]
        ws_aud.row_dimensions[ar_idx].height = 24
        for c_idx, val in enumerate(vals, start=1):
            cell = ws_aud.cell(row=ar_idx, column=c_idx, value=val)
            cell.border = cell_border
            cell.font = bold_font if c_idx == 2 else reg_font
            cell.alignment = Alignment(vertical="center", wrap_text=(c_idx == 6))
            if idx % 2 == 1:
                cell.fill = zebra_fill
        ar_idx += 1

    ws_aud.freeze_panes = "A5"
    apply_column_widths(ws_aud, {1: 24, 2: 24, 3: 24, 4: 18, 5: 28, 6: 54}, default_min=18, max_w=64)

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)

    filename = f"Gerrys_Grill_Lucena_Transparency_{data['period']}_{data['target_date'].strftime('%Y%m%d')}.xlsx"
    response = HttpResponse(
        buf.getvalue(),
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response
