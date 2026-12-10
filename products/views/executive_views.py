import math

from rest_framework import status
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from ..models import (
    SupplierProduct,
    SupplierCatalogProduct,
    CustomerProduct,
    Company, Supplier, Supplieruser, SupplierBill,
    SupplierExecutive, SupplierManager, ExecutiveAllocation,
    SupplierOrder, SupplierOrderItem, Products, Users, ChatMessage,
)
from ..password_utils import hash_password, verify_and_upgrade_password
from ..api_auth import issue_access_token
from django.db.models import Q
from django.db import transaction
from drf_spectacular.utils import extend_schema, OpenApiParameter, OpenApiResponse, OpenApiTypes, inline_serializer
from rest_framework import serializers


# ─── GPS helpers ─────────────────────────────────────────────────────────────

def calculate_distance_meters(lat1, lon1, lat2, lon2):
    try:
        R = 6371000  # Earth's radius in meters
        dLat = math.radians(lat2 - lat1)
        dLon = math.radians(lon2 - lon1)
        a = (math.sin(dLat / 2) * math.sin(dLat / 2) +
             math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) *
             math.sin(dLon / 2) * math.sin(dLon / 2))
        c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
        return R * c
    except Exception:
        return None


def parse_lat_lng(location_str):
    if not location_str:
        return None, None
    try:
        parts = str(location_str).split(',')
        if len(parts) >= 2:
            lat = float(parts[0].strip())
            lng = float(parts[1].strip())
            return lat, lng
    except Exception:
        pass
    return None, None


# ─── Supplier Executive Endpoints ─────────────────────────────────────────────

@extend_schema(
    summary="Register Supplier Executive",
    description="Register a new field executive under a supplier manager. Requires manager role token.",
    request=inline_serializer(
        name="RegisterExecutiveRequest",
        fields={
            "manager_id": serializers.IntegerField(help_text="Manager ID who owns this executive"),
            "executive_name": serializers.CharField(help_text="Full name of the executive"),
            "executive_username": serializers.CharField(help_text="Login username"),
            "executive_password": serializers.CharField(help_text="Login password"),
            "executive_phone": serializers.CharField(required=False, help_text="Phone number"),
        }
    ),
    responses={
        201: OpenApiResponse(description="Executive registered — returns executive_id"),
        400: OpenApiResponse(description="Username taken or validation error"),
        403: OpenApiResponse(description="Not authorized"),
        404: OpenApiResponse(description="Manager not found"),
    },
    tags=["Supplier Executive"]
)
@api_view(['POST'])
def register_supplier_executive(request):
    data = request.data
    manager_id = data.get('manager_id')
    name = data.get('executive_name') or data.get('name')
    username = data.get('executive_username') or data.get('username')
    password = data.get('executive_password') or data.get('password')
    phone = data.get('executive_phone') or data.get('phone')

    if request.user.role != 'manager' or request.user.manager_id != manager_id:
        try:
            owns_manager = request.user.role == 'manager' and request.user.manager_id == int(manager_id)
        except (TypeError, ValueError):
            owns_manager = False
        if not owns_manager:
            return Response({'error': 'Not authorized to create executives for this manager.'}, status=status.HTTP_403_FORBIDDEN)

    try:
        manager = SupplierManager.objects.get(manager_id=manager_id)

        if SupplierExecutive.objects.filter(executive_username__iexact=username).exists():
            return Response({'error': 'Username already taken.'}, status=status.HTTP_400_BAD_REQUEST)

        exec_obj = SupplierExecutive.objects.create(
            manager=manager,
            supplier_user=manager.supplier_user,
            executive_name=name,
            executive_username=username,
            executive_password=hash_password(password),
            executive_phone=phone
        )
        return Response({'message': 'Executive registered successfully', 'executive_id': exec_obj.executiveid}, status=status.HTTP_201_CREATED)
    except SupplierManager.DoesNotExist:
        return Response({'error': 'Manager not found.'}, status=status.HTTP_404_NOT_FOUND)
    except Exception as e:
        return Response({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)


@extend_schema(
    summary="Login Supplier Executive",
    description="Authenticates a supplier executive and returns an access token.",
    request=inline_serializer(
        name="LoginExecutiveRequest",
        fields={
            "username": serializers.CharField(help_text="Executive username"),
            "password": serializers.CharField(help_text="Executive password"),
        }
    ),
    responses={
        200: OpenApiResponse(description="Login successful — returns access_token, executive_id, manager_id"),
        401: OpenApiResponse(description="Incorrect password"),
        404: OpenApiResponse(description="Username not found"),
    },
    tags=["Supplier Executive"]
)
@api_view(['POST'])
@authentication_classes([])
@permission_classes([AllowAny])
def login_supplier_executive(request):
    data = request.data
    username = data.get('username')
    password = data.get('password')

    try:
        executive = SupplierExecutive.objects.select_related('manager', 'manager__supplier_user').get(executive_username__iexact=username)
        if verify_and_upgrade_password(executive, 'executive_password', password):
            return Response({
                'message': 'Login successful',
                'access_token': issue_access_token(
                    'executive',
                    executive.executiveid,
                    executive_id=executive.executiveid,
                    manager_id=executive.manager_id,
                    supplier_user_id=executive.supplier_user_id,
                ),
                'executive_id': executive.executiveid,
                'executive_name': executive.executive_name,
                'manager_id': executive.manager_id,
                'manager_name': executive.manager.manager_name,
                'supplier_user_id': executive.manager.supplier_user_id,
                'supplier_id': executive.manager.supplier_user.supplierid_id if (executive.manager and executive.manager.supplier_user) else None,
            }, status=status.HTTP_200_OK)
        return Response({'error': 'Incorrect password.'}, status=status.HTTP_401_UNAUTHORIZED)
    except SupplierExecutive.DoesNotExist:
        return Response({'error': 'Username not found.'}, status=status.HTTP_404_NOT_FOUND)


@extend_schema(
    summary="Get Executives Under Manager",
    description="Returns all executives registered under a specific manager.",
    parameters=[
        OpenApiParameter(name="manager_id", location=OpenApiParameter.PATH, description="Manager ID", required=True, type=OpenApiTypes.INT),
    ],
    responses={200: OpenApiResponse(description="List of executives with allocated company count")},
    tags=["Supplier Executive"]
)
@api_view(['GET'])
def get_supplier_executives(request, manager_id):
    try:
        executives = SupplierExecutive.objects.filter(manager_id=manager_id).order_by('-created_at')
        result = []
        for ex in executives:
            alloc_count = ExecutiveAllocation.objects.filter(executive=ex).count()
            result.append({
                'executive_id': ex.executiveid,
                'name': ex.executive_name,
                'username': ex.executive_username,
                'phone': ex.executive_phone,
                'allocated_companies': alloc_count,
            })
        return Response(result, status=status.HTTP_200_OK)
    except Exception as e:
        return Response({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)


@extend_schema(
    summary="Allocate Companies to Executive",
    description="Assigns a list of companies to a supplier executive. Replaces existing allocations and creates conversations.",
    request=inline_serializer(
        name="AllocateCompanyRequest",
        fields={
            "executive_id": serializers.IntegerField(help_text="Executive ID to allocate companies to"),
            "company_ids": serializers.ListField(child=serializers.IntegerField(), help_text="List of company IDs to allocate"),
        }
    ),
    responses={
        200: OpenApiResponse(description="Companies allocated successfully"),
        404: OpenApiResponse(description="Executive not found"),
    },
    tags=["Supplier Executive"]
)
@api_view(['POST'])
def allocate_company_to_executive(request):
    data = request.data
    executive_id = data.get('executive_id')
    company_ids = data.get('company_ids', [])

    try:
        from ..models import Conversation
        executive = SupplierExecutive.objects.select_related('supplier_user', 'manager').get(executiveid=executive_id)
        supp_user = executive.supplier_user or (executive.manager.supplier_user if executive.manager else None)

        # 1. Clear this executive's existing allocations
        ExecutiveAllocation.objects.filter(executive=executive).delete()

        # 2. If other executives of the same supplier were allocated to these companies, remove their allocation for these companies
        if supp_user:
            ExecutiveAllocation.objects.filter(
                executive__supplier_user=supp_user,
                company_id__in=company_ids
            ).exclude(executive=executive).delete()

        # 3. Create new allocations and ensure conversation exists
        for cid in company_ids:
            try:
                company = Company.objects.get(companyid=cid)
                ExecutiveAllocation.objects.get_or_create(executive=executive, company=company)
                Conversation.objects.get_or_create(
                    company=company,
                    executive=executive,
                    defaults={'conversation_type': 'executive'}
                )
            except Company.DoesNotExist:
                continue

        return Response({'message': 'Companies allocated successfully'}, status=status.HTTP_200_OK)
    except SupplierExecutive.DoesNotExist:
        return Response({'error': 'Executive not found.'}, status=status.HTTP_404_NOT_FOUND)
    except Exception as e:
        return Response({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)


@extend_schema(
    summary="Get Companies Allocated to Executive",
    description="Returns all companies assigned to a specific executive, with local supplier info.",
    parameters=[
        OpenApiParameter(name="executive_id", location=OpenApiParameter.PATH, description="Executive ID", required=True, type=OpenApiTypes.INT),
    ],
    responses={
        200: OpenApiResponse(description="List of allocated companies with supplier info"),
        404: OpenApiResponse(description="Executive not found"),
    },
    tags=["Supplier Executive"]
)
@api_view(['GET'])
def get_allocated_companies(request, executive_id):
    try:
        executive = SupplierExecutive.objects.select_related('manager', 'supplier_user').filter(executiveid=executive_id).first()
        if not executive:
            return Response({'error': 'Executive not found.'}, status=status.HTTP_404_NOT_FOUND)

        supp_user = executive.supplier_user or (executive.manager.supplier_user if executive.manager else None)

        allocations = ExecutiveAllocation.objects.filter(executive_id=executive_id).select_related('company')
        result = []
        for alloc in allocations:
            c = alloc.company
            local_supp = None
            if supp_user:
                supp_q = Q(companyid=c.companyid)
                filter_q = Q(supplierphonenumber=supp_user.supplieruserphone)
                if getattr(supp_user, 'supplierusergst', None):
                    filter_q |= Q(suppliergst=supp_user.supplierusergst)
                if getattr(supp_user, 'supplierusergstnumber', None):
                    filter_q |= Q(suppliergst=supp_user.supplierusergstnumber)
                if supp_user.supplierusername:
                    filter_q |= Q(suppliername__iexact=supp_user.supplierusername)
                local_supp = Supplier.objects.filter(supp_q & filter_q).first()

                if not local_supp:
                    # Auto-link local supplier for this allocated company
                    local_supp = Supplier.objects.create(
                        companyid=c,
                        suppliername=supp_user.supplierusername,
                        supplierphonenumber=supp_user.supplieruserphone,
                        suppliergst=getattr(supp_user, 'supplierusergst', '') or getattr(supp_user, 'supplierusergstnumber', '') or '',
                        supplieraddress=getattr(supp_user, 'supplieruseraddress', '') or '',
                        location_coordinates=getattr(supp_user, 'location_coordinates', None),
                    )

            result.append({
                'company_id': c.companyid,
                'company_name': c.companyname,
                'company_phone': c.companyphonenumber,
                'company_location': c.companylocation,
                'companylocation': c.companylocation,
                'location': c.companylocation,
                'address': c.companyaddress,
                'allocated_at': alloc.allocated_at,
                'supplier_id': local_supp.supplierid if local_supp else None,
                'supplier_name': local_supp.suppliername if local_supp else (supp_user.supplierusername if supp_user else None),
            })
        return Response(result, status=status.HTTP_200_OK)
    except Exception as e:
        return Response({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)


@extend_schema(
    summary="Place Order (Field Executive)",
    description="Places a supplier order from the field. Validates executive allocation and GPS location.",
    request=inline_serializer(
        name="PlaceExecutiveOrderRequest",
        fields={
            "executive_id": serializers.IntegerField(help_text="Executive placing the order"),
            "company_id": serializers.IntegerField(help_text="Company being ordered for"),
            "supplier_id": serializers.IntegerField(required=False, help_text="Specific supplier ID (optional, resolved automatically)"),
            "latitude": serializers.FloatField(required=False, help_text="Executive GPS latitude"),
            "longitude": serializers.FloatField(required=False, help_text="Executive GPS longitude"),
            "items": serializers.ListField(
                child=serializers.DictField(),
                help_text="List of order items: [{product_id, quantity, price}]"
            ),
        }
    ),
    responses={
        201: OpenApiResponse(description="Order placed — returns order_id, company, supplier, total_amount"),
        400: OpenApiResponse(description="Validation error"),
        403: OpenApiResponse(description="Company not allocated to this executive"),
        404: OpenApiResponse(description="Executive or company not found"),
    },
    tags=["Supplier Executive"]
)
@api_view(['POST'])
def place_executive_order(request):
    data = request.data
    executive_id = data.get('executive_id')
    company_id = data.get('company_id')
    supplier_id = data.get('supplier_id')
    items = data.get('items', [])
    lat = data.get('latitude')
    lng = data.get('longitude')

    try:
        executive = SupplierExecutive.objects.select_related('manager', 'supplier_user').get(executiveid=executive_id)
        company = Company.objects.get(companyid=company_id)

        # 1. Validate allocation
        if not ExecutiveAllocation.objects.filter(executive=executive, company=company).exists():
            return Response({'error': 'Company is not allocated to this executive.'}, status=status.HTTP_403_FORBIDDEN)

        # 2. Resolve Supplier strictly for THIS company
        supp_user = executive.supplier_user or (executive.manager.supplier_user if executive.manager else None)
        supplier = None

        if supplier_id:
            supplier = Supplier.objects.filter(supplierid=supplier_id, companyid=company).first()

        if not supplier and supp_user:
            supp_q = Q(companyid=company)
            filter_q = Q(supplierphonenumber=supp_user.supplieruserphone)
            if getattr(supp_user, 'supplierusergst', None):
                filter_q |= Q(suppliergst=supp_user.supplierusergst)
            if getattr(supp_user, 'supplierusergstnumber', None):
                filter_q |= Q(suppliergst=supp_user.supplierusergstnumber)
            if supp_user.supplierusername:
                filter_q |= Q(suppliername__iexact=supp_user.supplierusername)
            supplier = Supplier.objects.filter(supp_q & filter_q).first()

        if not supplier and supp_user:
            supplier = Supplier.objects.create(
                companyid=company,
                suppliername=supp_user.supplierusername,
                supplierphonenumber=supp_user.supplieruserphone,
                suppliergst=getattr(supp_user, 'supplierusergst', '') or getattr(supp_user, 'supplierusergstnumber', '') or '',
                supplieraddress=getattr(supp_user, 'supplieruseraddress', '') or '',
                location_coordinates=getattr(supp_user, 'location_coordinates', None),
            )

        if not supplier:
            return Response({'error': 'Unable to resolve supplier for this company.'}, status=status.HTTP_400_BAD_REQUEST)

        total_amount = sum(float(item.get('price', 0)) * int(item.get('quantity', 0)) for item in items)

        order = SupplierOrder.objects.create(
            company=company,
            supplier=supplier,
            executive=executive,
            total_amount=total_amount,
            gps_latitude=lat,
            gps_longitude=lng
        )

        for item in items:
            product_id = item.get('product_id') or item.get('productid')
            sp_id = item.get('supplier_product_id') or item.get('supplierproductid')
            cp_id = item.get('customer_product_id') or item.get('customerproductid')

            scp = None
            if sp_id:
                scp = SupplierCatalogProduct.objects.filter(supplier_product_id=sp_id).first()
            cp = None
            if cp_id:
                cp = CustomerProduct.objects.select_related('supplier_product').filter(customer_product_id=cp_id).first()
                if cp and not scp:
                    scp = cp.supplier_product
            if not scp and product_id:
                scp = SupplierCatalogProduct.objects.filter(
                    Q(supplier_product_id=product_id) | Q(reference_table_name='global_product', reference_table_id=product_id)
                ).first()

            product = None
            ref_gid = scp.reference_table_id if (scp and scp.reference_table_name == 'global_product') else product_id
            if ref_gid:
                product = Products.objects.filter(productid=ref_gid).first()

            if not cp and scp and company:
                cp = CustomerProduct.objects.filter(
                    customer_supplier_map__customer=company,
                    supplier_product=scp,
                    is_active=True,
                ).first()

            SupplierOrderItem.objects.create(
                order=order,
                product=product,
                supplier_catalog_product=scp,
                customer_product=cp,
                quantity=item.get('quantity', 1),
                price_at_order=item.get('price', 0)
            )

        # Notify Company of Executive Field Order
        try:
            from ..fcm_utils import send_push_to_user
            notif_title = f'Order Placed by {executive.executive_name}'
            notif_body = f'Executive {executive.executive_name} placed Order #{order.order_id} ({len(items)} items). Tap to view.'
            send_push_to_user(
                user_id=company.companyid,
                user_type='company',
                title=notif_title,
                body=notif_body,
                data={
                    'type': 'executive_order',
                    'order_id': str(order.order_id),
                    'company_id': str(company.companyid),
                    'executive_id': str(executive.executiveid),
                    'executive_name': str(executive.executive_name),
                    'total_amount': str(order.total_amount),
                    'supplier_id': str(supplier.supplierid if supplier else ''),
                    'supplier_name': str(supplier.suppliername if supplier else ''),
                }
            )
        except Exception as push_err:
            print(f'[FCM] Error notifying company of executive order: {push_err}')

        return Response({
            'message': 'Order placed successfully',
            'order_id': order.order_id,
            'company_id': company.companyid,
            'company_name': company.companyname,
            'supplier_id': supplier.supplierid,
            'supplier_name': supplier.suppliername,
            'executive_id': executive.executiveid,
            'executive_name': executive.executive_name,
            'total_amount': float(order.total_amount),
        }, status=status.HTTP_201_CREATED)
    except SupplierExecutive.DoesNotExist:
        return Response({'error': 'Executive not found.'}, status=status.HTTP_404_NOT_FOUND)
    except Company.DoesNotExist:
        return Response({'error': 'Company not found.'}, status=status.HTTP_404_NOT_FOUND)
    except Exception as e:
        print("ERROR in place_executive_order:", str(e))
        return Response({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)


@extend_schema(
    summary="Get Orders for Manager",
    description="Returns all orders placed by executives under a manager, with GPS verification info.",
    parameters=[
        OpenApiParameter(name="manager_id", location=OpenApiParameter.PATH, description="Manager ID", required=True, type=OpenApiTypes.INT),
    ],
    responses={200: OpenApiResponse(description="List of orders with items, GPS data, and location verification")},
    tags=["Supplier Executive"]
)
@api_view(['GET'])
def get_supplier_manager_orders(request, manager_id):
    try:
        orders = SupplierOrder.objects.filter(executive__manager_id=manager_id).select_related('company', 'executive', 'supplier').order_by('-created_at')
        result = []
        for o in orders:
            items = SupplierOrderItem.objects.filter(order=o).select_related('product', 'supplier_product', 'supplier_catalog_product')
            item_list = []
            for item in items:
                scp = item.supplier_catalog_product
                pname = scp.supplier_product_name if scp else (item.product.productname if item.product else 'N/A')
                item_list.append({
                    'item_id': item.item_id,
                    'product_id': item.product_id or (scp.supplier_product_id if scp else None),
                    'supplier_product_id': item.supplier_catalog_product_id or item.supplier_product_id,
                    'customer_product_id': item.customer_product_id,
                    'product_name': pname,
                    'quantity': item.quantity,
                    'price': float(item.price_at_order),
                })

            exec_lat = float(o.gps_latitude) if o.gps_latitude is not None else None
            exec_lng = float(o.gps_longitude) if o.gps_longitude is not None else None

            comp_lat, comp_lng = parse_lat_lng(o.company.companylocation)

            is_verified = False
            distance_meters = None

            if exec_lat is not None and exec_lng is not None:
                if comp_lat is not None and comp_lng is not None:
                    dist = calculate_distance_meters(exec_lat, exec_lng, comp_lat, comp_lng)
                    if dist is not None:
                        distance_meters = round(dist, 1)
                        is_verified = bool(dist <= 500.0)
                else:
                    is_verified = True

            is_company_order = ChatMessage.objects.filter(text_content__contains=f'[ref:#{o.order_id}]').exists() or (o.gps_latitude is None and o.gps_longitude is None)

            result.append({
                'order_id': o.order_id,
                'company_id': o.company_id,
                'order_source': 'company' if is_company_order else 'field_executive',
                'is_company_order': is_company_order,
                'source_label': 'Order from Company' if is_company_order else 'Field Visit',
                'company_name': o.company.companyname if o.company else 'N/A',
                'supplier_id': o.supplier_id,
                'supplier_name': o.supplier.suppliername if o.supplier else 'N/A',
                'executive_id': o.executive_id,
                'executive_name': o.executive.executive_name if o.executive else 'N/A',
                'total_amount': float(o.total_amount),
                'status': o.status,
                'gps_latitude': exec_lat,
                'gps_longitude': exec_lng,
                'company_latitude': comp_lat,
                'company_longitude': comp_lng,
                'distance_meters': distance_meters,
                'is_location_verified': is_verified,
                'created_at': o.created_at,
                'items': item_list,
            })
        return Response(result, status=status.HTTP_200_OK)
    except Exception as e:
        return Response({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)


@extend_schema(
    summary="Get Connected Companies for Manager",
    description="Returns all companies connected (as suppliers) to the supplier head linked to a manager.",
    parameters=[
        OpenApiParameter(name="manager_id", location=OpenApiParameter.PATH, description="Manager ID", required=True, type=OpenApiTypes.INT),
    ],
    responses={200: OpenApiResponse(description="List of connected companies")},
    tags=["Supplier Executive"]
)
@api_view(['GET'])
def get_connected_companies_for_manager(request, manager_id):
    try:
        mgr = SupplierManager.objects.get(manager_id=manager_id)
        supplier_user = mgr.supplier_user
        suppliers_q = Q()
        if supplier_user.supplierid_id:
            suppliers_q |= Q(supplierid=supplier_user.supplierid_id)
        if supplier_user.supplieruserphone:
            suppliers_q |= Q(supplierphonenumber=supplier_user.supplieruserphone)
        if supplier_user.supplierusergstnumber:
            suppliers_q |= Q(suppliergst=supplier_user.supplierusergstnumber)
        if supplier_user.suppliername:
            suppliers_q |= Q(suppliername__iexact=supplier_user.suppliername.strip())
        if supplier_user.supplierid:
            linked = supplier_user.supplierid
            if linked.supplierphonenumber:
                suppliers_q |= Q(supplierphonenumber=linked.supplierphonenumber)
            if linked.suppliergst:
                suppliers_q |= Q(suppliergst=linked.suppliergst)
            if linked.suppliername:
                suppliers_q |= Q(suppliername__iexact=linked.suppliername.strip())

        suppliers = Supplier.objects.select_related('companyid').filter(suppliers_q).distinct() if suppliers_q else Supplier.objects.none()

        result = []
        seen_ids = set()
        for s in suppliers:
            c = s.companyid
            if c and c.companyid not in seen_ids:
                seen_ids.add(c.companyid)
                result.append({
                    'companyid': c.companyid,
                    'companyname': c.companyname,
                    'companyphonenumber': c.companyphonenumber,
                    'companylocation': c.companylocation,
                    'companyaddress': c.companyaddress,
                })



        return Response(result, status=status.HTTP_200_OK)
    except Exception as e:
        return Response({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)


@extend_schema(
    summary="Get Orders by Executive",
    description="Returns all orders placed by a specific executive with GPS and product details.",
    parameters=[
        OpenApiParameter(name="executive_id", location=OpenApiParameter.PATH, description="Executive ID", required=True, type=OpenApiTypes.INT),
    ],
    responses={200: OpenApiResponse(description="List of orders with items and location verification")},
    tags=["Supplier Executive"]
)
@api_view(['GET'])
def get_executive_orders(request, executive_id):
    try:
        orders = SupplierOrder.objects.filter(executive_id=executive_id).select_related('company', 'supplier').order_by('-created_at')
        result = []
        for o in orders:
            items = SupplierOrderItem.objects.filter(order=o).select_related('product', 'supplier_product', 'supplier_catalog_product')
            item_list = []
            for item in items:
                scp = item.supplier_catalog_product
                pname = scp.supplier_product_name if scp else (item.product.productname if item.product else 'N/A')
                item_list.append({
                    'item_id': item.item_id,
                    'product_id': item.product_id or (scp.supplier_product_id if scp else None),
                    'supplier_product_id': item.supplier_catalog_product_id or item.supplier_product_id,
                    'customer_product_id': item.customer_product_id,
                    'product_name': pname,
                    'quantity': item.quantity,
                    'price': float(item.price_at_order),
                })

            exec_lat = float(o.gps_latitude) if o.gps_latitude is not None else None
            exec_lng = float(o.gps_longitude) if o.gps_longitude is not None else None

            comp_lat, comp_lng = parse_lat_lng(o.company.companylocation)
            is_verified = False
            distance_meters = None
            if exec_lat is not None and exec_lng is not None:
                if comp_lat is not None and comp_lng is not None:
                    dist = calculate_distance_meters(exec_lat, exec_lng, comp_lat, comp_lng)
                    if dist is not None:
                        distance_meters = round(dist, 1)
                        is_verified = bool(dist <= 500.0)
                else:
                    is_verified = True

            is_company_order = ChatMessage.objects.filter(text_content__contains=f'[ref:#{o.order_id}]').exists() or (o.gps_latitude is None and o.gps_longitude is None)

            result.append({
                'order_id': o.order_id,
                'company_id': o.company_id,
                'order_source': 'company' if is_company_order else 'field_executive',
                'is_company_order': is_company_order,
                'source_label': 'Order from Company' if is_company_order else 'Field Visit',
                'company_name': o.company.companyname if o.company else 'N/A',
                'supplier_id': o.supplier_id,
                'supplier_name': o.supplier.suppliername if o.supplier else 'N/A',
                'total_amount': float(o.total_amount),
                'status': o.status,
                'gps_latitude': exec_lat,
                'gps_longitude': exec_lng,
                'distance_meters': distance_meters,
                'is_location_verified': is_verified,
                'created_at': o.created_at,
                'items': item_list,
            })
        return Response(result, status=status.HTTP_200_OK)
    except Exception as e:
        return Response({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)




@extend_schema(
    summary="Delete Supplier Executive",
    description="Deletes a supplier executive and removes all their company allocations.",
    parameters=[
        OpenApiParameter(name="executive_id", location=OpenApiParameter.PATH, description="Executive ID", required=True, type=OpenApiTypes.INT),
    ],
    responses={
        200: OpenApiResponse(description="Executive deleted successfully"),
        404: OpenApiResponse(description="Executive not found"),
    },
    tags=["Supplier Executive"]
)
@api_view(['DELETE', 'POST'])
def delete_supplier_executive(request, executive_id):
    """Delete a Supplier Executive and clean up their allocations."""
    try:
        executive = SupplierExecutive.objects.get(executiveid=executive_id)
        ExecutiveAllocation.objects.filter(executive=executive).delete()
        executive.delete()
        return Response({'message': 'Executive deleted successfully.'}, status=status.HTTP_200_OK)
    except SupplierExecutive.DoesNotExist:
        return Response({'error': 'Executive not found.'}, status=status.HTTP_404_NOT_FOUND)
    except Exception as e:
        return Response({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)
