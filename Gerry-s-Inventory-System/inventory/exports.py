"""PDF and Excel exports for analytics and transaction records."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from io import BytesIO

from django.http import HttpResponse
from django.utils import timezone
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
        dishes = '; '.join(f"{d.get('name','Dish')} x{d.get('qty',0)}" for d in (txn.dish_orders_snapshot or []))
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
