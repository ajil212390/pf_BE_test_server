from django.conf import settings
from django.db.models import Q
from rest_framework import status
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from ..api_auth import issue_access_token
from ..models import CompanyUser, EndUser, SupplierUser
from ..password_utils import hash_password, verify_and_upgrade_password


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


@api_view(['POST'])
@authentication_classes([])
@permission_classes([AllowAny])
def login_user(request):
    username = (request.data.get('username') or '').strip()
    password = request.data.get('userpassword') or request.data.get('password')

    if not username or not password:
        return Response({'error': 'Username and password are required.'}, status=status.HTTP_400_BAD_REQUEST)

    user = CompanyUser.objects.select_related('company').filter(
        Q(company_user_name__iexact=username) | Q(company__company_phone=username)
    ).first()
    if not user:
        return Response({'error': 'Username not found.'}, status=status.HTTP_404_NOT_FOUND)

    if verify_and_upgrade_password(user, 'company_user_password', password):
        company = user.company
        cat = getattr(company, 'company_category', None) if company else None
        role = 'admin' if user.company_user_name.strip().lower() == 'admin' else 'company'
        return Response({
            'message': 'Login successful',
            'access_token': issue_access_token(
                role,
                user.company_user_id,
                company_id=company.companyid if company else None,
            ),
            'userid': user.company_user_id,
            'user_id': user.company_user_id,
            'username': user.company_user_name,
            'useremail': '',
            'companyid': company.companyid if company else None,
            'company_id': company.companyid if company else None,
            'companyname': company.company_name if company else '',
            'companyphonenumber': (company.company_phone if company else '') or '',
            'companygstnumber': (company.company_gst if company else '') or '',
            'companyaddress': (company.company_address if company else '') or '',
            'location_coordinates': (company.company_coordinates if company else None),
            'companylogourl': _build_media_url(company.company_logo_path, request) if company else None,
            'categoryid': cat.company_category_id if cat else None,
            'company_category_id': cat.company_category_id if cat else None,
            'categoryname': cat.company_category_name if cat else '',
        }, status=status.HTTP_200_OK)

    return Response({'error': 'Incorrect password.'}, status=status.HTTP_401_UNAUTHORIZED)


@api_view(['POST'])
@authentication_classes([])
@permission_classes([AllowAny])
def login_supplier(request):
    data = request.data
    username_or_phone = (
        data.get('supplierusername')
        or data.get('username')
        or data.get('supplieruserphone')
        or data.get('phone')
        or ''
    ).strip()
    password = data.get('supplieruserpassword') or data.get('password')

    if not username_or_phone or not password:
        return Response(
            {'error': 'Username (or phone) and password are required.'},
            status=status.HTTP_400_BAD_REQUEST,
        )

    su = SupplierUser.objects.select_related('supplier').filter(
        Q(supplier_user_name__iexact=username_or_phone)
        | Q(supplier__supplier_phone=username_or_phone)
    ).first()
    if not su:
        return Response({'error': 'Username or phone not found.'}, status=status.HTTP_404_NOT_FOUND)

    if verify_and_upgrade_password(su, 'supplier_user_password', password):
        sup = su.supplier
        return Response({
            'message': 'Login successful',
            'access_token': issue_access_token(
                'supplier',
                su.supplier_user_id,
                supplier_id=sup.supplierid if sup else None,
                supplier_user_id=su.supplier_user_id,
            ),
            'supplieruserid': su.supplier_user_id,
            'supplier_user_id': su.supplier_user_id,
            'supplierid': sup.supplierid if sup else None,
            'supplier_id': sup.supplierid if sup else None,
            'supplierusername': su.supplier_user_name,
            'suppliername': (sup.supplier_name if sup else '') or su.supplier_user_name,
            'supplieruseremail': '',
            'supplieruserphone': (sup.supplier_phone if sup else '') or '',
            'supplierusergstnumber': (sup.supplier_gst if sup else '') or '',
            'supplieruseraddress': (sup.supplier_address if sup else '') or '',
            'location_coordinates': (sup.supplier_coordinates if sup else None),
            'supplierlogourl': _build_media_url(sup.supplier_logo_path, request) if sup else None,
        }, status=status.HTTP_200_OK)

    return Response({'error': 'Incorrect password.'}, status=status.HTTP_401_UNAUTHORIZED)


@api_view(['POST'])
@authentication_classes([])
@permission_classes([AllowAny])
def login_enduser(request):
    username = (request.data.get('endusername') or request.data.get('username') or '').strip()
    password = request.data.get('enduserpassword') or request.data.get('password')

    if not username or not password:
        return Response({'error': 'Username and password are required.'}, status=status.HTTP_400_BAD_REQUEST)

    enduser = EndUser.objects.filter(
        Q(end_user_name__iexact=username) | Q(end_user_phone=username)
    ).first()
    if not enduser:
        return Response({'error': 'Username not found.'}, status=status.HTTP_404_NOT_FOUND)

    if verify_and_upgrade_password(enduser, 'end_user_password', password):
        return Response({
            'message': 'Login successful',
            'access_token': issue_access_token('enduser', enduser.end_user_id),
            'enduserid': enduser.end_user_id,
            'endusername': enduser.end_user_name,
            'enduseremail': enduser.end_user_email or '',
            'enduserphone': enduser.end_user_phone or '',
            'enduseraddress': enduser.end_user_address or '',
        }, status=status.HTTP_200_OK)

    return Response({'error': 'Incorrect password.'}, status=status.HTTP_401_UNAUTHORIZED)


@api_view(['POST'])
@authentication_classes([])
@permission_classes([AllowAny])
def register_enduser(request):
    data = request.data
    username = (data.get('endusername') or data.get('username') or '').strip()
    raw_password = data.get('enduserpassword') or data.get('password')
    phone = (data.get('enduserphone') or data.get('phone') or '').strip()
    email = (data.get('enduseremail') or data.get('email') or '').strip() or None
    address = (data.get('enduseraddress') or data.get('address') or '').strip() or None

    if not username or not raw_password or not phone:
        return Response(
            {'error': 'endusername, enduserpassword, and enduserphone are required.'},
            status=status.HTTP_400_BAD_REQUEST,
        )
    if EndUser.objects.filter(end_user_name__iexact=username).exists():
        return Response({'error': 'Username already taken.'}, status=status.HTTP_400_BAD_REQUEST)

    enduser = EndUser.objects.create(
        end_user_name=username,
        end_user_password=hash_password(raw_password),
        end_user_phone=phone,
        end_user_email=email,
        end_user_address=address,
    )
    return Response({
        'message': 'Registration successful',
        'access_token': issue_access_token('enduser', enduser.end_user_id),
        'enduserid': enduser.end_user_id,
        'endusername': enduser.end_user_name,
        'enduseremail': enduser.end_user_email or '',
        'enduserphone': enduser.end_user_phone or '',
    }, status=status.HTTP_201_CREATED)
