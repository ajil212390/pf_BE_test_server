import uuid

from django.conf import settings
from django.core.files.storage import default_storage
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework import status
from rest_framework.decorators import api_view, parser_classes
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response

from ..models import (
    ChatMessage,
    CompanyImage,
    CompanySupplierMap,
    Conversation,
    GlobalProduct,
    Maincategory,
    ProductMapping,
    Productunit,
    Subcategory,
    Supplier,
    SupplierBill,
    SupplierProducts,
    SupplierUser,
)


def _build_media_url(raw_path, request):
    path = (str(raw_path).strip() if raw_path else '')
    if not path:
        return None
    if path.startswith('http://') or path.startswith('https://'):
        return path
    media_url = getattr(settings, 'MEDIA_URL', '/media/')
    if not media_url.startswith('/'):
        media_url = f'/{media_url}'
    if not media_url.endswith('/'):
        media_url = f'{media_url}/'
    rel = f"{media_url}{path.lstrip('/')}"
    return request.build_absolute_uri(rel) if request else rel


def _build_photo_urls(raw_path, request):
    raw = (str(raw_path).strip() if raw_path else '')
    if not raw:
        return []
    urls = []
    for part in raw.split(','):
        u = _build_media_url(part.strip(), request)
        if u:
            urls.append(u)
    return urls


def _get_supplier_for_request(request):
    role = getattr(request.user, 'role', None)
    if role == 'supplier':
        if getattr(request.user, 'supplier_id', None):
            sup = Supplier.objects.filter(supplierid=request.user.supplier_id).first()
            if sup:
                return sup
        if getattr(request.user, 'supplier_user_id', None):
            su = SupplierUser.objects.select_related('supplier').filter(
                supplier_user_id=request.user.supplier_user_id
            ).first()
            if su and su.supplier:
                return su.supplier
    if role == 'admin':
        ident = (
            request.GET.get('supplier_id')
            or request.data.get('supplier_id')
            or request.GET.get('supplier_user_id')
            or request.data.get('supplier_user_id')
        )
        if ident:
            try:
                ident_int = int(ident)
                sup = Supplier.objects.filter(supplierid=ident_int).first()
                if sup:
                    return sup
                su = SupplierUser.objects.select_related('supplier').filter(
                    supplier_user_id=ident_int
                ).first()
                if su:
                    return su.supplier
            except (TypeError, ValueError):
                pass
    return None


def _page_queryset(request, queryset, page_size=50):
    try:
        requested_size = int(request.query_params.get('page_size', page_size))
    except (TypeError, ValueError):
        requested_size = page_size
    requested_size = max(1, min(requested_size, 100))
    paginator = Paginator(queryset, requested_size)
    page = paginator.get_page(request.query_params.get('page', 1))
    return page, {
        'count': paginator.count,
        'page': page.number,
        'page_size': requested_size,
        'total_pages': paginator.num_pages,
    }


def _apply_sort(qs, sort_param, name_field, id_field, cat_field):
    s = (sort_param or '').strip().lower()
    if s in ('name_asc', 'az', 'a_z', 'name'):
        return qs.order_by(name_field, id_field)
    if s in ('name_desc', 'za', 'z_a'):
        return qs.order_by(f'-{name_field}', f'-{id_field}')
    if s in ('category', 'cat'):
        return qs.order_by(cat_field, name_field)
    if s in ('oldest', 'id_asc'):
        return qs.order_by(id_field)
    return qs.order_by(f'-{id_field}')


def _serialize_global_product(gp, request=None, already_in_my_catalog=False):
    sub = gp.subcategory
    main = sub.maincategory if sub else None
    unit = gp.unit
    sub_name = sub.subcategoryname if sub else ''
    main_name = main.maincategoryname if main else ''
    combined_cat = f'{main_name} · {sub_name}' if (main_name and sub_name) else (sub_name or main_name)
    return {
        'id': gp.global_product_id,
        'global_product_id': gp.global_product_id,
        'productid': gp.global_product_id,
        'global_product_name': gp.global_product_name,
        'productname': gp.global_product_name,
        'maincategoryid': main.maincategoryid if main else None,
        'maincategoryname': main_name,
        'subcategoryid': sub.subcategoryid if sub else None,
        'subcategoryname': sub_name,
        'categoryid': sub.subcategoryid if sub else None,
        'categoryname': combined_cat,
        'unitid': unit.unitid if unit else None,
        'unit_id': unit.unitid if unit else None,
        'unitname': unit.unitname if unit else '',
        'productphotourl': _build_photo_urls(gp.global_image_path, request),
        'already_in_my_catalog': already_in_my_catalog,
        'catalog_status_message': 'Already exists in your product catalogue.' if already_in_my_catalog else '',
        'created_at': gp.createdat.isoformat() if gp.createdat else None,
    }


def _serialize_supplier_product(sp, request=None):
    gp = sp.global_product
    sub = gp.subcategory if gp else None
    main = sub.maincategory if sub else None
    unit = gp.unit if gp else None
    sub_name = sub.subcategoryname if sub else ''
    main_name = main.maincategoryname if main else ''
    return {
        'id': sp.supplier_product_id,
        'supplier_product_id': sp.supplier_product_id,
        'supplier_id': sp.supplier_id,
        'supplier_product_name': sp.supplier_product_name,
        'productname': sp.supplier_product_name,
        'global_product_id': gp.global_product_id if gp else None,
        'productid': gp.global_product_id if gp else None,
        'global_product_name': gp.global_product_name if gp else '',
        'maincategoryid': main.maincategoryid if main else None,
        'maincategoryname': main_name,
        'subcategoryid': sub.subcategoryid if sub else None,
        'subcategoryname': sub_name,
        'categoryid': sub.subcategoryid if sub else None,
        'categoryname': sub_name or main_name,
        'unit_id': unit.unitid if unit else None,
        'unitid': unit.unitid if unit else None,
        'unitname': unit.unitname if unit else '',
        'productphotourl': _build_photo_urls(
            gp.global_image_path if gp else '', request
        ),
        'is_active': True,
        'catalog_status_confirmed': True,
    }


def _save_uploaded_product_photos(request, existing_retained=None):
    files = (
        request.FILES.getlist('productphotopath')
        or request.FILES.getlist('photopath')
        or request.FILES.getlist('photos')
        or request.FILES.getlist('image')
    )
    retained_raw = existing_retained if existing_retained is not None else (request.data.get('retained_images') or '')
    saved_paths = []
    if retained_raw:
        for item in str(retained_raw).split(','):
            s = item.strip()
            if s:
                if '/media/' in s:
                    s = s.split('/media/', 1)[1]
                saved_paths.append(s)
    for f in files:
        ext = f.name.rsplit('.', 1)[-1].lower() if '.' in f.name else 'jpg'
        filename = f"global_products/{uuid.uuid4().hex}.{ext}"
        saved_paths.append(default_storage.save(filename, f))
    return ','.join(saved_paths)


def _resolve_subcategory_and_unit(data):
    sub_id = data.get('subcategory_id') or data.get('subcategoryid') or data.get('category_id') or data.get('productcategoryid')
    sub_name = (data.get('subcategory_name') or data.get('subcategoryname') or data.get('category_name') or data.get('categoryname') or '').strip()
    main_id = data.get('maincategory_id') or data.get('maincategoryid')
    main_name = (data.get('maincategory_name') or data.get('maincategoryname') or '').strip()

    sub_obj = None
    if sub_id:
        try:
            sub_obj = Subcategory.objects.select_related('maincategory').filter(subcategoryid=int(sub_id)).first()
        except (TypeError, ValueError):
            sub_obj = None
    if not sub_obj and sub_name:
        qs = Subcategory.objects.select_related('maincategory').filter(subcategoryname__iexact=sub_name)
        if main_id:
            try:
                qs = qs.filter(maincategory_id=int(main_id))
            except (TypeError, ValueError):
                pass
        sub_obj = qs.first()
        if not sub_obj and (main_id or main_name):
            main_obj = None
            if main_id:
                try:
                    main_obj = Maincategory.objects.filter(maincategoryid=int(main_id)).first()
                except (TypeError, ValueError):
                    main_obj = None
            if not main_obj and main_name:
                main_obj, _ = Maincategory.objects.get_or_create(maincategoryname=main_name[:200])
            if main_obj:
                sub_obj = Subcategory.objects.create(maincategory=main_obj, subcategoryname=sub_name[:200])

    unit_id = data.get('unit_id') or data.get('unitid') or data.get('productunitid')
    unit_name = (data.get('unit_name') or data.get('unitname') or data.get('unit') or '').strip()
    unit_obj = None
    if unit_id:
        try:
            unit_obj = Productunit.objects.filter(unitid=int(unit_id)).first()
        except (TypeError, ValueError):
            unit_obj = None
    if not unit_obj and unit_name:
        unit_obj = Productunit.objects.filter(unitname__iexact=unit_name).first()
        if not unit_obj:
            unit_obj = Productunit.objects.create(unitname=unit_name[:200])

    return sub_obj, unit_obj


@api_view(['GET'])
def maincategories_list(request):
    """Return all Main Categories with their nested Subcategories."""
    mains = Maincategory.objects.all().order_by('maincategoryname')
    subs = Subcategory.objects.select_related('maincategory').all().order_by('subcategoryname')
    subs_by_main = {}
    for s in subs:
        subs_by_main.setdefault(s.maincategory_id, []).append({
            'id': s.subcategoryid,
            'subcategoryid': s.subcategoryid,
            'maincategoryid': s.maincategory_id,
            'name': s.subcategoryname,
            'subcategoryname': s.subcategoryname,
        })
    result = []
    for m in mains:
        result.append({
            'id': m.maincategoryid,
            'maincategoryid': m.maincategoryid,
            'name': m.maincategoryname,
            'maincategoryname': m.maincategoryname,
            'subcategories': subs_by_main.get(m.maincategoryid, []),
        })
    return Response(result, status=status.HTTP_200_OK)


@api_view(['GET'])
def subcategories_list(request):
    """Return Subcategories, optionally filtered by ?maincategory_id=."""
    qs = Subcategory.objects.select_related('maincategory').all().order_by('subcategoryname')
    raw_main = request.query_params.get('maincategory_id') or request.query_params.get('maincategoryid')
    if raw_main:
        try:
            qs = qs.filter(maincategory_id=int(raw_main))
        except (TypeError, ValueError):
            pass
    result = [
        {
            'id': s.subcategoryid,
            'subcategoryid': s.subcategoryid,
            'maincategoryid': s.maincategory_id,
            'maincategoryname': s.maincategory.maincategoryname if s.maincategory else '',
            'name': s.subcategoryname,
            'subcategoryname': s.subcategoryname,
        }
        for s in qs
    ]
    return Response(result, status=status.HTTP_200_OK)


@api_view(['GET'])
def categories_list(request):
    """Compatibility categories endpoint backed by Subcategory + Maincategory."""
    qs = Subcategory.objects.select_related('maincategory').all().order_by('maincategory__maincategoryname', 'subcategoryname')
    result = [
        {
            'id': s.subcategoryid,
            'productcategoryid': s.subcategoryid,
            'subcategoryid': s.subcategoryid,
            'name': s.subcategoryname,
            'productcategoryname': s.subcategoryname,
            'maincategoryid': s.maincategory_id,
            'maincategoryname': s.maincategory.maincategoryname if s.maincategory else '',
        }
        for s in qs
    ]
    return Response(result, status=status.HTTP_200_OK)


@api_view(['GET'])
def units_list(request):
    units = Productunit.objects.all().order_by('unitname')
    result = [
        {
            'id': u.unitid,
            'unitid': u.unitid,
            'productunitid': u.unitid,
            'name': u.unitname,
            'unitname': u.unitname,
            'productunitname': u.unitname,
        }
        for u in units
    ]
    return Response(result, status=status.HTTP_200_OK)


@api_view(['GET'])
def supplier_dashboard(request, supplier_user_id):
    """Minimal dashboard payload for SupplierDashboardScreen (company mappings & product previews)."""
    if getattr(request.user, 'role', None) != 'supplier':
        return Response({'error': 'Not authorized for this supplier.'}, status=status.HTTP_403_FORBIDDEN)
    if supplier_user_id not in {request.user.supplier_user_id, request.user.supplier_id}:
        return Response({'error': 'Not authorized for this supplier.'}, status=status.HTTP_403_FORBIDDEN)

    sup = _get_supplier_for_request(request)
    if not sup:
        return Response({'error': 'Supplier profile not found.'}, status=status.HTTP_404_NOT_FOUND)

    from .bills_views import allocate_payments_to_bills, is_note_entry, is_payment_entry

    mappings = (
        CompanySupplierMap.objects
        .filter(supplier=sup, is_active=True)
        .select_related('company')
        .order_by('-company_supplier_map_id')
    )
    map_by_cid = {m.company_id: m for m in mappings if m.company_id}

    all_sup_bills = list(
        SupplierBill.objects
        .filter(supplier=sup)
        .select_related('company')
        .order_by('-supplierbilldate', '-supplierbillid')
    )
    bills_by_cid = {}
    company_objs = {m.company_id: m.company for m in mappings if m.company}
    for b in all_sup_bills:
        if b.company_id:
            bills_by_cid.setdefault(b.company_id, []).append(b)
            if b.company and b.company_id not in company_objs:
                company_objs[b.company_id] = b.company

    first_gallery_by_cid = {}
    if company_objs:
        for img_row in (
            CompanyImage.objects
            .filter(company_id__in=company_objs.keys())
            .order_by('id')
        ):
            if img_row.company_id not in first_gallery_by_cid:
                img_url = _build_media_url(img_row.image_path, request)
                if img_url:
                    first_gallery_by_cid[img_row.company_id] = img_url

    companies_data = []
    total_bills = 0
    total_amount = 0.0
    total_paid = 0.0
    total_balance = 0.0
    total_debit_notes = 0
    total_debit_amount = 0.0

    for cid, comp in company_objs.items():
        c_bills = bills_by_cid.get(cid, [])
        s_purchases = [b for b in c_bills if not is_note_entry(b.supplierbilltype) and not is_payment_entry(b.supplierbilltype, b.supplierbillno)]
        s_notes = [b for b in c_bills if is_note_entry(b.supplierbilltype)]
        s_pays = [b for b in c_bills if is_payment_entry(b.supplierbilltype, b.supplierbillno)]
        allocate_payments_to_bills(s_purchases, s_pays, is_customer=False)

        c_cnt = len(s_purchases)
        c_amt = sum(float(b.supplierbillamount or 0) for b in s_purchases)
        c_paid = sum(float(b.supplierbillamount or 0) for b in s_pays)
        if c_paid == 0.0:
            c_paid = sum(float(b.paidamount or 0) for b in s_purchases)
        c_notes_cnt = len(s_notes)
        c_notes_amt = sum(float(b.supplierbillamount or 0) for b in s_notes)
        c_bal = max(0.0, (c_amt - c_notes_amt) - c_paid)

        total_bills += c_cnt
        total_amount += c_amt
        total_paid += c_paid
        total_balance += c_bal
        total_debit_notes += c_notes_cnt
        total_debit_amount += c_notes_amt

        m = map_by_cid.get(cid)
        companies_data.append({
            'company_id': comp.companyid,
            'company_name': comp.company_name,
            'company_phone': comp.company_phone or '',
            'company_address': comp.company_address or '',
            'company_logo_url': (
                _build_media_url(comp.company_logo_path, request)
                or first_gallery_by_cid.get(comp.companyid)
            ),
            'supplier_id': sup.supplierid,
            'company_supplier_map_id': m.company_supplier_map_id if m else None,
            'mapping_id': m.company_supplier_map_id if m else None,
            'is_connected': 1 if m else 0,
            'summary': {
                'bills_count': c_cnt,
                'total_amount': c_amt,
                'paid_amount': c_paid,
                'balance': c_bal,
                'debit_notes_count': c_notes_cnt,
                'debit_notes_amount': c_notes_amt,
            },
        })

    sps = list(
        SupplierProducts.objects
        .filter(supplier=sup)
        .select_related(
            'global_product',
            'global_product__subcategory',
            'global_product__subcategory__maincategory',
        )
        .order_by('-supplier_product_id')
    )
    previews = []
    for sp in sps:
        gp = sp.global_product
        urls = _build_photo_urls(gp.global_image_path if gp else '', request)
        sub = gp.subcategory if gp else None
        previews.append({
            'id': sp.supplier_product_id,
            'product_id': gp.global_product_id if gp else sp.supplier_product_id,
            'name': sp.supplier_product_name,
            'category': sub.subcategoryname if sub else '',
            'image_url': urls[0] if urls else None,
        })
    previews.sort(key=lambda item: 0 if item['image_url'] else 1)

    direct_convs = Conversation.objects.filter(
        Q(supplier=sup) | Q(supplier_user__supplier=sup),
        conversation_type='supplier',
    )
    pending_reqs_count = direct_convs.filter(connection_status='pending').count()
    unread_msgs_count = ChatMessage.objects.filter(
        conversation__in=direct_convs,
        is_read=False,
    ).exclude(sender_type='supplier').count()

    return Response({
        'overview': {
            'total_companies': len(companies_data),
            'total_bills': total_bills,
            'total_amount': total_amount,
            'total_paid': total_paid,
            'total_balance': total_balance,
            'total_debit_notes': total_debit_notes,
            'total_debit_amount': total_debit_amount,
            'executive_count': 0,
            'field_orders_count': 0,
            'total_products': len(sps),
            'pending_connection_requests_count': pending_reqs_count,
            'unread_supplier_messages_count': unread_msgs_count,
            'supplierlogourl': _build_media_url(sup.supplier_logo_path, request),
            'coins_balance': sup.coins_balance or 0,
            'premium_tokens_balance': sup.premium_tokens_balance or 0,
        },
        'product_previews': previews[:10],
        'companies': companies_data,
    }, status=status.HTTP_200_OK)


@api_view(['GET'])
def supplier_global_products(request):
    """Search the shared global_product pool filtered by query / maincategory / subcategory."""
    if getattr(request.user, 'role', None) not in {'supplier', 'admin'}:
        return Response({'error': 'Not authorized.'}, status=status.HTTP_403_FORBIDDEN)
    sup = _get_supplier_for_request(request)
    q = (request.GET.get('q') or request.GET.get('search') or '').strip()
    main_id = request.GET.get('maincategory_id') or request.GET.get('maincategoryid')
    sub_id = request.GET.get('subcategory_id') or request.GET.get('subcategoryid')
    sort_param = request.GET.get('sort') or 'oldest'

    my_global_ids = set(
        SupplierProducts.objects.filter(supplier=sup).values_list('global_product_id', flat=True)
    ) if sup else set()

    qs = GlobalProduct.objects.select_related('subcategory', 'subcategory__maincategory', 'unit')
    exclude_existing = str(request.GET.get('exclude_existing') or '').strip().lower() in {'1', 'true', 'yes'}
    if exclude_existing and my_global_ids:
        qs = qs.exclude(global_product_id__in=my_global_ids)
    if main_id:
        try:
            qs = qs.filter(subcategory__maincategory_id=int(main_id))
        except (TypeError, ValueError):
            pass
    if sub_id:
        try:
            qs = qs.filter(subcategory_id=int(sub_id))
        except (TypeError, ValueError):
            pass
    if q:
        qs = qs.filter(
            Q(global_product_name__icontains=q)
            | Q(subcategory__subcategoryname__icontains=q)
            | Q(subcategory__maincategory__maincategoryname__icontains=q)
            | Q(unit__unitname__icontains=q)
        )
    qs = _apply_sort(qs, sort_param, 'global_product_name', 'global_product_id', 'subcategory__subcategoryname')

    page, pagination = _page_queryset(request, qs)
    items = [
        _serialize_global_product(gp, request, already_in_my_catalog=(gp.global_product_id in my_global_ids))
        for gp in page.object_list
    ]
    return Response({'products': items, 'pagination': pagination}, status=status.HTTP_200_OK)


@api_view(['GET'])
def supplier_my_products(request):
    """Return logged-in supplier's own `supplier_products` items."""
    if getattr(request.user, 'role', None) not in {'supplier', 'admin'}:
        return Response({'error': 'Not authorized.'}, status=status.HTTP_403_FORBIDDEN)
    sup = _get_supplier_for_request(request)
    if not sup:
        return Response({'error': 'Supplier account not found.'}, status=status.HTTP_404_NOT_FOUND)

    query = (request.query_params.get('q') or request.query_params.get('search') or '').strip()
    sort_param = request.query_params.get('sort') or ''
    sps = SupplierProducts.objects.filter(supplier=sup).select_related(
        'global_product',
        'global_product__subcategory',
        'global_product__subcategory__maincategory',
        'global_product__unit',
    )
    if query:
        sps = sps.filter(
            Q(supplier_product_name__icontains=query)
            | Q(global_product__global_product_name__icontains=query)
            | Q(global_product__subcategory__subcategoryname__icontains=query)
            | Q(global_product__subcategory__maincategory__maincategoryname__icontains=query)
        )
    sps = _apply_sort(
        sps,
        sort_param,
        'supplier_product_name',
        'supplier_product_id',
        'global_product__subcategory__subcategoryname',
    )

    page, pagination = _page_queryset(request, sps)
    result = [_serialize_supplier_product(sp, request) for sp in page.object_list]
    return Response({'products': result, 'total': pagination['count'], 'pagination': pagination}, status=status.HTTP_200_OK)


@api_view(['POST'])
@parser_classes([MultiPartParser, FormParser, JSONParser])
def supplier_add_my_product(request):
    """Add an existing global product or create a new GlobalProduct (using Maincategory->Subcategory & Unit) and link it under SupplierProducts."""
    if getattr(request.user, 'role', None) not in {'supplier', 'admin'}:
        return Response({'error': 'Not authorized.'}, status=status.HTTP_403_FORBIDDEN)
    sup = _get_supplier_for_request(request)
    if not sup:
        return Response({'error': 'Supplier account not found.'}, status=status.HTTP_404_NOT_FOUND)

    data = request.data
    existing_product_id = (
        data.get('existing_product_id')
        or data.get('global_product_id')
        or data.get('productid')
        or data.get('product_id')
    )
    raw_name = (
        data.get('supplier_product_name')
        or data.get('productname')
        or data.get('product_name')
        or data.get('name')
        or ''
    ).strip()

    if len(raw_name) > 200:
        return Response({'error': 'Product name must be 200 characters or fewer.'}, status=status.HTTP_400_BAD_REQUEST)

    has_upload = bool(
        request.FILES.getlist('productphotopath')
        or request.FILES.getlist('photopath')
        or request.FILES.getlist('photos')
        or request.FILES.getlist('image')
        or ('retained_images' in data)
    )

    with transaction.atomic():
        if existing_product_id:
            try:
                gp = GlobalProduct.objects.select_related(
                    'subcategory', 'subcategory__maincategory', 'unit'
                ).get(global_product_id=int(existing_product_id))
            except (GlobalProduct.DoesNotExist, TypeError, ValueError):
                return Response({'error': 'Selected global product not found.'}, status=status.HTTP_404_NOT_FOUND)
            display_name = (raw_name or gp.global_product_name).strip()
        else:
            if not raw_name:
                return Response({'error': 'Product name is required.'}, status=status.HTTP_400_BAD_REQUEST)

            sub_obj, unit_obj = _resolve_subcategory_and_unit(data)
            if sub_obj is None:
                return Response(
                    {'error': 'Please select a main category and subcategory.'},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            if unit_obj is None:
                return Response(
                    {'error': 'Please select or enter a unit.'},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            gp = GlobalProduct.objects.filter(
                global_product_name__iexact=raw_name,
                subcategory=sub_obj,
                unit=unit_obj,
            ).order_by('global_product_id').first()
            if gp is None:
                uploaded_photo = _save_uploaded_product_photos(request) if has_upload else ''
                gp = GlobalProduct.objects.create(
                    global_product_name=raw_name,
                    subcategory=sub_obj,
                    unit=unit_obj,
                    global_image_path=uploaded_photo or None,
                    createdat=timezone.now(),
                )
            display_name = raw_name

        sp, created = SupplierProducts.objects.get_or_create(
            supplier=sup,
            global_product=gp,
            defaults={'supplier_product_name': display_name},
        )
        if not created:
            return Response(
                {
                    'error': 'Already exists in your product catalogue.',
                    'already_in_catalog': True,
                    'global_product_id': gp.global_product_id,
                    'supplier_product_id': sp.supplier_product_id,
                },
                status=status.HTTP_409_CONFLICT,
            )

    return Response(
        _serialize_supplier_product(sp, request),
        status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
    )


@api_view(['GET', 'PATCH', 'POST', 'DELETE'])
@parser_classes([MultiPartParser, FormParser, JSONParser])
def supplier_update_delete_my_product(request, sp_id):
    """Update supplier product display name or delete it from supplier_products."""
    if getattr(request.user, 'role', None) not in {'supplier', 'admin'}:
        return Response({'error': 'Not authorized.'}, status=status.HTTP_403_FORBIDDEN)
    sup = _get_supplier_for_request(request)
    if not sup:
        return Response({'error': 'Supplier account not found.'}, status=status.HTTP_404_NOT_FOUND)

    sp = (
        SupplierProducts.objects
        .filter(supplier=sup, supplier_product_id=sp_id)
        .select_related(
            'global_product',
            'global_product__subcategory',
            'global_product__subcategory__maincategory',
            'global_product__unit',
        )
        .first()
    )
    if not sp:
        return Response({'error': 'Supplier product not found.'}, status=status.HTTP_404_NOT_FOUND)

    if request.method == 'DELETE':
        removed_id = sp.supplier_product_id
        with transaction.atomic():
            ProductMapping.objects.filter(supplier_product=sp).delete()
            sp.delete()
        return Response({'success': True, 'supplier_product_id': removed_id}, status=status.HTTP_200_OK)

    if request.method == 'GET':
        return Response(_serialize_supplier_product(sp, request), status=status.HTTP_200_OK)

    new_name = (
        request.data.get('supplier_product_name')
        or request.data.get('productname')
        or request.data.get('product_name')
        or request.data.get('name')
        or ''
    ).strip()
    if new_name:
        if len(new_name) > 200:
            return Response({'error': 'Product name must be 200 characters or fewer.'}, status=status.HTTP_400_BAD_REQUEST)
        sp.supplier_product_name = new_name[:200]
        sp.save(update_fields=['supplier_product_name'])

    return Response(_serialize_supplier_product(sp, request), status=status.HTTP_200_OK)


def _save_supplier_media_file(file_obj, subdir='supplier_logos'):
    raw_name = str(getattr(file_obj, 'name', '') or '')
    ext = raw_name.rsplit('.', 1)[-1].lower() if '.' in raw_name else 'jpg'
    if not ext.isalnum() or len(ext) > 8:
        ext = 'jpg'
    filename = f"{subdir}/{uuid.uuid4().hex}.{ext}"
    return default_storage.save(filename, file_obj)


def _delete_supplier_media_quietly(raw_path):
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


def _serialize_supplier_profile(sup, su=None, request=None):
    logo_url = _build_media_url(sup.supplier_logo_path, request)
    return {
        'id': sup.supplierid,
        'supplierid': sup.supplierid,
        'supplier_id': sup.supplierid,
        'supplieruserid': su.supplier_user_id if su else None,
        'supplier_user_id': su.supplier_user_id if su else None,
        'supplierusername': su.supplier_user_name if su else '',
        'suppliername': sup.supplier_name or '',
        'supplier_name': sup.supplier_name or '',
        'supplieruserphone': sup.supplier_phone or '',
        'supplieruseremail': '',
        'supplieruseraddress': sup.supplier_address or '',
        'supplierusergstnumber': sup.supplier_gst or '',
        'supplierlogourl': logo_url or '',
        'supplier_logo_url': logo_url or '',
        'coins_balance': sup.coins_balance or 0,
        'premium_tokens_balance': sup.premium_tokens_balance or 0,
    }


@api_view(['GET', 'POST'])
@parser_classes([MultiPartParser, FormParser, JSONParser])
def update_supplier_profile_view(request):
    """Fetch or update the logged-in supplier profile fields and/or profile logo."""
    role = getattr(request.user, 'role', None)
    if role not in {'supplier', 'admin'}:
        return Response({'error': 'Not authorized.'}, status=status.HTTP_403_FORBIDDEN)

    if role == 'supplier':
        raw_suid = (
            request.query_params.get('supplier_user_id')
            or request.data.get('supplier_user_id')
            or request.data.get('supplieruserid')
        )
        if raw_suid is not None and str(raw_suid).strip() != '':
            try:
                req_suid = int(raw_suid)
            except (TypeError, ValueError):
                req_suid = None
            allowed_ids = {
                getattr(request.user, 'supplier_user_id', None),
                getattr(request.user, 'supplier_id', None),
                getattr(request.user, 'user_id', None),
            }
            if req_suid is not None and req_suid not in allowed_ids:
                return Response({'error': 'Not authorized for this supplier.'}, status=status.HTTP_403_FORBIDDEN)

    sup = _get_supplier_for_request(request)
    if not sup:
        return Response({'error': 'Supplier profile not found.'}, status=status.HTTP_404_NOT_FOUND)

    su = None
    if getattr(request.user, 'supplier_user_id', None):
        su = SupplierUser.objects.filter(
            supplier_user_id=request.user.supplier_user_id,
            supplier=sup,
        ).first()
    if not su:
        su = SupplierUser.objects.filter(supplier=sup).order_by('supplier_user_id').first()

    if request.method == 'GET':
        return Response(_serialize_supplier_profile(sup, su=su, request=request), status=status.HTTP_200_OK)

    data = request.data
    update_fields = []

    name_val = (data.get('suppliername') or data.get('supplier_name') or '').strip()
    if name_val:
        sup.supplier_name = name_val[:200]
        update_fields.append('supplier_name')

    phone_val = data.get('supplieruserphone') if 'supplieruserphone' in data else data.get('supplier_phone')
    if phone_val is not None and str(phone_val).strip():
        sup.supplier_phone = str(phone_val).strip()[:200]
        update_fields.append('supplier_phone')

    addr_val = data.get('supplieruseraddress') if 'supplieruseraddress' in data else data.get('supplier_address')
    if addr_val is not None:
        sup.supplier_address = str(addr_val).strip()[:200] or None
        update_fields.append('supplier_address')

    gst_val = data.get('supplierusergstnumber') if 'supplierusergstnumber' in data else data.get('supplier_gst')
    if gst_val is not None:
        sup.supplier_gst = str(gst_val).strip()[:200] or None
        update_fields.append('supplier_gst')

    remove_flag = str(data.get('remove_logo') or '').strip().lower() in {'true', '1', 'yes'}
    uploaded_logo = (
        request.FILES.get('supplierlogo')
        or request.FILES.get('logo')
        or request.FILES.get('supplier_logo')
        or request.FILES.get('image')
    )

    if uploaded_logo is not None:
        old_logo = sup.supplier_logo_path
        saved_path = _save_supplier_media_file(uploaded_logo, 'supplier_logos')
        sup.supplier_logo_path = saved_path
        update_fields.append('supplier_logo_path')
        if old_logo and old_logo != saved_path:
            _delete_supplier_media_quietly(old_logo)
    elif remove_flag:
        old_logo = sup.supplier_logo_path
        sup.supplier_logo_path = None
        update_fields.append('supplier_logo_path')
        if old_logo:
            _delete_supplier_media_quietly(old_logo)

    if update_fields:
        sup.save(update_fields=list(dict.fromkeys(update_fields)))

    payload = _serialize_supplier_profile(sup, su=su, request=request)
    payload['success'] = True
    return Response(payload, status=status.HTTP_200_OK)
