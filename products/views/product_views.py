import uuid

from django.db.models import Q
from django.core.files.storage import default_storage
from rest_framework import viewsets, status
from rest_framework.decorators import api_view
from rest_framework.permissions import BasePermission, SAFE_METHODS
from rest_framework.response import Response

from ..models import (
    Products, Productcategory, ProductSubCategory, Productunit,
    Users, Company, CustomerProduct, SupplierCatalogProduct,
)
from ..serializers import (
    ProductSerializer, ProductCategorySerializer,
    ProductSubCategorySerializer, ProductUnitSerializer,
    build_product_photo_urls,
)


class GlobalPoolAdminOnlyPermission(BasePermission):
    """Only Admin can write directly to the Global Product Pool (`products`).
    Companies must import products from connected Suppliers via `CustomerProduct`.
    """

    def has_permission(self, request, view):
        if request.method in SAFE_METHODS:
            return True
        return getattr(request.user, 'role', None) == 'admin'

    def has_object_permission(self, request, view, obj):
        if request.method in SAFE_METHODS:
            return True
        return getattr(request.user, 'role', None) == 'admin'


class ReadOnlyOrAdminPermission(BasePermission):
    def has_permission(self, request, view):
        return request.method in SAFE_METHODS or getattr(request.user, 'role', None) == 'admin'


class SubCategoryPermission(BasePermission):
    def has_permission(self, request, view):
        if request.method in SAFE_METHODS:
            return True
        return getattr(request.user, 'role', None) in {'admin', 'supplier'}


def _serialize_customer_product(cp, owner_user_id, comp_obj, request=None):
    sp = cp.supplier_product
    su = sp.supplier_user
    main_cat = sp.main_category
    sub_cat = sp.sub_category
    unit_obj = sp.unit
    raw_photo = (sp.productphotopath or '').strip()
    photo_urls = build_product_photo_urls(raw_photo, request)

    main_name = main_cat.productcategoryname if main_cat else ''
    sub_name = sub_cat.subcategoryname if sub_cat else ''

    return {
        'id': cp.customer_product_id,
        'customer_product_id': cp.customer_product_id,
        'productid': cp.customer_product_id,
        'supplier_product_id': sp.supplier_product_id,
        'customer_supplier_map_id': cp.customer_supplier_map_id,
        'map_id': cp.customer_supplier_map_id,
        'global_product_id': sp.reference_table_id if sp.reference_table_name == 'global_product' else None,
        'reference_table_name': sp.reference_table_name,
        'reference_table_id': sp.reference_table_id,
        'productname': sp.supplier_product_name,
        'productprice': '0.00',
        'productphotopath': raw_photo or None,
        'productphotourl': photo_urls,
        'dateadded': None,
        'userid': owner_user_id,
        'companyid': comp_obj.companyid if comp_obj else cp.customer_supplier_map.customer_id,
        'companyname': comp_obj.companyname if comp_obj else '',
        'supplier_id': sp.supplier_user_id,
        'supplier_name': (su.suppliername or su.supplierusername or 'Supplier') if su else 'Supplier',
        'categoryname': main_name,
        'main_category_id': sp.main_category_id,
        'main_category_name': main_name,
        'sub_category_id': sp.sub_category_id,
        'sub_category_name': sub_name,
        'unitname': unit_obj.productunitname if unit_obj else '',
        'productcategoryid': sp.main_category_id,
        'subcategoryid': sp.sub_category_id,
        'productunitid': sp.unit_id,
        'createdat': cp.created_at.isoformat() if cp.created_at else None,
        'addtype': 'Supplier',
    }


class ProductViewSet(viewsets.ModelViewSet):
    """
    Company / Store catalog view powered by Table 4 (`customer_product`) -> Table 3 (`customer_supplier_map`)
    -> Table 2 (`supplier_catalog_product`). Companies can no longer create/edit standalone products directly.
    """
    queryset = Products.objects.all()
    serializer_class = ProductSerializer
    permission_classes = [GlobalPoolAdminOnlyPermission]

    def get_queryset(self):
        queryset = super().get_queryset()
        role = getattr(self.request.user, 'role', None)
        if role == 'admin':
            return queryset.select_related('productcategoryid', 'subcategory', 'productunitid')
        return queryset.none()

    def get_serializer_context(self):
        return {'request': self.request}

    def list(self, request, *args, **kwargs):
        role = getattr(request.user, 'role', None)
        company_id = None
        if role == 'company':
            company_id = request.user.company_id
        elif role == 'enduser':
            raw_cid = request.query_params.get('companyid') or request.query_params.get('company_id')
            try:
                company_id = int(raw_cid) if raw_cid else None
            except (TypeError, ValueError):
                company_id = None
        elif role == 'admin':
            raw_cid = request.query_params.get('companyid')
            try:
                company_id = int(raw_cid) if raw_cid else None
            except (TypeError, ValueError):
                company_id = None
        elif role in ('executive', 'manager'):
            raw_cid = request.query_params.get('companyid') or request.query_params.get('company_id')
            try:
                company_id = int(raw_cid) if raw_cid else None
            except (TypeError, ValueError):
                company_id = None

        if company_id:
            comp_obj = Company.objects.filter(companyid=company_id).first()
            comp_user = Users.objects.filter(companyid_id=company_id).order_by('userid').first()
            owner_user_id = (
                request.user.user_id
                if role == 'company'
                else (comp_user.userid if comp_user else None)
            )
            cps = (
                CustomerProduct.objects
                .filter(
                    customer_supplier_map__customer_id=company_id,
                    customer_supplier_map__status='accepted',
                    is_active=True,
                    supplier_product__is_active=True,
                )
                .select_related(
                    'customer_supplier_map',
                    'supplier_product',
                    'supplier_product__supplier_user',
                    'supplier_product__main_category',
                    'supplier_product__sub_category',
                    'supplier_product__unit',
                )
                .order_by('-customer_product_id')
            )
            items = [
                _serialize_customer_product(cp, owner_user_id, comp_obj, request)
                for cp in cps
            ]
            return Response(items)

        # Admin without companyid: return Global Product Pool
        if role == 'admin':
            queryset = self.filter_queryset(self.get_queryset())
            serializer = self.get_serializer(queryset, many=True)
            return Response(list(serializer.data))

        return Response([])

    def _handle_image_uploads(self, request, existing_images_str=''):
        files = request.FILES.getlist('productphotopath')
        retained_images = request.data.get('retained_images', '')
        saved_paths = []
        if retained_images:
            saved_paths.extend([img.strip() for img in retained_images.split(',') if img.strip()])
        for f in files:
            filename = f"scaled_{uuid.uuid4().hex}_{f.name}"
            file_name = default_storage.save(filename, f)
            saved_paths.append(file_name)
        return ','.join(saved_paths)

    def create(self, request, *args, **kwargs):
        if getattr(request.user, 'role', None) == 'company':
            return Response(
                {'error': 'Companies cannot create standalone products. Import products from a connected supplier.'},
                status=status.HTTP_403_FORBIDDEN,
            )
        data = request.data.dict() if hasattr(request.data, 'dict') else dict(request.data)
        if 'productphotopath' in request.FILES:
            data['productphotopath'] = self._handle_image_uploads(request)
        data['addtype'] = 'Global'
        data['productprice'] = '0'
        serializer = self.get_serializer(data=data)
        serializer.is_valid(raise_exception=True)
        self.perform_create(serializer)
        headers = self.get_success_headers(serializer.data)
        return Response(serializer.data, status=status.HTTP_201_CREATED, headers=headers)

    def update(self, request, *args, **kwargs):
        if getattr(request.user, 'role', None) == 'company':
            return Response(
                {'error': 'Companies cannot edit products directly.'},
                status=status.HTTP_403_FORBIDDEN,
            )
        partial = kwargs.pop('partial', False)
        instance = self.get_object()
        data = request.data.dict() if hasattr(request.data, 'dict') else dict(request.data)
        if 'productphotopath' in request.FILES or 'retained_images' in request.data:
            data['productphotopath'] = self._handle_image_uploads(request, str(instance.productphotopath or ''))
        serializer = self.get_serializer(instance, data=data, partial=partial)
        serializer.is_valid(raise_exception=True)
        self.perform_update(serializer)
        return Response(serializer.data)


@api_view(['DELETE', 'POST'])
def company_remove_customer_product(request, cp_id):
    """Allow a company to remove/un-import one product from its CustomerProduct catalog."""
    role = getattr(request.user, 'role', None)
    if role not in {'company', 'admin'}:
        return Response({'error': 'Not authorized.'}, status=status.HTTP_403_FORBIDDEN)

    qs = CustomerProduct.objects.filter(customer_product_id=cp_id)
    if role == 'company':
        qs = qs.filter(customer_supplier_map__customer_id=request.user.company_id)

    cp = qs.first()
    if not cp:
        return Response({'error': 'Imported product not found.'}, status=status.HTTP_404_NOT_FOUND)

    cp.is_active = False
    cp.save(update_fields=['is_active'])
    return Response({'success': True, 'customer_product_id': cp.customer_product_id}, status=status.HTTP_200_OK)


class ProductCategoryViewSet(viewsets.ModelViewSet):
    queryset = Productcategory.objects.prefetch_related('subcategories').order_by('productcategoryid')
    serializer_class = ProductCategorySerializer
    permission_classes = [ReadOnlyOrAdminPermission]


class ProductSubCategoryViewSet(viewsets.ModelViewSet):
    queryset = ProductSubCategory.objects.select_related('main_category').order_by('subcategoryid')
    serializer_class = ProductSubCategorySerializer
    permission_classes = [SubCategoryPermission]

    def get_queryset(self):
        qs = super().get_queryset()
        main_id = self.request.query_params.get('main_category_id') or self.request.query_params.get('category_id')
        if main_id:
            try:
                qs = qs.filter(main_category_id=int(main_id))
            except (TypeError, ValueError):
                pass
        return qs


class ProductUnitViewSet(viewsets.ModelViewSet):
    queryset = Productunit.objects.all()
    serializer_class = ProductUnitSerializer
    permission_classes = [ReadOnlyOrAdminPermission]
