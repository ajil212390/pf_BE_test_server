import uuid
from datetime import date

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
    SupplierProduct, Supplier, Products, Company,
    Productcategory, Productunit, Conversation, ChatMessage,
    Supplieruser, SupplierManager, SupplierExecutive, ExecutiveAllocation,
)
from ..serializers import build_product_photo_urls, build_supplier_logo_url


def _resolve_sp_fields(sp, request=None):
    """Resolve effective product attributes combining SupplierProduct overrides with global Products."""
    prod = sp.product
    name = (sp.custom_name or '').strip() or prod.productname
    cat_obj = sp.custom_category or getattr(prod, 'productcategoryid', None)
    unit_obj = sp.custom_unit or getattr(prod, 'productunitid', None)
    raw_photo = (sp.custom_photopath or '').strip() or (str(prod.productphotopath) if prod.productphotopath else '')
    photo_urls = build_product_photo_urls(raw_photo, request)
    return {
        'name': name,
        'category_id': cat_obj.productcategoryid if cat_obj else None,
        'category_name': getattr(cat_obj, 'productcategoryname', '') or '',
        'unit_id': unit_obj.productunitid if unit_obj else None,
        'unit_name': getattr(unit_obj, 'productunitname', '') or '',
        'photopath': raw_photo,
        'photourl': photo_urls,
        'is_customized': bool(
            (sp.custom_name and sp.custom_name != prod.productname)
            or (sp.custom_category_id and sp.custom_category_id != prod.productcategoryid_id)
            or (sp.custom_unit_id and sp.custom_unit_id != prod.productunitid_id)
            or (sp.custom_photopath and sp.custom_photopath != (str(prod.productphotopath or '')))
        ),
    }


def _resolve_taxonomy_ids(data):
    cat_id = data.get('category_id') or data.get('productcategoryid')
    cat_name = (data.get('category_name') or data.get('categoryname') or data.get('category') or '').strip()
    unit_id = data.get('unit_id') or data.get('productunitid')
    unit_name = (data.get('unit_name') or data.get('unitname') or data.get('unit') or '').strip()

    cat_obj = None
    if cat_id:
        try:
            cat_obj = Productcategory.objects.filter(productcategoryid=int(cat_id)).first()
        except (TypeError, ValueError):
            cat_obj = None
    if not cat_obj and cat_name:
        cat_obj = Productcategory.objects.filter(productcategoryname__iexact=cat_name).first()
        if not cat_obj:
            cat_obj = Productcategory.objects.create(productcategoryname=cat_name[:100])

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

    return cat_obj, unit_obj


def _save_uploaded_product_photos(request, existing_retained=None):
    files = request.FILES.getlist('productphotopath') or request.FILES.getlist('photos') or request.FILES.getlist('image')
    retained_raw = existing_retained if existing_retained is not None else (request.data.get('retained_images') or '')
    saved_paths = []
    if retained_raw:
        for item in str(retained_raw).split(','):
            s = item.strip()
            if s:
                # Strip base media prefix if client passed full URL back
                if '/media/' in s:
                    s = s.split('/media/', 1)[1]
                saved_paths.append(s)
    for f in files:
        filename = f"scaled_{uuid.uuid4().hex}_{f.name}"
        saved_paths.append(default_storage.save(filename, f))
    return ','.join(saved_paths)


def _get_product_taxonomy(product):
    category = getattr(product, 'productcategoryid', None)
    unit = getattr(product, 'productunitid', None)
    return (
        getattr(category, 'productcategoryname', '') or '',
        getattr(unit, 'productunitname', '') or '',
    )

@extend_schema(
    responses={200: inline_serializer(
        name='SupplierProductsResponse',
        fields={
            'id': serializers.IntegerField(),
            'supplier_product_id': serializers.IntegerField(),
            'product_id': serializers.IntegerField(),
            'supplier_id': serializers.IntegerField(),
            'company_id': serializers.IntegerField(),
            'product_name': serializers.CharField(),
            'product_price': serializers.FloatField(),
            'supplier_price': serializers.FloatField(allow_null=True),
            'is_active': serializers.BooleanField(),
            'category_name': serializers.CharField(required=False),
            'unit': serializers.CharField(required=False),
        },
        many=True
    )}
)
@api_view(['GET'])
def get_supplier_products(request, supplier_id):
    try:
        company_id = request.GET.get('companyid') or request.GET.get('company_id')
        executive_id = request.GET.get('executive_id')
        manager_id = request.GET.get('manager_id')
        role = request.user.role

        supp_user = None
        supplier = None

        if role == 'company':
            try:
                requested_company_id = int(company_id)
            except (TypeError, ValueError):
                return Response({'error': 'A company context is required.'}, status=status.HTTP_400_BAD_REQUEST)
            if requested_company_id != request.user.company_id:
                return Response({'error': 'Not authorized for this company.'}, status=status.HTTP_403_FORBIDDEN)
            company_id = request.user.company_id

            # 1. If executive_id provided, resolve supplier through the executive
            if executive_id:
                exe = SupplierExecutive.objects.select_related('manager', 'supplier_user').filter(executiveid=executive_id).first()
                if exe:
                    supp_user = exe.supplier_user or (exe.manager.supplier_user if exe.manager else None)
                    if supp_user:
                        supplier = Supplier.objects.filter(
                            Q(supplierphonenumber=supp_user.supplieruserphone)
                            | (Q(suppliergst=supp_user.supplierusergst) if getattr(supp_user, 'supplierusergst', None) else Q())
                            | (Q(suppliergst=supp_user.supplierusergstnumber) if getattr(supp_user, 'supplierusergstnumber', None) else Q()),
                            companyid_id=company_id,
                        ).first()

            # 2. Check local supplier by supplier_id in this company
            if not supplier and supplier_id and int(supplier_id) > 0:
                supplier = Supplier.objects.filter(
                    supplierid=supplier_id,
                    companyid_id=company_id,
                ).first()

            # 3. Check if supplier_id matches a Supplieruser ID
            if not supplier and supplier_id and int(supplier_id) > 0:
                su = Supplieruser.objects.filter(supplieruserid=supplier_id).first()
                if su:
                    supp_user = su
                    supplier = Supplier.objects.filter(
                        Q(supplierphonenumber=su.supplieruserphone)
                        | (Q(suppliergst=su.supplierusergst) if getattr(su, 'supplierusergst', None) else Q())
                        | (Q(suppliergst=su.supplierusergstnumber) if getattr(su, 'supplierusergstnumber', None) else Q()),
                        companyid_id=company_id,
                    ).first()

            # 4. Check if supplier_id matches a Supplier record from another company
            if not supplier and supplier_id and int(supplier_id) > 0:
                other_supp = Supplier.objects.filter(supplierid=supplier_id).first()
                if other_supp:
                    supplier = Supplier.objects.filter(
                        Q(supplierphonenumber=other_supp.supplierphonenumber)
                        | (Q(suppliergst=other_supp.suppliergst) if other_supp.suppliergst else Q()),
                        companyid_id=company_id,
                    ).first() or other_supp

            if not supplier and not supp_user:
                return Response({'error': 'Supplier is not connected to this company.'}, status=status.HTTP_404_NOT_FOUND)

        elif role == 'executive':
            requested_executive_id = request.user.executive_id or getattr(request.user, 'user_id', None)
            if executive_id and requested_executive_id and int(executive_id) != requested_executive_id:
                return Response({'error': 'Not authorized for this executive.'}, status=status.HTTP_403_FORBIDDEN)
            executive_id = requested_executive_id or (int(executive_id) if executive_id else None)
            try:
                company_id = int(company_id)
            except (TypeError, ValueError):
                return Response({'error': 'A company context is required.'}, status=status.HTTP_400_BAD_REQUEST)
            if not ExecutiveAllocation.objects.filter(
                executive_id=executive_id,
                company_id=company_id,
            ).exists():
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
            if not ExecutiveAllocation.objects.filter(
                executive__manager_id=manager_id,
                company_id=company_id,
            ).exists():
                return Response({'error': 'This manager has no executive allocated to the company.'}, status=status.HTTP_403_FORBIDDEN)
            mgr = SupplierManager.objects.select_related('supplier_user').filter(manager_id=manager_id).first()
            if mgr:
                supp_user = mgr.supplier_user

        elif role == 'supplier':
            if int(supplier_id) not in {request.user.supplier_user_id, request.user.supplier_id}:
                return Response({'error': 'Not authorized for this supplier.'}, status=status.HTTP_403_FORBIDDEN)
            supp_user = Supplieruser.objects.filter(supplieruserid=request.user.supplier_user_id).first()
            try:
                company_id = int(company_id)
            except (TypeError, ValueError):
                return Response({'error': 'A company context is required.'}, status=status.HTTP_400_BAD_REQUEST)

        elif role == 'admin':
            if not company_id:
                return Response({'error': 'A company context is required.'}, status=status.HTTP_400_BAD_REQUEST)
            if supplier_id and int(supplier_id) > 0:
                supp_user = Supplieruser.objects.filter(supplieruserid=supplier_id).first()
                if not supp_user:
                    supplier = Supplier.objects.filter(supplierid=supplier_id).first()
        else:
            return Response({'error': 'Not authorized to view supplier products.'}, status=status.HTTP_403_FORBIDDEN)

        # 2. Resolve Supplier record if not yet resolved
        if not supplier and company_id:
            if supp_user:
                supp_q = Q(companyid=company_id)
                filter_q = Q(supplierphonenumber=supp_user.supplieruserphone)
                if getattr(supp_user, 'supplierusergst', None):
                    filter_q |= Q(suppliergst=supp_user.supplierusergst)
                if getattr(supp_user, 'supplierusergstnumber', None):
                    filter_q |= Q(suppliergst=supp_user.supplierusergstnumber)
                if supp_user.supplierusername:
                    filter_q |= Q(suppliername__iexact=supp_user.supplierusername)
                supplier = Supplier.objects.filter(supp_q & filter_q).first()

            if not supplier and supplier_id and int(supplier_id) > 0:
                supplier = Supplier.objects.filter(supplierid=supplier_id, companyid=company_id).first()

            if not supplier and supplier_id and int(supplier_id) > 0:
                other_supp = Supplier.objects.filter(supplierid=supplier_id).first()
                if other_supp:
                    supp_q = Q(companyid=company_id)
                    filter_q = Q(supplierphonenumber=other_supp.supplierphonenumber)
                    if other_supp.suppliergst:
                        filter_q |= Q(suppliergst=other_supp.suppliergst)
                    if other_supp.suppliername:
                        filter_q |= Q(suppliername__iexact=other_supp.suppliername)
                    supplier = Supplier.objects.filter(supp_q & filter_q).first() or other_supp

        if not supplier and supp_user:
            supplier = Supplier.objects.filter(supplierphonenumber=supp_user.supplieruserphone).first()

        # 3. Collect all supplier IDs belonging to this supplier identity
        matching_supplier_ids = []
        if supplier:
            matching_supplier_ids.append(supplier.supplierid)
            if supplier.supplierphonenumber:
                matching_supplier_ids.extend(
                    Supplier.objects.filter(supplierphonenumber=supplier.supplierphonenumber).values_list('supplierid', flat=True)
                )
            if supplier.suppliergst:
                matching_supplier_ids.extend(
                    Supplier.objects.filter(suppliergst=supplier.suppliergst).values_list('supplierid', flat=True)
                )
            if supplier.suppliername:
                matching_supplier_ids.extend(
                    Supplier.objects.filter(suppliername=supplier.suppliername).values_list('supplierid', flat=True)
                )

        if supp_user:
            matching_supplier_ids.extend(
                Supplier.objects.filter(supplierphonenumber=supp_user.supplieruserphone).values_list('supplierid', flat=True)
            )
            if getattr(supp_user, 'supplierusergst', None):
                matching_supplier_ids.extend(
                    Supplier.objects.filter(suppliergst=supp_user.supplierusergst).values_list('supplierid', flat=True)
                )
            if getattr(supp_user, 'supplierusergstnumber', None):
                matching_supplier_ids.extend(
                    Supplier.objects.filter(suppliergst=supp_user.supplierusergstnumber).values_list('supplierid', flat=True)
                )

        matching_supplier_ids = list(set(matching_supplier_ids))

        # 4. Fetch active products assigned to this supplier
        # Priority 1: company-specific products for this supplier
        queryset = SupplierProduct.objects.filter(
            supplier_id__in=matching_supplier_ids,
            company_id=company_id,
            is_active=True
        ).select_related('product', 'product__productcategoryid', 'product__productunitid')

        # Priority 2: if no company-specific products, load all active products across this supplier's identity
        if not queryset.exists():
            queryset = SupplierProduct.objects.filter(
                supplier_id__in=matching_supplier_ids,
                is_active=True
            ).select_related('product', 'product__productcategoryid', 'product__productunitid')

        data = []
        seen_pids = set()
        for sp in queryset:
            pid = sp.product.productid
            if pid in seen_pids:
                continue
            seen_pids.add(pid)

            resolved = _resolve_sp_fields(sp, request)

            data.append({
                'id': sp.id,
                'supplier_product_id': sp.id,
                'supplierproductid': sp.id,
                'product_id': pid,
                'productid': pid,
                'supplier_id': supplier.supplierid if supplier else sp.supplier_id,
                'supplierid': supplier.supplierid if supplier else sp.supplier_id,
                'company_id': company_id or sp.company_id,
                'companyid': company_id or sp.company_id,
                'product_name': resolved['name'],
                'product_price': 0.0,
                'supplier_price': 0.0,
                'is_active': sp.is_active,
                'category_name': resolved['category_name'],
                'unit': resolved['unit_name'],
                'productphotourl': resolved['photourl'],
            })

        # Fallback for executives/managers if no products found at all
        if not data and role in ('executive', 'manager') and company_id:
            company_products = Products.objects.filter(
                companyid=company_id
            ).select_related('productcategoryid', 'productunitid')
            for p in company_products:
                cat_name, unit_name = _get_product_taxonomy(p)
                data.append({
                    'id': None,
                    'supplier_product_id': None,
                    'supplierproductid': None,
                    'product_id': p.productid,
                    'productid': p.productid,
                    'supplier_id': supplier.supplierid if supplier else None,
                    'supplierid': supplier.supplierid if supplier else None,
                    'company_id': company_id,
                    'companyid': company_id,
                    'product_name': p.productname,
                    'product_price': float(p.productprice or 0),
                    'supplier_price': float(p.productprice or 0),
                    'is_active': True,
                    'category_name': cat_name,
                    'unit': unit_name,
                })

        return Response(data, status=status.HTTP_200_OK)
    except Supplier.DoesNotExist:
        return Response({'error': 'Supplier not found.'}, status=status.HTTP_404_NOT_FOUND)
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
    try:
        if request.user.role == 'company':
            supplier = Supplier.objects.filter(
                supplierid=supplier_id,
                companyid_id=request.user.company_id,
            ).first()
            if not supplier:
                return Response({'error': 'Not authorized for this supplier.'}, status=status.HTTP_403_FORBIDDEN)
        elif request.user.role == 'supplier':
            supp_user_obj = Supplieruser.objects.filter(supplieruserid=request.user.supplier_user_id).first()
            if not supp_user_obj:
                return Response({'error': 'Supplier account not found.'}, status=status.HTTP_404_NOT_FOUND)
            supplier = Supplier.objects.filter(supplierid=supplier_id).first()
            if not supplier:
                return Response({'error': 'Supplier not found.'}, status=status.HTTP_404_NOT_FOUND)
            phone_ok = supp_user_obj.supplieruserphone and supplier.supplierphonenumber == supp_user_obj.supplieruserphone
            gst_ok = getattr(supp_user_obj, 'supplierusergst', None) and supplier.suppliergst == supp_user_obj.supplierusergst
            gst_ok2 = getattr(supp_user_obj, 'supplierusergstnumber', None) and supplier.suppliergst == supp_user_obj.supplierusergstnumber
            name_ok = supp_user_obj.supplierusername and supplier.suppliername.lower() == supp_user_obj.supplierusername.lower()
            if not (phone_ok or gst_ok or gst_ok2 or name_ok):
                return Response({'error': 'Not authorized for this supplier.'}, status=status.HTTP_403_FORBIDDEN)
        elif request.user.role == 'admin':
            supplier = Supplier.objects.get(supplierid=supplier_id)
        else:
            return Response({'error': 'Only the owning company or supplier can manage supplier products.'}, status=status.HTTP_403_FORBIDDEN)
        company = supplier.companyid
        product_ids = request.data.get('product_ids', [])

        with transaction.atomic():
            # First, deactivate all existing
            SupplierProduct.objects.filter(supplier=supplier).update(is_active=False)

            # Then, activate or create the requested ones
            for pid in product_ids:
                try:
                    product = Products.objects.get(productid=pid, companyid=company)
                    sp, created = SupplierProduct.objects.get_or_create(
                        supplier=supplier,
                        product=product,
                        company=company,
                        defaults={'is_active': True}
                    )
                    if not created:
                        sp.is_active = True
                        sp.save()
                except Products.DoesNotExist:
                    pass

        return Response({'success': True, 'message': 'Supplier products updated successfully'}, status=status.HTTP_200_OK)
    except Supplier.DoesNotExist:
        return Response({'error': 'Supplier not found.'}, status=status.HTTP_404_NOT_FOUND)


@api_view(['GET'])
def get_product_suppliers(request, product_id):
    """Return all suppliers associated with / supplying a specific product."""
    try:
        from products.models import SupplierProduct, Supplier
        product = Products.objects.filter(productid=product_id).first()
        if not product:
            return Response({'success': False, 'error': 'Product not found.', 'suppliers': []}, status=status.HTTP_404_NOT_FOUND)
        if request.user.role == 'company':
            if product.companyid_id != request.user.company_id:
                return Response({'error': 'Not authorized for this product.'}, status=status.HTTP_403_FORBIDDEN)
            supplier_products = SupplierProduct.objects.filter(
                product_id=product_id,
                company_id=request.user.company_id,
                is_active=True,
            ).select_related('supplier')
        elif request.user.role == 'admin':
            supplier_products = SupplierProduct.objects.filter(
                product_id=product_id,
                is_active=True,
            ).select_related('supplier')
        else:
            return Response({'error': 'Not authorized to view product suppliers.'}, status=status.HTTP_403_FORBIDDEN)
        suppliers_data = []
        seen_ids = set()
        for sp in supplier_products:
            if sp.supplier and sp.supplier.supplierid not in seen_ids:
                s = sp.supplier
                seen_ids.add(s.supplierid)
                suppliers_data.append({
                    'id': s.supplierid,
                    'name': s.suppliername,
                    'phone': s.supplierphonenumber or '',
                    'address': s.supplieraddress or '',
                    'email': s.supplieremail or '',
                    'gst_number': s.suppliergst or '',
                    'price': float(sp.supplier_price) if sp.supplier_price is not None else None,
                    'is_active': sp.is_active,
                    'is_connected': s.isconnected,
                    'location_coordinates': s.location_coordinates or '',
                })
        return Response({'success': True, 'suppliers': suppliers_data}, status=status.HTTP_200_OK)
    except Exception as e:
        return Response({'success': False, 'error': str(e), 'suppliers': []}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


def _get_supplier_user_for_request(request):
    role = getattr(request.user, 'role', None)
    if role == 'supplier':
        return Supplieruser.objects.filter(supplieruserid=request.user.supplier_user_id).first()
    if role == 'admin':
        su_id = request.GET.get('supplier_user_id') or request.data.get('supplier_user_id')
        if su_id:
            return Supplieruser.objects.filter(supplieruserid=su_id).first()
    return None


@api_view(['GET'])
def supplier_global_products(request):
    """Search global canonical Products pool so a supplier can adopt & customize existing items."""
    if getattr(request.user, 'role', None) not in {'supplier', 'admin'}:
        return Response({'error': 'Not authorized.'}, status=status.HTTP_403_FORBIDDEN)
    su = _get_supplier_user_for_request(request)
    q = (request.GET.get('q') or request.GET.get('search') or '').strip()

    my_product_ids = set()
    if su:
        my_product_ids = set(
            SupplierProduct.objects.filter(
                supplier_user=su,
                company__isnull=True,
                is_active=True,
            ).values_list('product_id', flat=True)
        )

    qs = Products.objects.select_related('productcategoryid', 'productunitid').order_by('productid')
    if q:
        qs = qs.filter(
            Q(productname__icontains=q)
            | Q(productcategoryid__productcategoryname__icontains=q)
            | Q(productunitid__productunitname__icontains=q)
        )

    # Deduplicate canonical global entries by normalized name while preferring entries with photos
    best_by_name = {}
    for p in qs[:200]:
        key = (p.productname or '').strip().lower()
        if not key:
            continue
        existing = best_by_name.get(key)
        has_img = bool(p.productphotopath)
        if existing is None or (has_img and not bool(existing.productphotopath)):
            best_by_name[key] = p

    items = []
    for p in list(best_by_name.values())[:60]:
        cat_name, unit_name = _get_product_taxonomy(p)
        photos = build_product_photo_urls(str(p.productphotopath or ''), request)
        items.append({
            'productid': p.productid,
            'productname': p.productname,
            'categoryid': p.productcategoryid_id,
            'categoryname': cat_name,
            'unitid': p.productunitid_id,
            'unitname': unit_name,
            'productphotourl': photos,
            'already_in_my_catalog': p.productid in my_product_ids,
        })
    return Response({'products': items}, status=status.HTTP_200_OK)


@api_view(['GET'])
def supplier_my_products(request):
    """Return the logged-in supplier's master catalog items (resolved with custom_* overrides)."""
    if getattr(request.user, 'role', None) not in {'supplier', 'admin'}:
        return Response({'error': 'Not authorized.'}, status=status.HTTP_403_FORBIDDEN)
    su = _get_supplier_user_for_request(request)
    if not su:
        return Response({'error': 'Supplier account not found.'}, status=status.HTTP_404_NOT_FOUND)

    sps = SupplierProduct.objects.filter(
        supplier_user=su,
        company__isnull=True,
        is_active=True,
    ).select_related(
        'product', 'product__productcategoryid', 'product__productunitid',
        'custom_category', 'custom_unit',
    ).order_by('-id')

    result = []
    for sp in sps:
        resolved = _resolve_sp_fields(sp, request)
        result.append({
            'id': sp.id,
            'supplier_product_id': sp.id,
            'productid': sp.product_id,
            'productname': resolved['name'],
            'categoryid': resolved['category_id'],
            'categoryname': resolved['category_name'],
            'unitid': resolved['unit_id'],
            'unitname': resolved['unit_name'],
            'productphotourl': resolved['photourl'],
            'is_customized': resolved['is_customized'],
            'created_at': sp.created_at.isoformat() if sp.created_at else None,
        })
    return Response({'products': result, 'total': len(result)}, status=status.HTTP_200_OK)


@api_view(['POST'])
@parser_classes([MultiPartParser, FormParser, JSONParser])
def supplier_add_my_product(request):
    """Add an existing global product (with supplier-only overrides) OR create one new global product."""
    if getattr(request.user, 'role', None) not in {'supplier', 'admin'}:
        return Response({'error': 'Not authorized.'}, status=status.HTTP_403_FORBIDDEN)
    su = _get_supplier_user_for_request(request)
    if not su:
        return Response({'error': 'Supplier account not found.'}, status=status.HTTP_404_NOT_FOUND)

    data = request.data
    existing_product_id = data.get('existing_product_id') or data.get('productid') or data.get('product_id')
    name = (data.get('productname') or data.get('product_name') or data.get('name') or '').strip()
    cat_obj, unit_obj = _resolve_taxonomy_ids(data)
    has_upload_or_retained = bool(
        request.FILES.getlist('productphotopath')
        or request.FILES.getlist('photos')
        or request.FILES.getlist('image')
        or ('retained_images' in data)
    )

    with transaction.atomic():
        if existing_product_id:
            try:
                prod = Products.objects.select_related('productcategoryid', 'productunitid').get(
                    productid=int(existing_product_id)
                )
            except (Products.DoesNotExist, TypeError, ValueError):
                return Response({'error': 'Selected global product not found.'}, status=status.HTTP_404_NOT_FOUND)

            sp = SupplierProduct.objects.filter(
                supplier_user=su,
                company__isnull=True,
                product=prod,
            ).first()
            if not sp:
                sp = SupplierProduct(
                    supplier_user=su,
                    company=None,
                    supplier=su.supplierid,
                    product=prod,
                    is_active=True,
                )
            else:
                sp.is_active = True

            if name and name != prod.productname:
                sp.custom_name = name[:150]
            elif name == prod.productname:
                sp.custom_name = None

            if cat_obj:
                sp.custom_category = cat_obj if cat_obj.productcategoryid != prod.productcategoryid_id else None
            if unit_obj:
                sp.custom_unit = unit_obj if unit_obj.productunitid != prod.productunitid_id else None
            if has_upload_or_retained:
                saved_photo = _save_uploaded_product_photos(request)
                sp.custom_photopath = saved_photo or None
            sp.save()
        else:
            if not name:
                return Response({'error': 'Product name is required.'}, status=status.HTTP_400_BAD_REQUEST)

            # Reuse exact canonical match in Products if identical name + category + unit already exists
            dup_qs = Products.objects.filter(productname__iexact=name)
            if cat_obj:
                dup_qs = dup_qs.filter(productcategoryid=cat_obj)
            if unit_obj:
                dup_qs = dup_qs.filter(productunitid=unit_obj)
            prod = dup_qs.first()

            if prod is None:
                photo_str = _save_uploaded_product_photos(request) if has_upload_or_retained else ''
                prod = Products.objects.create(
                    productname=name[:150],
                    productcategoryid=cat_obj,
                    productunitid=unit_obj,
                    productprice=0,
                    productphotopath=photo_str or None,
                    dateadded=date.today(),
                    addtype='Supplier',
                )
                custom_photo = None
            else:
                custom_photo = _save_uploaded_product_photos(request) if has_upload_or_retained else None

            sp = SupplierProduct.objects.filter(
                supplier_user=su,
                company__isnull=True,
                product=prod,
            ).first()
            if not sp:
                sp = SupplierProduct.objects.create(
                    supplier_user=su,
                    company=None,
                    supplier=su.supplierid,
                    product=prod,
                    custom_photopath=custom_photo or None,
                    is_active=True,
                )
            else:
                sp.is_active = True
                if custom_photo:
                    sp.custom_photopath = custom_photo
                sp.save()

    resolved = _resolve_sp_fields(sp, request)
    return Response({
        'id': sp.id,
        'supplier_product_id': sp.id,
        'productid': sp.product_id,
        'productname': resolved['name'],
        'categoryid': resolved['category_id'],
        'categoryname': resolved['category_name'],
        'unitid': resolved['unit_id'],
        'unitname': resolved['unit_name'],
        'productphotourl': resolved['photourl'],
        'is_customized': resolved['is_customized'],
    }, status=status.HTTP_201_CREATED)


@api_view(['PATCH', 'POST', 'DELETE'])
@parser_classes([MultiPartParser, FormParser, JSONParser])
def supplier_update_delete_my_product(request, sp_id):
    """Update supplier-only overrides or remove a product from supplier catalog."""
    if getattr(request.user, 'role', None) not in {'supplier', 'admin'}:
        return Response({'error': 'Not authorized.'}, status=status.HTTP_403_FORBIDDEN)
    su = _get_supplier_user_for_request(request)
    if not su:
        return Response({'error': 'Supplier account not found.'}, status=status.HTTP_404_NOT_FOUND)

    sp = SupplierProduct.objects.select_related('product').filter(
        id=sp_id,
        supplier_user=su,
        company__isnull=True,
    ).first()
    if not sp:
        return Response({'error': 'Supplier product not found.'}, status=status.HTTP_404_NOT_FOUND)

    if request.method == 'DELETE':
        sp.is_active = False
        sp.save(update_fields=['is_active'])
        return Response({'success': True}, status=status.HTTP_200_OK)

    data = request.data
    prod = sp.product
    if 'productname' in data or 'product_name' in data or 'name' in data:
        new_name = (data.get('productname') or data.get('product_name') or data.get('name') or '').strip()
        if new_name:
            sp.custom_name = new_name[:150] if new_name != prod.productname else None

    cat_obj, unit_obj = _resolve_taxonomy_ids(data)
    if cat_obj:
        sp.custom_category = cat_obj if cat_obj.productcategoryid != prod.productcategoryid_id else None
    if unit_obj:
        sp.custom_unit = unit_obj if unit_obj.productunitid != prod.productunitid_id else None

    has_photo_change = bool(
        request.FILES.getlist('productphotopath')
        or request.FILES.getlist('photos')
        or request.FILES.getlist('image')
        or ('retained_images' in data)
    )
    if has_photo_change:
        sp.custom_photopath = _save_uploaded_product_photos(request) or None

    sp.save()
    resolved = _resolve_sp_fields(sp, request)
    return Response({
        'id': sp.id,
        'supplier_product_id': sp.id,
        'productid': sp.product_id,
        'productname': resolved['name'],
        'categoryid': resolved['category_id'],
        'categoryname': resolved['category_name'],
        'unitid': resolved['unit_id'],
        'unitname': resolved['unit_name'],
        'productphotourl': resolved['photourl'],
        'is_customized': resolved['is_customized'],
    }, status=status.HTTP_200_OK)


def _resolve_supplier_user_and_local_suppliers(company_id, identifier):
    """Resolve a Supplieruser and all matching local Supplier records in a company."""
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


@api_view(['GET'])
def get_supplier_catalog_for_import(request, supplier_id):
    """Return a connected/accepted supplier's full catalog + already_imported state for a company."""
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

    imported_pids = set(
        SupplierProduct.objects.filter(
            company_id=company_id,
            is_active=True,
        ).filter(
            Q(supplier__in=matched_local_qs) | (Q(supplier_user=su) if su else Q(pk__in=[]))
        ).values_list('product_id', flat=True)
    )

    if su:
        master_qs = SupplierProduct.objects.filter(
            supplier_user=su,
            company__isnull=True,
            is_active=True,
        ).select_related(
            'product', 'product__productcategoryid', 'product__productunitid',
            'custom_category', 'custom_unit',
        ).order_by('-id')
    else:
        master_qs = SupplierProduct.objects.filter(
            supplier__in=matched_local_qs,
            is_active=True,
        ).select_related(
            'product', 'product__productcategoryid', 'product__productunitid',
            'custom_category', 'custom_unit',
        ).order_by('-id')

    products_data = []
    seen_pids = set()
    for sp in master_qs:
        if sp.product_id in seen_pids:
            continue
        seen_pids.add(sp.product_id)
        resolved = _resolve_sp_fields(sp, request)
        products_data.append({
            'id': sp.id,
            'productid': sp.product_id,
            'productname': resolved['name'],
            'categoryid': resolved['category_id'],
            'categoryname': resolved['category_name'],
            'unitid': resolved['unit_id'],
            'unitname': resolved['unit_name'],
            'productphotourl': resolved['photourl'],
            'already_imported': sp.product_id in imported_pids,
        })

    first_local = matched_local_qs.first()
    supplier_info = {
        'supplier_user_id': su.supplieruserid if su else None,
        'supplier_id': first_local.supplierid if first_local else (su.supplierid_id if su else None),
        'name': (su.suppliername if su and su.suppliername else None) or (first_local.suppliername if first_local else 'Supplier'),
        'phone': (su.supplieruserphone if su else None) or (first_local.supplierphonenumber if first_local else '') or '',
        'email': (su.supplieruseremail if su else None) or (first_local.supplieremail if first_local else '') or '',
        'address': (su.supplieruseraddress if su else None) or (first_local.supplieraddress if first_local else '') or '',
        'gst_number': (su.supplierusergstnumber if su else None) or (first_local.suppliergst if first_local else '') or '',
        'supplierlogourl': build_supplier_logo_url(su, request) if su else None,
        'is_connected': any(s.isconnected == 1 for s in matched_local_qs),
        'total_products': len(products_data),
        'imported_count': len(imported_pids),
    }

    return Response({
        'supplier': supplier_info,
        'products': products_data,
    }, status=status.HTTP_200_OK)


@api_view(['POST'])
def import_supplier_products(request, supplier_id):
    """Import checked products from a connected supplier into `supplier_product` for this company."""
    if getattr(request.user, 'role', None) != 'company':
        return Response({'error': 'Only a company account can import supplier products.'}, status=status.HTTP_403_FORBIDDEN)

    company = Company.objects.filter(companyid=request.user.company_id).first()
    if not company:
        return Response({'error': 'Company not found.'}, status=status.HTTP_404_NOT_FOUND)

    su, matched_local_qs = _resolve_supplier_user_and_local_suppliers(company.companyid, supplier_id)
    local_supplier = matched_local_qs.first()
    if not local_supplier and su:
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
    if not local_supplier:
        return Response({'error': 'Supplier not connected to this company.'}, status=status.HTTP_404_NOT_FOUND)

    raw_ids = request.data.get('product_ids', [])
    product_ids = []
    for x in raw_ids:
        try:
            product_ids.append(int(x))
        except (TypeError, ValueError):
            pass

    master_by_pid = {}
    if su:
        for m in SupplierProduct.objects.filter(
            supplier_user=su,
            company__isnull=True,
            is_active=True,
            product_id__in=product_ids,
        ):
            master_by_pid[m.product_id] = m

    with transaction.atomic():
        if local_supplier.isconnected != 1:
            local_supplier.isconnected = 1
            local_supplier.save(update_fields=['isconnected'])

        # Deactivate items previously imported from this supplier, then activate checked ones
        base_filter = Q(company=company) & (
            Q(supplier=local_supplier) | (Q(supplier_user=su) if su else Q(pk__in=[]))
        )
        SupplierProduct.objects.filter(base_filter).update(is_active=False)

        imported_count = 0
        for pid in product_ids:
            prod = Products.objects.filter(productid=pid).first()
            if not prod:
                continue
            master = master_by_pid.get(pid)
            sp = SupplierProduct.objects.filter(
                company=company,
                supplier=local_supplier,
                product=prod,
            ).first()
            if not sp:
                sp = SupplierProduct(
                    company=company,
                    supplier=local_supplier,
                    supplier_user=su,
                    product=prod,
                )
            else:
                sp.supplier_user = su
            sp.is_active = True
            if master:
                sp.custom_name = master.custom_name
                sp.custom_category = master.custom_category
                sp.custom_unit = master.custom_unit
                sp.custom_photopath = master.custom_photopath
            sp.save()
            imported_count += 1

    return Response({
        'success': True,
        'imported_count': imported_count,
        'supplier_id': local_supplier.supplierid,
    }, status=status.HTTP_200_OK)


@api_view(['POST'])
def disconnect_supplier(request, supplier_id):
    """Disconnect a supplier from the company and remove all products imported from them."""
    if getattr(request.user, 'role', None) != 'company':
        return Response({'error': 'Only a company account can disconnect suppliers.'}, status=status.HTTP_403_FORBIDDEN)

    company = Company.objects.filter(companyid=request.user.company_id).first()
    if not company:
        return Response({'error': 'Company not found.'}, status=status.HTTP_404_NOT_FOUND)

    su, matched_local_qs = _resolve_supplier_user_and_local_suppliers(company.companyid, supplier_id)
    if not su and not matched_local_qs.exists():
        return Response({'error': 'Supplier not found.'}, status=status.HTTP_404_NOT_FOUND)

    with transaction.atomic():
        sp_filter = Q(company=company) & (
            Q(supplier__in=matched_local_qs) | (Q(supplier_user=su) if su else Q(pk__in=[]))
        )
        removed_count, _ = SupplierProduct.objects.filter(sp_filter).delete()
        matched_local_qs.update(isconnected=0)

        if su:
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
