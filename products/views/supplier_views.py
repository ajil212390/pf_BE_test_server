import logging
logger = logging.getLogger(__name__)
from ..serializers import CommitmentSerializer
from rest_framework import status
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from django.db import transaction
from django.db.models import Q
from drf_spectacular.utils import extend_schema, OpenApiParameter, OpenApiResponse, OpenApiTypes, inline_serializer
from rest_framework import serializers

from ..models import (
    Commitment, Supplier, Supplieruser, SupplierBill, Company, Users,
    SupplierOrder, SupplierExecutive, SupplierProduct, SupplierCatalogProduct,
    CustomerSupplierMap, Conversation, ChatMessage,
)
from ..serializers import build_supplier_logo_url, build_product_photo_urls
from ..fcm_utils import notify_chat_message
from ..password_utils import hash_password
from ..api_auth import RoleTokenAuthentication


@extend_schema(
    parameters=[
        OpenApiParameter(name="phone", description="Supplier Phone Number", required=False, type=OpenApiTypes.STR),
        OpenApiParameter(name="gstn", description="Supplier GST Number", required=False, type=OpenApiTypes.STR),
    ],
    responses={200: OpenApiResponse(description="Supplier found"), 404: OpenApiResponse(description="Not found")}
)
def _is_note_entry(entry_type):
    if not entry_type:
        return False
    normalized = str(entry_type).strip().lower()
    return any(marker in normalized for marker in ['return', 'credit', 'debit', 'note', 'rtn'])


def _is_payment_entry(entry_type, bill_no=''):
    if entry_type:
        normalized = str(entry_type).strip().lower()
        if any(marker in normalized for marker in ['receipt', 'payment', 'rcpt', 'pay']):
            return True
    if bill_no:
        bn = str(bill_no).strip().lower()
        if bn.startswith('rcpt') or bn.startswith('pay') or 'rcpt-' in bn or 'pay-' in bn:
            return True
    return False


def _allocate_payments_to_bills(regular_bills, payment_bills):
    bill_payments_map = {b.pk: [] for b in regular_bills}
    sorted_bills = sorted(regular_bills, key=lambda b: (getattr(b, 'customerbilldate', None) or getattr(b, 'supplierbilldate', None), b.pk))
    sorted_payments = sorted(payment_bills, key=lambda p: (getattr(p, 'customerbilldate', None) or getattr(p, 'supplierbilldate', None), p.pk))
    
    bill_idx = 0
    cur_bill_capacity = float(getattr(sorted_bills[0], 'customerbillamount', None) or getattr(sorted_bills[0], 'supplierbillamount', None)) if sorted_bills else 0
    cur_bill_allocated = 0.0
    
    for p in sorted_payments:
        p_amt = float(getattr(p, 'customerbillamount', None) or getattr(p, 'supplierbillamount', None) or 0)
        while bill_idx < len(sorted_bills) - 1 and cur_bill_allocated + p_amt > cur_bill_capacity + 0.01:
            bill_idx += 1
            cur_bill_capacity = float(getattr(sorted_bills[bill_idx], 'customerbillamount', None) or getattr(sorted_bills[bill_idx], 'supplierbillamount', None))
            cur_bill_allocated = 0.0
        
        if bill_idx < len(sorted_bills):
            bill_payments_map[sorted_bills[bill_idx].pk].append(p)
            cur_bill_allocated += p_amt
            
    return bill_payments_map


@api_view(['GET'])
def search_supplier_globally(request):
    if request.user.role not in {'company', 'admin'}:
        return Response({'error': 'Only a company account can search suppliers.'}, status=status.HTTP_403_FORBIDDEN)
    phone = request.GET.get('phone')
    gstn = request.GET.get('gstn')

    supplier = None
    if phone:
        supplier = Supplieruser.objects.filter(supplieruserphone=phone).first()
    elif gstn:
        supplier = Supplieruser.objects.filter(supplierusergstnumber=gstn).first()

    if supplier:
        return Response({
            'id': supplier.supplieruserid,
            'supplier_id': supplier.supplierid_id,
            'name': supplier.suppliername,
            'phone': supplier.supplieruserphone,
            'gst_number': supplier.supplierusergstnumber,
            'email': supplier.supplieruseremail,
            'address': supplier.supplieruseraddress,
            'location_coordinates': getattr(supplier, 'location_coordinates', None),
        }, status=status.HTTP_200_OK)

    return Response({'message': 'Not found'}, status=status.HTTP_404_NOT_FOUND)


@extend_schema(
    parameters=[
        OpenApiParameter(name="phone", description="Supplier Phone Number", required=False, type=OpenApiTypes.STR),
        OpenApiParameter(name="gstn", description="Supplier GST Number", required=False, type=OpenApiTypes.STR),
        OpenApiParameter(name="company_id", description="Company ID", required=False, type=OpenApiTypes.INT),
        OpenApiParameter(name="user_id", description="User ID", required=False, type=OpenApiTypes.INT),
    ],
    responses={200: OpenApiResponse(description="Supplier found"), 404: OpenApiResponse(description="Not found")}
)
@api_view(['GET'])
def search_local_supplier(request):
    if request.user.role != 'company':
        return Response({'error': 'Only a company account can search its local suppliers.'}, status=status.HTTP_403_FORBIDDEN)
    phone = request.GET.get('phone')
    gstn = request.GET.get('gstn')
    company_user_id = (
        request.GET.get('company_id') or
        request.GET.get('user_id') or
        request.GET.get('userid') or
        request.GET.get('companyid')
    )

    if company_user_id:
        try:
            requested_id = int(company_user_id)
        except (TypeError, ValueError):
            return Response({'error': 'Invalid company ID.'}, status=status.HTTP_400_BAD_REQUEST)
        if requested_id not in {request.user.user_id, request.user.company_id}:
            return Response({'error': 'Not authorized for this company.'}, status=status.HTTP_403_FORBIDDEN)
    company = Company.objects.filter(companyid=request.user.company_id).first()
    if not company:
        return Response({'error': 'Company not found.'}, status=status.HTTP_404_NOT_FOUND)

    supplier = None
    qs = Supplier.objects.all()
    if company:
        qs = qs.filter(companyid=company)

    if phone:
        supplier = qs.filter(supplierphonenumber=phone).first()
    elif gstn:
        supplier = qs.filter(suppliergst=gstn).first()

    if supplier:
        return Response({
            'id': supplier.supplierid,
            'name': supplier.suppliername,
            'phone': supplier.supplierphonenumber,
            'gst_number': supplier.suppliergst,
            'email': supplier.supplieremail,
            'address': supplier.supplieraddress,
            'isconnected': bool(supplier.isconnected),
            'location_coordinates': getattr(supplier, 'location_coordinates', None),
        }, status=status.HTTP_200_OK)

    return Response({'message': 'Not found'}, status=status.HTTP_404_NOT_FOUND)


@extend_schema(
    request=inline_serializer(
        name="ConnectSupplierRequest",
        fields={
            "supplieruserid": serializers.IntegerField(required=False),
            "supplier_user_id": serializers.IntegerField(required=False),
            "supplier_id": serializers.IntegerField(required=False),
            "userid": serializers.IntegerField(required=False),
            "user_id": serializers.IntegerField(required=False),
            "company_user_id": serializers.IntegerField(required=False),
        }
    ),
    responses={200: OpenApiResponse(description="Supplier connected successfully"), 400: OpenApiResponse(description="Bad request"), 404: OpenApiResponse(description="Not found")}
)
@api_view(['POST'])
def connect_supplier(request):
    data = request.data
    supplier_user_id = data.get('supplieruserid') or data.get('supplier_user_id') or data.get('supplier_id')
    company_user_id = data.get('userid') or data.get('user_id') or data.get('company_user_id')

    if request.user.role != 'company':
        return Response({'error': 'Only a company account can connect suppliers.'}, status=status.HTTP_403_FORBIDDEN)
    try:
        requested_company_id = int(company_user_id)
    except (TypeError, ValueError):
        return Response({'error': 'A valid company ID is required.'}, status=status.HTTP_400_BAD_REQUEST)
    if requested_company_id not in {request.user.user_id, request.user.company_id}:
        return Response({'error': 'Not authorized for this company.'}, status=status.HTTP_403_FORBIDDEN)

    if not supplier_user_id or not company_user_id:
        return Response({'error': 'supplieruserid and userid are required.'}, status=status.HTTP_400_BAD_REQUEST)

    try:
        supplier_user = Supplieruser.objects.get(supplieruserid=supplier_user_id)
    except Supplieruser.DoesNotExist:
        return Response({'error': 'Supplier user not found.'}, status=status.HTTP_404_NOT_FOUND)

    company = None
    try:
        company_user = Users.objects.select_related('companyid').get(userid=company_user_id)
        company = company_user.companyid
    except Users.DoesNotExist:
        company = Company.objects.filter(companyid=company_user_id).first()

    if company is None:
        return Response({'error': 'Company not found for this user.'}, status=status.HTTP_404_NOT_FOUND)
    if company.companyid != request.user.company_id:
        return Response({'error': 'Not authorized for this company.'}, status=status.HTTP_403_FORBIDDEN)

    local_supplier = None
    phone = supplier_user.supplieruserphone
    gst = supplier_user.supplierusergstnumber

    if phone:
        local_supplier = Supplier.objects.filter(companyid=company, supplierphonenumber=phone).first()
    if not local_supplier and gst:
        local_supplier = Supplier.objects.filter(companyid=company, suppliergst=gst).first()

    if not local_supplier:
        local_supplier = Supplier.objects.create(
            suppliername=supplier_user.suppliername or '',
            supplierphonenumber=phone,
            supplieraddress=supplier_user.supplieruseraddress,
            supplieremail=supplier_user.supplieruseremail,
            suppliergst=gst,
            isconnected=1,
            companyid=company,
            location_coordinates=getattr(supplier_user, 'location_coordinates', None)
        )
    else:
        updated = False
        if not local_supplier.isconnected:
            local_supplier.isconnected = 1
            updated = True
        if supplier_user.suppliername and supplier_user.suppliername != local_supplier.suppliername:
            local_supplier.suppliername = supplier_user.suppliername
            updated = True
        if supplier_user.supplieruseraddress and supplier_user.supplieruseraddress != local_supplier.supplieraddress:
            local_supplier.supplieraddress = supplier_user.supplieruseraddress
            updated = True
        if supplier_user.supplieruseremail and supplier_user.supplieruseremail != local_supplier.supplieremail:
            local_supplier.supplieremail = supplier_user.supplieruseremail
            updated = True
        if supplier_user.supplierusergstnumber and supplier_user.supplierusergstnumber != local_supplier.suppliergst:
            local_supplier.suppliergst = supplier_user.supplierusergstnumber
            updated = True
        su_coords = getattr(supplier_user, 'location_coordinates', None)
        if su_coords and getattr(local_supplier, 'location_coordinates', None) != su_coords:
            local_supplier.location_coordinates = su_coords
            updated = True
        if updated:
            local_supplier.save()

    # Link the SupplierUser to the local Supplier via FK
    if supplier_user.supplierid_id != local_supplier.supplierid:
        supplier_user.supplierid = local_supplier
        supplier_user.save(update_fields=['supplierid'])

    return Response({
        'success': True,
        'message': 'Supplier connected successfully.',
        'supplier_id': local_supplier.supplierid,
        'supplier_user_id': supplier_user.supplieruserid,
    }, status=status.HTTP_200_OK)


@api_view(['GET'])
def supplier_bills(request, supplier_user_id):
    allowed_roles = ['supplier', 'executive', 'manager', 'company', 'admin']
    user_role = getattr(request.user, 'role', None)
    if user_role not in allowed_roles:
        return Response({'error': 'Not authorized.'}, status=status.HTTP_403_FORBIDDEN)

    supplier_user = Supplieruser.objects.filter(
        Q(supplieruserid=supplier_user_id) | Q(supplierid=supplier_user_id)
    ).first()

    suppliers_q = Q()
    if supplier_user:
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
    suppliers_q |= Q(supplierid=supplier_user_id)

    company_id_param = request.query_params.get('company_id') or request.query_params.get('companyid')
    if company_id_param:
        try:
            suppliers_q &= Q(companyid=int(company_id_param))
        except (ValueError, TypeError):
            pass

    suppliers = Supplier.objects.filter(suppliers_q).distinct() if suppliers_q else Supplier.objects.none()

    bills = (
        SupplierBill.objects
        .select_related('supplierid__companyid')
        .filter(supplierid__in=suppliers)
        .order_by('-supplierbilldate', '-supplierbillid')
    )

    try:
        # Pre-fetch latest commitments for all bills
        bill_nos = [b.supplierbillno for b in bills if b.supplierbillno]
        latest_commitments = {}
        commitment_counts = {}
        if bill_nos:
            commits = Commitment.objects.filter(bill_no__in=bill_nos).order_by('created_at')
            for c in commits:
                latest_commitments[c.bill_no] = c.new_due_date or (str(c.bill_due_date) if c.bill_due_date else '')
                commitment_counts[c.bill_no] = commitment_counts.get(c.bill_no, 0) + 1

        result = []
        for supplier in suppliers:
            s_bills = [b for b in bills if b.supplierid_id == supplier.supplierid]
            company = supplier.companyid

            s_purchases = [b for b in s_bills if not _is_note_entry(b.supplierbilltype) and not _is_payment_entry(b.supplierbilltype, b.supplierbillno)]
            s_notes = [b for b in s_bills if _is_note_entry(b.supplierbilltype)]
            s_pays = [b for b in s_bills if _is_payment_entry(b.supplierbilltype, b.supplierbillno)]

            s_mapping = _allocate_payments_to_bills(s_purchases, s_pays)

            for bill in s_purchases:
                b_no = bill.supplierbillno or ''
                due_date = latest_commitments.get(b_no) or (str(bill.supplierbillduedate) if bill.supplierbillduedate else '')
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
                if p_tot == 0.0 and getattr(bill, 'paidamount', None) is not None and float(bill.paidamount or 0) > 0:
                    p_tot = float(bill.paidamount or 0)
                    matched_payments = [{
                        'payment_id': f"PAY-{b_no}",
                        'bill_no': b_no,
                        'date': str(bill.supplierbilldate) if bill.supplierbilldate else '',
                        'amount': p_tot,
                        'type': 'Payment',
                        'narration': bill.narration or f'Payment against {b_no}',
                    }]
                bal = float(bill.balance) if getattr(bill, 'balance', None) is not None else max(0.0, amt - p_tot)

                result.append({
                    'id': bill.supplierbillid,
                    'supplier_id': supplier.supplierid,
                    'supplier_name': supplier.suppliername or '',
                    'bill_no': b_no,
                    'date': str(bill.supplierbilldate) if bill.supplierbilldate else '',
                    'due_date': due_date,
                    'amount': amt,
                    'paid_amount': p_tot,
                    'balance': bal,
                    'type': bill.supplierbilltype or 'Purchase',
                    'narration': bill.narration or '',
                    'extension_count': commitment_counts.get(b_no, 0),
                    'extensions_count': commitment_counts.get(b_no, 0),
                    'company_id': company.companyid if company else None,
                    'company_name': company.companyname if company else '',
                    'company_phone': str(company.companyphonenumber) if company and company.companyphonenumber else '',
                    'company_email': '',
                    'company_gst': (getattr(company, 'companygstnumber', '') or '') if company else '',
                    'company_address': '',
                    'payments': matched_payments,
                })

            for bill in s_notes:
                b_no = bill.supplierbillno or ''
                due_date = str(bill.supplierbillduedate) if bill.supplierbillduedate else ''
                amt = float(bill.supplierbillamount or 0)
                result.append({
                    'id': bill.supplierbillid,
                    'supplier_id': supplier.supplierid,
                    'supplier_name': supplier.suppliername or '',
                    'bill_no': b_no,
                    'date': str(bill.supplierbilldate) if bill.supplierbilldate else '',
                    'due_date': due_date,
                    'amount': amt,
                    'paid_amount': 0.0,
                    'balance': amt,
                    'type': bill.supplierbilltype or 'Debit Note',
                    'narration': bill.narration or '',
                    'company_id': company.companyid if company else None,
                    'company_name': company.companyname if company else '',
                    'company_phone': str(company.companyphonenumber) if company and company.companyphonenumber else '',
                    'company_email': '',
                    'company_gst': '',
                    'company_address': '',
                    'payments': [],
                })

        return Response(result, status=status.HTTP_200_OK)
    except Exception as e:
        return Response({'error': str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)



@api_view(['GET'])
def supplier_dashboard(request, supplier_user_id):
    if request.user.role != 'supplier' or request.user.supplier_user_id != supplier_user_id:
        return Response({'error': 'Not authorized for this supplier.'}, status=status.HTTP_403_FORBIDDEN)
    try:
        supplier_user = Supplieruser.objects.get(supplieruserid=supplier_user_id)
    except Supplieruser.DoesNotExist:
        return Response({'error': 'Supplier user not found.'}, status=status.HTTP_404_NOT_FOUND)

    # Find ALL matching supplier records across companies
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

    companies_data = []
    total_bills = 0
    total_paid = 0.0
    total_balance = 0.0
    total_amount = 0.0
    total_debit_notes_count = 0
    total_debit_notes_amount = 0.0

    for supplier in suppliers:
        company = supplier.companyid
        if not company:
            continue

        bills = list(SupplierBill.objects.filter(supplierid=supplier))

        s_purchases = [b for b in bills if not _is_note_entry(b.supplierbilltype) and not _is_payment_entry(b.supplierbilltype, b.supplierbillno)]
        s_notes = [b for b in bills if _is_note_entry(b.supplierbilltype)]
        s_pays = [b for b in bills if _is_payment_entry(b.supplierbilltype, b.supplierbillno)]

        s_mapping = _allocate_payments_to_bills(s_purchases, s_pays)

        comp_bills_count = len(s_purchases)
        comp_amount = sum(float(b.supplierbillamount or 0) for b in s_purchases)
        comp_paid = sum(float(b.supplierbillamount or 0) for b in s_pays)
        if comp_paid == 0.0:
            comp_paid = sum(float(getattr(b, 'paidamount', 0) or 0) for b in s_purchases)
        comp_debit_notes = len(s_notes)
        comp_debit_amount = sum(float(b.supplierbillamount or 0) for b in s_notes)
        comp_balance = (comp_amount - comp_debit_amount) - comp_paid

        total_bills += comp_bills_count
        total_amount += comp_amount
        total_paid += comp_paid
        total_balance += comp_balance
        total_debit_notes_count += comp_debit_notes
        total_debit_notes_amount += comp_debit_amount

        companies_data.append({
            'company_id': company.companyid,
            'company_name': company.companyname or '',
            'company_phone': company.companyphonenumber or '',
            'company_email': '',
            'company_address': '',
            'supplier_id': supplier.supplierid,
            'is_connected': supplier.isconnected,
            'summary': {
                'bills_count': comp_bills_count,
                'total_amount': comp_amount,
                'paid_amount': comp_paid,
                'balance': comp_balance,
                'debit_notes_count': comp_debit_notes,
                'debit_notes_amount': comp_debit_amount,
            }
        })

    executive_count = SupplierExecutive.objects.filter(manager_id=supplier_user_id).count()
    field_orders_count = SupplierOrder.objects.filter(executive__manager_id=supplier_user_id).count()

    master_sps = list(
        SupplierCatalogProduct.objects.filter(
            supplier_user=supplier_user,
            is_active=True,
        ).select_related('category').order_by('-supplier_product_id')
    )
    product_previews = []
    for sp in master_sps:
        raw_photo = (sp.productphotopath or '').strip()
        urls = build_product_photo_urls(raw_photo, request)
        cat_name = getattr(sp.category, 'productcategoryname', '') or ''
        product_previews.append({
            'id': sp.supplier_product_id,
            'product_id': sp.reference_table_id or sp.supplier_product_id,
            'name': sp.supplier_product_name,
            'category': cat_name,
            'image_url': urls[0] if urls else None,
        })
    # Prioritize items with photos first for dashboard stacked thumbnails
    product_previews.sort(key=lambda item: 0 if item['image_url'] else 1)

    direct_convs = Conversation.objects.filter(
        supplier_user=supplier_user,
        conversation_type='supplier',
    )
    pending_requests_count = direct_convs.filter(connection_status='pending').count()
    unread_supplier_messages_count = ChatMessage.objects.filter(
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
            'total_debit_notes': total_debit_notes_count,
            'total_debit_amount': total_debit_notes_amount,
            'executive_count': executive_count,
            'field_orders_count': field_orders_count,
            'total_products': len(master_sps),
            'pending_connection_requests_count': pending_requests_count,
            'unread_supplier_messages_count': unread_supplier_messages_count,
            'supplierlogourl': build_supplier_logo_url(supplier_user, request),
        },
        'product_previews': product_previews[:10],
        'companies': companies_data
    }, status=status.HTTP_200_OK)



@extend_schema(
    request=inline_serializer(
        name="OnboardSupplierRequest",
        fields={
            "phone": serializers.CharField(required=False),
            "username": serializers.CharField(required=False),
            "userid": serializers.IntegerField(required=False),
            "user_id": serializers.IntegerField(required=False),
            "companyid": serializers.IntegerField(required=False),
            "company_id": serializers.IntegerField(required=False),
        }
    ),
    responses={201: OpenApiResponse(description="Supplier onboarded successfully"), 400: OpenApiResponse(description="Bad request"), 404: OpenApiResponse(description="Not found")}
)
@api_view(['POST'])
def onboard_supplier(request):
    data = request.data
    try:
        if request.user.role != 'company':
            return Response({'error': 'Only a company account can onboard suppliers.'}, status=status.HTTP_403_FORBIDDEN)
        phone = data.get('phone')
        username = data.get('username')
        # determine company context (accept either userid or companyid)
        company = None
        user_id = data.get('userid') or data.get('user_id')
        company_id = data.get('companyid') or data.get('company_id')
        requested_company_id = company_id or user_id
        try:
            requested_company_id = int(requested_company_id)
        except (TypeError, ValueError):
            return Response({'error': 'A valid company ID is required.'}, status=status.HTTP_400_BAD_REQUEST)
        if requested_company_id not in {request.user.user_id, request.user.company_id}:
            return Response({'error': 'Not authorized for this company.'}, status=status.HTTP_403_FORBIDDEN)
        if user_id:
            try:
                user_obj = Users.objects.select_related('companyid').get(userid=user_id)
                company = user_obj.companyid
            except Users.DoesNotExist:
                company = Company.objects.filter(companyid=user_id).first()
        elif company_id:
            try:
                company = Company.objects.get(companyid=company_id)
            except Company.DoesNotExist:
                user_obj = Users.objects.filter(userid=company_id).select_related('companyid').first()
                company = user_obj.companyid if user_obj else None

        if not company or company.companyid != request.user.company_id:
            return Response({'error': 'Not authorized for this company.'}, status=status.HTTP_403_FORBIDDEN)

        with transaction.atomic():
            if phone and Supplieruser.objects.filter(supplieruserphone=phone).exists():
                return Response({'error': 'Supplier with this phone already exists'}, status=status.HTTP_400_BAD_REQUEST)

            if username and Supplieruser.objects.filter(supplierusername=username).exists():
                return Response({'error': 'Username already taken'}, status=status.HTTP_400_BAD_REQUEST)

            supplier_user = Supplieruser.objects.create(
                suppliername=data.get('suppliername') or data.get('name'),
                supplierusername=username,
                supplieruserpassword=hash_password(data.get('password')),
                supplieruserphone=phone,
                supplieruseremail=data.get('email'),
                supplierusergstnumber=data.get('gst_number'),
                supplieruseraddress=data.get('address'),
                location_coordinates=data.get('location_coordinates')
            )

            # If company context is provided, ensure a local Supplier entry exists for that company
            if company:
                gst = data.get('gst_number')
                local_supplier = None
                if phone:
                    local_supplier = Supplier.objects.filter(companyid=company, supplierphonenumber=phone).first()
                if not local_supplier and gst:
                    local_supplier = Supplier.objects.filter(companyid=company, suppliergst=gst).first()
                if not local_supplier:
                    local_supplier = Supplier.objects.create(
                        suppliername=data.get('name') or supplier_user.suppliername,
                        supplierphonenumber=phone,
                        supplieraddress=data.get('address'),
                        supplieremail=data.get('email'),
                        suppliergst=gst,
                        isconnected=1,
                        companyid=company,
                        location_coordinates=data.get('location_coordinates')
                    )
                else:
                    # Mark existing local supplier as connected
                    update_fields = []
                    if not local_supplier.isconnected:
                        local_supplier.isconnected = 1
                        update_fields.append('isconnected')
                    coords = data.get('location_coordinates') or getattr(supplier_user, 'location_coordinates', None)
                    if coords and local_supplier.location_coordinates != coords:
                        local_supplier.location_coordinates = coords
                        update_fields.append('location_coordinates')
                    if update_fields:
                        local_supplier.save(update_fields=update_fields)
                # Link the SupplierUser to the local Supplier via FK
                supplier_user.supplierid = local_supplier
                supplier_user.save(update_fields=['supplierid'])

        resp = {
            'success': True,
            'id': supplier_user.supplieruserid,
            'supplier_user_id': supplier_user.supplieruserid,
            'supplierid': supplier_user.supplierid_id,
            'supplier_id': supplier_user.supplierid_id,
            'username': supplier_user.supplierusername,
            'message': 'Successfully onboarded the supplier'
        }

        return Response(resp, status=status.HTTP_201_CREATED)
    except Exception as e:
        return Response({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)


def _commitment_coin_cost(bill_amount, extension_count):
    """
    B2B Commitment Due Date Extension Formula:
      - 1st extension (count=0): 10% of bill amount
      - 2nd extension (count=1): 11% of bill amount
      - 3rd extension (count=2): 12% of bill amount
      - 4th+ extension (count>=3): escalates +1% per extension (13%, 14%, 15%...).
      - No maximum extension limit.
    """
    count = max(0, int(extension_count or 0))
    rate = (10 + count) / 100.0

    amt = float(bill_amount or 0)
    if amt <= 0:
        amt = 1000.0
    return max(0, int(round(amt * rate)))


def _supplier_local_ids(supplier_user_id):
    supplier_user = Supplieruser.objects.filter(supplieruserid=supplier_user_id).first()
    if not supplier_user:
        return []
    match = Q()
    if supplier_user.supplieruserphone:
        match |= Q(supplierphonenumber=supplier_user.supplieruserphone)
    if supplier_user.supplierusergstnumber:
        match |= Q(suppliergst=supplier_user.supplierusergstnumber)
    if supplier_user.suppliername:
        match |= Q(suppliername__iexact=supplier_user.suppliername.strip())
    if supplier_user.supplierid:
        match |= Q(supplierid=supplier_user.supplierid_id)
        if supplier_user.supplierid.supplierphonenumber:
            match |= Q(supplierphonenumber=supplier_user.supplierid.supplierphonenumber)
        if supplier_user.supplierid.suppliergst:
            match |= Q(suppliergst=supplier_user.supplierid.suppliergst)
        if supplier_user.supplierid.suppliername:
            match |= Q(suppliername__iexact=supplier_user.supplierid.suppliername.strip())
    if not match:
        return []
    return list(Supplier.objects.filter(match).values_list('supplierid', flat=True))


@api_view(['GET', 'POST'])
@authentication_classes([RoleTokenAuthentication])
@permission_classes([IsAuthenticated])
def bill_commitments_view(request, bill_no=None):
    if request.method == 'POST':
        data = request.data
        b_no = str(data.get('bill_no') or bill_no or '').strip()
        if not b_no:
            return Response({'error': 'bill_no is required'}, status=status.HTTP_400_BAD_REQUEST)

        new_due = str(data.get('new_due_date') or '').strip()
        prev_due = str(data.get('previous_due_date') or '').strip()
        narration = str(data.get('narration') or '')
        try:
            ext_days = int(data.get('extension_days') or 0)
            from datetime import datetime
            due_date_val = datetime.strptime(new_due, '%Y-%m-%d').date()
        except (TypeError, ValueError):
            return Response({'error': 'A valid extension_days and new_due_date are required.'}, status=status.HTTP_400_BAD_REQUEST)
        if ext_days <= 0 or ext_days > 365:
            return Response({'error': 'extension_days must be between 1 and 365.'}, status=status.HTTP_400_BAD_REQUEST)

        bill_id = data.get('bill_id')
        company_id = data.get('company_id')
        supplier_id = data.get('supplier_id')
        charge_company_wallet = data.get('charge_company_wallet') is True

        user_role = getattr(request.user, 'role', None)
        user_company_id = getattr(request.user, 'company_id', None)

        if user_role == 'company':
            if not company_id and user_company_id:
                company_id = user_company_id
            elif company_id and user_company_id and int(company_id) != user_company_id:
                return Response({'error': 'Not authorized for this company.'}, status=status.HTTP_403_FORBIDDEN)
            charge_company_wallet = True
        elif user_role == 'supplier':
            if charge_company_wallet:
                return Response({'error': 'Supplier commitments cannot charge a company wallet.'}, status=status.HTTP_403_FORBIDDEN)
        elif user_role in ['executive', 'manager', 'admin']:
            pass
        else:
            return Response({'error': 'Not authorized to create commitments.'}, status=status.HTTP_403_FORBIDDEN)

        matched_su_id = None
        try:
            with transaction.atomic():
                bill_query = SupplierBill.objects.select_related('supplierid')
                bill = None
                if bill_id:
                    bill = bill_query.filter(supplierbillid=bill_id, supplierbillno=b_no).first()
                if bill is None:
                    bill = bill_query.filter(supplierbillno=b_no).order_by('supplierbillid').first()

                if bill:
                    bill_id = bill.supplierbillid
                    if not supplier_id:
                        supplier_id = bill.supplierid_id
                    bill_company_id = bill.supplierid.companyid_id if bill.supplierid else None
                    if charge_company_wallet:
                        if not company_id and bill_company_id:
                            company_id = bill_company_id
                        elif company_id and bill_company_id and int(company_id) != bill_company_id:
                            return Response({'error': 'The company does not own this bill.'}, status=status.HTTP_403_FORBIDDEN)
                        company = Company.objects.select_for_update().filter(companyid=bill_company_id).first()
                        if not company:
                            return Response({'error': 'Company not found.'}, status=status.HTTP_404_NOT_FOUND)
                        extension_count = Commitment.objects.filter(
                            bill_no=b_no,
                            company_id=bill_company_id,
                            supplier_id=supplier_id,
                        ).count()

                        # No maximum extension limit per user requirement
                        bill_amt = float(bill.supplierbillamount or bill.balance or 0)
                        coin_cost = _commitment_coin_cost(bill_amt, extension_count)
                        current_balance = getattr(company, 'premium_tokens_balance', 0) or 0

                        if coin_cost > 0:
                            if current_balance < coin_cost:
                                return Response({
                                    'success': False,
                                    'error': f'Insufficient Premium Tokens. Required: {coin_cost}, Available: {current_balance}',
                                    'coins_balance': current_balance,
                                    'premium_tokens_balance': current_balance,
                                    'required': coin_cost,
                                }, status=status.HTTP_400_BAD_REQUEST)

                            # Deduct from company premium tokens
                            company.premium_tokens_balance = current_balance - coin_cost
                            company.save(update_fields=['premium_tokens_balance'])

                            # Step 2.4: Direct Token Transfer to Supplier
                            supplier = Supplier.objects.filter(supplierid=supplier_id).first()
                            matched_su_id = None
                            if supplier:
                                s_curr = getattr(supplier, 'premium_tokens_balance', 0) or 0
                                supplier.premium_tokens_balance = s_curr + coin_cost
                                supplier.save(update_fields=['premium_tokens_balance'])

                                # Also credit the corresponding Supplieruser
                                match_su = Q(supplierid=supplier_id)
                                if supplier.supplierphonenumber:
                                    match_su |= Q(supplieruserphone=supplier.supplierphonenumber)
                                if supplier.suppliergst:
                                    match_su |= Q(supplierusergstnumber=supplier.suppliergst)
                                su_obj = Supplieruser.objects.filter(match_su).first()
                                if su_obj:
                                    matched_su_id = su_obj.supplieruserid
                                    su_curr = getattr(su_obj, 'premium_tokens_balance', 0) or 0
                                    su_obj.premium_tokens_balance = su_curr + coin_cost
                                    su_obj.save(update_fields=['premium_tokens_balance'])
                    else:
                        if supplier_id not in _supplier_local_ids(request.user.supplier_user_id):
                            return Response({'error': 'Not authorized for this supplier bill.'}, status=status.HTTP_403_FORBIDDEN)
                        company_id = bill_company_id
                else:
                    return Response({'error': 'Bill not found.'}, status=status.HTTP_404_NOT_FOUND)

                commitment = Commitment.objects.create(
                    bill_no=b_no,
                    bill_id=bill_id,
                    company_id=company_id,
                    supplier_id=supplier_id,
                    previous_due_date=prev_due,
                    new_due_date=new_due,
                    bill_due_date=due_date_val,
                    extension_days=ext_days,
                    narration=narration,
                )

                if bill:
                    SupplierBill.objects.filter(supplierbillid=bill.supplierbillid).update(
                        supplierbillduedate=due_date_val,
                    )

                if charge_company_wallet:
                    try:
                        from products.models import PremiumTokenTransaction
                        cid = int(company_id) if company_id else None
                        sid = int(supplier_id) if supplier_id else None
                        bid = int(bill_id) if bill_id else (bill.supplierbillid if bill else None)
                        PremiumTokenTransaction.objects.create(
                            company_id=cid,
                            supplier_id=sid,
                            supplier_user_id=matched_su_id or getattr(request.user, 'supplier_user_id', None),
                            bill_no=b_no,
                            bill_id=bid,
                            amount=int(coin_cost or 0),
                            transaction_type='due_date_extension',
                            company_balance_after=getattr(company, 'premium_tokens_balance', None),
                            supplier_balance_after=getattr(supplier, 'premium_tokens_balance', None) if supplier else None,
                            extension_days=int(ext_days or 0),
                            note=f'Bill #{b_no} extended by {ext_days} days (Direct Commitment)',
                        )
                    except Exception as ptt_e:
                        logger.warning(f'Failed to log PremiumTokenTransaction: {ptt_e}')

            response_data = CommitmentSerializer(commitment).data
            if charge_company_wallet:
                response_data['coins_balance'] = getattr(company, 'premium_tokens_balance', 0)
                response_data['premium_tokens_balance'] = getattr(company, 'premium_tokens_balance', 0)
                response_data['coins_deducted'] = coin_cost
            return Response(response_data, status=status.HTTP_201_CREATED)
        except (TypeError, ValueError) as te:
            logger.error(f'[bill_commitments_view error]: {te}', exc_info=True)
            return Response({'error': f'Invalid parameter: {te}'}, status=status.HTTP_400_BAD_REQUEST)
        except Exception as e:
            return Response({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)

    b_no = bill_no or request.GET.get('bill_no')
    if not b_no:
        return Response({'error': 'bill_no is required'}, status=status.HTTP_400_BAD_REQUEST)

    commitments = Commitment.objects.filter(bill_no=b_no)
    if request.user.role == 'company':
        bill_exists = SupplierBill.objects.filter(
            supplierbillno=b_no,
            supplierid__companyid_id=request.user.company_id,
        ).exists()
        if not bill_exists:
            return Response({'error': 'Not authorized for this bill.'}, status=status.HTTP_403_FORBIDDEN)
        commitments = commitments.filter(company_id=request.user.company_id)
    elif request.user.role == 'supplier':
        supplier_ids = _supplier_local_ids(request.user.supplier_user_id)
        if not supplier_ids or not SupplierBill.objects.filter(
            supplierbillno=b_no,
            supplierid_id__in=supplier_ids,
        ).exists():
            return Response({'error': 'Not authorized for this bill.'}, status=status.HTTP_403_FORBIDDEN)
        commitments = commitments.filter(supplier_id__in=supplier_ids)
    else:
        return Response({'error': 'Not authorized to read commitments.'}, status=status.HTTP_403_FORBIDDEN)
    commitments = commitments.order_by('-created_at')
    serializer = CommitmentSerializer(commitments, many=True)
    return Response(serializer.data, status=status.HTTP_200_OK)


@extend_schema(
    parameters=[
        OpenApiParameter(name="user_id", description="Company / User ID", required=False, type=OpenApiTypes.INT),
        OpenApiParameter(name="company_id", description="Company ID", required=False, type=OpenApiTypes.INT),
        OpenApiParameter(name="search", description="Search query", required=False, type=OpenApiTypes.STR),
    ],
    responses={200: OpenApiResponse(description="List of available unconnected suppliers")}
)
@api_view(['GET'])
def get_available_suppliers(request):
    if request.user.role != 'company':
        return Response({'error': 'Only a company account can search available suppliers.'}, status=status.HTTP_403_FORBIDDEN)
    company_user_id = request.GET.get('userid') or request.GET.get('user_id') or request.GET.get('companyid') or request.GET.get('company_id')
    query = request.GET.get('search') or request.GET.get('query') or ''

    if company_user_id:
        try:
            requested_id = int(company_user_id)
        except (TypeError, ValueError):
            return Response({'error': 'Invalid company ID.'}, status=status.HTTP_400_BAD_REQUEST)
        if requested_id not in {request.user.user_id, request.user.company_id}:
            return Response({'error': 'Not authorized for this company.'}, status=status.HTTP_403_FORBIDDEN)
    company = Company.objects.filter(companyid=request.user.company_id).first()
    if not company:
        return Response({'error': 'Company not found.'}, status=status.HTTP_404_NOT_FOUND)

    connected_phones = set()
    connected_gsts = set()
    connected_ids = set()

    if company:
        connected_suppliers = Supplier.objects.filter(companyid=company, isconnected=1)
        connected_phones = {s.supplierphonenumber for s in connected_suppliers if s.supplierphonenumber}
        connected_gsts = {s.suppliergst for s in connected_suppliers if s.suppliergst}
        connected_ids = {s.supplierid for s in connected_suppliers}

    all_suppliers = Supplieruser.objects.all()
    if query.strip():
        q_str = query.strip()
        all_suppliers = all_suppliers.filter(
            Q(suppliername__icontains=q_str) |
            Q(supplierusername__icontains=q_str) |
            Q(supplieruserphone__icontains=q_str) |
            Q(supplierusergstnumber__icontains=q_str) |
            Q(supplieruseraddress__icontains=q_str)
        )

    from django.db.models import Count
    product_counts = dict(
        SupplierCatalogProduct.objects.filter(
            is_active=True,
        ).values('supplier_user_id').annotate(cnt=Count('supplier_product_id')).values_list('supplier_user_id', 'cnt')
    )

    map_status_by_su = {}
    conv_by_su = {}
    if company:
        for m in CustomerSupplierMap.objects.filter(customer=company):
            map_status_by_su[m.supplier_user_id] = m.status
        for conv in Conversation.objects.filter(company=company, conversation_type='supplier', supplier_user_id__isnull=False):
            conv_by_su[conv.supplier_user_id] = conv

    result = []
    for su in all_suppliers:
        is_conn = map_status_by_su.get(su.supplieruserid) == 'accepted'
        if not is_conn:
            if su.supplieruserphone and su.supplieruserphone in connected_phones:
                is_conn = True
            elif su.supplierusergstnumber and su.supplierusergstnumber in connected_gsts:
                is_conn = True
            elif su.supplierid_id and su.supplierid_id in connected_ids:
                is_conn = True

        conv = conv_by_su.get(su.supplieruserid)
        conn_status = conv.connection_status if conv else ('accepted' if is_conn else 'none')
        if is_conn and conn_status in ('none', 'disconnected'):
            conn_status = 'accepted'
        if not is_conn and conn_status == 'accepted':
            conn_status = 'disconnected'

        result.append({
            'id': su.supplieruserid,
            'supplier_user_id': su.supplieruserid,
            'supplier_id': su.supplierid_id,
            'name': su.suppliername or su.supplierusername or 'Supplier',
            'phone': su.supplieruserphone or '',
            'gst_number': su.supplierusergstnumber or '',
            'email': su.supplieruseremail or '',
            'address': su.supplieruseraddress or '',
            'location_coordinates': getattr(su, 'location_coordinates', None),
            'supplierlogourl': build_supplier_logo_url(su, request),
            'products_count': product_counts.get(su.supplieruserid, 0),
            'is_connected': is_conn,
            'connection_status': conn_status,
            'conversation_id': conv.id if conv else None,
        })

    return Response(result, status=status.HTTP_200_OK)


@api_view(['POST'])
def send_supplier_connection_request(request):
    """Send a connection request from a company to a registered supplier inside direct Chat."""
    if getattr(request.user, 'role', None) != 'company':
        return Response({'error': 'Only a company account can send supplier requests.'}, status=status.HTTP_403_FORBIDDEN)

    company = Company.objects.filter(companyid=request.user.company_id).first()
    if not company:
        return Response({'error': 'Company not found.'}, status=status.HTTP_404_NOT_FOUND)

    data = request.data
    su_id = data.get('supplier_user_id') or data.get('supplieruserid') or data.get('supplier_id')
    try:
        su = Supplieruser.objects.get(supplieruserid=int(su_id))
    except (Supplieruser.DoesNotExist, TypeError, ValueError):
        return Response({'error': 'Supplier not found.'}, status=status.HTTP_404_NOT_FOUND)

    conv, created = Conversation.objects.get_or_create(
        company=company,
        supplier_user=su,
        conversation_type='supplier',
        defaults={'connection_status': 'pending'},
    )

    is_already_connected = False
    local_q = Q(companyid=company, isconnected=1)
    id_q = Q(pk__in=[])
    if su.supplieruserphone:
        id_q |= Q(supplierphonenumber=su.supplieruserphone)
    if su.supplierusergstnumber:
        id_q |= Q(suppliergst=su.supplierusergstnumber)
    if su.supplierid_id:
        id_q |= Q(supplierid=su.supplierid_id)
    if id_q and Supplier.objects.filter(local_q & id_q).exists() and conv.connection_status == 'accepted':
        is_already_connected = True

    if is_already_connected:
        return Response({
            'success': True,
            'conversation_id': conv.id,
            'connection_status': 'accepted',
            'message': 'Already connected with this supplier.',
        }, status=status.HTTP_200_OK)

    has_pending_req_msg = ChatMessage.objects.filter(
        conversation=conv,
        text_content__startswith='[SUPPLIER_CONNECTION_REQUEST]',
        order_status='pending',
    ).exists()

    if not created and conv.connection_status == 'pending' and has_pending_req_msg:
        return Response({
            'success': True,
            'conversation_id': conv.id,
            'connection_status': 'pending',
            'message': 'Connection request already pending.',
        }, status=status.HTTP_200_OK)

    conv.connection_status = 'pending'
    conv.save(update_fields=['connection_status', 'updated_at'])

    ChatMessage.objects.filter(
        conversation=conv,
        text_content__startswith='[SUPPLIER_CONNECTION_REQUEST]',
        order_status='pending',
    ).update(order_status='cancelled')

    req_msg = ChatMessage.objects.create(
        conversation=conv,
        sender_type='company',
        text_content=f'[SUPPLIER_CONNECTION_REQUEST]\n{company.companyname} wants to connect and import products from your catalog.',
        order_status='pending',
    )
    conv.updated_at = req_msg.timestamp
    conv.save(update_fields=['updated_at'])

    notify_chat_message(
        conversation=conv,
        sender_type='company',
        text_content='[SUPPLIER_CONNECTION_REQUEST]',
    )

    return Response({
        'success': True,
        'conversation_id': conv.id,
        'message_id': req_msg.id,
        'connection_status': 'pending',
    }, status=status.HTTP_200_OK)


@api_view(['POST'])
def respond_supplier_connection_request(request, conversation_id):
    """Accept or decline a company connection request inside the direct Supplier Chat."""
    if getattr(request.user, 'role', None) not in {'supplier', 'admin'}:
        return Response({'error': 'Only a supplier account can respond to this request.'}, status=status.HTTP_403_FORBIDDEN)

    conv = Conversation.objects.select_related('company', 'supplier_user').filter(
        id=conversation_id,
        conversation_type='supplier',
    ).first()
    if not conv:
        return Response({'error': 'Conversation not found.'}, status=status.HTTP_404_NOT_FOUND)

    if request.user.role == 'supplier' and conv.supplier_user_id != request.user.supplier_user_id:
        return Response({'error': 'Not authorized for this conversation.'}, status=status.HTTP_403_FORBIDDEN)

    action = (request.data.get('action') or '').strip().lower()
    if action not in ('accept', 'decline'):
        return Response({'error': "action must be 'accept' or 'decline'."}, status=status.HTTP_400_BAD_REQUEST)

    su = conv.supplier_user
    company = conv.company
    new_status = 'accepted' if action == 'accept' else 'declined'

    with transaction.atomic():
        if action == 'accept' and su and company:
            local_supplier = None
            if su.supplieruserphone:
                local_supplier = Supplier.objects.filter(
                    companyid=company, supplierphonenumber=su.supplieruserphone
                ).first()
            if not local_supplier and su.supplierusergstnumber:
                local_supplier = Supplier.objects.filter(
                    companyid=company, suppliergst=su.supplierusergstnumber
                ).first()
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

            csm, created_csm = CustomerSupplierMap.objects.get_or_create(
                supplier_user=su,
                customer=company,
                defaults={'status': 'accepted'},
            )
            if not created_csm and csm.status != 'accepted':
                csm.status = 'accepted'
                csm.save(update_fields=['status', 'updated_at'])
        elif action == 'decline' and su and company:
            CustomerSupplierMap.objects.filter(
                supplier_user=su,
                customer=company,
            ).update(status='declined')

        conv.connection_status = new_status
        ChatMessage.objects.filter(
            conversation=conv,
            text_content__startswith='[SUPPLIER_CONNECTION_REQUEST]',
        ).update(order_status=new_status)

        status_text = (
            f'[SUPPLIER_ACCEPTED]\n{su.suppliername if su and su.suppliername else "Supplier"} accepted your connection request. You can now add products from their catalog.'
            if action == 'accept'
            else f'[SUPPLIER_DECLINED]\n{su.suppliername if su and su.suppliername else "Supplier"} declined the connection request.'
        )
        reply_msg = ChatMessage.objects.create(
            conversation=conv,
            sender_type='supplier',
            text_content=status_text,
            order_status=new_status,
        )
        conv.updated_at = reply_msg.timestamp
        conv.save(update_fields=['connection_status', 'updated_at'])

    notify_chat_message(
        conversation=conv,
        sender_type='supplier',
        text_content='[SUPPLIER_ACCEPTED]' if action == 'accept' else '[SUPPLIER_DECLINED]',
    )

    return Response({
        'success': True,
        'conversation_id': conv.id,
        'connection_status': new_status,
        'message_id': reply_msg.id,
    }, status=status.HTTP_200_OK)


@api_view(['GET'])
def get_product_suppliers(request, product_id):
    """Return all suppliers associated with / supplying a specific product."""
    try:
        from products.models import SupplierProduct, Supplier
        supplier_products = SupplierProduct.objects.filter(product_id=product_id).select_related('supplier')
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
