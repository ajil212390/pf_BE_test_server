import uuid

from django.core.files.storage import default_storage
from django.db import transaction
from django.db.models import Count, Q
from rest_framework import status
from rest_framework.decorators import api_view, parser_classes
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response

from ..fcm_utils import notify_chat_message
from ..models import (
    ChatMessage,
    Company,
    CompanyCategory,
    CompanyImage,
    CompanySupplierMap,
    CompanyUser,
    Conversation,
    Customer,
    CustomerBill,
    ProductMapping,
    Supplier,
    SupplierBill,
    SupplierProducts,
    SupplierUser,
)
from .supplier_product_views import (
    _apply_sort,
    _build_media_url,
    _build_photo_urls,
    _page_queryset,
)


def _resolve_company_for_request(request, requested_user_id=None):
    role = getattr(request.user, 'role', None)
    if role == 'company':
        cid = getattr(request.user, 'company_id', None)
        if requested_user_id is not None and requested_user_id not in {
            getattr(request.user, 'user_id', None),
            cid,
        }:
            return None, Response(
                {'error': 'Not authorized for this company.'},
                status=status.HTTP_403_FORBIDDEN,
            )
        comp = Company.objects.filter(companyid=cid).first() if cid else None
        if not comp and getattr(request.user, 'user_id', None):
            cu = (
                CompanyUser.objects.select_related('company')
                .filter(company_user_id=request.user.user_id)
                .first()
            )
            comp = cu.company if cu else None
        if not comp:
            return None, Response(
                {'error': 'Company account not found.'},
                status=status.HTTP_404_NOT_FOUND,
            )
        return comp, None

    if role == 'admin':
        target_id = requested_user_id or request.GET.get('company_id') or request.GET.get('companyid')
        if target_id:
            try:
                tid = int(target_id)
                comp = Company.objects.filter(companyid=tid).first()
                if not comp:
                    cu = CompanyUser.objects.select_related('company').filter(company_user_id=tid).first()
                    comp = cu.company if cu else None
                if comp:
                    return comp, None
            except (TypeError, ValueError):
                pass
        return None, Response({'error': 'Company not found.'}, status=status.HTTP_404_NOT_FOUND)

    return None, Response({'error': 'Not authorized.'}, status=status.HTTP_403_FORBIDDEN)


def _resolve_supplier_by_identifier(supplier_identifier):
    try:
        ident = int(supplier_identifier)
    except (TypeError, ValueError):
        return None, None
    sup = Supplier.objects.filter(supplierid=ident).first()
    su = None
    if sup:
        su = SupplierUser.objects.filter(supplier=sup).order_by('supplier_user_id').first()
        return sup, su
    su = SupplierUser.objects.select_related('supplier').filter(supplier_user_id=ident).first()
    if su and su.supplier:
        return su.supplier, su
    return None, None


def _save_company_media_file(file_obj, subdir):
    raw_name = str(getattr(file_obj, 'name', '') or '')
    ext = raw_name.rsplit('.', 1)[-1].lower() if '.' in raw_name else 'jpg'
    if not ext.isalnum() or len(ext) > 8:
        ext = 'jpg'
    filename = f"{subdir}/{uuid.uuid4().hex}.{ext}"
    return default_storage.save(filename, file_obj)


def _delete_media_file_quietly(raw_path):
    path = str(raw_path or '').strip()
    if not path or path.startswith('http://') or path.startswith('https://'):
        return
    if '/media/' in path:
        path = path.split('/media/', 1)[1]
    try:
        if default_storage.exists(path):
            default_storage.delete(path)
    except Exception:
        pass


def _serialize_company_gallery(comp, request=None, prefetched_rows=None):
    rows = (
        prefetched_rows
        if prefetched_rows is not None
        else list(CompanyImage.objects.filter(company=comp).order_by('id'))
    )
    items = []
    for row in rows:
        url = _build_media_url(row.image_path, request)
        if url:
            items.append({'id': row.id, 'url': url})
    return items


def _serialize_company(company, request=None, gallery_rows=None):
    logo_url = _build_media_url(company.company_logo_path, request)
    coords = company.company_coordinates or ''
    cat = getattr(company, 'company_category', None)
    cat_id = cat.company_category_id if cat else getattr(company, 'company_category_id', None)
    cat_name = cat.company_category_name if cat else ''
    gallery_items = _serialize_company_gallery(company, request=request, prefetched_rows=gallery_rows)
    gallery_urls = [item['url'] for item in gallery_items]
    combined_images = ([logo_url] if logo_url else []) + [u for u in gallery_urls if u != logo_url]
    return {
        'id': company.companyid,
        'companyid': company.companyid,
        'company_id': company.companyid,
        'name': company.company_name,
        'companyname': company.company_name,
        'company_name': company.company_name,
        'companyaddress': company.company_address or '',
        'address': company.company_address or '',
        'companyphone': company.company_phone or '',
        'companyphonenumber': company.company_phone or '',
        'companylocation': coords,
        'company_coordinates': coords,
        'companygstnumber': company.company_gst or '',
        'companylogourl': logo_url or '',
        'companyimages': gallery_items,
        'companyphotourls': gallery_urls,
        'company_images': combined_images,
        'categoryid': cat_id,
        'category_id': cat_id,
        'company_category_id': cat_id,
        'categoryname': cat_name,
        'category_name': cat_name,
        'company_category_name': cat_name,
    }


def _serialize_product_mapping(pm, request=None):
    sp = pm.supplier_product
    mapping = pm.company_supplier_map
    gp = sp.global_product if sp else None
    sub = gp.subcategory if gp else None
    main = sub.maincategory if sub else None
    unit = gp.unit if gp else None
    comp = mapping.company if mapping else None
    sup = mapping.supplier if mapping else None
    sub_name = sub.subcategoryname if sub else ''
    main_name = main.maincategoryname if main else ''
    sup_name = sp.supplier_product_name if sp else ''
    custom_name = (getattr(pm, 'company_product_name', None) or '').strip()
    display_name = custom_name or sup_name

    return {
        'id': pm.product_map_id,
        'product_map_id': pm.product_map_id,
        'customer_product_id': pm.product_map_id,
        'mapping_product_id': pm.product_map_id,
        'productid': gp.global_product_id if gp else (sp.supplier_product_id if sp else pm.product_map_id),
        'supplier_product_id': sp.supplier_product_id if sp else None,
        'map_id': mapping.company_supplier_map_id if mapping else None,
        'company_supplier_map_id': mapping.company_supplier_map_id if mapping else None,
        'customer_supplier_map_id': mapping.company_supplier_map_id if mapping else None,
        'global_product_id': gp.global_product_id if gp else None,
        'productname': display_name,
        'company_product_name': display_name,
        'supplier_product_name': sup_name,
        'maincategoryid': main.maincategoryid if main else None,
        'maincategoryname': main_name,
        'subcategoryid': sub.subcategoryid if sub else None,
        'subcategoryname': sub_name,
        'categoryid': sub.subcategoryid if sub else None,
        'categoryname': sub_name or main_name or 'General',
        'unitid': unit.unitid if unit else None,
        'unitname': unit.unitname if unit else '',
        'productprice': 0,
        'productphotourl': _build_photo_urls(gp.global_image_path if gp else '', request),
        'companyid': comp.companyid if comp else None,
        'companyname': comp.company_name if comp else '',
        'companyphone': comp.company_phone if comp else '',
        'suppliername': sup.supplier_name if sup else '',
    }


def _collect_company_products(company_id=None, request=None):
    """Collect active company-imported products from product_mapping."""
    pm_qs = (
        ProductMapping.objects
        .filter(company_supplier_map__is_active=True)
        .select_related(
            'company_supplier_map',
            'company_supplier_map__company',
            'company_supplier_map__supplier',
            'supplier_product',
            'supplier_product__global_product',
            'supplier_product__global_product__subcategory',
            'supplier_product__global_product__subcategory__maincategory',
            'supplier_product__global_product__unit',
        )
        .order_by('-product_map_id')
    )
    if company_id is not None:
        pm_qs = pm_qs.filter(company_supplier_map__company_id=company_id)

    seen_sp_ids = set()
    items = []
    for pm in pm_qs:
        sp = pm.supplier_product
        if not sp or sp.supplier_product_id in seen_sp_ids:
            continue
        seen_sp_ids.add(sp.supplier_product_id)
        items.append(_serialize_product_mapping(pm, request=request))
    return items


@api_view(['GET'])
def companies_list(request):
    """Return all registered stores/companies for End Users and Finder views."""
    qs = Company.objects.all().select_related('company_category').order_by('company_name')
    search = (request.query_params.get('search') or request.query_params.get('q') or '').strip()
    if search:
        qs = qs.filter(
            Q(company_name__icontains=search)
            | Q(company_address__icontains=search)
            | Q(company_phone__icontains=search)
        )
    companies = list(qs)
    cids = [c.companyid for c in companies]
    gallery_by_cid = {}
    if cids:
        for img in CompanyImage.objects.filter(company_id__in=cids).order_by('id'):
            gallery_by_cid.setdefault(img.company_id, []).append(img)
    return Response(
        [_serialize_company(c, request, gallery_rows=gallery_by_cid.get(c.companyid, [])) for c in companies],
        status=status.HTTP_200_OK,
    )


@api_view(['GET'])
def company_detail(request, company_id):
    comp = Company.objects.select_related('company_category').filter(companyid=company_id).first()
    if not comp:
        return Response({'error': 'Company not found.'}, status=status.HTTP_404_NOT_FOUND)
    return Response(_serialize_company(comp, request), status=status.HTTP_200_OK)


@api_view(['POST'])
@parser_classes([MultiPartParser, FormParser, JSONParser])
def update_company_view(request):
    """Update company profile fields and/or upload or remove company logo."""
    data = request.data
    raw_uid = data.get('userid') or data.get('user_id') or data.get('companyid') or data.get('company_id')
    try:
        req_uid = int(raw_uid) if raw_uid is not None and str(raw_uid).strip() != '' else None
    except (TypeError, ValueError):
        req_uid = None

    comp, err_resp = _resolve_company_for_request(request, requested_user_id=req_uid)
    if err_resp:
        return err_resp

    update_fields = []
    name_val = (data.get('companyname') or data.get('company_name') or '').strip()
    if name_val:
        comp.company_name = name_val
        update_fields.append('company_name')

    phone_val = data.get('companyphonenumber') if 'companyphonenumber' in data else data.get('company_phone')
    if phone_val is not None and str(phone_val).strip():
        comp.company_phone = str(phone_val).strip()
        update_fields.append('company_phone')

    gst_val = data.get('companygstnumber') if 'companygstnumber' in data else data.get('company_gst')
    if gst_val is not None:
        comp.company_gst = str(gst_val).strip() or None
        update_fields.append('company_gst')

    addr_val = data.get('companyaddress') if 'companyaddress' in data else data.get('address')
    if addr_val is not None:
        comp.company_address = str(addr_val).strip() or None
        update_fields.append('company_address')

    coords_val = data.get('companylocation') if 'companylocation' in data else data.get('company_coordinates')
    if coords_val is not None:
        comp.company_coordinates = str(coords_val).strip() or None
        update_fields.append('company_coordinates')

    for cat_key in ('company_category_id', 'categoryid', 'category_id'):
        if cat_key in data:
            raw_cat = data.get(cat_key)
            if raw_cat in (None, '', 'null', 0, '0'):
                comp.company_category = None
            else:
                try:
                    cat_obj = CompanyCategory.objects.filter(company_category_id=int(raw_cat)).first()
                except (TypeError, ValueError):
                    cat_obj = None
                if not cat_obj:
                    return Response({'error': 'Invalid company category.'}, status=status.HTTP_400_BAD_REQUEST)
                comp.company_category = cat_obj
            update_fields.append('company_category')
            break

    remove_flag = str(data.get('remove_logo') or '').strip().lower() in {'true', '1', 'yes'}
    uploaded_logo = (
        request.FILES.get('companylogo')
        or request.FILES.get('logo')
        or request.FILES.get('company_logo')
        or request.FILES.get('image')
    )

    if uploaded_logo is not None:
        old_logo = comp.company_logo_path
        saved_path = _save_company_media_file(uploaded_logo, 'company_logos')
        comp.company_logo_path = saved_path
        update_fields.append('company_logo_path')
        if old_logo and old_logo != saved_path:
            _delete_media_file_quietly(old_logo)
    elif remove_flag:
        old_logo = comp.company_logo_path
        comp.company_logo_path = None
        update_fields.append('company_logo_path')
        if old_logo:
            _delete_media_file_quietly(old_logo)

    if update_fields:
        comp.save(update_fields=list(dict.fromkeys(update_fields)))

    payload = _serialize_company(comp, request)
    payload['success'] = True
    return Response(payload, status=status.HTTP_200_OK)


@api_view(['GET'])
def company_categories_list(request):
    """Return company categories from company_category table."""
    cats = CompanyCategory.objects.all().order_by('company_category_id')
    return Response([
        {
            'id': cat.company_category_id,
            'categoryid': cat.company_category_id,
            'category_id': cat.company_category_id,
            'company_category_id': cat.company_category_id,
            'name': cat.company_category_name,
            'categoryname': cat.company_category_name,
            'category_name': cat.company_category_name,
            'company_category_name': cat.company_category_name,
        }
        for cat in cats
    ], status=status.HTTP_200_OK)


@api_view(['GET', 'POST'])
@parser_classes([MultiPartParser, FormParser, JSONParser])
def company_images_view(request):
    """GET gallery images for ?company_id= or POST multiple store photos."""
    if request.method == 'POST':
        comp, err_resp = _resolve_company_for_request(request)
        if err_resp:
            return err_resp

        files = (
            request.FILES.getlist('images')
            or request.FILES.getlist('image')
            or request.FILES.getlist('files')
        )
        if not files:
            return Response(
                {'error': 'Please select at least one image to upload.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        with transaction.atomic():
            for f in files:
                saved_path = _save_company_media_file(f, 'company_images')
                CompanyImage.objects.create(company=comp, image_path=saved_path)

        return Response(
            {'success': True, 'images': _serialize_company_gallery(comp, request=request)},
            status=status.HTTP_201_CREATED,
        )

    raw_cid = request.query_params.get('company_id') or request.query_params.get('companyid')
    if not raw_cid:
        comp, err_resp = _resolve_company_for_request(request)
        if err_resp or not comp:
            return Response({'images': []}, status=status.HTTP_200_OK)
        return Response({'images': _serialize_company_gallery(comp, request=request)}, status=status.HTTP_200_OK)
    try:
        comp = Company.objects.filter(companyid=int(raw_cid)).first()
    except (TypeError, ValueError):
        comp = None
    if not comp:
        return Response({'images': []}, status=status.HTTP_200_OK)
    return Response({'images': _serialize_company_gallery(comp, request=request)}, status=status.HTTP_200_OK)


@api_view(['DELETE'])
def company_image_delete_view(request, image_id):
    """Delete a store gallery image owned by the logged-in company."""
    comp, err_resp = _resolve_company_for_request(request)
    if err_resp:
        return err_resp

    img = CompanyImage.objects.filter(id=image_id, company=comp).first()
    if not img:
        return Response({'error': 'Image not found.'}, status=status.HTTP_404_NOT_FOUND)

    old_path = img.image_path
    img.delete()
    _delete_media_file_quietly(old_path)
    return Response(
        {'success': True, 'images': _serialize_company_gallery(comp, request=request)},
        status=status.HTTP_200_OK,
    )


@api_view(['GET'])
def products_list(request):
    """Return imported company products from product_mapping filtered optionally by ?companyid=."""
    raw_cid = request.query_params.get('companyid') or request.query_params.get('company_id')
    cid = None
    if raw_cid:
        try:
            cid = int(raw_cid)
        except (TypeError, ValueError):
            return Response([], status=status.HTTP_200_OK)

    items = _collect_company_products(company_id=cid, request=request)
    return Response(items, status=status.HTTP_200_OK)


@api_view(['GET'])
def company_user_products(request, user_id):
    """Company Dashboard products summary payload."""
    comp, err_resp = _resolve_company_for_request(request, requested_user_id=user_id)
    if err_resp:
        return err_resp

    items = _collect_company_products(company_id=comp.companyid, request=request)
    return Response(
        {
            'companyid': comp.companyid,
            'total': len(items),
            'products': items,
        },
        status=status.HTTP_200_OK,
    )


@api_view(['GET'])
def company_customer_supplier_overview(request, user_id):
    """Company Dashboard connected suppliers, customer bills, supplier bills & overview payload."""
    from .bills_views import (
        _build_commitment_index,
        allocate_payments_to_bills,
        build_financial_summary,
        is_note_entry,
        is_payment_entry,
    )

    comp, err_resp = _resolve_company_for_request(request, requested_user_id=user_id)
    if err_resp:
        return err_resp

    customers = list(Customer.objects.filter(company=comp).order_by('customername'))
    customer_bills = list(CustomerBill.objects.filter(customer__company=comp).select_related('customer').order_by('-customerbilldate', '-customerbillid'))

    c_regular, c_notes_list, c_pays_list = [], [], []
    for bill in customer_bills:
        if is_note_entry(bill.customerbilltype):
            c_notes_list.append(bill)
        elif is_payment_entry(bill.customerbilltype, bill.customerbillno):
            c_pays_list.append(bill)
        else:
            c_regular.append(bill)

    customer_bill_items = []
    customer_list = []
    for customer in customers:
        c_sales = [b for b in c_regular if b.customer_id == customer.customerid]
        c_notes = [b for b in c_notes_list if b.customer_id == customer.customerid]
        c_rcpts = [b for b in c_pays_list if b.customer_id == customer.customerid]
        c_map = allocate_payments_to_bills(c_sales, c_rcpts, is_customer=True)
        for bill in c_sales:
            p_list = c_map.get(bill.pk, [])
            matched_payments = [{
                'payment_id': p.customerbillno or str(p.customerbillid),
                'bill_no': p.customerbillno or '',
                'date': str(p.customerbilldate) if p.customerbilldate else '',
                'amount': float(p.customerbillamount or 0),
                'type': p.customerbilltype or 'Receipt',
                'narration': p.narration or '',
            } for p in p_list]
            p_tot = sum(p['amount'] for p in matched_payments)
            amt = float(bill.customerbillamount or 0)
            if p_tot == 0.0 and bill.paidamount is not None and float(bill.paidamount or 0) > 0:
                p_tot = float(bill.paidamount or 0)
                matched_payments = [{
                    'payment_id': f'RCPT-{bill.customerbillno}',
                    'bill_no': bill.customerbillno or '',
                    'date': str(bill.customerbilldate) if bill.customerbilldate else '',
                    'amount': p_tot,
                    'type': 'Receipt',
                    'narration': bill.narration or f'Receipt against {bill.customerbillno}',
                }]
            bal = float(bill.balance) if bill.balance is not None else max(0.0, amt - p_tot)
            customer_bill_items.append({
                'id': bill.customerbillid,
                'customer_id': customer.customerid,
                'customer_name': customer.customername,
                'bill_no': bill.customerbillno or '',
                'date': str(bill.customerbilldate) if bill.customerbilldate else '',
                'due_date': str(bill.customerbillduedate) if bill.customerbillduedate else '',
                'amount': amt,
                'paid_amount': p_tot,
                'balance': bal,
                'narration': bill.narration or '',
                'type': bill.customerbilltype or 'Sales',
                'payments': matched_payments,
            })

        c_sales_amt = sum(float(b.customerbillamount or 0) for b in c_sales)
        c_notes_amt = sum(float(b.customerbillamount or 0) for b in c_notes)
        c_paid_amt = max(sum(float(b.customerbillamount or 0) for b in c_rcpts), sum(float(b.paidamount or 0) for b in c_sales))
        c_out = max(0.0, (c_sales_amt - c_notes_amt) - c_paid_amt)
        customer_list.append({
            'id': customer.customerid,
            'name': customer.customername,
            'gst_number': customer.customergst or '',
            'phone': customer.customerphonenumber or '',
            'email': customer.customeremail or '',
            'address': customer.customeraddress or '',
            'bills_count': len(c_sales),
            'bills_amount': c_sales_amt,
            'credit_notes_count': len(c_notes),
            'credit_notes_amount': c_notes_amt,
            'paid_amount': c_paid_amt,
            'balance_amount': c_out,
        })

    customer_note_items = [{
        'id': b.customerbillid,
        'customer_id': b.customer_id,
        'customer_name': b.customer.customername if b.customer else '',
        'bill_no': b.customerbillno or '',
        'date': str(b.customerbilldate) if b.customerbilldate else '',
        'due_date': str(b.customerbillduedate) if b.customerbillduedate else '',
        'amount': float(b.customerbillamount or 0),
        'paid_amount': 0.0,
        'balance': float(b.customerbillamount or 0),
        'narration': b.narration or '',
        'type': b.customerbilltype or 'Return',
    } for b in c_notes_list]

    customer_payment_items = [{
        'id': b.customerbillid,
        'customer_id': b.customer_id,
        'customer_name': b.customer.customername if b.customer else '',
        'bill_no': b.customerbillno or '',
        'date': str(b.customerbilldate) if b.customerbilldate else '',
        'due_date': str(b.customerbillduedate) if b.customerbillduedate else '',
        'amount': float(b.customerbillamount or 0),
        'paid_amount': float(b.customerbillamount or 0),
        'balance': 0.0,
        'narration': b.narration or '',
        'type': b.customerbilltype or 'Receipt',
        'status': 'Paid',
    } for b in c_pays_list]

    customer_summary = build_financial_summary(
        total_count=len(customer_list),
        bill_count=sum(i['bills_count'] for i in customer_list),
        bill_amount=sum(i['bills_amount'] for i in customer_list),
        note_count=sum(i['credit_notes_count'] for i in customer_list),
        note_amount=sum(i['credit_notes_amount'] for i in customer_list),
        paid_amount=sum(i['paid_amount'] for i in customer_list),
        balance_amount=sum(i['balance_amount'] for i in customer_list),
    )

    mappings = (
        CompanySupplierMap.objects
        .filter(company=comp, is_active=True)
        .select_related('supplier')
        .order_by('-company_supplier_map_id')
    )
    supplier_objs = {m.supplier_id: m.supplier for m in mappings if m.supplier}
    map_id_by_sup = {m.supplier_id: m.company_supplier_map_id for m in mappings}

    sup_bills_qs = list(
        SupplierBill.objects.filter(company=comp).select_related('supplier').order_by('-supplierbilldate', '-supplierbillid')
    )
    for b in sup_bills_qs:
        if b.supplier and b.supplier_id not in supplier_objs:
            supplier_objs[b.supplier_id] = b.supplier

    s_regular, s_notes_list, s_pays_list = [], [], []
    for bill in sup_bills_qs:
        if is_note_entry(bill.supplierbilltype):
            s_notes_list.append(bill)
        elif is_payment_entry(bill.supplierbilltype, bill.supplierbillno):
            s_pays_list.append(bill)
        else:
            s_regular.append(bill)

    sup_bill_nos = [b.supplierbillno for b in s_regular if b.supplierbillno]
    sup_serialized_commits, sup_latest_dues, sup_orig_dues = _build_commitment_index(
        sup_bill_nos,
        company_id=comp.companyid,
    )

    supplier_bill_items = []
    supplier_list = []
    for sid, sup in supplier_objs.items():
        s_purchases = [b for b in s_regular if b.supplier_id == sid]
        s_notes = [b for b in s_notes_list if b.supplier_id == sid]
        s_pays = [b for b in s_pays_list if b.supplier_id == sid]
        s_map = allocate_payments_to_bills(s_purchases, s_pays, is_customer=False)

        for bill in s_purchases:
            p_list = s_map.get(bill.pk, [])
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
                    'payment_id': f'PAY-{bill.supplierbillno}',
                    'bill_no': bill.supplierbillno or '',
                    'date': str(bill.supplierbilldate) if bill.supplierbilldate else '',
                    'amount': p_tot,
                    'type': 'Payment',
                    'narration': bill.narration or f'Payment against {bill.supplierbillno}',
                }]
            bal = float(bill.balance) if bill.balance is not None else max(0.0, amt - p_tot)
            b_no = bill.supplierbillno or ''
            ckey = (comp.companyid, sid, b_no)
            bill_commits = sup_serialized_commits.get(ckey, [])
            due_date = (
                sup_latest_dues.get(ckey)
                or (str(bill.supplierbillduedate) if bill.supplierbillduedate else '')
            )
            orig_due = sup_orig_dues.get(ckey) or (
                str(bill.supplierbillduedate) if bill.supplierbillduedate else ''
            )
            supplier_bill_items.append({
                'id': bill.supplierbillid,
                'supplier_id': sid,
                'supplier_name': sup.supplier_name,
                'bill_no': b_no,
                'date': str(bill.supplierbilldate) if bill.supplierbilldate else '',
                'due_date': due_date,
                'original_due_date': orig_due,
                'amount': amt,
                'paid_amount': p_tot,
                'balance': bal,
                'narration': bill.narration or '',
                'type': bill.supplierbilltype or 'Purchase',
                'extension_count': len(bill_commits),
                'extensions_count': len(bill_commits),
                'commitments': bill_commits,
                'payments': matched_payments,
            })

        s_amt = sum(float(b.supplierbillamount or 0) for b in s_purchases)
        s_notes_amt = sum(float(b.supplierbillamount or 0) for b in s_notes)
        s_paid_amt = max(sum(float(b.supplierbillamount or 0) for b in s_pays), sum(float(b.paidamount or 0) for b in s_purchases))
        s_out = max(0.0, (s_amt - s_notes_amt) - s_paid_amt)
        supplier_list.append({
            'id': sid,
            'supplierid': sid,
            'supplier_id': sid,
            'mapping_id': map_id_by_sup.get(sid),
            'name': sup.supplier_name,
            'suppliername': sup.supplier_name,
            'supplier_name': sup.supplier_name,
            'gst_number': sup.supplier_gst or '',
            'phone': sup.supplier_phone or '',
            'supplierphone': sup.supplier_phone or '',
            'address': sup.supplier_address or '',
            'supplieraddress': sup.supplier_address or '',
            'location_coordinates': sup.supplier_coordinates,
            'companyid': comp.companyid,
            'is_connected': 1 if sid in map_id_by_sup else 0,
            'isconnected': 1 if sid in map_id_by_sup else 0,
            'bills_count': len(s_purchases),
            'bills_amount': s_amt,
            'debit_notes_count': len(s_notes),
            'debit_notes_amount': s_notes_amt,
            'paid_amount': s_paid_amt,
            'balance_amount': s_out,
        })

    supplier_note_items = [{
        'id': b.supplierbillid,
        'supplier_id': b.supplier_id,
        'supplier_name': b.supplier.supplier_name if b.supplier else '',
        'bill_no': b.supplierbillno or '',
        'date': str(b.supplierbilldate) if b.supplierbilldate else '',
        'due_date': str(b.supplierbillduedate) if b.supplierbillduedate else '',
        'amount': float(b.supplierbillamount or 0),
        'paid_amount': 0.0,
        'balance': float(b.supplierbillamount or 0),
        'narration': b.narration or '',
        'type': b.supplierbilltype or 'Debit Note',
    } for b in s_notes_list]

    supplier_payment_items = [{
        'id': b.supplierbillid,
        'supplier_id': b.supplier_id,
        'supplier_name': b.supplier.supplier_name if b.supplier else '',
        'bill_no': b.supplierbillno or '',
        'date': str(b.supplierbilldate) if b.supplierbilldate else '',
        'due_date': str(b.supplierbillduedate) if b.supplierbillduedate else '',
        'amount': float(b.supplierbillamount or 0),
        'paid_amount': float(b.supplierbillamount or 0),
        'balance': 0.0,
        'narration': b.narration or '',
        'type': b.supplierbilltype or 'Payment',
        'status': 'Paid',
    } for b in s_pays_list]

    supplier_summary = build_financial_summary(
        total_count=len(supplier_list),
        bill_count=sum(i['bills_count'] for i in supplier_list),
        bill_amount=sum(i['bills_amount'] for i in supplier_list),
        note_count=sum(i['debit_notes_count'] for i in supplier_list),
        note_amount=sum(i['debit_notes_amount'] for i in supplier_list),
        paid_amount=sum(i['paid_amount'] for i in supplier_list),
        balance_amount=sum(i['balance_amount'] for i in supplier_list),
    )

    return Response(
        {
            'company': comp.company_name,
            'companyid': comp.companyid,
            'customers': customer_summary,
            'suppliers': supplier_summary,
            'customer_list': customer_list,
            'supplier_list': supplier_list,
            'customer_bills': customer_bill_items,
            'customer_notes': customer_note_items,
            'customer_payments': customer_payment_items,
            'supplier_bills': supplier_bill_items,
            'supplier_notes': supplier_note_items,
            'supplier_payments': supplier_payment_items,
            'totalCustomers': customer_summary['count'],
            'totalSuppliers': supplier_summary['count'],
        },
        status=status.HTTP_200_OK,
    )


def _remove_company_product_mapping(comp, pm_id):
    pm = (
        ProductMapping.objects
        .select_related('company_supplier_map')
        .filter(product_map_id=pm_id, company_supplier_map__company=comp)
        .first()
    )
    if not pm:
        return None
    removed_id = pm.product_map_id
    pm.delete()
    return removed_id


@api_view(['PUT', 'PATCH', 'DELETE'])
def company_remove_product(request, mp_id):
    """Update company_product_name or remove an imported product mapping from product_mapping."""
    comp, err_resp = _resolve_company_for_request(request)
    if err_resp:
        return err_resp

    if request.method in {'PUT', 'PATCH'}:
        pm = (
            ProductMapping.objects
            .select_related(
                'company_supplier_map',
                'company_supplier_map__company',
                'company_supplier_map__supplier',
                'supplier_product',
                'supplier_product__global_product',
                'supplier_product__global_product__subcategory',
                'supplier_product__global_product__subcategory__maincategory',
                'supplier_product__global_product__unit',
            )
            .filter(product_map_id=mp_id, company_supplier_map__company=comp)
            .first()
        )
        if not pm:
            return Response({'error': 'Product mapping not found.'}, status=status.HTTP_404_NOT_FOUND)
        new_name = (
            request.data.get('company_product_name')
            or request.data.get('productname')
            or request.data.get('name')
            or ''
        ).strip()
        if not new_name:
            return Response({'error': 'Company product name is required.'}, status=status.HTTP_400_BAD_REQUEST)
        pm.company_product_name = new_name[:200]
        pm.save(update_fields=['company_product_name'])
        payload = _serialize_product_mapping(pm, request=request)
        payload['success'] = True
        return Response(payload, status=status.HTTP_200_OK)

    removed_id = _remove_company_product_mapping(comp, mp_id)
    if removed_id is None:
        return Response({'error': 'Product mapping not found.'}, status=status.HTTP_404_NOT_FOUND)
    return Response({'success': True, 'product_map_id': removed_id, 'mapping_product_id': removed_id}, status=status.HTTP_200_OK)


@api_view(['GET'])
def available_suppliers_list(request):
    """List suppliers for the logged-in company with connection status from company_supplier_map."""
    requested_uid = request.query_params.get('user_id')
    try:
        parsed_uid = int(requested_uid) if requested_uid else None
    except (TypeError, ValueError):
        parsed_uid = None
    comp, err_resp = _resolve_company_for_request(request, requested_user_id=parsed_uid)
    if err_resp:
        return err_resp

    search = (request.query_params.get('search') or request.query_params.get('q') or '').strip()
    suppliers_qs = Supplier.objects.all().order_by('supplier_name')
    if search:
        suppliers_qs = suppliers_qs.filter(
            Q(supplier_name__icontains=search)
            | Q(supplier_phone__icontains=search)
            | Q(supplier_address__icontains=search)
        )

    suppliers = list(suppliers_qs)
    sup_ids = [s.supplierid for s in suppliers]

    primary_su_by_sup = {}
    for su in SupplierUser.objects.filter(supplier_id__in=sup_ids).order_by('supplier_user_id'):
        primary_su_by_sup.setdefault(su.supplier_id, su.supplier_user_id)

    product_counts = {
        row['supplier_id']: row['cnt']
        for row in SupplierProducts.objects.filter(supplier_id__in=sup_ids)
        .values('supplier_id')
        .annotate(cnt=Count('supplier_product_id'))
    }
    active_maps = {
        m.supplier_id: m
        for m in CompanySupplierMap.objects.filter(company=comp, is_active=True)
    }
    pending_conv_sup_ids = set(
        Conversation.objects.filter(
            company=comp, conversation_type='supplier', connection_status='pending'
        ).values_list('supplier_id', flat=True)
    )
    conv_id_by_sup = {}
    for c in Conversation.objects.filter(company=comp, conversation_type='supplier').order_by('id'):
        if c.supplier_id:
            conv_id_by_sup[c.supplier_id] = c.id

    result = []
    for s in suppliers:
        active_map = active_maps.get(s.supplierid)
        su_id = primary_su_by_sup.get(s.supplierid) or s.supplierid
        if active_map is not None:
            conn_status = 'accepted'
        elif s.supplierid in pending_conv_sup_ids:
            conn_status = 'pending'
        else:
            conn_status = 'none'
        logo_url = _build_media_url(s.supplier_logo_path, request) or ''
        result.append({
            'id': su_id,
            'supplier_id': s.supplierid,
            'supplier_user_id': su_id,
            'name': s.supplier_name,
            'supplier_name': s.supplier_name,
            'phone': s.supplier_phone or '',
            'address': s.supplier_address or '',
            'gst_number': s.supplier_gst or '',
            'location': s.supplier_coordinates or '',
            'supplierlogourl': logo_url,
            'supplier_logo_url': logo_url,
            'products_count': product_counts.get(s.supplierid, 0),
            'is_connected': active_map is not None,
            'connection_status': conn_status,
            'conversation_id': conv_id_by_sup.get(s.supplierid),
            'mapping_id': active_map.company_supplier_map_id if active_map else None,
        })

    result.sort(key=lambda item: (0 if item['is_connected'] else 1, (item['name'] or '').lower()))
    return Response(result, status=status.HTTP_200_OK)


@api_view(['POST'])
def send_supplier_connection_request(request):
    """Send a connection request from a logged-in company to a registered supplier inside direct chat."""
    comp, err_resp = _resolve_company_for_request(request)
    if err_resp:
        return err_resp

    data = request.data
    ident = data.get('supplier_user_id') or data.get('supplieruserid') or data.get('supplier_id')
    sup, su = _resolve_supplier_by_identifier(ident)
    if not sup:
        return Response({'error': 'Supplier not found.'}, status=status.HTTP_404_NOT_FOUND)

    active_map = (
        CompanySupplierMap.objects
        .filter(company=comp, supplier=sup, is_active=True)
        .order_by('-company_supplier_map_id')
        .first()
    )
    conv = Conversation.objects.filter(
        company=comp, supplier=sup, conversation_type='supplier'
    ).order_by('-id').first()
    if not conv:
        conv = Conversation.objects.create(
            company=comp,
            supplier=sup,
            supplier_user=su,
            conversation_type='supplier',
            connection_status='accepted' if active_map else 'pending',
        )

    if active_map is not None:
        if conv.connection_status != 'accepted':
            conv.connection_status = 'accepted'
            conv.save(update_fields=['connection_status', 'updated_at'])
        return Response({
            'success': True,
            'conversation_id': conv.id,
            'mapping_id': active_map.company_supplier_map_id,
            'connection_status': 'accepted',
            'message': 'Already connected with this supplier.',
        }, status=status.HTTP_200_OK)

    has_pending_msg = ChatMessage.objects.filter(
        conversation=conv,
        text_content__startswith='[SUPPLIER_CONNECTION_REQUEST]',
        order_status='pending',
    ).exists()
    if conv.connection_status == 'pending' and has_pending_msg:
        return Response({
            'success': True,
            'conversation_id': conv.id,
            'connection_status': 'pending',
            'message': 'Connection request already pending.',
        }, status=status.HTTP_200_OK)

    with transaction.atomic():
        conv.connection_status = 'pending'
        if su and not conv.supplier_user_id:
            conv.supplier_user = su
        conv.save(update_fields=['connection_status', 'supplier_user', 'updated_at'])

        ChatMessage.objects.filter(
            conversation=conv,
            text_content__startswith='[SUPPLIER_CONNECTION_REQUEST]',
            order_status='pending',
        ).update(order_status='cancelled')

        req_msg = ChatMessage.objects.create(
            conversation=conv,
            sender_type='company',
            message_type='connection_request',
            text_content=(
                f'[SUPPLIER_CONNECTION_REQUEST]\n{comp.company_name} '
                'wants to connect and import products from your catalog.'
            ),
            order_status='pending',
        )

    try:
        notify_chat_message(
            conversation=conv,
            sender_type='company',
            text_content=req_msg.text_content,
        )
    except Exception as _fcm_err:
        print(f'[FCM] Error notifying connection request: {_fcm_err}')

    return Response({
        'success': True,
        'conversation_id': conv.id,
        'message_id': req_msg.id,
        'connection_status': 'pending',
    }, status=status.HTTP_200_OK)


@api_view(['POST'])
def respond_supplier_connection_request(request, conversation_id):
    """Accept or decline a company's connection request and form/update company_supplier_map."""
    role = getattr(request.user, 'role', None)
    if role not in {'supplier', 'admin'}:
        return Response(
            {'error': 'Only a supplier account can respond to this request.'},
            status=status.HTTP_403_FORBIDDEN,
        )

    conv = (
        Conversation.objects
        .select_related('company', 'supplier', 'supplier_user', 'supplier_user__supplier')
        .filter(id=conversation_id, conversation_type='supplier')
        .first()
    )
    if not conv:
        return Response({'error': 'Conversation not found.'}, status=status.HTTP_404_NOT_FOUND)

    sup = conv.supplier or (conv.supplier_user.supplier if conv.supplier_user else None)
    if role == 'supplier':
        claim_sup_id = getattr(request.user, 'supplier_id', None)
        claim_su_id = getattr(request.user, 'supplier_user_id', None)
        if not (
            (claim_sup_id and sup and claim_sup_id == sup.supplierid)
            or (claim_su_id and conv.supplier_user_id == claim_su_id)
        ):
            return Response({'error': 'Not authorized for this conversation.'}, status=status.HTTP_403_FORBIDDEN)

    action = (request.data.get('action') or '').strip().lower()
    if action not in {'accept', 'decline'}:
        return Response({'error': "action must be 'accept' or 'decline'."}, status=status.HTTP_400_BAD_REQUEST)
    if not sup or not conv.company:
        return Response({'error': 'Invalid supplier or company on conversation.'}, status=status.HTTP_400_BAD_REQUEST)

    new_status = 'accepted' if action == 'accept' else 'declined'
    mapping_obj = None

    with transaction.atomic():
        if action == 'accept':
            mapping_obj = (
                CompanySupplierMap.objects
                .filter(company=conv.company, supplier=sup, is_active=True)
                .order_by('-company_supplier_map_id')
                .first()
            )
            if mapping_obj is None:
                inactive_map = (
                    CompanySupplierMap.objects
                    .filter(company=conv.company, supplier=sup, is_active=False)
                    .order_by('-company_supplier_map_id')
                    .first()
                )
                if inactive_map is not None:
                    inactive_map.is_active = True
                    inactive_map.save(update_fields=['is_active'])
                    mapping_obj = inactive_map
                else:
                    mapping_obj = CompanySupplierMap.objects.create(
                        company=conv.company,
                        supplier=sup,
                        is_active=True,
                    )
        else:
            CompanySupplierMap.objects.filter(
                company=conv.company, supplier=sup, is_active=True
            ).update(is_active=False)

        conv.connection_status = new_status
        conv.save(update_fields=['connection_status', 'updated_at'])

        # Remove the pending request card so the chat shows only the final response card
        ChatMessage.objects.filter(
            conversation=conv,
            text_content__startswith='[SUPPLIER_CONNECTION_REQUEST]',
        ).delete()

        sup_label = sup.supplier_name or 'Supplier'
        status_text = (
            f'[SUPPLIER_ACCEPTED]\n{sup_label} accepted your connection request. You can now add products from their catalog.'
            if action == 'accept'
            else f'[SUPPLIER_DECLINED]\n{sup_label} declined the connection request.'
        )
        reply_msg = ChatMessage.objects.create(
            conversation=conv,
            sender_type='supplier',
            message_type='connection_response',
            text_content=status_text,
            order_status=new_status,
        )

    try:
        notify_chat_message(
            conversation=conv,
            sender_type='supplier',
            text_content=reply_msg.text_content,
        )
    except Exception as _fcm_err:
        print(f'[FCM] Error notifying connection response: {_fcm_err}')

    return Response({
        'success': True,
        'conversation_id': conv.id,
        'mapping_id': mapping_obj.company_supplier_map_id if mapping_obj else None,
        'connection_status': new_status,
        'message_id': reply_msg.id,
    }, status=status.HTTP_200_OK)


@api_view(['GET'])
def supplier_catalog_for_import(request, supplier_identifier):
    """Return supplier catalog with already_imported status (or read-only preview if not connected)."""
    comp, err_resp = _resolve_company_for_request(request)
    if err_resp:
        return err_resp

    sup, su = _resolve_supplier_by_identifier(supplier_identifier)
    if not sup:
        return Response({'error': 'Supplier not found.'}, status=status.HTTP_404_NOT_FOUND)

    is_preview = str(request.query_params.get('preview') or '').strip().lower() in {'1', 'true', 'yes'}

    mapping = (
        CompanySupplierMap.objects
        .filter(company=comp, supplier=sup, is_active=True)
        .order_by('-company_supplier_map_id')
        .first()
    )
    if not mapping and not is_preview:
        return Response(
            {'error': 'You are not connected with this supplier.'},
            status=status.HTTP_403_FORBIDDEN,
        )

    is_connected = mapping is not None
    if is_connected:
        conn_status = 'accepted'
    else:
        has_pending = Conversation.objects.filter(
            company=comp, supplier=sup, conversation_type='supplier', connection_status='pending'
        ).exists()
        conn_status = 'pending' if has_pending else 'none'

    company_pms = list(
        ProductMapping.objects
        .filter(company_supplier_map__company=comp, company_supplier_map__is_active=True)
        .select_related('supplier_product', 'company_supplier_map__supplier')
    )
    existing_pm_by_sp = {}
    company_gp_map = {}
    for pm in company_pms:
        if mapping and pm.company_supplier_map_id == mapping.company_supplier_map_id:
            existing_pm_by_sp[pm.supplier_product_id] = pm
        gp_id = pm.supplier_product.global_product_id if pm.supplier_product else None
        if gp_id:
            company_gp_map.setdefault(gp_id, pm)

    sort_param = request.query_params.get('sort') or 'name_asc'
    exclude_existing = str(request.query_params.get('exclude_existing') or '').strip().lower() in {'1', 'true', 'yes'}
    base_qs = SupplierProducts.objects.filter(supplier=sup)
    sps_qs = base_qs.select_related(
        'global_product',
        'global_product__subcategory',
        'global_product__subcategory__maincategory',
        'global_product__unit',
    )
    if exclude_existing:
        if existing_pm_by_sp:
            sps_qs = sps_qs.exclude(supplier_product_id__in=list(existing_pm_by_sp.keys()))
        if company_gp_map:
            sps_qs = sps_qs.exclude(global_product_id__in=list(company_gp_map.keys()))
    sps_qs = _apply_sort(
        sps_qs,
        sort_param,
        'supplier_product_name',
        'supplier_product_id',
        'global_product__subcategory__subcategoryname',
    )
    page, pagination = _page_queryset(request, sps_qs, page_size=100)
    total_catalog_count = base_qs.count() if exclude_existing else pagination.get('count', 0)

    products = []
    for sp in page.object_list:
        gp = sp.global_product
        sub = gp.subcategory if gp else None
        main = sub.maincategory if sub else None
        unit = gp.unit if gp else None
        sub_name = sub.subcategoryname if sub else ''
        main_name = main.maincategoryname if main else ''

        active_pm = existing_pm_by_sp.get(sp.supplier_product_id)
        gp_id = gp.global_product_id if gp else None
        same_global_pm = company_gp_map.get(gp_id) if gp_id else None
        pm_id = active_pm.product_map_id if active_pm else None
        already_in_catalog = same_global_pm is not None
        duplicate_global = already_in_catalog and (active_pm is None)
        existing_sup_name = (
            same_global_pm.company_supplier_map.supplier.supplier_name
            if same_global_pm
            and same_global_pm.company_supplier_map
            and same_global_pm.company_supplier_map.supplier
            else ''
        )

        products.append({
            'id': sp.supplier_product_id,
            'supplier_product_id': sp.supplier_product_id,
            'global_product_id': gp_id,
            'productid': gp_id if gp_id else sp.supplier_product_id,
            'productname': sp.supplier_product_name,
            'maincategoryid': main.maincategoryid if main else None,
            'maincategoryname': main_name,
            'subcategoryid': sub.subcategoryid if sub else None,
            'subcategoryname': sub_name,
            'categoryname': sub_name or main_name or 'General',
            'unitid': unit.unitid if unit else None,
            'unitname': unit.unitname if unit else '',
            'productphotourl': _build_photo_urls(gp.global_image_path if gp else '', request),
            'already_imported': active_pm is not None,
            'already_in_company_catalog': already_in_catalog,
            'duplicate_global_product': duplicate_global,
            'existing_supplier_name': existing_sup_name if duplicate_global else '',
            'catalog_status_message': (
                'Already exists in your product catalogue.'
                if already_in_catalog else ''
            ),
            'mapping_product_id': pm_id,
            'product_map_id': pm_id,
            'selectable': is_connected and not duplicate_global,
            'catalog_status_confirmed': True,
        })

    return Response(
        {
            'supplier': {
                'id': su.supplier_user_id if su else sup.supplierid,
                'supplier_id': sup.supplierid,
                'supplier_user_id': su.supplier_user_id if su else sup.supplierid,
                'name': sup.supplier_name,
                'phone': sup.supplier_phone or '',
                'address': sup.supplier_address or '',
                'gst_number': sup.supplier_gst or '',
                'location_coordinates': sup.supplier_coordinates or '',
                'supplierlogourl': _build_media_url(sup.supplier_logo_path, request) or '',
                'is_connected': is_connected,
                'connection_status': conn_status,
                'total_products': total_catalog_count,
                'imported_count': len(existing_pm_by_sp),
            },
            'is_connected': is_connected,
            'connection_status': conn_status,
            'mapping_id': mapping.company_supplier_map_id if mapping else None,
            'products': products,
            'pagination': pagination,
        },
        status=status.HTTP_200_OK,
    )


@api_view(['POST'])
def import_supplier_products(request, supplier_identifier):
    """Import selected supplier_products into product_mapping(supplier_product_id, company_supplier_map_id)."""
    comp, err_resp = _resolve_company_for_request(request)
    if err_resp:
        return err_resp

    sup, _ = _resolve_supplier_by_identifier(supplier_identifier)
    if not sup:
        return Response({'error': 'Supplier not found.'}, status=status.HTTP_404_NOT_FOUND)

    mapping = (
        CompanySupplierMap.objects
        .filter(company=comp, supplier=sup, is_active=True)
        .order_by('-company_supplier_map_id')
        .first()
    )
    if not mapping:
        return Response(
            {'error': 'You are not connected with this supplier.'},
            status=status.HTTP_403_FORBIDDEN,
        )

    raw_ids = request.data.get('supplier_product_ids') or request.data.get('product_ids') or []
    if not isinstance(raw_ids, list):
        return Response({'error': 'supplier_product_ids must be a list.'}, status=status.HTTP_400_BAD_REQUEST)

    parsed_ids = []
    for item in raw_ids:
        try:
            parsed_ids.append(int(item))
        except (TypeError, ValueError):
            continue

    valid_sps = list(SupplierProducts.objects.filter(supplier=sup, supplier_product_id__in=parsed_ids))
    existing_company_pms = list(
        ProductMapping.objects
        .filter(company_supplier_map__company=comp, company_supplier_map__is_active=True)
        .select_related('supplier_product')
    )
    existing_sp_in_mapping = {
        pm.supplier_product_id
        for pm in existing_company_pms
        if pm.company_supplier_map_id == mapping.company_supplier_map_id
    }
    company_global_ids = {
        pm.supplier_product.global_product_id
        for pm in existing_company_pms
        if pm.supplier_product and pm.supplier_product.global_product_id
    }

    imported_count = 0
    skipped_duplicates = []
    with transaction.atomic():
        for sp in valid_sps:
            gp_id = sp.global_product_id
            if sp.supplier_product_id in existing_sp_in_mapping:
                skipped_duplicates.append({
                    'supplier_product_id': sp.supplier_product_id,
                    'global_product_id': gp_id,
                    'productname': sp.supplier_product_name,
                    'message': 'Already exists in your product catalogue.',
                })
                continue
            if gp_id and gp_id in company_global_ids:
                skipped_duplicates.append({
                    'supplier_product_id': sp.supplier_product_id,
                    'global_product_id': gp_id,
                    'productname': sp.supplier_product_name,
                    'message': 'Already exists in your product catalogue.',
                })
                continue
            ProductMapping.objects.get_or_create(
                company_supplier_map=mapping,
                supplier_product=sp,
                defaults={'company_product_name': sp.supplier_product_name},
            )
            existing_sp_in_mapping.add(sp.supplier_product_id)
            if gp_id:
                company_global_ids.add(gp_id)
            imported_count += 1

    return Response(
        {
            'success': True,
            'mapping_id': mapping.company_supplier_map_id,
            'imported_count': imported_count,
            'skipped_count': len(skipped_duplicates),
            'skipped_duplicates': skipped_duplicates,
            'message': (
                f"{len(skipped_duplicates)} product{'s' if len(skipped_duplicates) != 1 else ''} skipped: Already exists in your product catalogue."
                if skipped_duplicates else ''
            ),
        },
        status=status.HTTP_200_OK,
    )


@api_view(['POST'])
def deactivate_mapping_product(request, mp_id):
    comp, err_resp = _resolve_company_for_request(request)
    if err_resp:
        return err_resp
    removed_id = _remove_company_product_mapping(comp, mp_id)
    if removed_id is None:
        return Response({'error': 'Product mapping not found.'}, status=status.HTTP_404_NOT_FOUND)
    return Response({'success': True, 'product_map_id': removed_id, 'mapping_product_id': removed_id, 'is_active': False}, status=status.HTTP_200_OK)


@api_view(['POST'])
def reactivate_mapping_product(request, mp_id):
    comp, err_resp = _resolve_company_for_request(request)
    if err_resp:
        return err_resp
    pm = (
        ProductMapping.objects
        .filter(product_map_id=mp_id, company_supplier_map__company=comp)
        .first()
    )
    if not pm:
        return Response({'error': 'Product mapping not found.'}, status=status.HTTP_404_NOT_FOUND)
    return Response({'success': True, 'product_map_id': pm.product_map_id, 'mapping_product_id': pm.product_map_id, 'is_active': True}, status=status.HTTP_200_OK)


@api_view(['POST'])
def company_disconnect_supplier(request, supplier_identifier):
    comp, err_resp = _resolve_company_for_request(request)
    if err_resp:
        return err_resp
    sup, _ = _resolve_supplier_by_identifier(supplier_identifier)
    if not sup:
        return Response({'error': 'Supplier not found.'}, status=status.HTTP_404_NOT_FOUND)

    mappings = list(CompanySupplierMap.objects.filter(company=comp, supplier=sup, is_active=True))
    with transaction.atomic():
        for m in mappings:
            ProductMapping.objects.filter(company_supplier_map=m).delete()
            m.is_active = False
            m.save(update_fields=['is_active'])
        Conversation.objects.filter(
            company=comp, supplier=sup, conversation_type='supplier'
        ).update(connection_status='none')

    return Response({'success': True, 'disconnected_mappings': len(mappings)}, status=status.HTTP_200_OK)
