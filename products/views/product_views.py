import uuid
from datetime import datetime, date

from django.db.models import Q
from django.core.files.storage import default_storage
from rest_framework import viewsets, status
from rest_framework.permissions import BasePermission, SAFE_METHODS
from rest_framework.response import Response

from ..models import Products, Productcategory, Productunit, Users, SupplierProduct, Company
from ..serializers import ProductSerializer, ProductCategorySerializer, ProductUnitSerializer
from .supplier_product_views import _resolve_sp_fields


class ProductOwnerPermission(BasePermission):
    def has_permission(self, request, view):
        if request.method in SAFE_METHODS:
            return True
        return getattr(request.user, 'role', None) in {'admin', 'company'}

    def has_object_permission(self, request, view, obj):
        if request.method in SAFE_METHODS or request.user.role == 'admin':
            return True
        return request.user.role == 'company' and obj.companyid_id == request.user.company_id


class ReadOnlyOrAdminPermission(BasePermission):
    def has_permission(self, request, view):
        return request.method in SAFE_METHODS or getattr(request.user, 'role', None) == 'admin'


class ProductViewSet(viewsets.ModelViewSet):
    queryset = Products.objects.all()
    serializer_class = ProductSerializer
    permission_classes = [ProductOwnerPermission]

    def get_queryset(self):
        queryset = super().get_queryset()
        role = getattr(self.request.user, 'role', None)
        if role == 'company':
            if not self.request.user.company_id:
                return queryset.none()
            requested_company_id = self.request.query_params.get('companyid')
            requested_user_id = self.request.query_params.get('userid')
            if requested_company_id and requested_company_id != str(self.request.user.company_id):
                return queryset.none()
            if requested_user_id and requested_user_id != str(self.request.user.user_id):
                return queryset.none()
            return queryset.filter(companyid_id=self.request.user.company_id)
        if role == 'enduser':
            company_id = self.request.query_params.get('companyid') or self.request.query_params.get('company_id')
            try:
                company_id = int(company_id)
            except (TypeError, ValueError):
                return queryset.none()
            return queryset.filter(companyid_id=company_id)
        if role != 'admin':
            return queryset.none()
        company_id = self.request.query_params.get('companyid')
        user_id = self.request.query_params.get('userid')
        if company_id:
            queryset = queryset.filter(companyid=company_id)
        elif user_id:
            try:
                user_obj = Users.objects.get(userid=user_id)
                if user_obj.companyid:
                    queryset = queryset.filter(Q(companyid=user_obj.companyid) | Q(userid=user_obj))
                else:
                    queryset = queryset.filter(userid=user_obj)
            except Users.DoesNotExist:
                queryset = queryset.filter(userid=user_id)
        return queryset

    def get_serializer_context(self):
        return {'request': self.request}

    def list(self, request, *args, **kwargs):
        queryset = self.filter_queryset(self.get_queryset())
        serializer = self.get_serializer(queryset, many=True)
        items = list(serializer.data)
        seen_pids = {item.get('productid') for item in items if item.get('productid') is not None}

        role = getattr(request.user, 'role', None)
        company_id = None
        if role == 'company':
            company_id = request.user.company_id
        elif role == 'enduser':
            raw_cid = request.query_params.get('companyid') or request.query_params.get('company_id')
            try:
                company_id = int(raw_cid)
            except (TypeError, ValueError):
                company_id = None
        elif role == 'admin':
            raw_cid = request.query_params.get('companyid')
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
            imported_sps = SupplierProduct.objects.filter(
                company_id=company_id,
                is_active=True,
            ).select_related(
                'product', 'product__productcategoryid', 'product__productunitid',
                'custom_category', 'custom_unit',
            ).order_by('-id')
            for sp in imported_sps:
                pid = sp.product_id
                if pid in seen_pids:
                    continue
                seen_pids.add(pid)
                resolved = _resolve_sp_fields(sp, request)
                items.append({
                    'productid': pid,
                    'productname': resolved['name'],
                    'productprice': '0.00',
                    'productphotopath': resolved['photopath'] or None,
                    'productphotourl': resolved['photourl'],
                    'dateadded': str(sp.product.dateadded) if sp.product.dateadded else None,
                    'userid': owner_user_id,
                    'companyid': company_id,
                    'companyname': comp_obj.companyname if comp_obj else '',
                    'categoryname': resolved['category_name'],
                    'unitname': resolved['unit_name'],
                    'productcategoryid': resolved['category_id'],
                    'productunitid': resolved['unit_id'],
                    'createdat': sp.created_at.isoformat() if sp.created_at else None,
                    'addtype': 'Supplier',
                })

        return Response(items)

    def _handle_image_uploads(self, request, existing_images_str=''):
        files = request.FILES.getlist('productphotopath')
        retained_images = request.data.get('retained_images', '')

        saved_paths = []
        if retained_images:
            saved_paths.extend([img.strip() for img in retained_images.split(',') if img.strip()])

        for f in files:
            # Generate a unique filename to avoid overwrites
            filename = f"scaled_{uuid.uuid4().hex}_{f.name}"
            # Save file to media root
            file_name = default_storage.save(filename, f)
            saved_paths.append(file_name)

        return ','.join(saved_paths)

    def create(self, request, *args, **kwargs):
        if request.user.role == 'company' and not request.user.company_id:
            return Response({'error': 'Company account has no company.'}, status=status.HTTP_403_FORBIDDEN)
        data = request.data.dict() if hasattr(request.data, 'dict') else dict(request.data)
        if 'productphotopath' in request.FILES:
            data['productphotopath'] = self._handle_image_uploads(request)
        data['addtype'] = 'Single'   # mark as single add
        if 'productprice' not in data or str(data.get('productprice', '')).strip() == '':
            data['productprice'] = '0'

        if request.user.role == 'company':
            data['userid'] = request.user.user_id
            data['companyid'] = request.user.company_id

        serializer = self.get_serializer(data=data)
        serializer.is_valid(raise_exception=True)
        self.perform_create(serializer)
        headers = self.get_success_headers(serializer.data)
        return Response(serializer.data, status=status.HTTP_201_CREATED, headers=headers)

    def update(self, request, *args, **kwargs):
        partial = kwargs.pop('partial', False)
        instance = self.get_object()
        data = request.data.dict() if hasattr(request.data, 'dict') else dict(request.data)

        if 'productphotopath' in request.FILES or 'retained_images' in request.data:
            data['productphotopath'] = self._handle_image_uploads(request, str(instance.productphotopath or ''))

        serializer = self.get_serializer(instance, data=data, partial=partial)
        serializer.is_valid(raise_exception=True)
        self.perform_update(serializer)
        return Response(serializer.data)


class ProductCategoryViewSet(viewsets.ModelViewSet):
    queryset = Productcategory.objects.all()
    serializer_class = ProductCategorySerializer
    permission_classes = [ReadOnlyOrAdminPermission]


class ProductUnitViewSet(viewsets.ModelViewSet):
    queryset = Productunit.objects.all()
    serializer_class = ProductUnitSerializer
    permission_classes = [ReadOnlyOrAdminPermission]
