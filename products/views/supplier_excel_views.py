import csv
import io
import json
import re
import zipfile
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.utils import timezone
from rest_framework import status
from rest_framework.decorators import (
    api_view,
    authentication_classes,
    parser_classes,
    permission_classes,
)
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from ..api_auth import RoleTokenAuthentication
from ..models import (
    Company,
    PendingSupplierBill,
    Supplier,
    SupplierBill,
    Supplieruser,
)


def _normalize_gst(raw):
    if raw is None:
        return ''
    return re.sub(r'[^A-Z0-9]', '', str(raw).strip().upper())


def _extract_gst_from_company(company):
    if not company:
        return ''
    direct = _normalize_gst(getattr(company, 'companygstnumber', '') or '')
    if direct:
        return direct
    addr = str(getattr(company, 'companyaddress', '') or '').upper()
    m = re.search(r'GST(?:IN|NO|NUMBER)?[:\s-]*([A-Z0-9]{10,20})', addr)
    if m:
        return _normalize_gst(m.group(1))
    return ''


def resolve_company_by_gst(gst_clean):
    """Find the single registered Company matching a normalized GSTIN."""
    if not gst_clean:
        return None
    try:
        exact = Company.objects.filter(companygstnumber__iexact=gst_clean).first()
        if exact:
            return exact
        for comp in Company.objects.exclude(companygstnumber__isnull=True).exclude(
            companygstnumber=''
        ):
            if _normalize_gst(comp.companygstnumber) == gst_clean:
                return comp
    except Exception:
        pass

    pattern = re.compile(
        r'(?<![A-Z0-9])' + re.escape(gst_clean) + r'(?![A-Z0-9])'
    )
    for comp in Company.objects.filter(companyaddress__icontains=gst_clean):
        normalized_addr = re.sub(
            r'[^A-Z0-9]+', ' ', str(comp.companyaddress or '').upper()
        )
        if pattern.search(normalized_addr):
            return comp
    return None


def _find_or_create_local_supplier(supplier_user, company):
    """Get or create the local Supplier record scoped strictly to one Company."""
    scoped = Supplier.objects.filter(companyid=company)
    local_supplier = None
    su_gst = _normalize_gst(getattr(supplier_user, 'supplierusergstnumber', '') or '')
    su_phone = str(getattr(supplier_user, 'supplieruserphone', '') or '').strip()
    su_name = str(getattr(supplier_user, 'suppliername', '') or '').strip()

    if su_gst:
        local_supplier = scoped.filter(suppliergst__iexact=su_gst).first()
    if not local_supplier and su_phone:
        local_supplier = scoped.filter(supplierphonenumber=su_phone).first()
    if not local_supplier and su_name:
        local_supplier = scoped.filter(suppliername__iexact=su_name).first()

    if local_supplier:
        update_fields = []
        if not local_supplier.isconnected:
            local_supplier.isconnected = 1
            update_fields.append('isconnected')
        if su_gst and not local_supplier.suppliergst:
            local_supplier.suppliergst = su_gst
            update_fields.append('suppliergst')
        if update_fields:
            local_supplier.save(update_fields=update_fields)
        return local_supplier

    return Supplier.objects.create(
        suppliername=su_name or supplier_user.supplierusername or 'Supplier',
        supplierphonenumber=su_phone or None,
        supplieraddress=getattr(supplier_user, 'supplieruseraddress', None),
        supplieremail=getattr(supplier_user, 'supplieruseremail', None),
        suppliergst=su_gst or None,
        isconnected=1,
        companyid=company,
        location_coordinates=getattr(supplier_user, 'location_coordinates', None),
    )


def _upsert_supplier_bill(
    local_supplier,
    bill_no,
    bill_date,
    due_date,
    bill_amount,
    paid_amount,
    balance,
    bill_type,
    narration,
):
    existing = SupplierBill.objects.filter(
        supplierid=local_supplier,
        supplierbillno__iexact=bill_no,
    ).first()
    if existing:
        existing.supplierbilldate = bill_date
        existing.supplierbillduedate = due_date
        existing.supplierbillamount = bill_amount
        existing.paidamount = paid_amount
        existing.balance = balance
        existing.supplierbilltype = bill_type
        existing.narration = narration
        existing.save()
        return existing, False

    created = SupplierBill.objects.create(
        supplierid=local_supplier,
        supplierbillno=bill_no,
        supplierbilldate=bill_date,
        supplierbillduedate=due_date,
        supplierbillamount=bill_amount,
        paidamount=paid_amount,
        balance=balance,
        supplierbilltype=bill_type,
        narration=narration,
    )
    return created, True


def reconcile_pending_bills_for_company(company):
    """Auto-link any staged Excel bills whose customer_gst matches this company."""
    gst_clean = _extract_gst_from_company(company)
    if not gst_clean:
        return 0
    try:
        pending_qs = list(
            PendingSupplierBill.objects.select_related('supplier_user').filter(
                customer_gst__iexact=gst_clean,
                status='pending',
            )
        )
    except Exception:
        return 0

    if not pending_qs:
        return 0

    linked = 0
    now = timezone.now()
    with transaction.atomic():
        for row in pending_qs:
            local_supplier = _find_or_create_local_supplier(
                row.supplier_user, company
            )
            _upsert_supplier_bill(
                local_supplier=local_supplier,
                bill_no=row.bill_no,
                bill_date=row.bill_date,
                due_date=row.due_date or (row.bill_date + timedelta(days=30)),
                bill_amount=row.bill_amount,
                paid_amount=row.paid_amount,
                balance=row.balance,
                bill_type=row.bill_type or 'Purchase',
                narration=row.narration or 'Imported via Supplier Excel',
            )
            row.status = 'mapped'
            row.mapped_company = company
            row.mapped_at = now
            row.save(
                update_fields=['status', 'mapped_company', 'mapped_at', 'updated_at']
            )
            linked += 1
    return linked


def _parse_decimal(val, default=Decimal('0.00')):
    if val is None or val == '':
        return default
    if isinstance(val, (int, float, Decimal)):
        try:
            return Decimal(str(val)).quantize(Decimal('0.01'))
        except (InvalidOperation, ValueError):
            return default
    cleaned = re.sub(r'[₹$,\s]', '', str(val).strip())
    if not cleaned:
        return default
    try:
        return Decimal(cleaned).quantize(Decimal('0.01'))
    except (InvalidOperation, ValueError):
        return default


def _parse_date_cell(val):
    if val is None or val == '':
        return None
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, date):
        return val
    if isinstance(val, (int, float)):
        try:
            if 1000 < val < 100000:
                return (datetime(1899, 12, 30) + timedelta(days=int(val))).date()
        except Exception:
            pass
    text = str(val).strip()
    if not text:
        return None
    for fmt in (
        '%Y-%m-%d',
        '%d-%m-%Y',
        '%d/%m/%Y',
        '%d-%b-%Y',
        '%d-%b-%y',
        '%m/%d/%Y',
        '%Y/%m/%d',
    ):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


_HEADER_ALIASES = {
    'customer_gst': {
        'gst',
        'gstin',
        'gstno',
        'gstnumber',
        'customergst',
        'customergstin',
        'partygst',
        'partygstin',
        'companygst',
        'companygstin',
        'companygstnumber',
        'buyergst',
        'buyergstin',
    },
    'customer_name': {
        'customer',
        'customername',
        'party',
        'partyname',
        'company',
        'companyname',
        'buyer',
        'buyername',
        'store',
        'storename',
    },
    'bill_no': {
        'billno',
        'billnumber',
        'invoiceno',
        'invoicenumber',
        'invno',
        'refno',
        'voucherno',
        'billid',
    },
    'bill_date': {
        'billdate',
        'date',
        'invoicedate',
        'voucherdate',
    },
    'due_date': {
        'duedate',
        'creditduedate',
        'paymentdue',
        'paymentduedate',
    },
    'amount': {
        'amount',
        'billamount',
        'total',
        'totalamount',
        'invoiceamount',
        'originalamount',
        'netamount',
    },
    'paid_amount': {
        'paid',
        'paidamount',
        'received',
        'receivedamount',
        'advance',
    },
    'balance': {
        'balance',
        'pending',
        'pendingbalance',
        'pendingamount',
        'dueamount',
        'closingbalance',
        'outstanding',
    },
    'bill_type': {
        'type',
        'billtype',
        'vouchertype',
    },
    'narration': {
        'narration',
        'notes',
        'note',
        'remarks',
        'remark',
        'description',
    },
}


def _canonical_header(raw_header):
    norm = re.sub(r'[^a-z0-9]', '', str(raw_header or '').strip().lower())
    for field, aliases in _HEADER_ALIASES.items():
        if norm in aliases:
            return field
    return None


def _col_ref_to_index(cell_ref):
    letters = ''.join(ch for ch in (cell_ref or '') if ch.isalpha()).upper()
    idx = 0
    for ch in letters:
        idx = idx * 26 + (ord(ch) - ord('A') + 1)
    return max(0, idx - 1)


def _extract_xlsx_via_stdlib(raw_bytes):
    """Zero-dependency .xlsx reader using zipfile + xml.etree.ElementTree."""
    with zipfile.ZipFile(io.BytesIO(raw_bytes)) as zf:
        names = set(zf.namelist())
        shared_strings = []
        if 'xl/sharedStrings.xml' in names:
            ss_root = ET.fromstring(zf.read('xl/sharedStrings.xml'))
            for si in ss_root.iter():
                if si.tag.endswith('}si') or si.tag == 'si':
                    parts = [
                        t.text or ''
                        for t in si.iter()
                        if t.tag.endswith('}t') or t.tag == 't'
                    ]
                    shared_strings.append(''.join(parts))

        sheet_paths = sorted(
            n for n in names if n.startswith('xl/worksheets/sheet') and n.endswith('.xml')
        )
        if not sheet_paths:
            return []

        sheet_root = ET.fromstring(zf.read(sheet_paths[0]))
        rows = []
        for row_el in sheet_root.iter():
            if not (row_el.tag.endswith('}row') or row_el.tag == 'row'):
                continue
            row_cells = {}
            max_col = -1
            for c_el in row_el:
                if not (c_el.tag.endswith('}c') or c_el.tag == 'c'):
                    continue
                col_idx = _col_ref_to_index(c_el.attrib.get('r', ''))
                if c_el.attrib.get('r', '') == '':
                    col_idx = max_col + 1
                max_col = max(max_col, col_idx)
                cell_type = c_el.attrib.get('t', '')

                val = None
                if cell_type == 'inlineStr':
                    parts = [
                        t.text or ''
                        for t in c_el.iter()
                        if t.tag.endswith('}t') or t.tag == 't'
                    ]
                    val = ''.join(parts)
                else:
                    v_el = next(
                        (
                            ch
                            for ch in c_el
                            if ch.tag.endswith('}v') or ch.tag == 'v'
                        ),
                        None,
                    )
                    if v_el is not None and v_el.text is not None:
                        raw_v = v_el.text
                        if cell_type == 's':
                            try:
                                val = shared_strings[int(raw_v)]
                            except (ValueError, IndexError):
                                val = raw_v
                        elif cell_type in ('str', 'b', 'e'):
                            val = raw_v
                        else:
                            try:
                                num = float(raw_v)
                                val = int(num) if num.is_integer() else num
                            except ValueError:
                                val = raw_v
                row_cells[col_idx] = val

            if max_col >= 0:
                rows.append([row_cells.get(i) for i in range(max_col + 1)])
        return rows


def _extract_rows_from_upload(uploaded_file):
    filename = str(getattr(uploaded_file, 'name', '') or '').lower()
    raw_bytes = uploaded_file.read()
    if filename.endswith('.csv'):
        text = raw_bytes.decode('utf-8-sig', errors='replace')
        reader = list(csv.reader(io.StringIO(text)))
        return reader, None

    if filename.endswith('.xls') and not filename.endswith('.xlsx'):
        return None, 'Legacy .xls binary format is not supported. Please save as .xlsx or .csv.'

    try:
        import openpyxl

        wb = openpyxl.load_workbook(
            io.BytesIO(raw_bytes), data_only=True, read_only=True
        )
        ws = wb.active
        rows = [list(r) for r in ws.iter_rows(values_only=True)]
        wb.close()
        return rows, None
    except ImportError:
        try:
            return _extract_xlsx_via_stdlib(raw_bytes), None
        except Exception as exc:
            return None, f'Unable to read Excel file: {exc}'
    except Exception as exc:
        return None, f'Unable to read Excel file: {exc}'


def _parse_sheet_to_normalized_rows(raw_rows, supplier_user):
    """Parse raw spreadsheet grid into validated bill dicts + row errors."""
    if not raw_rows or len(raw_rows) < 2:
        return None, 0, ['The uploaded sheet is empty or has no data rows.'], (
            'The uploaded sheet is empty or has no data rows.'
        )

    header_idx = None
    col_map = {}
    for idx, row in enumerate(raw_rows[:10]):
        candidate = {}
        for col_i, cell in enumerate(row):
            field = _canonical_header(cell)
            if field and field not in candidate:
                candidate[field] = col_i
        if 'customer_gst' in candidate and (
            'bill_no' in candidate or 'amount' in candidate
        ):
            header_idx = idx
            col_map = candidate
            break

    if header_idx is None:
        msg = (
            'Could not find required columns. Include columns for '
            '"Customer GST", "Bill No", and "Amount".'
        )
        return None, 0, [msg], msg

    missing_required = [
        col for col in ('customer_gst', 'bill_no', 'amount') if col not in col_map
    ]
    if missing_required:
        msg = f'Missing required column(s): {", ".join(missing_required)}'
        return None, 0, [msg], msg

    def _cell(row, key):
        c_idx = col_map.get(key)
        if c_idx is None or c_idx >= len(row):
            return None
        return row[c_idx]

    today = timezone.now().date()
    parsed = []
    errors = []
    skipped = 0

    for row_num, row in enumerate(raw_rows[header_idx + 1 :], start=header_idx + 2):
        if not row or all(cell is None or str(cell).strip() == '' for cell in row):
            continue

        gst_clean = _normalize_gst(_cell(row, 'customer_gst'))
        bill_no = str(_cell(row, 'bill_no') or '').strip()
        amount = _parse_decimal(_cell(row, 'amount'), default=Decimal('0.00'))

        if not gst_clean or not bill_no or amount <= Decimal('0.00'):
            skipped += 1
            if len(errors) < 10:
                errors.append(
                    f'Row {row_num}: Requires Customer GST, Bill No, and Amount > 0.'
                )
            continue

        bill_date = _parse_date_cell(_cell(row, 'bill_date')) or today
        due_date = _parse_date_cell(_cell(row, 'due_date')) or (
            bill_date + timedelta(days=30)
        )
        paid_raw = _cell(row, 'paid_amount')
        bal_raw = _cell(row, 'balance')
        paid_amount = _parse_decimal(paid_raw, default=Decimal('0.00'))
        if bal_raw is not None and str(bal_raw).strip() != '':
            balance = max(Decimal('0.00'), _parse_decimal(bal_raw, default=amount))
            if paid_raw is None or str(paid_raw).strip() == '':
                paid_amount = max(Decimal('0.00'), amount - balance)
        else:
            balance = max(Decimal('0.00'), amount - paid_amount)

        bill_type = str(_cell(row, 'bill_type') or 'Purchase').strip() or 'Purchase'
        narration = (
            str(_cell(row, 'narration') or '').strip()
            or f'Uploaded via Excel by {supplier_user.suppliername or "Supplier"}'
        )[:500]

        parsed.append({
            'row_number': row_num,
            'customer_gst': gst_clean,
            'customer_name': str(_cell(row, 'customer_name') or '').strip(),
            'bill_no': bill_no,
            'bill_date': bill_date,
            'due_date': due_date,
            'amount': amount,
            'paid_amount': paid_amount,
            'balance': balance,
            'bill_type': bill_type[:100],
            'narration': narration,
        })

    return parsed, skipped, errors, None


def _parse_json_submitted_rows(raw_items, supplier_user):
    """Validate and normalize rows sent from the Flutter preview screen."""
    today = timezone.now().date()
    parsed = []
    errors = []
    skipped = 0

    for idx, item in enumerate(raw_items, start=1):
        if not isinstance(item, dict):
            skipped += 1
            continue
        gst_clean = _normalize_gst(item.get('customer_gst'))
        bill_no = str(item.get('bill_no') or '').strip()
        amount = _parse_decimal(item.get('amount'), default=Decimal('0.00'))
        if not gst_clean or not bill_no or amount <= Decimal('0.00'):
            skipped += 1
            if len(errors) < 10:
                errors.append(
                    f'Item {idx}: Requires Customer GST, Bill No, and Amount > 0.'
                )
            continue

        bill_date = _parse_date_cell(item.get('bill_date')) or today
        due_date = _parse_date_cell(item.get('due_date')) or (
            bill_date + timedelta(days=30)
        )
        paid_amount = _parse_decimal(item.get('paid_amount'), default=Decimal('0.00'))
        bal_raw = item.get('balance')
        if bal_raw is not None and str(bal_raw).strip() != '':
            balance = max(Decimal('0.00'), _parse_decimal(bal_raw, default=amount))
        else:
            balance = max(Decimal('0.00'), amount - paid_amount)

        bill_type = str(item.get('bill_type') or 'Purchase').strip() or 'Purchase'
        narration = (
            str(item.get('narration') or '').strip()
            or f'Uploaded via Excel by {supplier_user.suppliername or "Supplier"}'
        )[:500]

        parsed.append({
            'row_number': item.get('row_number') or idx,
            'customer_gst': gst_clean,
            'customer_name': str(item.get('customer_name') or '').strip(),
            'bill_no': bill_no,
            'bill_date': bill_date,
            'due_date': due_date,
            'amount': amount,
            'paid_amount': paid_amount,
            'balance': balance,
            'bill_type': bill_type[:100],
            'narration': narration,
        })
    return parsed, skipped, errors


def _run_excel_upload_handler(request, force_preview=False):
    """Shared handler for preview and upload of supplier Excel bills."""
    if getattr(request.user, 'role', None) != 'supplier':
        return Response(
            {'error': 'Only a supplier account can upload customer bills.'},
            status=status.HTTP_403_FORBIDDEN,
        )

    supplier_user = Supplieruser.objects.filter(
        supplieruserid=getattr(request.user, 'supplier_user_id', None)
    ).first()
    if not supplier_user:
        return Response(
            {'error': 'Supplier profile not found.'},
            status=status.HTTP_404_NOT_FOUND,
        )

    if request.method == 'GET' and not force_preview:
        try:
            pending_rows = list(
                PendingSupplierBill.objects.filter(
                    supplier_user=supplier_user,
                    status='pending',
                ).order_by('-created_at', '-id')
            )
        except Exception:
            pending_rows = []
        return Response(
            {
                'pending_bills': [
                    {
                        'id': r.id,
                        'customer_gst': r.customer_gst,
                        'bill_no': r.bill_no,
                        'bill_date': str(r.bill_date),
                        'due_date': str(r.due_date) if r.due_date else '',
                        'amount': float(r.bill_amount),
                        'paid_amount': float(r.paid_amount),
                        'balance': float(r.balance),
                        'type': r.bill_type,
                        'narration': r.narration,
                    }
                    for r in pending_rows
                ],
                'required_columns': ['Customer GST', 'Bill No', 'Amount'],
                'optional_columns': [
                    'Bill Date',
                    'Due Date',
                    'Paid Amount',
                    'Balance',
                    'Bill Type',
                    'Narration',
                ],
            },
            status=status.HTTP_200_OK,
        )

    is_preview = (
        force_preview
        or str(request.query_params.get('preview', '')).lower() == 'true'
        or str(request.data.get('preview', '')).lower() == 'true'
    )

    uploaded_file = request.FILES.get('file') or request.FILES.get('excel')
    json_rows = request.data.get('rows') if isinstance(request.data, dict) else None
    if isinstance(json_rows, str):
        try:
            json_rows = json.loads(json_rows)
        except Exception:
            json_rows = None

    if uploaded_file:
        raw_rows, parse_err = _extract_rows_from_upload(uploaded_file)
        if parse_err:
            return Response({'error': parse_err}, status=status.HTTP_400_BAD_REQUEST)
        parsed_rows, skipped_count, row_errors, fatal_err = (
            _parse_sheet_to_normalized_rows(raw_rows, supplier_user)
        )
        if fatal_err:
            return Response({'error': fatal_err}, status=status.HTTP_400_BAD_REQUEST)
    elif isinstance(json_rows, list) and json_rows:
        parsed_rows, skipped_count, row_errors = _parse_json_submitted_rows(
            json_rows, supplier_user
        )
    else:
        return Response(
            {'error': 'Please choose an .xlsx or .csv file to upload.'},
            status=status.HTTP_400_BAD_REQUEST,
        )

    gst_company_cache = {}
    for row in parsed_rows:
        gst = row['customer_gst']
        if gst not in gst_company_cache:
            gst_company_cache[gst] = resolve_company_by_gst(gst)

    if is_preview:
        preview_rows = []
        ready_count = 0
        pending_count = 0
        for row in parsed_rows:
            comp = gst_company_cache.get(row['customer_gst'])
            if comp:
                ready_count += 1
            else:
                pending_count += 1
            preview_rows.append({
                'row_number': row['row_number'],
                'customer_gst': row['customer_gst'],
                'matched_company_id': comp.companyid if comp else None,
                'matched_company_name': comp.companyname if comp else None,
                'is_matched': comp is not None,
                'bill_no': row['bill_no'],
                'bill_date': str(row['bill_date']),
                'due_date': str(row['due_date']),
                'amount': float(row['amount']),
                'paid_amount': float(row['paid_amount']),
                'balance': float(row['balance']),
                'bill_type': row['bill_type'],
                'narration': row['narration'],
            })
        return Response(
            {
                'preview': True,
                'total_rows': len(preview_rows),
                'ready_count': ready_count,
                'pending_gst_count': pending_count,
                'skipped_count': skipped_count,
                'rows': preview_rows,
                'errors': row_errors,
            },
            status=status.HTTP_200_OK,
        )

    created_count = 0
    updated_count = 0
    pending_gst_count = 0
    matched_by_company = {}
    unmatched_by_gst = {}

    for row in parsed_rows:
        gst_clean = row['customer_gst']
        matched_company = gst_company_cache.get(gst_clean)
        if matched_company:
            with transaction.atomic():
                local_supplier = _find_or_create_local_supplier(
                    supplier_user, matched_company
                )
                _, is_created = _upsert_supplier_bill(
                    local_supplier=local_supplier,
                    bill_no=row['bill_no'],
                    bill_date=row['bill_date'],
                    due_date=row['due_date'],
                    bill_amount=row['amount'],
                    paid_amount=row['paid_amount'],
                    balance=row['balance'],
                    bill_type=row['bill_type'],
                    narration=row['narration'],
                )
                if is_created:
                    created_count += 1
                else:
                    updated_count += 1

                try:
                    PendingSupplierBill.objects.filter(
                        supplier_user=supplier_user,
                        customer_gst__iexact=gst_clean,
                        bill_no=row['bill_no'],
                        status='pending',
                    ).update(
                        status='mapped',
                        mapped_company=matched_company,
                        mapped_at=timezone.now(),
                    )
                except Exception:
                    pass

            cid = matched_company.companyid
            bucket = matched_by_company.setdefault(
                cid,
                {
                    'company_id': cid,
                    'company_name': matched_company.companyname or '',
                    'gst': gst_clean,
                    'bills_count': 0,
                    'total_amount': 0.0,
                    'balance': 0.0,
                },
            )
            bucket['bills_count'] += 1
            bucket['total_amount'] += float(row['amount'])
            bucket['balance'] += float(row['balance'])
        else:
            try:
                PendingSupplierBill.objects.update_or_create(
                    supplier_user=supplier_user,
                    customer_gst=gst_clean,
                    bill_no=row['bill_no'],
                    defaults={
                        'customer_name': row['customer_name'][:200],
                        'bill_date': row['bill_date'],
                        'due_date': row['due_date'],
                        'bill_amount': row['amount'],
                        'paid_amount': row['paid_amount'],
                        'balance': row['balance'],
                        'bill_type': row['bill_type'][:100],
                        'narration': row['narration'],
                        'status': 'pending',
                        'mapped_company': None,
                        'mapped_at': None,
                    },
                )
                pending_gst_count += 1
                ub = unmatched_by_gst.setdefault(
                    gst_clean,
                    {
                        'gst': gst_clean,
                        'bills_count': 0,
                        'total_amount': 0.0,
                    },
                )
                ub['bills_count'] += 1
                ub['total_amount'] += float(row['amount'])
            except Exception as exc:
                skipped_count += 1
                if len(row_errors) < 10:
                    row_errors.append(
                        f'Row {row["row_number"]}: Could not stage bill ({exc}).'
                    )

    return Response(
        {
            'success': True,
            'mapped_count': created_count + updated_count,
            'created_count': created_count,
            'updated_count': updated_count,
            'pending_gst_count': pending_gst_count,
            'skipped_count': skipped_count,
            'matched_companies': list(matched_by_company.values()),
            'unmatched_gsts': list(unmatched_by_gst.values()),
            'errors': row_errors,
        },
        status=status.HTTP_200_OK,
    )


@api_view(['GET', 'POST'])
@authentication_classes([RoleTokenAuthentication])
@permission_classes([IsAuthenticated])
@parser_classes([MultiPartParser, FormParser, JSONParser])
def upload_supplier_bills_excel(request):
    return _run_excel_upload_handler(request, force_preview=False)


@api_view(['POST'])
@authentication_classes([RoleTokenAuthentication])
@permission_classes([IsAuthenticated])
@parser_classes([MultiPartParser, FormParser, JSONParser])
def preview_supplier_bills_excel(request):
    """Parse an uploaded Excel/CSV file and return preview rows without saving."""
    return _run_excel_upload_handler(request, force_preview=True)
