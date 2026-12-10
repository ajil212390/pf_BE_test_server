import uuid

from rest_framework import status
from rest_framework.decorators import api_view, parser_classes
from rest_framework.parsers import MultiPartParser, FormParser, JSONParser
from rest_framework.response import Response
from django.core.files.storage import default_storage
from django.db import transaction
from django.db.models import Q
from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import serializers

from ..models import (
    SupplierCatalogProduct, CustomerSupplierMap, CustomerProduct,
    Supplier, Products, Company, Productcategory, ProductSubCategory,
    Productunit, Conversation, ChatMessage, Supplieruser,
    SupplierManager, SupplierExecutive, ExecutiveAllocation,
)
from ..serializers import build_product_photo_urls, build_supplier_logo_url


def _resolve_taxonomy_ids(data):
    """Resolve Main Category, Sub Category, and optional Unit from request payload."""
    main_id = data.get('main_category_id') or data.get('category_id') or data.get('productcategoryid')
    main_name = (data.get('main_category_name') or data.get('category_name') or data.get('categoryname') or data.get('category') or '').strip()
    sub_id = data.get('sub_category_id') or data.get('subcategory_id') or data.get('subcategoryid')
    sub_name = (data.get('sub_category_name') or data.get('subcategory_name') or data.get('subcategoryname') or '').strip()
    unit_id = data.get('unit_id') or data.get('productunitid')
    unit_name = (data.get('unit_name') or data.get('unitname') or data.get('unit') or '').strip()

    main_obj = None
    if main_id:
        try:
            main_obj = Productcategory.objects.filter(productcategoryid=int(main_id)).first()
        except (TypeError, ValueError):
            main_obj = None
    if not main_obj and main_name:
        main_obj = Productcategory.objects.filter(productcategoryname__iexact=main_name).first()
        if not main_obj:
            main_obj = Productcategory.objects.create(productcategoryname=main_name[:100])

    sub_obj = None
    if sub_id:
        try:
            sub_obj = ProductSubCategory.objects.filter(subcategoryid=int(sub_id)).first()
            if sub_obj and not main_obj:
                main_obj = sub_obj.main_category
        except (TypeError, ValueError):
            sub_obj = None
    if not sub_obj and sub_name and main_obj:
        sub_obj = ProductSubCategory.objects.filter(
            main_category=main_obj,
            subcategoryname__iexact=sub_name,
        ).first()
        if not sub_obj:
            sub_obj = ProductSubCategory.objects.create(
                main_category=main_obj,
                subcategoryname=sub_name[:100],
            )

    unit_obj = None
    if unit_id:
        try:
            unit_obj = Productunit.objects.filter(productunitid=int(unit_id)).first()
        except (TypeError, ValueError):
            unit_obj = None
    if not unit_obj and unit_name:
        unit_obj = Productunit.objects.filter(productunitname__iexact=unit_name).first()
        if not unit_obj:
            unit_obj = Productunit.objects.create(productunitname=unit_name[:50])

    return main_obj, sub_obj, unit_obj


def _save_uploaded_product_photos(request, existing_retained=None):
    files = request.FILES.getlist('productphotopath') or request.FILES.getlist('photos') or request.FILES.getlist('image')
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
        filename = f"scaled_{uuid.uuid4().hex}_{f.name}"
        saved_paths.append(default_storage.save(filename, f))
    return ','.join(saved_paths)


def _serialize_supplier_catalog_product(sp, request=None):
    main_cat = sp.main_category
    sub_cat = sp.sub_category
    unit_obj = sp.unit
    raw_photo = (sp.productphotopath or '').strip()
    photo_urls = build_product_photo_urls(raw_photo, request)

    main_name = main_cat.productcategoryname if main_cat else ''
    sub_name = sub_cat.subcategoryname if sub_cat else ''

    return {
        'id': sp.supplier_product_id,
        'supplier_product_id': sp.supplier_product_id,
        'supplier_id': sp.supplier_user_id,
        'supplier_product_name': sp.supplier_product_name,
        'productname': sp.supplier_product_name,
        'reference_table_name': sp.reference_table_name,
        'reference_table_id': sp.reference_table_id,
        'global_product_id': sp.reference_table_id if sp.reference_table_name == 'global_product' else None,
        'productid': sp.reference_table_id or sp.supplier_product_id,
        'main_category_id': sp.main_category_id,
        'main_category_name': main_name,
        'sub_category_id': sp.sub_category_id,
        'sub_category_name': sub_name,
        'categoryid': sp.main_category_id,
        'categoryname': main_name,
        'subcategoryid': sp.sub_category_id,
        'subcategoryname': sub_name,
        'unit_id': sp.unit_id,
        'unitid': sp.unit_id,
        'unitname': unit_obj.productunitname if unit_obj else '',
        'productphotourl': photo_urls,
        'is_active': sp.is_active,
        'created_at': sp.created_at.isoformat() if sp.created_at else None,
    }


def _get_supplier_user_for_request(request):
    role = getattr(request.user, 'role', None)
    if role == 'supplier':
        return Supplieruser.objects.filter(supplieruserid=request.user.supplier_user_id).first()
    if role == 'admin':
        su_id = request.GET.get('supplier_user_id') or request.data.get('supplier_user_id')
        if su_id:
            return Supplieruser.objects.filter(supplieruserid=su_id).first()
    return None


def _resolve_supplier_user_and_local_suppliers(company_id, identifier):
    """Resolve a Supplieruser and all matching local Supplier ledger records in a company."""
    su = Supplieruser.objects.filter(supplieruserid=identifier).first()
    local_suppliers = Supplier.objects.filter(companyid_id=company_id)

    matched_supplier = local_suppliers.filter(supplierid=identifier).first()
    if not su and matched_supplier:
        q = Q()
        if matched_supplier.supplierphonenumber:
            q |= Q(supplieruserphone=matched_supplier.supplierphonenumber)
        if matched_supplier.suppliergst:
            q |= Q(supplierusergstnumber=matched_supplier.suppliergst)
        if matched_supplier.suppliername:
            q |= Q(suppliername__iexact=matched_supplier.suppliername.strip())
        if q:
            su = Supplieruser.objects.filter(q).first()

    if su:
        q = Q(supplierid=su.supplierid_id) if su.supplierid_id else Q(pk__in=[])
        if su.supplieruserphone:
            q |= Q(supplierphonenumber=su.supplieruserphone)
        if su.supplierusergstnumber:
            q |= Q(suppliergst=su.supplierusergstnumber)
        if su.suppliername:
            q |= Q(suppliername__iexact=su.suppliername.strip())
        matched_qs = local_suppliers.filter(q).distinct()
    elif matched_supplier:
        matched_qs = local_suppliers.filter(supplierid=matched_supplier.supplierid)
    else:
        matched_qs = Supplier.objects.none()

    return su, matched_qs


def _ensure_accepted_map_and_local_supplier(company, su):
    """Ensure Table 3 (`CustomerSupplierMap`) and local `Supplier` ledger row exist as accepted/connected."""
    csm = None
    if su and company:
        csm, created = CustomerSupplierMap.objects.get_or_create(
            supplier_user=su,
            customer=company,
            defaults={'status': 'accepted'},
        )
        if not created and csm.status != 'accepted':
            csm.status = 'accepted'
            csm.save(update_fields=['status', 'updated_at'])

    local_supplier = None
    if su and company:
        q = Q(supplierid=su.supplierid_id) if su.supplierid_id else Q(pk__in=[])
        if su.supplieruserphone:
            q |= Q(supplierphonenumber=su.supplieruserphone)
        if su.supplierusergstnumber:
            q |= Q(suppliergst=su.supplierusergstnumber)
        if su.suppliername:
            q |= Q(suppliername__iexact=su.suppliername.strip())
        local_supplier = Supplier.objects.filter(companyid=company).filter(q).first()
        if not local_supplier:
            local_supplier = Supplier.objects.create(
                suppliername=su.suppliername or su.supplierusername or 'Supplier',
                supplierphonenumber=su.supplieruserphone,
                supplieraddress=su.supplieruseraddress,
                supplieremail=su.supplieruseremail,
                suppliergst=su.supplierusergstnumber,
                isconnected=1,
                companyid=company,
                location_coordinates=getattr(su, 'location_coordinates', None),
            )
        else:
            local_supplier.isconnected = 1
            local_supplier.suppliername = su.suppliername or local_supplier.suppliername
            local_supplier.supplieraddress = su.supplieruseraddress or local_supplier.supplieraddress
            local_supplier.supplieremail = su.supplieruseremail or local_supplier.supplieremail
            local_supplier.suppliergst = su.supplierusergstnumber or local_supplier.suppliergst
            local_supplier.save()
        if not su.supplierid_id:
            su.supplierid = local_supplier
            su.save(update_fields=['supplierid'])

    return csm, local_supplier


@extend_schema(
    responses={200: inline_serializer(
        name='SupplierProductsResponse',
        fields={
            'id': serializers.IntegerField(),
            'supplier_product_id': serializers.IntegerField(),
            'customer_product_id': serializers.IntegerField(allow_null=True),
            'product_id': serializers.IntegerField(),
            'supplier_id': serializers.IntegerField(allow_null=True),
            'company_id': serializers.IntegerField(allow_null=True),
            'product_name': serializers.CharField(),
            'product_price': serializers.FloatField(),
            'supplier_price': serializers.FloatField(allow_null=True),
            'is_active': serializers.BooleanField(),
            'category_name': serializers.CharField(required=False),
            'sub_category_name': serializers.CharField(required=False),
            'unit': serializers.CharField(required=False),
        },
        many=True
    )}
)
@api_view(['GET'])
def get_supplier_products(request, supplier_id):
    """Fetch supplier products for Executive field ordering & Company-Exec chat sheet using the 4-table flow."""
    company_id = request.GET.get('companyid') or request.GET.get('company_id')
    executive_id = request.GET.get('executive_id')
    manager_id = request.GET.get('manager_id')
    role = getattr(request.user, 'role', None)

    supp_user = None
    local_supplier = None

    if role == 'company':
        try:
            requested_company_id = int(company_id)
        except (TypeError, ValueError):
            return Response({'error': 'A company context is required.'}, status=status.HTTP_400_BAD_REQUEST)
        if requested_company_id != request.user.company_id:
            return Response({'error': 'Not authorized for this company.'}, status=status.HTTP_403_FORBIDDEN)
        company_id = request.user.company_id
        if executive_id:
            exe = SupplierExecutive.objects.select_related('manager', 'supplier_user').filter(executiveid=executive_id).first()
            if exe:
                supp_user = exe.supplier_user or (exe.manager.supplier_user if exe.manager else None)
        if not supp_user and supplier_id and int(supplier_id) > 0:
            supp_user, matched = _resolve_supplier_user_and_local_suppliers(company_id, int(supplier_id))
            local_supplier = matched.first()

    elif role == 'executive':
        requested_executive_id = request.user.executive_id or getattr(request.user, 'user_id', None)
        if executive_id and requested_executive_id and int(executive_id) != requested_executive_id:
            return Response({'error': 'Not authorized for this executive.'}, status=status.HTTP_403_FORBIDDEN)
        executive_id = requested_executive_id or (int(executive_id) if executive_id else None)
        try:
            company_id = int(company_id)
        except (TypeError, ValueError):
            return Response({'error': 'A company context is required.'}, status=status.HTTP_400_BAD_REQUEST)
        if not ExecutiveAllocation.objects.filter(executive_id=executive_id, company_id=company_id).exists():
            return Response({'error': 'Executive is not allocated to this company.'}, status=status.HTTP_403_FORBIDDEN)
        exe = SupplierExecutive.objects.select_related('manager', 'supplier_user').filter(executiveid=executive_id).first()
        if exe:
            supp_user = exe.supplier_user or (exe.manager.supplier_user if exe.manager else None)

    elif role == 'manager':
        requested_manager_id = request.user.manager_id or getattr(request.user, 'user_id', None)
        if manager_id and requested_manager_id and int(manager_id) != requested_manager_id:
            return Response({'error': 'Not authorized for this manager.'}, status=status.HTTP_403_FORBIDDEN)
        manager_id = requested_manager_id or (int(manager_id) if manager_id else None)
        try:
            company_id = int(company_id)
        except (TypeError, ValueError):
            return Response({'error': 'A company context is required.'}, status=status.HTTP_400_BAD_REQUEST)
        if not ExecutiveAllocation.objects.filter(executive__manager_id=manager_id, company_id=company_id).exists():
            return Response({'error': 'This manager has no executive allocated to the company.'}, status=status.HTTP_403_FORBIDDEN)
        mgr = SupplierManager.objects.select_related('supplier_user').filter(manager_id=manager_id).first()
        if mgr:
            supp_user = mgr.supplier_user

    elif role == 'supplier':
        supp_user = Supplieruser.objects.filter(supplieruserid=request.user.supplier_user_id).first()
        try:
            company_id = int(company_id)
        except (TypeError, ValueError):
            company_id = None

    elif role == 'admin':
        if supplier_id and int(supplier_id) > 0:
            supp_user = Supplieruser.objects.filter(supplieruserid=supplier_id).first()
        try:
            company_id = int(company_id) if company_id else None
        except (TypeError, ValueError):
            company_id = None
    else:
        return Response({'error': 'Not authorized to view supplier products.'}, status=status.HTTP_403_FORBIDDEN)

    if not supp_user and company_id and supplier_id:
        supp_user, matched = _resolve_supplier_user_and_local_suppliers(company_id, int(supplier_id))
        local_supplier = matched.first()

    if not supp_user:
        return Response([], status=status.HTTP_200_OK)

    if not local_supplier and company_id:
        _, matched = _resolve_supplier_user_and_local_suppliers(company_id, supp_user.supplieruserid)
        local_supplier = matched.first()

    # Check if customer (company) has imported products via CustomerSupplierMap -> CustomerProduct
    imported_cp_by_sp = {}
    if company_id:
        csm = CustomerSupplierMap.objects.filter(
            supplier_user=supp_user,
            customer_id=company_id,
            status='accepted',
        ).first()
        if csm:
            for cp in CustomerProduct.objects.filter(
                customer_supplier_map=csm,
                is_active=True,
                supplier_product__is_active=True,
            ).select_related(
                'supplier_product',
                'supplier_product__main_category',
                'supplier_product__sub_category',
                'supplier_product__unit',
            ):
                imported_cp_by_sp[cp.supplier_product_id] = cp

    catalog_qs = SupplierCatalogProduct.objects.filter(
        supplier_user=supp_user,
        is_active=True,
    ).select_related('main_category', 'sub_category', 'unit').order_by('-supplier_product_id')

    data = []
    # If company already imported products, show imported ones first; otherwise full supplier catalog for B2B ordering
    source_sps = (
        [cp.supplier_product for cp in imported_cp_by_sp.values()]
        if imported_cp_by_sp
        else list(catalog_qs)
    )
    for sp in source_sps:
        ser = _serialize_supplier_catalog_product(sp, request)
        cp = imported_cp_by_sp.get(sp.supplier_product_id)
        data.append({
            'id': sp.supplier_product_id,
            'supplier_product_id': sp.supplier_product_id,
            'supplierproductid': sp.supplier_product_id,
            'customer_product_id': cp.customer_product_id if cp else None,
            'product_id': ser['global_product_id'] or sp.supplier_product_id,
            'productid': ser['global_product_id'] or sp.supplier_product_id,
            'supplier_id': local_supplier.supplierid if local_supplier else supp_user.supplieruserid,
            'supplierid': local_supplier.supplierid if local_supplier else supp_user.supplieruserid,
            'supplier_user_id': supp_user.supplieruserid,
            'company_id': company_id,
            'companyid': company_id,
            'product_name': ser['supplier_product_name'],
            'product_price': 0.0,
            'supplier_price': 0.0,
            'is_active': sp.is_active,
            'category_name': ser['main_category_name'],
            'main_category_name': ser['main_category_name'],
            'sub_category_name': ser['sub_category_name'],
            'unit': ser['unitname'],
            'productphotourl': ser['productphotourl'],
        })

    return Response(data, status=status.HTTP_200_OK)


@extend_schema(
    request=inline_serializer(
        name='ManageSupplierProductsRequest',
        fields={
            'product_ids': serializers.ListField(child=serializers.IntegerField()),
        }
    )
)
@api_view(['POST'])
def manage_supplier_products(request, supplier_id):
    """Legacy-compatible endpoint: delegates company-supplier selection into `CustomerSupplierMap` + `CustomerProduct`."""
    raw_ids = request.data.get('supplier_product_ids') or request.data.get('product_ids') or []
    request._full_data = {'supplier_product_ids': raw_ids}
    return import_supplier_products(request, supplier_id)


@api_view(['GET'])
def get_product_suppliers(request, product_id):
    """Return suppliers offering a given customer_product_id / global_product_id / supplier_product_id."""
    try:
        role = getattr(request.user, 'role', None)
        if role not in {'company', 'admin'}:
            return Response({'error': 'Not authorized to view product suppliers.'}, status=status.HTTP_403_FORBIDDEN)

        cp = None
        if role == 'company':
            cp = CustomerProduct.objects.select_related(
                'customer_supplier_map__supplier_user',
                'supplier_product',
            ).filter(
                customer_product_id=product_id,
                customer_supplier_map__customer_id=request.user.company_id,
                is_active=True,
            ).first()

        su_ids = set()
        if cp:
            su_ids.add(cp.supplier_product.supplier_user_id)
            if cp.supplier_product.reference_table_name == 'global_product' and cp.supplier_product.reference_table_id:
                for row_su_id in SupplierCatalogProduct.objects.filter(
                    reference_table_name='global_product',
                    reference_table_id=cp.supplier_product.reference_table_id,
                    is_active=True,
                ).values_list('supplier_user_id', flat=True):
                    su_ids.add(row_su_id)
        else:
            for row_su_id in SupplierCatalogProduct.objects.filter(
                Q(supplier_product_id=product_id) | Q(reference_table_name='global_product', reference_table_id=product_id),
                is_active=True,
            ).values_list('supplier_user_id', flat=True):
                su_ids.add(row_su_id)

        suppliers_data = []
        connected_su_ids = set()
        if role == 'company':
            connected_su_ids = set(
                CustomerSupplierMap.objects.filter(
                    customer_id=request.user.company_id,
                    status='accepted',
                    supplier_user_id__in=su_ids,
                ).values_list('supplier_user_id', flat=True)
            )

        for su in Supplieruser.objects.filter(supplieruserid__in=su_ids):
            if role == 'company' and su.supplieruserid not in connected_su_ids:
                continue
            suppliers_data.append({
                'id': su.supplieruserid,
                'supplier_user_id': su.supplieruserid,
                'name': su.suppliername or su.supplierusername or 'Supplier',
                'phone': su.supplieruserphone or '',
                'address': su.supplieruseraddress or '',
                'email': su.supplieruseremail or '',
                'gst_number': su.supplierusergstnumber or '',
                'supplierlogourl': build_supplier_logo_url(su, request),
                'is_active': True,
                'is_connected': 1 if su.supplieruserid in connected_su_ids else 0,
                'location_coordinates': su.location_coordinates or '',
            })
        return Response({'success': True, 'suppliers': suppliers_data}, status=status.HTTP_200_OK)
    except Exception as e:
        return Response({'success': False, 'error': str(e), 'suppliers': []}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


@api_view(['GET'])
def supplier_global_products(request):
    """Table 1 Search: search Global Product Pool (`products`) so supplier can copy & customize items."""
    if getattr(request.user, 'role', None) not in {'supplier', 'admin'}:
        return Response({'error': 'Not authorized.'}, status=status.HTTP_403_FORBIDDEN)
    su = _get_supplier_user_for_request(request)
    q = (request.GET.get('q') or request.GET.get('search') or '').strip()

    my_global_ids = set()
    if su:
        my_global_ids = set(
            SupplierCatalogProduct.objects.filter(
                supplier_user=su,
                reference_table_name='global_product',
                is_active=True,
                reference_table_id__isnull=False,
            ).values_list('reference_table_id', flat=True)
        )

    qs = Products.objects.select_related('productcategoryid', 'subcategory', 'productunitid').order_by('productid')
    if q:
        qs = qs.filter(
            Q(productname__icontains=q)
            | Q(productcategoryid__productcategoryname__icontains=q)
            | Q(subcategory__subcategoryname__icontains=q)
        )

    best_by_name = {}
    for p in qs[:250]:
        key = (p.productname or '').strip().lower()
        if not key:
            continue
        existing = best_by_name.get(key)
        has_img = bool(p.productphotopath)
        if existing is None or (has_img and not bool(existing.productphotopath)):
            best_by_name[key] = p

    items = []
    for p in list(best_by_name.values())[:60]:
        main_cat = getattr(p, 'productcategoryid', None)
        sub_cat = getattr(p, 'subcategory', None)
        unit_obj = getattr(p, 'productunitid', None)
        photos = build_product_photo_urls(str(p.productphotopath or ''), request)
        items.append({
            'global_product_id': p.productid,
            'productid': p.productid,
            'global_product_name': p.productname,
            'productname': p.productname,
            'main_category_id': p.productcategoryid_id,
            'main_category_name': getattr(main_cat, 'productcategoryname', '') or '',
            'sub_category_id': p.subcategory_id,
            'sub_category_name': getattr(sub_cat, 'subcategoryname', '') or '',
            'categoryid': p.productcategoryid_id,
            'categoryname': getattr(main_cat, 'productcategoryname', '') or '',
            'unitid': p.productunitid_id,
            'unitname': getattr(unit_obj, 'productunitname', '') or '',
            'productphotourl': photos,
            'already_in_my_catalog': p.productid in my_global_ids,
        })
    return Response({'products': items}, status=status.HTTP_200_OK)


@api_view(['GET'])
def supplier_my_products(request):
    """Table 2 Read: Return the logged-in supplier's own `supplier_catalog_product` items."""
    if getattr(request.user, 'role', None) not in {'supplier', 'admin'}:
        return Response({'error': 'Not authorized.'}, status=status.HTTP_403_FORBIDDEN)
    su = _get_supplier_user_for_request(request)
    if not su:
        return Response({'error': 'Supplier account not found.'}, status=status.HTTP_404_NOT_FOUND)

    sps = (
        SupplierCatalogProduct.objects
        .filter(supplier_user=su, is_active=True)
        .select_related('main_category', 'sub_category', 'unit')
        .order_by('-supplier_product_id')
    )
    result = [_serialize_supplier_catalog_product(sp, request) for sp in sps]
    return Response({'products': result, 'total': len(result)}, status=status.HTTP_200_OK)


@api_view(['POST'])
@parser_classes([MultiPartParser, FormParser, JSONParser])
def supplier_add_my_product(request):
    """
    Create or copy a product into Table 2 (`supplier_catalog_product`):
      - If `existing_product_id` is passed: copies that Global Pool product into `supplier_catalog_product`
        with `reference_table_name='global_product'`, `reference_table_id=prod.productid`, storing supplier edits only in Table 2.
      - Otherwise: atomically inserts into Table 1 (`products` Global Pool) first AND copies immediately into Table 2 (`supplier_catalog_product`).
    """
    if getattr(request.user, 'role', None) not in {'supplier', 'admin'}:
        return Response({'error': 'Not authorized.'}, status=status.HTTP_403_FORBIDDEN)
    su = _get_supplier_user_for_request(request)
    if not su:
        return Response({'error': 'Supplier account not found.'}, status=status.HTTP_404_NOT_FOUND)

    data = request.data
    existing_product_id = data.get('existing_product_id') or data.get('global_product_id') or data.get('productid') or data.get('product_id')
    raw_name = (data.get('supplier_product_name') or data.get('productname') or data.get('product_name') or data.get('name') or '').strip()
    main_obj, sub_obj, unit_obj = _resolve_taxonomy_ids(data)
    has_upload_or_retained = bool(
        request.FILES.getlist('productphotopath')
        or request.FILES.getlist('photos')
        or request.FILES.getlist('image')
        or ('retained_images' in data)
    )

    with transaction.atomic():
        if existing_product_id:
            try:
                prod = Products.objects.select_related('productcategoryid', 'subcategory', 'productunitid').get(
                    productid=int(existing_product_id)
                )
            except (Products.DoesNotExist, TypeError, ValueError):
                return Response({'error': 'Selected global product not found.'}, status=status.HTTP_404_NOT_FOUND)

            eff_name = (raw_name or prod.productname)[:150]
            eff_main = main_obj or prod.productcategoryid
            eff_sub = sub_obj if sub_obj is not None else (prod.subcategory if (eff_main and prod.subcategory and prod.subcategory.main_category_id == eff_main.productcategoryid) else None)
            eff_unit = unit_obj or prod.productunitid
            eff_photo = _save_uploaded_product_photos(request) if has_upload_or_retained else (str(prod.productphotopath or '').strip() or None)

            sp = SupplierCatalogProduct.objects.filter(
                supplier_user=su,
                reference_table_name='global_product',
                reference_table_id=prod.productid,
            ).first()
            if not sp:
                sp = SupplierCatalogProduct.objects.create(
                    supplier_user=su,
                    supplier_product_name=eff_name,
                    reference_table_name='global_product',
                    reference_table_id=prod.productid,
                    main_category=eff_main,
                    sub_category=eff_sub,
                    unit=eff_unit,
                    productphotopath=eff_photo,
                    is_active=True,
                )
            else:
                sp.supplier_product_name = eff_name
                sp.main_category = eff_main
                sp.sub_category = eff_sub
                sp.unit = eff_unit
                if has_upload_or_retained:
                    sp.productphotopath = eff_photo
                sp.is_active = True
                sp.save()
        else:
            if not raw_name:
                return Response({'error': 'Product name is required.'}, status=status.HTTP_400_BAD_REQUEST)

            uploaded_photo = _save_uploaded_product_photos(request) if has_upload_or_retained else ''
            # Reuse existing Global Pool entry if identical name already exists
            prod = Products.objects.filter(productname__iexact=raw_name).first()
            if prod is None:
                prod = Products.objects.create(
                    productname=raw_name[:150],
                    productcategoryid=main_obj,
                    subcategory=sub_obj,
                    productunitid=unit_obj,
                    productprice=0,
                    productphotopath=uploaded_photo or None,
                    addtype='Global',
                )
            elif uploaded_photo and not prod.productphotopath:
                prod.productphotopath = uploaded_photo
                prod.save(update_fields=['productphotopath'])

            eff_photo = uploaded_photo or (str(prod.productphotopath or '').strip() or None)
            eff_main = main_obj or prod.productcategoryid
            eff_sub = sub_obj or prod.subcategory
            eff_unit = unit_obj or prod.productunitid

            sp = SupplierCatalogProduct.objects.filter(
                supplier_user=su,
                reference_table_name='global_product',
                reference_table_id=prod.productid,
            ).first()
            if not sp:
                sp = SupplierCatalogProduct.objects.create(
                    supplier_user=su,
                    supplier_product_name=raw_name[:150],
                    reference_table_name='global_product',
                    reference_table_id=prod.productid,
                    main_category=eff_main,
                    sub_category=eff_sub,
                    unit=eff_unit,
                    productphotopath=eff_photo,
                    is_active=True,
                )
            else:
                sp.supplier_product_name = raw_name[:150]
                sp.main_category = eff_main
                sp.sub_category = eff_sub
                sp.unit = eff_unit
                if uploaded_photo:
                    sp.productphotopath = uploaded_photo
                sp.is_active = True
                sp.save()

    return Response(_serialize_supplier_catalog_product(sp, request), status=status.HTTP_201_CREATED)


@api_view(['PATCH', 'POST', 'DELETE'])
@parser_classes([MultiPartParser, FormParser, JSONParser])
def supplier_update_delete_my_product(request, sp_id):
    """Update ONLY this supplier's row in `supplier_catalog_product`, or deactivate it."""
    if getattr(request.user, 'role', None) not in {'supplier', 'admin'}:
        return Response({'error': 'Not authorized.'}, status=status.HTTP_403_FORBIDDEN)
    su = _get_supplier_user_for_request(request)
    if not su:
        return Response({'error': 'Supplier account not found.'}, status=status.HTTP_404_NOT_FOUND)

    sp = SupplierCatalogProduct.objects.filter(
        supplier_product_id=sp_id,
        supplier_user=su,
    ).first()
    if not sp:
        return Response({'error': 'Supplier product not found.'}, status=status.HTTP_404_NOT_FOUND)

    if request.method == 'DELETE':
        with transaction.atomic():
            sp.is_active = False
            sp.save(update_fields=['is_active', 'updated_at'])
            CustomerProduct.objects.filter(supplier_product=sp).update(is_active=False)
        return Response({'success': True}, status=status.HTTP_200_OK)

    data = request.data
    new_name = (data.get('supplier_product_name') or data.get('productname') or data.get('product_name') or data.get('name') or '').strip()
    if new_name:
        sp.supplier_product_name = new_name[:150]

    main_obj, sub_obj, unit_obj = _resolve_taxonomy_ids(data)
    if main_obj:
        sp.main_category = main_obj
        if sub_obj is None and sp.sub_category and sp.sub_category.main_category_id != main_obj.productcategoryid:
            sp.sub_category = None
    if sub_obj is not None:
        sp.sub_category = sub_obj
    if unit_obj is not None:
        sp.unit = unit_obj

    has_photo_change = bool(
        request.FILES.getlist('productphotopath')
        or request.FILES.getlist('photos')
        or request.FILES.getlist('image')
        or ('retained_images' in data)
    )
    if has_photo_change:
        sp.productphotopath = _save_uploaded_product_photos(request) or None

    sp.save()
    return Response(_serialize_supplier_catalog_product(sp, request), status=status.HTTP_200_OK)


@api_view(['GET'])
def get_supplier_catalog_for_import(request, supplier_id):
    """Return a supplier's Table 2 catalog + Table 4 `already_imported` state for this customer (company)."""
    if getattr(request.user, 'role', None) not in {'company', 'admin'}:
        return Response({'error': 'Not authorized.'}, status=status.HTTP_403_FORBIDDEN)

    company_id = request.user.company_id if request.user.role == 'company' else (
        request.GET.get('companyid') or request.GET.get('company_id')
    )
    try:
        company_id = int(company_id)
    except (TypeError, ValueError):
        return Response({'error': 'A valid company ID is required.'}, status=status.HTTP_400_BAD_REQUEST)

    su, matched_local_qs = _resolve_supplier_user_and_local_suppliers(company_id, supplier_id)
    if not su and not matched_local_qs.exists():
        return Response({'error': 'Supplier not found.'}, status=status.HTTP_404_NOT_FOUND)

    csm = None
    imported_sp_ids = set()
    if su:
        csm = CustomerSupplierMap.objects.filter(
            supplier_user=su,
            customer_id=company_id,
        ).first()
        if csm and csm.status == 'accepted':
            imported_sp_ids = set(
                CustomerProduct.objects.filter(
                    customer_supplier_map=csm,
                    is_active=True,
                ).values_list('supplier_product_id', flat=True)
            )

    master_qs = (
        SupplierCatalogProduct.objects
        .filter(supplier_user=su, is_active=True)
        .select_related('main_category', 'sub_category', 'unit')
        .order_by('-supplier_product_id')
        if su
        else SupplierCatalogProduct.objects.none()
    )

    products_data = []
    for sp in master_qs:
        ser = _serialize_supplier_catalog_product(sp, request)
        ser['already_imported'] = sp.supplier_product_id in imported_sp_ids
        products_data.append(ser)

    first_local = matched_local_qs.first()
    is_connected = bool(
        (csm and csm.status == 'accepted')
        or any(s.isconnected == 1 for s in matched_local_qs)
    )
    supplier_info = {
        'supplier_user_id': su.supplieruserid if su else None,
        'supplier_id': first_local.supplierid if first_local else (su.supplierid_id if su else None),
        'map_id': csm.map_id if csm else None,
        'name': (su.suppliername if su and su.suppliername else None) or (first_local.suppliername if first_local else 'Supplier'),
        'phone': (su.supplieruserphone if su else None) or (first_local.supplierphonenumber if first_local else '') or '',
        'email': (su.supplieruseremail if su else None) or (first_local.supplieremail if first_local else '') or '',
        'address': (su.supplieruseraddress if su else None) or (first_local.supplieraddress if first_local else '') or '',
        'gst_number': (su.supplierusergstnumber if su else None) or (first_local.suppliergst if first_local else '') or '',
        'location_coordinates': (getattr(su, 'location_coordinates', None) if su else None) or (first_local.location_coordinates if first_local else '') or '',
        'supplierlogourl': build_supplier_logo_url(su, request) if su else None,
        'is_connected': is_connected,
        'total_products': len(products_data),
        'imported_count': len(imported_sp_ids),
    }

    return Response({
        'supplier': supplier_info,
        'products': products_data,
    }, status=status.HTTP_200_OK)


@api_view(['POST'])
def import_supplier_products(request, supplier_id):
    """Import checked Table 2 products into Table 4 (`customer_product`) via Table 3 (`customer_supplier_map`)."""
    if getattr(request.user, 'role', None) != 'company':
        return Response({'error': 'Only a company account can import supplier products.'}, status=status.HTTP_403_FORBIDDEN)

    company = Company.objects.filter(companyid=request.user.company_id).first()
    if not company:
        return Response({'error': 'Company not found.'}, status=status.HTTP_404_NOT_FOUND)

    su, matched_local_qs = _resolve_supplier_user_and_local_suppliers(company.companyid, supplier_id)
    if not su:
        return Response({'error': 'Supplier account not found.'}, status=status.HTTP_404_NOT_FOUND)

    raw_ids = request.data.get('supplier_product_ids')
    if raw_ids is None:
        raw_ids = request.data.get('product_ids', [])
    selected_sp_ids = []
    for x in (raw_ids or []):
        try:
            selected_sp_ids.append(int(x))
        except (TypeError, ValueError):
            pass

    with transaction.atomic():
        csm, local_supplier = _ensure_accepted_map_and_local_supplier(company, su)

        # Deactivate previously imported products for this customer-supplier map, then activate checked ones
        CustomerProduct.objects.filter(customer_supplier_map=csm).update(is_active=False)

        valid_sps = SupplierCatalogProduct.objects.filter(
            supplier_user=su,
            is_active=True,
        ).filter(
            Q(supplier_product_id__in=selected_sp_ids)
            | Q(reference_table_name='global_product', reference_table_id__in=selected_sp_ids)
        )

        imported_count = 0
        for sp in valid_sps:
            cp, created = CustomerProduct.objects.get_or_create(
                customer_supplier_map=csm,
                supplier_product=sp,
                defaults={'is_active': True},
            )
            if not created and not cp.is_active:
                cp.is_active = True
                cp.save(update_fields=['is_active'])
            imported_count += 1

    return Response({
        'success': True,
        'imported_count': imported_count,
        'map_id': csm.map_id if csm else None,
        'supplier_id': local_supplier.supplierid if local_supplier else su.supplieruserid,
    }, status=status.HTTP_200_OK)


@api_view(['POST'])
def disconnect_supplier(request, supplier_id):
    """Disconnect supplier (`CustomerSupplierMap.status='disconnected'`) and remove Table 4 `CustomerProduct` rows."""
    if getattr(request.user, 'role', None) != 'company':
        return Response({'error': 'Only a company account can disconnect suppliers.'}, status=status.HTTP_403_FORBIDDEN)

    company = Company.objects.filter(companyid=request.user.company_id).first()
    if not company:
        return Response({'error': 'Company not found.'}, status=status.HTTP_404_NOT_FOUND)

    su, matched_local_qs = _resolve_supplier_user_and_local_suppliers(company.companyid, supplier_id)
    if not su and not matched_local_qs.exists():
        return Response({'error': 'Supplier not found.'}, status=status.HTTP_404_NOT_FOUND)

    removed_count = 0
    with transaction.atomic():
        matched_local_qs.update(isconnected=0)

        if su:
            csm = CustomerSupplierMap.objects.filter(supplier_user=su, customer=company).first()
            if csm:
                removed_count, _ = CustomerProduct.objects.filter(customer_supplier_map=csm).delete()
                csm.status = 'disconnected'
                csm.save(update_fields=['status', 'updated_at'])

            convs = Conversation.objects.filter(
                company=company,
                supplier_user=su,
                conversation_type='supplier',
            )
            convs.update(connection_status='disconnected')
            for conv in convs:
                ChatMessage.objects.filter(
                    conversation=conv,
                    text_content__startswith='[SUPPLIER_CONNECTION_REQUEST]',
                ).update(order_status='disconnected')
                ChatMessage.objects.create(
                    conversation=conv,
                    sender_type='company',
                    text_content='[SUPPLIER_DISCONNECTED] Supplier disconnected and imported products were removed.',
                    order_status='disconnected',
                )

    return Response({
        'success': True,
        'removed_products_count': removed_count,
        'message': 'Supplier disconnected and imported products removed.',
    }, status=status.HTTP_200_OK)
