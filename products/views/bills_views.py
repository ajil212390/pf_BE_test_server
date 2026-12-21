
import csv
import io
import json
import random
import re
import zipfile
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework import status
from rest_framework.decorators import api_view, parser_classes
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response

from ..fcm_utils import _safe_log, send_push_to_user
from ..models import (
    Commitment,
    Company,
    CompanyImage,
    CompanySupplierMap,
    CompanyUser,
    Customer,
    CustomerBill,
    DueDateExtensionOtp,
    EndUser,
    PendingSupplierBill,
    PremiumTokenTransaction,
    Supplier,
    SupplierBill,
    SupplierUser,
)
from .supplier_product_views import _build_media_url, _get_supplier_for_request


def is_note_entry(entry_type):
    if not entry_type:
        return False
    normalized = str(entry_type).strip().lower()
    return any(marker in normalized for marker in ['return', 'credit', 'debit', 'note', 'rtn'])


def is_payment_entry(entry_type, bill_no=''):
    if entry_type:
        normalized = str(entry_type).strip().lower()
        if any(marker in normalized for marker in ['receipt', 'payment', 'rcpt', 'pay']):
            return True
    if bill_no:
        bn = str(bill_no).strip().lower()
        if bn.startswith('rcpt') or bn.startswith('pay') or 'rcpt-' in bn or 'pay-' in bn:
            return True
    return False


def allocate_payments_to_bills(regular_bills, payment_bills, is_customer=False):
    amt_attr = 'customerbillamount' if is_customer else 'supplierbillamount'
    date_attr = 'customerbilldate' if is_customer else 'supplierbilldate'
    bill_payments_map = {b.pk: [] for b in regular_bills}
    sorted_bills = sorted(regular_bills, key=lambda b: (getattr(b, date_attr, None) or date.min, b.pk))
    sorted_payments = sorted(payment_bills, key=lambda p: (getattr(p, date_attr, None) or date.min, p.pk))

    bill_idx = 0
    cur_bill_capacity = float(getattr(sorted_bills[0], amt_attr, 0) or 0) if sorted_bills else 0.0
    cur_bill_allocated = 0.0

    for p in sorted_payments:
        p_amt = float(getattr(p, amt_attr, 0) or 0)
        while bill_idx < len(sorted_bills) - 1 and cur_bill_allocated + p_amt > cur_bill_capacity + 0.01:
            bill_idx += 1
            cur_bill_capacity = float(getattr(sorted_bills[bill_idx], amt_attr, 0) or 0)
            cur_bill_allocated = 0.0
        if bill_idx < len(sorted_bills):
            bill_payments_map[sorted_bills[bill_idx].pk].append(p)
            cur_bill_allocated += p_amt
    return bill_payments_map


def _currency_value(value):
    if value is None:
        return 0.0
    return float(Decimal(str(value)).quantize(Decimal('0.01')))


def build_financial_summary(total_count, bill_count, bill_amount, note_count, note_amount, paid_amount, balance_amount):
    return {
        'count': total_count,
        'bills_count': bill_count,
        'bills_amount': _currency_value(bill_amount),
        'notes_count': note_count,
        'notes_amount': _currency_value(note_amount),
        'paid_amount': _currency_value(paid_amount),
        'balance_amount': _currency_value(balance_amount),
    }


def _commitment_coin_cost(bill_amount, extension_count):
    count = max(0, int(extension_count or 0))
    rate = (10 + count) / 100.0
    amt = float(bill_amount or 0)
    if amt <= 0:
        amt = 1000.0
    return max(0, int(round(amt * rate)))


def _serialize_commitment(c):
    return {
        'id': c.commitment_id,
        'commitment_id': c.commitment_id,
        'bill_no': c.bill_no,
        'bill_id': c.bill_id,
        'company_id': c.company_id,
        'supplier_id': c.supplier_id,
        'previous_due_date': c.previous_due_date or '',
        'new_due_date': c.new_due_date or '',
        'bill_due_date': str(c.bill_due_date) if c.bill_due_date else None,
        'extension_days': c.extension_days,
        'narration': c.narration or '',
        'created_at': c.created_at.isoformat() if c.created_at else None,
    }


def _parse_flexible_date_str(raw):
    text = str(raw or '').strip()
    if not text:
        return None
    if 'T' in text:
        text = text.split('T', 1)[0].strip()
    for fmt in ('%Y-%m-%d', '%d-%m-%Y', '%d/%m/%Y', '%Y/%m/%d'):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def _bill_extension_base_amount(bill):
    """Match Flutter's balance > 0 ? balance : totalAmount basis for token fees."""
    if bill.balance is not None and float(bill.balance) > 0:
        return float(bill.balance)
    return float(bill.supplierbillamount or 0)


def _resolve_bill_for_extension(bill_id=None, bill_no='', company_id=None, supplier_id=None):
    qs = SupplierBill.objects.select_related('supplier', 'company')
    try:
        bid = int(bill_id) if bill_id is not None and str(bill_id).strip() != '' else 0
    except (TypeError, ValueError):
        bid = 0
    if bid > 0:
        by_id = qs.filter(supplierbillid=bid)
        if company_id:
            scoped = by_id.filter(company_id=company_id).first()
            if scoped:
                return scoped
        bill = by_id.first()
        if bill:
            return bill
    b_no = str(bill_no or '').strip()
    if not b_no:
        return None
    by_no = qs.filter(supplierbillno=b_no)
    if company_id:
        by_no = by_no.filter(company_id=company_id)
    if supplier_id:
        by_no = by_no.filter(supplier_id=supplier_id)
    return by_no.order_by('-supplierbillid').first()


def _build_commitment_index(bill_nos, company_id=None, supplier_id=None):
    """Return commitment history indexed by (company_id, supplier_id, bill_no) and bill_no."""
    if not bill_nos:
        return {}, {}, {}
    qs = Commitment.objects.filter(bill_no__in=bill_nos)
    if company_id is not None:
        qs = qs.filter(company_id=company_id)
    if supplier_id is not None:
        qs = qs.filter(supplier_id=supplier_id)
    history_by_key = {}
    history_by_no = {}
    for c in qs.order_by('-created_at', '-commitment_id'):
        key = (c.company_id, c.supplier_id, c.bill_no)
        history_by_key.setdefault(key, []).append(c)
        history_by_no.setdefault(c.bill_no, []).append(c)

    serialized_by_key = {}
    latest_due_by_key = {}
    orig_due_by_key = {}
    for key, rows in history_by_key.items():
        serialized_by_key[key] = [_serialize_commitment(c) for c in rows]
        latest = rows[0]
        latest_due_by_key[key] = latest.new_due_date or (str(latest.bill_due_date) if latest.bill_due_date else '')
        earliest = rows[-1]
        orig_due_by_key[key] = earliest.previous_due_date or ''
    return serialized_by_key, latest_due_by_key, orig_due_by_key


def _resolve_company_id_for_user(request):
    comp_id = getattr(request.user, 'company_id', None)
    if comp_id:
        return comp_id
    uid = getattr(request.user, 'user_id', None)
    if uid:
        return (
            CompanyUser.objects
            .filter(company_user_id=uid)
            .values_list('company_id', flat=True)
            .first()
        )
    return None


def _resolve_supplier_from_identifier(supplier_user_id):
    su = SupplierUser.objects.select_related('supplier').filter(
        Q(supplier_user_id=supplier_user_id) | Q(supplier_id=supplier_user_id)
    ).first()
    if su and su.supplier:
        return su.supplier, su
    sup = Supplier.objects.filter(supplierid=supplier_user_id).first()
    return sup, su


def _normalize_gst(raw):
    if raw is None:
        return ''
    return re.sub(r'[^A-Z0-9]', '', str(raw).strip().upper())


def resolve_company_by_gst(gst_clean):
    if not gst_clean:
        return None
    exact = Company.objects.filter(company_gst__iexact=gst_clean).first()
    if exact:
        return exact
    for comp in Company.objects.exclude(company_gst__isnull=True).exclude(company_gst=''):
        if _normalize_gst(comp.company_gst) == gst_clean:
            return comp
    pattern = re.compile(r'(?<![A-Z0-9])' + re.escape(gst_clean) + r'(?![A-Z0-9])')
    for comp in Company.objects.filter(company_address__icontains=gst_clean):
        normalized_addr = re.sub(r'[^A-Z0-9]+', ' ', str(comp.company_address or '').upper())
        if pattern.search(normalized_addr):
            return comp
    return None


def _upsert_supplier_bill(
    supplier,
    company,
    bill_no,
    bill_date,
    due_date,
    bill_amount,
    paid_amount,
    balance,
    bill_type,
    narration,
):
    active_map = (
        CompanySupplierMap.objects
        .filter(company=company, supplier=supplier, is_active=True)
        .order_by('-company_supplier_map_id')
        .first()
    )
    existing = SupplierBill.objects.filter(
        supplier=supplier,
        company=company,
        supplierbillno__iexact=bill_no,
    ).first()
    if existing:
        existing.company_supplier_map = active_map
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
        supplier=supplier,
        company=company,
        company_supplier_map=active_map,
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


@api_view(['GET'])
def supplier_bills(request, supplier_user_id):
    user_role = getattr(request.user, 'role', None)
    if user_role not in {'supplier', 'executive', 'manager', 'company', 'admin'}:
        return Response({'error': 'Not authorized.'}, status=status.HTTP_403_FORBIDDEN)

    sup, _ = _resolve_supplier_from_identifier(supplier_user_id)
    if not sup:
        return Response([], status=status.HTTP_200_OK)

    if user_role == 'supplier':
        claim_sup_id = getattr(request.user, 'supplier_id', None)
        if claim_sup_id and claim_sup_id != sup.supplierid:
            return Response({'error': 'Not authorized for this supplier.'}, status=status.HTTP_403_FORBIDDEN)

    bills_qs = (
        SupplierBill.objects
        .select_related('company', 'supplier')
        .filter(supplier=sup)
        .order_by('-supplierbilldate', '-supplierbillid')
    )
    company_id_param = request.query_params.get('company_id') or request.query_params.get('companyid')
    if company_id_param:
        try:
            bills_qs = bills_qs.filter(company_id=int(company_id_param))
        except (TypeError, ValueError):
            pass

    bills = list(bills_qs)
    bill_nos = [b.supplierbillno for b in bills if b.supplierbillno]
    serialized_commits, latest_commitments, orig_commit_dues = _build_commitment_index(
        bill_nos,
        supplier_id=sup.supplierid,
    )

    # Group per company so payment allocation stays scoped to each company
    by_company = {}
    for b in bills:
        by_company.setdefault(b.company_id, []).append(b)

    first_gallery_by_cid = {}
    cids_to_lookup = [cid for cid in by_company.keys() if cid]
    if cids_to_lookup:
        for img_row in (
            CompanyImage.objects
            .filter(company_id__in=cids_to_lookup)
            .order_by('id')
        ):
            if img_row.company_id not in first_gallery_by_cid:
                img_url = _build_media_url(img_row.image_path, request)
                if img_url:
                    first_gallery_by_cid[img_row.company_id] = img_url

    result = []
    for cid, c_bills in by_company.items():
        s_purchases = [b for b in c_bills if not is_note_entry(b.supplierbilltype) and not is_payment_entry(b.supplierbilltype, b.supplierbillno)]
        s_notes = [b for b in c_bills if is_note_entry(b.supplierbilltype)]
        s_pays = [b for b in c_bills if is_payment_entry(b.supplierbilltype, b.supplierbillno)]
        s_mapping = allocate_payments_to_bills(s_purchases, s_pays, is_customer=False)

        for bill in s_purchases:
            comp = bill.company
            b_no = bill.supplierbillno or ''
            ckey = (bill.company_id, sup.supplierid, b_no)
            bill_commits = serialized_commits.get(ckey, [])
            due_date = (
                latest_commitments.get(ckey)
                or (str(bill.supplierbillduedate) if bill.supplierbillduedate else '')
            )
            orig_due = orig_commit_dues.get(ckey) or (
                str(bill.supplierbillduedate) if bill.supplierbillduedate else ''
            )
            p_list = s_mapping.get(bill.pk, [])
            matched_payments = [{
                'payment_id': p.supplierbillno or str(p.supplierbillid),
                'bill_no': p.supplierbillno or '',
                'date': str(p.supplierbilldate) if p.supplierbilldate else '',
                'amount': float(p.supplierbillamount or 0),
                'type': p.supplierbilltype or 'Payment',
                'narration': p.narration or '',
            } for p in p_list]

            p_tot = sum(p['amount'] for p in matched_payments)
            amt = float(bill.supplierbillamount or 0)
            if p_tot == 0.0 and bill.paidamount is not None and float(bill.paidamount or 0) > 0:
                p_tot = float(bill.paidamount or 0)
                matched_payments = [{
                    'payment_id': f'PAY-{b_no}',
                    'bill_no': b_no,
                    'date': str(bill.supplierbilldate) if bill.supplierbilldate else '',
                    'amount': p_tot,
                    'type': 'Payment',
                    'narration': bill.narration or f'Payment against {b_no}',
                }]
            bal = float(bill.balance) if bill.balance is not None else max(0.0, amt - p_tot)

            result.append({
                'id': bill.supplierbillid,
                'supplier_id': sup.supplierid,
                'supplier_name': sup.supplier_name or '',
                'bill_no': b_no,
                'date': str(bill.supplierbilldate) if bill.supplierbilldate else '',
                'due_date': due_date,
                'original_due_date': orig_due,
                'amount': amt,
                'paid_amount': p_tot,
                'balance': bal,
                'type': bill.supplierbilltype or 'Purchase',
                'narration': bill.narration or '',
                'extension_count': len(bill_commits),
                'extensions_count': len(bill_commits),
                'commitments': bill_commits,
                'company_id': comp.companyid if comp else cid,
                'company_name': comp.company_name if comp else '',
                'company_phone': str(comp.company_phone) if comp and comp.company_phone else '',
                'company_email': '',
                'company_gst': (comp.company_gst or '') if comp else '',
                'company_address': (comp.company_address or '') if comp else '',
                'company_logo_url': (
                    (_build_media_url(comp.company_logo_path, request) if comp else None)
                    or first_gallery_by_cid.get(comp.companyid if comp else cid)
                    or ''
                ),
                'payments': matched_payments,
            })

        for bill in s_notes:
            comp = bill.company
            amt = float(bill.supplierbillamount or 0)
            result.append({
                'id': bill.supplierbillid,
                'supplier_id': sup.supplierid,
                'supplier_name': sup.supplier_name or '',
                'bill_no': bill.supplierbillno or '',
                'date': str(bill.supplierbilldate) if bill.supplierbilldate else '',
                'due_date': str(bill.supplierbillduedate) if bill.supplierbillduedate else '',
                'amount': amt,
                'paid_amount': 0.0,
                'balance': amt,
                'type': bill.supplierbilltype or 'Debit Note',
                'narration': bill.narration or '',
                'company_id': comp.companyid if comp else cid,
                'company_name': comp.company_name if comp else '',
                'company_phone': str(comp.company_phone) if comp and comp.company_phone else '',
                'company_email': '',
                'company_gst': '',
                'company_address': '',
                'company_logo_url': (
                    (_build_media_url(comp.company_logo_path, request) if comp else None)
                    or first_gallery_by_cid.get(comp.companyid if comp else cid)
                    or ''
                ),
                'payments': [],
            })

    return Response(result, status=status.HTTP_200_OK)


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
    if isinstance(val, (int, float)) and 1000 < val < 100000:
        try:
            return (datetime(1899, 12, 30) + timedelta(days=int(val))).date()
        except Exception:
            pass
    text = str(val).strip()
    for fmt in ('%Y-%m-%d', '%d-%m-%Y', '%d/%m/%Y', '%d-%b-%Y', '%d-%b-%y', '%m/%d/%Y', '%Y/%m/%d'):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


_HEADER_ALIASES = {
    'customer_gst': {'gst', 'gstin', 'gstno', 'gstnumber', 'customergst', 'customergstin', 'partygst', 'partygstin', 'companygst', 'companygstin', 'companygstnumber', 'buyergst', 'buyergstin'},
    'customer_name': {'customer', 'customername', 'party', 'partyname', 'company', 'companyname', 'buyer', 'buyername', 'store', 'storename'},
    'bill_no': {'billno', 'billnumber', 'invoiceno', 'invoicenumber', 'invno', 'refno', 'voucherno', 'billid'},
    'bill_date': {'billdate', 'date', 'invoicedate', 'voucherdate'},
    'due_date': {'duedate', 'creditduedate', 'paymentdue', 'paymentduedate'},
    'amount': {'amount', 'billamount', 'total', 'totalamount', 'invoiceamount', 'originalamount', 'netamount'},
    'paid_amount': {'paid', 'paidamount', 'received', 'receivedamount', 'advance'},
    'balance': {'balance', 'pending', 'pendingbalance', 'pendingamount', 'dueamount', 'closingbalance', 'outstanding'},
    'bill_type': {'type', 'billtype', 'vouchertype'},
    'narration': {'narration', 'notes', 'note', 'remarks', 'remark', 'description'},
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
    with zipfile.ZipFile(io.BytesIO(raw_bytes)) as zf:
        names = set(zf.namelist())
        shared_strings = []
        if 'xl/sharedStrings.xml' in names:
            ss_root = ET.fromstring(zf.read('xl/sharedStrings.xml'))
            for si in ss_root.iter():
                if si.tag.endswith('}si') or si.tag == 'si':
                    shared_strings.append(''.join(t.text or '' for t in si.iter() if t.tag.endswith('}t') or t.tag == 't'))
        sheet_paths = sorted(n for n in names if n.startswith('xl/worksheets/sheet') and n.endswith('.xml'))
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
                if not c_el.attrib.get('r'):
                    col_idx = max_col + 1
                max_col = max(max_col, col_idx)
                cell_type = c_el.attrib.get('t', '')
                val = None
                if cell_type == 'inlineStr':
                    val = ''.join(t.text or '' for t in c_el.iter() if t.tag.endswith('}t') or t.tag == 't')
                else:
                    v_el = next((ch for ch in c_el if ch.tag.endswith('}v') or ch.tag == 'v'), None)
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
        return list(csv.reader(io.StringIO(text))), None
    if filename.endswith('.xls') and not filename.endswith('.xlsx'):
        return None, 'Legacy .xls binary format is not supported. Please save as .xlsx or .csv.'
    try:
        return _extract_xlsx_via_stdlib(raw_bytes), None
    except Exception as exc:
        return None, f'Unable to read Excel file: {exc}'


def _parse_sheet_to_normalized_rows(raw_rows, sup):
    if not raw_rows or len(raw_rows) < 2:
        msg = 'The uploaded sheet is empty or has no data rows.'
        return None, 0, [msg], msg

    header_idx = None
    col_map = {}
    for idx, row in enumerate(raw_rows[:10]):
        candidate = {}
        for col_i, cell in enumerate(row):
            field = _canonical_header(cell)
            if field and field not in candidate:
                candidate[field] = col_i
        if 'customer_gst' in candidate and ('bill_no' in candidate or 'amount' in candidate):
            header_idx = idx
            col_map = candidate
            break
    if header_idx is None:
        msg = 'Could not find required columns. Include columns for "Customer GST", "Bill No", and "Amount".'
        return None, 0, [msg], msg
    missing = [col for col in ('customer_gst', 'bill_no', 'amount') if col not in col_map]
    if missing:
        msg = f'Missing required column(s): {", ".join(missing)}'
        return None, 0, [msg], msg

    def _cell(row, key):
        c_idx = col_map.get(key)
        return None if (c_idx is None or c_idx >= len(row)) else row[c_idx]

    today = timezone.now().date()
    parsed, errors, skipped = [], [], 0
    for row_num, row in enumerate(raw_rows[header_idx + 1:], start=header_idx + 2):
        if not row or all(cell is None or str(cell).strip() == '' for cell in row):
            continue
        gst_clean = _normalize_gst(_cell(row, 'customer_gst'))
        bill_no = str(_cell(row, 'bill_no') or '').strip()
        amount = _parse_decimal(_cell(row, 'amount'), default=Decimal('0.00'))
        if not gst_clean or not bill_no or amount <= Decimal('0.00'):
            skipped += 1
            if len(errors) < 10:
                errors.append(f'Row {row_num}: Requires Customer GST, Bill No, and Amount > 0.')
            continue
        bill_date = _parse_date_cell(_cell(row, 'bill_date')) or today
        due_date = _parse_date_cell(_cell(row, 'due_date')) or (bill_date + timedelta(days=30))
        paid_raw, bal_raw = _cell(row, 'paid_amount'), _cell(row, 'balance')
        paid_amount = _parse_decimal(paid_raw, default=Decimal('0.00'))
        if bal_raw is not None and str(bal_raw).strip() != '':
            balance = max(Decimal('0.00'), _parse_decimal(bal_raw, default=amount))
            if paid_raw is None or str(paid_raw).strip() == '':
                paid_amount = max(Decimal('0.00'), amount - balance)
        else:
            balance = max(Decimal('0.00'), amount - paid_amount)
        bill_type = str(_cell(row, 'bill_type') or 'Purchase').strip() or 'Purchase'
        narration = (str(_cell(row, 'narration') or '').strip() or f'Uploaded via Excel by {sup.supplier_name}')[:500]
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


def _parse_json_submitted_rows(raw_items, sup):
    today = timezone.now().date()
    parsed, errors, skipped = [], [], 0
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
                errors.append(f'Item {idx}: Requires Customer GST, Bill No, and Amount > 0.')
            continue
        bill_date = _parse_date_cell(item.get('bill_date')) or today
        due_date = _parse_date_cell(item.get('due_date')) or (bill_date + timedelta(days=30))
        paid_amount = _parse_decimal(item.get('paid_amount'), default=Decimal('0.00'))
        bal_raw = item.get('balance')
        balance = max(Decimal('0.00'), _parse_decimal(bal_raw, default=amount)) if (bal_raw is not None and str(bal_raw).strip() != '') else max(Decimal('0.00'), amount - paid_amount)
        bill_type = str(item.get('bill_type') or 'Purchase').strip() or 'Purchase'
        narration = (str(item.get('narration') or '').strip() or f'Uploaded via Excel by {sup.supplier_name}')[:500]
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
    if getattr(request.user, 'role', None) != 'supplier':
        return Response({'error': 'Only a supplier account can upload customer bills.'}, status=status.HTTP_403_FORBIDDEN)

    sup = _get_supplier_for_request(request)
    if not sup:
        return Response({'error': 'Supplier profile not found.'}, status=status.HTTP_404_NOT_FOUND)
    su = SupplierUser.objects.filter(supplier_user_id=getattr(request.user, 'supplier_user_id', None)).first()
    if not su:
        su = SupplierUser.objects.filter(supplier=sup).order_by('supplier_user_id').first()

    if request.method == 'GET' and not force_preview:
        pending_rows = list(PendingSupplierBill.objects.filter(supplier=sup, status='pending').order_by('-created_at', '-id')) if sup else []
        return Response({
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
            'optional_columns': ['Bill Date', 'Due Date', 'Paid Amount', 'Balance', 'Bill Type', 'Narration'],
        }, status=status.HTTP_200_OK)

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
        parsed_rows, skipped_count, row_errors, fatal_err = _parse_sheet_to_normalized_rows(raw_rows, sup)
        if fatal_err:
            return Response({'error': fatal_err}, status=status.HTTP_400_BAD_REQUEST)
    elif isinstance(json_rows, list) and json_rows:
        parsed_rows, skipped_count, row_errors = _parse_json_submitted_rows(json_rows, sup)
    else:
        return Response({'error': 'Please choose an .xlsx or .csv file to upload.'}, status=status.HTTP_400_BAD_REQUEST)

    gst_company_cache = {}
    for row in parsed_rows:
        gst = row['customer_gst']
        if gst not in gst_company_cache:
            gst_company_cache[gst] = resolve_company_by_gst(gst)

    if is_preview:
        preview_rows, ready_count, pending_count = [], 0, 0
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
                'matched_company_name': comp.company_name if comp else None,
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
        return Response({
            'preview': True,
            'total_rows': len(preview_rows),
            'ready_count': ready_count,
            'pending_gst_count': pending_count,
            'skipped_count': skipped_count,
            'rows': preview_rows,
            'errors': row_errors,
        }, status=status.HTTP_200_OK)

    created_count = updated_count = pending_gst_count = 0
    matched_by_company, unmatched_by_gst = {}, {}

    for row in parsed_rows:
        gst_clean = row['customer_gst']
        matched_company = gst_company_cache.get(gst_clean)
        if matched_company:
            with transaction.atomic():
                _, is_created = _upsert_supplier_bill(
                    supplier=sup,
                    company=matched_company,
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
                PendingSupplierBill.objects.filter(
                    supplier=sup,
                    customer_gst__iexact=gst_clean,
                    bill_no=row['bill_no'],
                    status='pending',
                ).update(status='mapped', mapped_company=matched_company, mapped_at=timezone.now())

            cid = matched_company.companyid
            bucket = matched_by_company.setdefault(cid, {
                'company_id': cid,
                'company_name': matched_company.company_name or '',
                'gst': gst_clean,
                'bills_count': 0,
                'total_amount': 0.0,
                'balance': 0.0,
            })
            bucket['bills_count'] += 1
            bucket['total_amount'] += float(row['amount'])
            bucket['balance'] += float(row['balance'])
        elif su:
            PendingSupplierBill.objects.update_or_create(
                supplier_user=su,
                customer_gst=gst_clean,
                bill_no=row['bill_no'],
                defaults={
                    'supplier': sup,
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
            ub = unmatched_by_gst.setdefault(gst_clean, {'gst': gst_clean, 'bills_count': 0, 'total_amount': 0.0})
            ub['bills_count'] += 1
            ub['total_amount'] += float(row['amount'])

    return Response({
        'success': True,
        'mapped_count': created_count + updated_count,
        'created_count': created_count,
        'updated_count': updated_count,
        'pending_gst_count': pending_gst_count,
        'skipped_count': skipped_count,
        'matched_companies': list(matched_by_company.values()),
        'unmatched_gsts': list(unmatched_by_gst.values()),
        'errors': row_errors,
    }, status=status.HTTP_200_OK)


@api_view(['GET', 'POST'])
@parser_classes([MultiPartParser, FormParser, JSONParser])
def upload_supplier_bills_excel(request):
    return _run_excel_upload_handler(request, force_preview=False)


@api_view(['POST'])
@parser_classes([MultiPartParser, FormParser, JSONParser])
def preview_supplier_bills_excel(request):
    return _run_excel_upload_handler(request, force_preview=True)


@api_view(['GET', 'POST'])
def bill_commitments_view(request, bill_no=None):
    user_role = getattr(request.user, 'role', None)
    if request.method == 'POST':
        data = request.data
        b_no = str(data.get('bill_no') or bill_no or '').strip()
        bill_id = data.get('bill_id')
        if not b_no and not bill_id:
            return Response({'error': 'bill_no is required'}, status=status.HTTP_400_BAD_REQUEST)
        new_due_raw = str(data.get('new_due_date') or '').strip()
        prev_due = str(data.get('previous_due_date') or '').strip()
        narration = str(data.get('narration') or '').strip()
        due_date_val = _parse_flexible_date_str(new_due_raw)
        try:
            ext_days = int(data.get('extension_days') or 0)
        except (TypeError, ValueError):
            ext_days = 0
        if not due_date_val or ext_days <= 0 or ext_days > 365:
            return Response(
                {'error': 'A valid extension_days (1-365) and new_due_date are required.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        new_due = due_date_val.strftime('%Y-%m-%d')

        company_id = data.get('company_id')
        supplier_id = data.get('supplier_id')
        charge_company_wallet = data.get('charge_company_wallet') is True
        user_company_id = _resolve_company_id_for_user(request) if user_role == 'company' else getattr(request.user, 'company_id', None)

        if user_role == 'company':
            if company_id and user_company_id and int(company_id) != user_company_id:
                return Response({'error': 'Not authorized for this company.'}, status=status.HTTP_403_FORBIDDEN)
            company_id = user_company_id
            charge_company_wallet = True
        elif user_role == 'supplier':
            if charge_company_wallet:
                return Response({'error': 'Supplier commitments cannot charge a company wallet.'}, status=status.HTTP_403_FORBIDDEN)
        elif user_role not in {'executive', 'manager', 'admin'}:
            return Response({'error': 'Not authorized to create commitments.'}, status=status.HTTP_403_FORBIDDEN)

        with transaction.atomic():
            bill = _resolve_bill_for_extension(
                bill_id=bill_id,
                bill_no=b_no,
                company_id=company_id,
                supplier_id=supplier_id,
            )
            if not bill:
                return Response({'error': 'Bill not found.'}, status=status.HTTP_404_NOT_FOUND)

            eff_bill_no = bill.supplierbillno or b_no
            eff_bill_id = bill.supplierbillid
            eff_supplier_id = bill.supplier_id
            eff_company_id = bill.company_id or company_id

            if user_role == 'supplier':
                req_sup_id = getattr(request.user, 'supplier_id', None)
                if not req_sup_id:
                    req_sup = _get_supplier_for_request(request)
                    req_sup_id = req_sup.supplierid if req_sup else None
                if req_sup_id and req_sup_id != eff_supplier_id:
                    return Response({'error': 'Not authorized for this supplier bill.'}, status=status.HTTP_403_FORBIDDEN)

            if user_role == 'company' and bill.company_id and user_company_id and bill.company_id != user_company_id:
                return Response({'error': 'The company does not own this bill.'}, status=status.HTTP_403_FORBIDDEN)

            if not prev_due:
                prev_due = str(bill.supplierbillduedate or bill.supplierbilldate or '')

            prior_count = Commitment.objects.filter(
                Q(bill_id=eff_bill_id)
                | Q(bill_no=eff_bill_no, company_id=eff_company_id, supplier_id=eff_supplier_id)
            ).count()

            coin_cost = 0
            company = None
            supplier = bill.supplier
            matched_su = SupplierUser.objects.filter(supplier=supplier).order_by('supplier_user_id').first() if supplier else None

            if charge_company_wallet:
                target_cid = eff_company_id
                if bill.company_id and target_cid and int(target_cid) != bill.company_id:
                    return Response({'error': 'The company does not own this bill.'}, status=status.HTTP_403_FORBIDDEN)
                company = Company.objects.select_for_update().filter(companyid=target_cid).first()
                if not company:
                    return Response({'error': 'Company not found.'}, status=status.HTTP_404_NOT_FOUND)
                coin_cost = _commitment_coin_cost(_bill_extension_base_amount(bill), prior_count)
                current_bal = company.premium_tokens_balance or 0
                if coin_cost > 0:
                    if current_bal < coin_cost:
                        return Response({
                            'success': False,
                            'error': f'Insufficient Premium Tokens. Required: {coin_cost}, Available: {current_bal}',
                            'coins_balance': current_bal,
                            'premium_tokens_balance': current_bal,
                            'required': coin_cost,
                        }, status=status.HTTP_400_BAD_REQUEST)
                    company.premium_tokens_balance = current_bal - coin_cost
                    company.save(update_fields=['premium_tokens_balance'])
                    if supplier:
                        supplier = Supplier.objects.select_for_update().filter(supplierid=supplier.supplierid).first()
                        supplier.premium_tokens_balance = (supplier.premium_tokens_balance or 0) + coin_cost
                        supplier.save(update_fields=['premium_tokens_balance'])
                    if matched_su:
                        matched_su.premium_tokens_balance = (matched_su.premium_tokens_balance or 0) + coin_cost
                        matched_su.save(update_fields=['premium_tokens_balance'])

            commitment = Commitment.objects.create(
                bill_no=eff_bill_no,
                bill_id=eff_bill_id,
                company_id=eff_company_id,
                supplier_id=eff_supplier_id,
                previous_due_date=prev_due,
                new_due_date=new_due,
                bill_due_date=due_date_val,
                extension_days=ext_days,
                narration=narration or f'Extended by {ext_days} days',
            )
            SupplierBill.objects.filter(supplierbillid=eff_bill_id).update(supplierbillduedate=due_date_val)

            if charge_company_wallet and company:
                PremiumTokenTransaction.objects.create(
                    company=company,
                    supplier=supplier,
                    supplier_user=matched_su,
                    bill_no=eff_bill_no,
                    bill_id=eff_bill_id,
                    amount=int(coin_cost or 0),
                    transaction_type='due_date_extension',
                    company_balance_after=company.premium_tokens_balance,
                    supplier_balance_after=supplier.premium_tokens_balance if supplier else None,
                    extension_days=ext_days,
                    note=f'Bill #{eff_bill_no} extended by {ext_days} days to {new_due}',
                )

        resp = _serialize_commitment(commitment)
        resp['extension_count'] = prior_count + 1
        resp['tokens_transferred'] = coin_cost
        if charge_company_wallet and company:
            resp['coins_balance'] = company.premium_tokens_balance
            resp['premium_tokens_balance'] = company.premium_tokens_balance
            resp['coins_deducted'] = coin_cost
            resp['supplier_coins_balance'] = supplier.premium_tokens_balance if supplier else 0
            resp['supplier_premium_tokens_balance'] = supplier.premium_tokens_balance if supplier else 0
            try:
                if eff_supplier_id:
                    send_push_to_user(
                        user_id=eff_supplier_id,
                        user_type='supplier',
                        title='Bill Due Date Extended',
                        body=(
                            f'{company.company_name} extended Bill #{eff_bill_no} to {new_due} '
                            f'(+{ext_days} Days). +{coin_cost} Premium Tokens credited.'
                        ),
                        data={
                            'type': 'due_extension_supplier_credited',
                            'bill_id': str(eff_bill_id),
                            'bill_no': str(eff_bill_no),
                            'new_due_date': str(new_due),
                            'extension_days': str(ext_days),
                            'token_cost': str(coin_cost),
                            'company_id': str(eff_company_id or ''),
                            'company_name': str(company.company_name or 'Company'),
                            'supplier_id': str(eff_supplier_id),
                        },
                    )
            except Exception as _e:
                _safe_log(f'[FCM Direct Extension Error] {_e}')
        return Response(resp, status=status.HTTP_201_CREATED)

    b_no = str(bill_no or request.GET.get('bill_no') or '').strip()
    if not b_no:
        return Response({'error': 'bill_no is required'}, status=status.HTTP_400_BAD_REQUEST)

    qs = Commitment.objects.filter(bill_no=b_no)
    matched_bill_by_id = None
    if b_no.isdigit() and not SupplierBill.objects.filter(supplierbillno=b_no).exists():
        matched_bill_by_id = SupplierBill.objects.filter(supplierbillid=int(b_no)).first()
        if matched_bill_by_id:
            qs = Commitment.objects.filter(
                Q(bill_id=matched_bill_by_id.supplierbillid)
                | Q(bill_no=matched_bill_by_id.supplierbillno, company_id=matched_bill_by_id.company_id)
            )

    req_cid = request.GET.get('company_id')
    req_sid = request.GET.get('supplier_id')
    if req_cid:
        try:
            qs = qs.filter(company_id=int(req_cid))
        except (TypeError, ValueError):
            pass
    if req_sid:
        try:
            qs = qs.filter(supplier_id=int(req_sid))
        except (TypeError, ValueError):
            pass

    if user_role == 'company':
        comp_id = _resolve_company_id_for_user(request)
        bill_q = (
            Q(supplierbillid=matched_bill_by_id.supplierbillid, company_id=comp_id)
            if matched_bill_by_id
            else Q(supplierbillno=b_no, company_id=comp_id)
        )
        if not comp_id or (not SupplierBill.objects.filter(bill_q).exists() and not qs.filter(company_id=comp_id).exists()):
            return Response({'error': 'Not authorized for this bill.'}, status=status.HTTP_403_FORBIDDEN)
        qs = qs.filter(company_id=comp_id)
    elif user_role == 'supplier':
        sup_id = getattr(request.user, 'supplier_id', None)
        if not sup_id:
            sup_obj = _get_supplier_for_request(request)
            sup_id = sup_obj.supplierid if sup_obj else None
        bill_q = (
            Q(supplierbillid=matched_bill_by_id.supplierbillid, supplier_id=sup_id)
            if matched_bill_by_id
            else Q(supplierbillno=b_no, supplier_id=sup_id)
        )
        if not sup_id or (not SupplierBill.objects.filter(bill_q).exists() and not qs.filter(supplier_id=sup_id).exists()):
            return Response({'error': 'Not authorized for this bill.'}, status=status.HTTP_403_FORBIDDEN)
        qs = qs.filter(supplier_id=sup_id)
    elif user_role not in {'executive', 'manager', 'admin'}:
        return Response({'error': 'Not authorized.'}, status=status.HTTP_403_FORBIDDEN)
    return Response([_serialize_commitment(c) for c in qs.order_by('-created_at', '-commitment_id')], status=status.HTTP_200_OK)


@api_view(['POST'])
def request_extension_otp_view(request):
    user_role = getattr(request.user, 'role', None)
    if user_role not in {'executive', 'manager', 'supplier', 'admin'}:
        return Response({'success': False, 'error': 'Not authorized to request extension OTP.'}, status=status.HTTP_403_FORBIDDEN)
    data = request.data
    try:
        company_id = int(data.get('company_id') or 0)
        supplier_id = int(data.get('supplier_id') or 0)
        bill_id = int(data.get('bill_id') or 0)
        bill_no = str(data.get('bill_no') or '').strip()
        new_due_date_str = str(data.get('new_due_date') or '').strip()
        extension_days = int(data.get('extension_days') or 7)
        token_cost = int(data.get('token_cost') or 0)
        due_date_obj = _parse_flexible_date_str(new_due_date_str)
        if not due_date_obj or extension_days <= 0 or extension_days > 365:
            raise ValueError('new_due_date and extension_days (1-365) must be valid')
    except (ValueError, TypeError) as e:
        return Response({'success': False, 'error': f'Invalid parameter: {e}'}, status=status.HTTP_400_BAD_REQUEST)

    bill = _resolve_bill_for_extension(
        bill_id=bill_id,
        bill_no=bill_no,
        company_id=company_id or None,
        supplier_id=supplier_id or None,
    )
    if not bill:
        return Response({'success': False, 'error': f'Bill #{bill_no or bill_id} not found'}, status=status.HTTP_404_NOT_FOUND)

    eff_cid = company_id or (bill.company_id or 0)
    eff_sid = supplier_id or bill.supplier_id
    company = Company.objects.filter(companyid=eff_cid).first()
    if not company:
        return Response({'success': False, 'error': 'Company not found'}, status=status.HTTP_404_NOT_FOUND)

    ext_count = Commitment.objects.filter(
        Q(bill_id=bill.supplierbillid)
        | Q(bill_no=bill.supplierbillno, company_id=eff_cid, supplier_id=eff_sid)
    ).count()
    calculated_cost = _commitment_coin_cost(_bill_extension_base_amount(bill), ext_count)
    final_cost = calculated_cost if calculated_cost > 0 else max(0, token_cost)
    current_bal = company.premium_tokens_balance or 0
    if final_cost > 0 and current_bal < final_cost:
        return Response({
            'success': False,
            'error': f'Store has insufficient Premium Tokens. Required: {final_cost}, Available: {current_bal}',
            'required': final_cost,
            'available': current_bal,
        }, status=status.HTTP_400_BAD_REQUEST)

    otp_code = str(random.SystemRandom().randint(1000, 9999))
    now = timezone.now()
    canonical_due_str = due_date_obj.strftime('%Y-%m-%d')
    with transaction.atomic():
        DueDateExtensionOtp.objects.filter(company_id=eff_cid, bill_id=bill.supplierbillid, is_used=False).update(is_used=True)
        DueDateExtensionOtp.objects.create(
            company_id=eff_cid,
            supplier_id=eff_sid,
            bill_id=bill.supplierbillid,
            bill_no=bill.supplierbillno,
            otp_code=otp_code,
            new_due_date=due_date_obj,
            extension_days=extension_days,
            token_cost=final_cost,
            expires_at=now + timedelta(minutes=5),
            is_used=False,
        )

    fee_percent = 10 + ext_count
    try:
        send_push_to_user(
            user_id=eff_cid,
            user_type='company',
            title=f'Approval OTP ({fee_percent}%)',
            body=(
                f'OTP: {otp_code} for Bill #{bill.supplierbillno} (+{extension_days} Days). '
                f'Cost: {final_cost} tokens ({fee_percent}%).'
            ),
            data={
                'type': 'due_extension_otp',
                'otp': str(otp_code),
                'bill_id': str(bill.supplierbillid),
                'bill_no': str(bill.supplierbillno),
                'extension_days': str(extension_days),
                'new_due_date': canonical_due_str,
                'token_cost': str(final_cost),
                'fee_percent': str(fee_percent),
                'extension_count': str(ext_count),
                'expires_in': '300',
            },
        )
    except Exception as _e:
        _safe_log(f'[FCM Extension OTP Error] {_e}')

    return Response({
        'success': True,
        'message': 'OTP generated for Store Owner',
        'bill_id': bill.supplierbillid,
        'bill_no': bill.supplierbillno,
        'new_due_date': canonical_due_str,
        'expires_in': 300,
        'otp': otp_code,
        'token_cost': final_cost,
        'extension_count': ext_count,
        'fee_percent': 10 + ext_count,
        'company_premium_tokens_balance': current_bal,
    }, status=status.HTTP_200_OK)


@api_view(['GET'])
def get_pending_extension_otp_view(request):
    user_role = getattr(request.user, 'role', None)
    if user_role not in {'company', 'executive', 'manager', 'supplier', 'admin'}:
        return Response({'has_pending': False, 'pending': []}, status=status.HTTP_403_FORBIDDEN)

    cid = request.query_params.get('company_id')
    if user_role == 'company':
        user_cid = _resolve_company_id_for_user(request)
        if cid and user_cid and str(cid).strip() != str(user_cid):
            return Response({'has_pending': False, 'pending': []}, status=status.HTTP_403_FORBIDDEN)
        cid = user_cid

    if not cid:
        return Response({'has_pending': False, 'pending': []}, status=status.HTTP_200_OK)
    try:
        cid_int = int(cid)
    except (TypeError, ValueError):
        return Response({'has_pending': False, 'pending': []}, status=status.HTTP_200_OK)

    now = timezone.now()
    rows = list(
        DueDateExtensionOtp.objects.filter(
            company_id=cid_int,
            is_used=False,
            expires_at__gt=now,
        ).order_by('-id')[:10]
    )
    pending_list = [
        {
            'id': r.id,
            'otp_id': r.id,
            'bill_id': r.bill_id,
            'bill_no': r.bill_no,
            'otp': r.otp_code,
            'otp_code': r.otp_code,
            'new_due_date': str(r.new_due_date),
            'extension_days': r.extension_days,
            'token_cost': r.token_cost,
            'expires_at': r.expires_at.isoformat(),
        }
        for r in rows
    ]
    if pending_list:
        latest = pending_list[0]
        return Response({
            'has_pending': True,
            'otp_id': latest['id'],
            'otp': latest['otp_code'],
            'otp_code': latest['otp_code'],
            'bill_id': latest['bill_id'],
            'bill_no': latest['bill_no'],
            'new_due_date': latest['new_due_date'],
            'extension_days': latest['extension_days'],
            'token_cost': latest['token_cost'],
            'expires_at': latest['expires_at'],
            'pending': pending_list,
        }, status=status.HTTP_200_OK)
    return Response({'has_pending': False, 'pending': []}, status=status.HTTP_200_OK)


@api_view(['POST'])
def verify_and_extend_view(request):
    user_role = getattr(request.user, 'role', None)
    if user_role not in {'executive', 'manager', 'supplier', 'admin'}:
        return Response({'success': False, 'error': 'Not authorized to verify extension OTP.'}, status=status.HTTP_403_FORBIDDEN)
    data = request.data
    try:
        company_id = int(data.get('company_id') or 0)
        supplier_id = int(data.get('supplier_id') or 0)
        bill_id = int(data.get('bill_id') or 0)
        bill_no = str(data.get('bill_no') or '').strip()
        otp_code = str(data.get('otp_code') or '').strip()
        new_due_date_str = str(data.get('new_due_date') or '').strip()
        extension_days = int(data.get('extension_days') or 7)
        executive_id = data.get('executive_id')
        due_date_obj = _parse_flexible_date_str(new_due_date_str)
        if not otp_code or not due_date_obj:
            raise ValueError('otp_code and new_due_date are required')
    except (ValueError, TypeError) as e:
        return Response({'success': False, 'error': f'Invalid parameter: {e}'}, status=status.HTTP_400_BAD_REQUEST)

    bill = _resolve_bill_for_extension(
        bill_id=bill_id,
        bill_no=bill_no,
        company_id=company_id or None,
        supplier_id=supplier_id or None,
    )
    if not bill:
        return Response({'success': False, 'error': 'Bill not found'}, status=status.HTTP_404_NOT_FOUND)

    eff_cid = company_id or (bill.company_id or 0)
    eff_sid = supplier_id or bill.supplier_id
    with transaction.atomic():
        otp_row = DueDateExtensionOtp.objects.select_for_update().filter(
            company_id=eff_cid, bill_id=bill.supplierbillid, otp_code=otp_code
        ).order_by('-id').first()
        if not otp_row:
            return Response({'success': False, 'error': 'Invalid OTP entered.'}, status=status.HTTP_400_BAD_REQUEST)
        if otp_row.is_used:
            return Response({'success': False, 'error': 'This OTP has already been used.'}, status=status.HTTP_400_BAD_REQUEST)
        if timezone.now() > otp_row.expires_at:
            return Response({'success': False, 'error': 'This OTP has expired.'}, status=status.HTTP_400_BAD_REQUEST)

        recorded_cost = otp_row.token_cost or 0
        eff_due_date = otp_row.new_due_date or due_date_obj
        eff_due_str = eff_due_date.strftime('%Y-%m-%d')
        eff_days = otp_row.extension_days or extension_days

        company = Company.objects.select_for_update().filter(companyid=eff_cid).first()
        if not company:
            return Response({'success': False, 'error': 'Company not found'}, status=status.HTTP_404_NOT_FOUND)
        if recorded_cost > 0 and (company.premium_tokens_balance or 0) < recorded_cost:
            return Response({'success': False, 'error': 'Insufficient Premium Tokens.'}, status=status.HTTP_400_BAD_REQUEST)

        otp_row.is_used = True
        otp_row.save(update_fields=['is_used'])
        prev_due = str(bill.supplierbillduedate or bill.supplierbilldate or '')
        bill.supplierbillduedate = eff_due_date
        bill.save(update_fields=['supplierbillduedate'])

        narration = f'Extended by +{eff_days} days via Field Executive #{executive_id or "Field"} (Fee: {recorded_cost} tokens)'
        commitment = Commitment.objects.create(
            bill_no=bill.supplierbillno,
            bill_id=bill.supplierbillid,
            company_id=eff_cid,
            supplier_id=eff_sid,
            previous_due_date=prev_due,
            new_due_date=eff_due_str,
            bill_due_date=eff_due_date,
            extension_days=eff_days,
            narration=narration,
        )

        if recorded_cost > 0:
            company.premium_tokens_balance = max(0, (company.premium_tokens_balance or 0) - recorded_cost)
            company.save(update_fields=['premium_tokens_balance'])
        supplier = Supplier.objects.select_for_update().filter(supplierid=eff_sid).first()
        matched_su = SupplierUser.objects.filter(supplier=supplier).order_by('supplier_user_id').first() if supplier else None
        if supplier and recorded_cost > 0:
            supplier.premium_tokens_balance = (supplier.premium_tokens_balance or 0) + recorded_cost
            supplier.save(update_fields=['premium_tokens_balance'])
        if matched_su and recorded_cost > 0:
            matched_su.premium_tokens_balance = (matched_su.premium_tokens_balance or 0) + recorded_cost
            matched_su.save(update_fields=['premium_tokens_balance'])

        PremiumTokenTransaction.objects.create(
            company=company,
            supplier=supplier,
            supplier_user=matched_su,
            bill_no=bill.supplierbillno,
            bill_id=bill.supplierbillid,
            amount=recorded_cost,
            transaction_type='due_date_extension',
            company_balance_after=company.premium_tokens_balance,
            supplier_balance_after=supplier.premium_tokens_balance if supplier else None,
            extension_days=eff_days,
            executive_id=executive_id,
            note=f'Bill #{bill.supplierbillno} extended by {eff_days} days to {eff_due_str}',
        )
        total_ext = Commitment.objects.filter(
            Q(bill_id=bill.supplierbillid)
            | Q(bill_no=bill.supplierbillno, company_id=eff_cid, supplier_id=eff_sid)
        ).count()

    try:
        send_push_to_user(
            user_id=eff_cid,
            user_type='company',
            title='Due Date Extended',
            body=f'Bill #{bill.supplierbillno} extended to {eff_due_str}. {recorded_cost} tokens transferred.',
            data={
                'type': 'due_extension_success',
                'bill_id': str(bill.supplierbillid),
                'bill_no': str(bill.supplierbillno),
                'new_due_date': eff_due_str,
                'token_cost': str(recorded_cost),
                'company_tokens': str(company.premium_tokens_balance),
                'supplier_tokens': str(supplier.premium_tokens_balance if supplier else 0),
                'supplier_id': str(eff_sid or ''),
            },
        )
        if eff_sid:
            comp_name = company.company_name if company else 'Company'
            send_push_to_user(
                user_id=eff_sid,
                user_type='supplier',
                title='Bill Due Date Extended',
                body=(
                    f'{comp_name} extended Bill #{bill.supplierbillno} to {eff_due_str} '
                    f'(+{eff_days} Days). +{recorded_cost} Premium Tokens credited.'
                ),
                data={
                    'type': 'due_extension_supplier_credited',
                    'bill_id': str(bill.supplierbillid),
                    'bill_no': str(bill.supplierbillno),
                    'new_due_date': eff_due_str,
                    'extension_days': str(eff_days),
                    'token_cost': str(recorded_cost),
                    'company_tokens': str(company.premium_tokens_balance),
                    'supplier_tokens': str(supplier.premium_tokens_balance if supplier else 0),
                    'company_id': str(eff_cid),
                    'company_name': str(comp_name),
                    'supplier_id': str(eff_sid),
                },
            )
    except Exception as _e:
        _safe_log(f'[FCM Extension Verify Error] {_e}')

    return Response({
        'success': True,
        'commitment_id': commitment.commitment_id,
        'bill_id': bill.supplierbillid,
        'bill_no': bill.supplierbillno,
        'new_due_date': eff_due_str,
        'extension_days': eff_days,
        'extension_count': total_ext,
        'token_cost': recorded_cost,
        'new_wallet_balance': company.premium_tokens_balance,
        'company_premium_tokens_balance': company.premium_tokens_balance,
        'supplier_premium_tokens_balance': supplier.premium_tokens_balance if supplier else 0,
    }, status=status.HTTP_200_OK)


@api_view(['GET'])
def get_enduser_store_bills_summary(request, enduser_id):
    role = getattr(request.user, 'role', None)
    if role not in {'enduser', 'admin'} or (role == 'enduser' and getattr(request.user, 'user_id', None) != enduser_id):
        return Response({'error': 'Not authorized.'}, status=status.HTTP_403_FORBIDDEN)

    eu = EndUser.objects.filter(end_user_id=enduser_id).first()
    if not eu:
        return Response({'error': 'Enduser not found'}, status=status.HTTP_404_NOT_FOUND)
    digits = re.sub(r'[^0-9]', '', (eu.end_user_phone or '').strip())
    last10 = digits[-10:] if len(digits) >= 10 else digits
    if not last10:
        return Response([], status=status.HTTP_200_OK)

    customers = Customer.objects.filter(customerphonenumber__icontains=last10).select_related('company')
    summaries = []
    for customer in customers:
        comp = customer.company
        entries = list(CustomerBill.objects.filter(customer=customer))
        c_sales = [b for b in entries if not is_note_entry(b.customerbilltype) and not is_payment_entry(b.customerbilltype, b.customerbillno)]
        c_notes = [b for b in entries if is_note_entry(b.customerbilltype)]
        c_pays = [b for b in entries if is_payment_entry(b.customerbilltype, b.customerbillno)]
        s_amt = sum(float(b.customerbillamount or 0) for b in c_sales)
        n_amt = sum(float(b.customerbillamount or 0) for b in c_notes)
        p_amt = sum(float(b.customerbillamount or 0) for b in c_pays)
        summaries.append({
            'company_id': comp.companyid if comp else None,
            'company_name': comp.company_name if comp else 'Store',
            'company_phone': comp.company_phone or '' if comp else '',
            'company_address': comp.company_address or '' if comp else '',
            'customer_id': customer.customerid,
            'customer_name': customer.customername,
            'bills_count': len(c_sales),
            'bills_amount': s_amt,
            'credit_notes_count': len(c_notes),
            'credit_notes_amount': n_amt,
            'gross_bill_amount': s_amt - n_amt,
            'paid_amount': p_amt,
            'balance_amount': (s_amt - n_amt) - p_amt,
        })
    return Response(summaries, status=status.HTTP_200_OK)
