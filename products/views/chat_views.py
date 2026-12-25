import os
import time
import uuid
from datetime import timedelta

from django.conf import settings
from django.core.files.storage import default_storage
from django.db import transaction
from django.db.models import F, Q
from django.utils import timezone
from rest_framework import status
from rest_framework.decorators import api_view, authentication_classes, parser_classes, permission_classes
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from ..fcm_utils import (
    get_recipient_tokens,
    notify_bill_sent,
    notify_chat_message,
    notify_new_order,
    notify_order_locked,
    notify_order_packed,
    notify_order_picked_up,
    notify_order_status,
    notify_token_credit,
    notify_token_debit,
    send_push,
)
from ..models import (
    ChatMessage,
    CoinTransaction,
    Company,
    CompanyImage,
    CompanySupplierMap,
    CompanyUser,
    Conversation,
    CustomerOrder,
    CustomerOrderItem,
    DeviceFCMToken,
    EndUser,
    GlobalProduct,
    PremiumTokenTransaction,
    ProductMapping,
    Supplier,
    SupplierExecutive,
    SupplierOrder,
    SupplierOrderItem,
    SupplierProducts,
    SupplierUser,
)
from .supplier_product_views import _build_media_url


def _to_int(val):
    try:
        parsed = int(val)
        return parsed if parsed > 0 else None
    except (TypeError, ValueError):
        return None


def _save_chat_media(uploaded_file, folder):
    if not uploaded_file:
        return ''
    ext = os.path.splitext(uploaded_file.name or '')[1].lower()
    if not ext or len(ext) > 10:
        ext = '.bin'
    rel_path = f'{folder}/{uuid.uuid4().hex}{ext}'
    return default_storage.save(rel_path, uploaded_file)


def _resolve_or_create_company_buyer_enduser(buyer_company_id, company_name=None):
    comp = Company.objects.filter(companyid=buyer_company_id).first()
    base_name = (company_name or (comp.company_name if comp else '') or f'Company #{buyer_company_id}').strip()
    eu = EndUser.objects.filter(end_user_name__iexact=base_name).first()
    if not eu:
        eu = EndUser.objects.filter(end_user_name__iexact=f'{base_name} (Store)').first()
    if not eu:
        eu = EndUser.objects.create(
            end_user_name=base_name[:200],
            end_user_password='',
            end_user_phone=(comp.company_phone if comp and comp.company_phone else '')[:200],
        )
    return eu


def _user_can_access_conversation(user, conv):
    role = getattr(user, 'role', None)
    if role == 'admin':
        return True
    if role == 'company':
        comp_id = getattr(user, 'company_id', None)
        if comp_id == conv.company_id:
            return True
        if comp_id and conv.end_user_id:
            comp = Company.objects.filter(companyid=comp_id).first()
            if comp and conv.end_user and (conv.end_user.end_user_name or '').strip().lower() in {
                (comp.company_name or '').strip().lower(),
                f'{(comp.company_name or "").strip().lower()} (store)',
            }:
                return True
        return False
    if role == 'enduser':
        return conv.end_user_id == getattr(user, 'user_id', None)
    if role == 'supplier':
        return (
            conv.supplier_id == getattr(user, 'supplier_id', None)
            or conv.supplier_user_id == getattr(user, 'supplier_user_id', None)
        )
    if role == 'executive':
        return conv.executive_id == getattr(user, 'executive_id', None)
    return False


def _serialize_message(msg, request=None):
    return {
        'id': msg.id,
        'conversation_id': msg.conversation_id,
        'sender_type': msg.sender_type,
        'message_type': msg.message_type,
        'text_content': msg.text_content or '',
        'audio_url': _build_media_url(msg.audio_file, request),
        'image_url': _build_media_url(msg.image_file, request),
        'duration': msg.duration,
        'waveform': msg.waveform,
        'is_read': bool(msg.is_read),
        'order_status': msg.order_status or 'pending',
        'commitment_coins_locked': msg.commitment_coins_locked,
        'is_customer_confirmed': bool(msg.is_customer_confirmed),
        'is_pack_confirmed': bool(msg.is_pack_confirmed),
        'is_coins_refunded': bool(msg.is_coins_refunded),
        'is_picked_up': bool(msg.is_picked_up),
        'pack_confirmed_at': msg.pack_confirmed_at.isoformat() if msg.pack_confirmed_at else None,
        'expires_at': msg.expires_at.isoformat() if msg.expires_at else None,
        'timestamp': msg.timestamp.isoformat() if msg.timestamp else None,
    }


def _first_company_gallery_map(company_ids, request=None):
    ids = {cid for cid in company_ids if cid}
    if not ids:
        return {}
    gallery_map = {}
    for img_row in CompanyImage.objects.filter(company_id__in=ids).order_by('id'):
        if img_row.company_id not in gallery_map:
            url = _build_media_url(img_row.image_path, request)
            if url:
                gallery_map[img_row.company_id] = url
    return gallery_map


def _serialize_conversation(conv, viewer_sender_type='', request=None, gallery_map=None):
    last_msg = conv.messages.order_by('-id').first()
    if last_msg:
        if (last_msg.text_content or '').strip():
            last_preview = last_msg.text_content.strip()
        elif last_msg.audio_file:
            last_preview = 'Voice message'
        elif last_msg.image_file:
            last_preview = 'Photo'
        else:
            last_preview = ''
        last_sender = last_msg.sender_type
        has_audio = bool(last_msg.audio_file)
    else:
        last_preview = ''
        last_sender = ''
        has_audio = False

    unread_qs = conv.messages.filter(is_read=False)
    if viewer_sender_type:
        unread_qs = unread_qs.exclude(sender_type=viewer_sender_type)
    unread_count = unread_qs.count()

    has_company_reply = conv.messages.filter(sender_type='company').exists()
    if conv.conversation_type == 'supplier':
        is_accepted = conv.connection_status == 'accepted'
    else:
        is_accepted = conv.connection_status == 'accepted' or has_company_reply

    comp = conv.company
    eu = conv.end_user
    sup = conv.supplier or (conv.supplier_user.supplier if conv.supplier_user else None)
    su = conv.supplier_user
    exe = conv.executive

    comp_logo_url = _build_media_url(comp.company_logo_path if comp else '', request)
    if not comp_logo_url and conv.company_id:
        if gallery_map is not None:
            comp_logo_url = gallery_map.get(conv.company_id)
        else:
            first_img = CompanyImage.objects.filter(company_id=conv.company_id).order_by('id').first()
            if first_img:
                comp_logo_url = _build_media_url(first_img.image_path, request)

    sup_name = (
        (sup.supplier_name if sup and sup.supplier_name else '')
        or (su.supplier_user_name if su and su.supplier_user_name else '')
        or ('Supplier' if conv.conversation_type == 'supplier' else '')
    )
    comp_name = comp.company_name if comp else ''
    eu_name = eu.end_user_name if eu else ''
    exe_name = exe.executive_name if exe else ''

    if viewer_sender_type == 'company':
        if conv.conversation_type == 'supplier':
            display_name = sup_name
        elif conv.conversation_type == 'executive':
            display_name = exe_name or sup_name
        else:
            display_name = eu_name
    elif viewer_sender_type in {'supplier', 'enduser', 'executive'}:
        display_name = comp_name
    else:
        display_name = eu_name or sup_name or exe_name or comp_name

    return {
        'id': conv.id,
        'conversation_id': conv.id,
        'name': display_name,
        'company_id': conv.company_id,
        'companyid': conv.company_id,
        'company_name': comp_name,
        'company_phone': comp.company_phone if comp else '',
        'company_logo_url': comp_logo_url,
        'enduser_id': conv.end_user_id,
        'enduser_name': eu_name,
        'enduser_phone': eu.end_user_phone if eu else '',
        'supplier_id': sup.supplierid if sup else conv.supplier_id,
        'supplier_user_id': conv.supplier_user_id,
        'supplier_name': sup_name,
        'supplier_phone': sup.supplier_phone if sup else '',
        'supplier_logo_url': _build_media_url(sup.supplier_logo_path if sup else '', request),
        'executive_id': conv.executive_id,
        'executive_name': exe_name,
        'conversation_type': conv.conversation_type,
        'is_supplier_conv': conv.conversation_type == 'supplier',
        'is_direct_supplier_conv': conv.conversation_type == 'supplier',
        'is_allocated': conv.conversation_type in {'supplier', 'executive'},
        'connection_status': conv.connection_status,
        'is_accepted': is_accepted,
        'trusted_customer': bool(getattr(conv, 'trusted_customer', False)),
        'is_established': has_company_reply or conv.messages.exists(),
        'has_company_replied': has_company_reply,
        'last_message': last_preview,
        'last_message_sender': last_sender,
        'has_audio': has_audio,
        'unread_count': unread_count,
        'has_unread': unread_count > 0,
        'updated_at': conv.updated_at.isoformat() if conv.updated_at else None,
    }


def _conv_base_qs():
    return Conversation.objects.select_related(
        'company', 'end_user', 'supplier', 'supplier_user', 'supplier_user__supplier', 'executive'
    )


@api_view(['GET'])
def company_conversations_list(request, company_id):
    role = getattr(request.user, 'role', None)
    if role not in {'company', 'admin'} or (role == 'company' and getattr(request.user, 'company_id', None) != company_id):
        return Response({'error': 'Not authorized.'}, status=status.HTTP_403_FORBIDDEN)
    convs = list(
        _conv_base_qs()
        .filter(company_id=company_id, conversation_type='customer', end_user__isnull=False)
        .order_by('-updated_at')
    )
    gmap = _first_company_gallery_map([c.company_id for c in convs], request)
    return Response([_serialize_conversation(c, 'company', request, gallery_map=gmap) for c in convs], status=status.HTTP_200_OK)


@api_view(['GET'])
def company_executive_conversations_list(request, company_id):
    role = getattr(request.user, 'role', None)
    if role not in {'company', 'admin'} or (role == 'company' and getattr(request.user, 'company_id', None) != company_id):
        return Response({'error': 'Not authorized.'}, status=status.HTTP_403_FORBIDDEN)
    convs = list(
        _conv_base_qs()
        .filter(company_id=company_id, conversation_type__in=['executive', 'supplier'])
        .order_by('-updated_at')
    )
    gmap = _first_company_gallery_map([c.company_id for c in convs], request)
    items = []
    for c in convs:
        payload = _serialize_conversation(c, 'company', request, gallery_map=gmap)
        if c.conversation_type == 'supplier' and payload['supplier_name']:
            payload['company_name'] = payload['supplier_name']
            payload['name'] = payload['supplier_name']
        items.append(payload)
    return Response(items, status=status.HTTP_200_OK)


@api_view(['GET'])
def enduser_conversations_list(request, enduser_id):
    role = getattr(request.user, 'role', None)
    if role not in {'enduser', 'admin'} or (role == 'enduser' and getattr(request.user, 'user_id', None) != enduser_id):
        return Response({'error': 'Not authorized.'}, status=status.HTTP_403_FORBIDDEN)
    convs = list(_conv_base_qs().filter(end_user_id=enduser_id).order_by('-updated_at'))
    gmap = _first_company_gallery_map([c.company_id for c in convs], request)
    return Response([_serialize_conversation(c, 'enduser', request, gallery_map=gmap) for c in convs], status=status.HTTP_200_OK)


@api_view(['GET'])
def supplier_direct_conversations_list(request, supplier_user_id):
    role = getattr(request.user, 'role', None)
    if role not in {'supplier', 'admin'}:
        return Response({'error': 'Not authorized.'}, status=status.HTTP_403_FORBIDDEN)
    su = SupplierUser.objects.select_related('supplier').filter(supplier_user_id=supplier_user_id).first()
    sup_id = su.supplier_id if su else supplier_user_id
    claim_sup_id = getattr(request.user, 'supplier_id', None)
    claim_su_id = getattr(request.user, 'supplier_user_id', None)
    if role == 'supplier' and not (
        (claim_sup_id and claim_sup_id == sup_id)
        or (claim_su_id and claim_su_id == supplier_user_id)
    ):
        return Response({'error': 'Not authorized.'}, status=status.HTTP_403_FORBIDDEN)
    convs = list(
        _conv_base_qs()
        .filter(Q(supplier_user_id=supplier_user_id) | Q(supplier_id=sup_id))
        .order_by('-updated_at')
    )
    gmap = _first_company_gallery_map([c.company_id for c in convs], request)
    return Response([_serialize_conversation(c, 'supplier', request, gallery_map=gmap) for c in convs], status=status.HTTP_200_OK)


@api_view(['GET'])
def executive_conversations_list(request, executive_id):
    role = getattr(request.user, 'role', None)
    if role not in {'executive', 'admin'} or (role == 'executive' and getattr(request.user, 'executive_id', None) != executive_id):
        return Response({'error': 'Not authorized.'}, status=status.HTTP_403_FORBIDDEN)
    convs = list(_conv_base_qs().filter(executive_id=executive_id).order_by('-updated_at'))
    gmap = _first_company_gallery_map([c.company_id for c in convs], request)
    return Response([_serialize_conversation(c, 'executive', request, gallery_map=gmap) for c in convs], status=status.HTTP_200_OK)


@api_view(['GET'])
def conversation_details_view(request, conversation_id=None):
    conv = None
    if conversation_id:
        conv = _conv_base_qs().filter(id=conversation_id).first()
    else:
        cid = _to_int(request.query_params.get('company_id'))
        eid = _to_int(request.query_params.get('enduser_id'))
        exid = _to_int(request.query_params.get('executive_id'))
        if cid and eid:
            conv = _conv_base_qs().filter(company_id=cid, end_user_id=eid, conversation_type='customer').first()
        elif cid and exid:
            conv = _conv_base_qs().filter(company_id=cid, executive_id=exid, conversation_type='executive').first()
    if not conv:
        return Response({'error': 'Conversation not found.'}, status=status.HTTP_404_NOT_FOUND)
    if not _user_can_access_conversation(request.user, conv):
        return Response({'error': 'Not authorized.'}, status=status.HTTP_403_FORBIDDEN)
    viewer_role = getattr(request.user, 'role', '') or ''
    return Response(_serialize_conversation(conv, viewer_role, request), status=status.HTTP_200_OK)


@api_view(['GET'])
def conversation_messages_list(request, conversation_id):
    conv = Conversation.objects.filter(id=conversation_id).first()
    if not conv:
        return Response({'error': 'Conversation not found.'}, status=status.HTTP_404_NOT_FOUND)
    if not _user_can_access_conversation(request.user, conv):
        return Response({'error': 'Not authorized.'}, status=status.HTTP_403_FORBIDDEN)

    sender_type = (request.query_params.get('sender_type') or '').strip()
    mark_read = (request.query_params.get('mark_read') or 'true').lower() != 'false'
    if mark_read and sender_type:
        ChatMessage.objects.filter(conversation=conv, is_read=False).exclude(sender_type=sender_type).update(is_read=True)

    msgs = list(ChatMessage.objects.filter(conversation=conv).order_by('id'))
    if conv.conversation_type == 'supplier':
        latest_response_id = max(
            (
                m.id for m in msgs
                if (m.text_content or '').startswith('[SUPPLIER_ACCEPTED]')
                or (m.text_content or '').startswith('[SUPPLIER_DECLINED]')
            ),
            default=0,
        )
        if latest_response_id:
            msgs = [
                m for m in msgs
                if not (
                    (m.text_content or '').startswith('[SUPPLIER_CONNECTION_REQUEST]')
                    and m.id < latest_response_id
                )
            ]
    return Response([_serialize_message(m, request) for m in msgs], status=status.HTTP_200_OK)


def _get_or_create_conversation(company_id, enduser_id=None, supplier_user_id=None, executive_id=None, conv_id=None):
    if conv_id:
        existing = Conversation.objects.filter(id=conv_id).first()
        if existing:
            return existing
    if executive_id:
        exe = SupplierExecutive.objects.filter(executiveid=executive_id).first()
        conv, _ = Conversation.objects.get_or_create(
            company_id=company_id,
            executive_id=executive_id,
            conversation_type='executive',
            defaults={'supplier_id': exe.supplier_id if exe else None},
        )
        return conv
    if supplier_user_id:
        su = SupplierUser.objects.filter(supplier_user_id=supplier_user_id).first()
        sup_id = su.supplier_id if su else None
        existing = Conversation.objects.filter(
            company_id=company_id, supplier_user_id=supplier_user_id, conversation_type='supplier'
        ).first()
        if existing:
            return existing
        return Conversation.objects.create(
            company_id=company_id,
            supplier_user_id=su.supplier_user_id if su else None,
            supplier_id=sup_id,
            conversation_type='supplier',
        )
    if enduser_id:
        conv, _ = Conversation.objects.get_or_create(
            company_id=company_id,
            end_user_id=enduser_id,
            conversation_type='customer',
        )
        return conv
    return None


@api_view(['POST'])
@parser_classes([MultiPartParser, FormParser, JSONParser])
def send_chat_message_view(request):
    company_id = _to_int(request.data.get('company_id'))
    enduser_id = _to_int(request.data.get('enduser_id'))
    executive_id = _to_int(request.data.get('executive_id'))
    supplier_user_id = _to_int(request.data.get('supplier_user_id'))
    conv_id = _to_int(request.data.get('conversation_id'))
    sender_type = (request.data.get('sender_type') or '').strip()

    if not sender_type:
        return Response({'error': 'sender_type is required.'}, status=status.HTTP_400_BAD_REQUEST)
    if not company_id and not conv_id:
        return Response({'error': 'company_id or conversation_id is required.'}, status=status.HTTP_400_BAD_REQUEST)

    conv = _get_or_create_conversation(company_id, enduser_id, supplier_user_id, executive_id, conv_id)
    if not conv:
        return Response({'error': 'Could not resolve conversation.'}, status=status.HTTP_400_BAD_REQUEST)
    if not _user_can_access_conversation(request.user, conv):
        return Response({'error': 'Not authorized.'}, status=status.HTTP_403_FORBIDDEN)

    text_content = (request.data.get('text_content') or '').strip()
    img_path = _save_chat_media(request.FILES.get('image_file'), 'chat_images')
    audio_path = _save_chat_media(request.FILES.get('audio_file'), 'chat_audio')
    if not text_content and not img_path and not audio_path:
        return Response({'error': 'Empty message.'}, status=status.HTTP_400_BAD_REQUEST)

    msg_type = 'audio' if audio_path else ('image' if img_path else 'text')
    with transaction.atomic():
        msg = ChatMessage.objects.create(
            conversation=conv,
            sender_type=sender_type,
            message_type=msg_type,
            text_content=text_content or None,
            image_file=img_path or None,
            audio_file=audio_path or None,
            duration=_to_int(request.data.get('duration')),
            waveform=(request.data.get('waveform') or None),
            is_read=False,
        )
        Conversation.objects.filter(id=conv.id).update(updated_at=timezone.now())

    try:
        is_bill = (
            msg_type == 'order_status'
            or '[BILL_SENT]' in text_content
            or '[INVOICE]' in text_content
            or 'bill sent' in text_content.lower()
            or 'bill amount' in text_content.lower()
        )
        if is_bill:
            notify_bill_sent(conv, text_content, sender_type=sender_type)
        else:
            notify_chat_message(
                conversation=conv,
                sender_type=sender_type,
                text_content=text_content,
                has_audio=bool(audio_path),
                has_image=bool(img_path),
            )
    except Exception as _fcm_err:
        print(f'[FCM] Error notifying in send_chat_message_view: {_fcm_err}')

    return Response(
        {'success': True, 'conversation_id': conv.id, 'message': _serialize_message(msg, request)},
        status=status.HTTP_200_OK,
    )


@api_view(['DELETE'])
def delete_chat_message_view(request, message_id):
    msg = ChatMessage.objects.select_related('conversation').filter(id=message_id).first()
    if not msg:
        return Response({'error': 'Message not found.'}, status=status.HTTP_404_NOT_FOUND)
    if not _user_can_access_conversation(request.user, msg.conversation):
        return Response({'error': 'Not authorized.'}, status=status.HTTP_403_FORBIDDEN)
    msg.delete()
    return Response({'success': True}, status=status.HTTP_200_OK)


@api_view(['POST'])
def delete_conversations_view(request):
    ids = request.data.get('conversation_ids') or []
    if not isinstance(ids, list):
        return Response({'error': 'conversation_ids must be a list.'}, status=status.HTTP_400_BAD_REQUEST)
    valid_ids = [i for i in (_to_int(x) for x in ids) if i]
    convs = [c for c in Conversation.objects.filter(id__in=valid_ids) if _user_can_access_conversation(request.user, c)]
    Conversation.objects.filter(id__in=[c.id for c in convs]).delete()
    return Response({'success': True, 'deleted': len(convs)}, status=status.HTTP_200_OK)


@api_view(['POST'])
def get_or_create_company_buyer_profile_view(request):
    cid = _to_int(request.data.get('company_id'))
    if not cid:
        return Response({'error': 'company_id is required.'}, status=status.HTTP_400_BAD_REQUEST)
    role = getattr(request.user, 'role', None)
    if role == 'company' and getattr(request.user, 'company_id', None) != cid:
        return Response({'error': 'Not authorized.'}, status=status.HTTP_403_FORBIDDEN)
    eu = _resolve_or_create_company_buyer_enduser(cid, request.data.get('company_name'))
    return Response({
        'enduser_id': eu.end_user_id,
        'end_user_id': eu.end_user_id,
        'enduser_name': eu.end_user_name,
    }, status=status.HTTP_200_OK)


@api_view(['POST'])
def send_order_message_view(request):
    company_id = _to_int(request.data.get('company_id'))
    enduser_id = _to_int(request.data.get('enduser_id'))
    buyer_company_id = _to_int(request.data.get('buyer_company_id'))
    executive_id = _to_int(request.data.get('executive_id'))
    conv_id = _to_int(request.data.get('conversation_id'))
    cart_items = request.data.get('cart_items') or []
    note = (request.data.get('note') or '').strip()
    sender_type = (request.data.get('sender_type') or getattr(request.user, 'role', None) or 'enduser').strip()

    if not company_id or not isinstance(cart_items, list) or not cart_items:
        return Response({'error': 'company_id and non-empty cart_items are required.'}, status=status.HTTP_400_BAD_REQUEST)

    if not enduser_id and buyer_company_id:
        buyer_eu = _resolve_or_create_company_buyer_enduser(buyer_company_id)
        enduser_id = buyer_eu.end_user_id
    elif not enduser_id and getattr(request.user, 'role', None) == 'enduser':
        enduser_id = getattr(request.user, 'user_id', None)

    conv = _get_or_create_conversation(company_id, enduser_id=enduser_id, executive_id=executive_id, conv_id=conv_id)
    if not conv:
        return Response({'error': 'Could not resolve conversation.'}, status=status.HTTP_400_BAD_REQUEST)
    if not _user_can_access_conversation(request.user, conv):
        return Response({'error': 'Not authorized.'}, status=status.HTTP_403_FORBIDDEN)

    lines = ['🛍️ New Order']
    parsed_items = []
    for raw in cart_items:
        if not isinstance(raw, dict):
            continue
        name = (raw.get('name') or raw.get('productname') or 'Item').strip()[:200]
        qty = _to_int(raw.get('qty') or raw.get('quantity')) or 1
        pm_id = _to_int(raw.get('customer_product_id') or raw.get('product_map_id'))
        sp_id = _to_int(raw.get('supplier_product_id'))
        gp_id = _to_int(raw.get('global_product_id') or raw.get('product_id'))

        # Resolve and validate foreign keys safely so customer_product_id passed as product_id never breaks FK constraints
        pm_obj = (
            ProductMapping.objects.select_related('supplier_product')
            .filter(product_map_id=pm_id)
            .first()
            if pm_id else None
        )
        valid_pm_id = pm_obj.product_map_id if pm_obj else None
        if pm_obj and pm_obj.supplier_product:
            sp_id = sp_id or pm_obj.supplier_product_id
            gp_id = pm_obj.supplier_product.global_product_id or gp_id

        valid_sp_id = sp_id if (sp_id and SupplierProducts.objects.filter(supplier_product_id=sp_id).exists()) else None
        if valid_sp_id and not gp_id:
            sp_obj = SupplierProducts.objects.filter(supplier_product_id=valid_sp_id).first()
            gp_id = sp_obj.global_product_id if sp_obj else None
        valid_gp_id = gp_id if (gp_id and GlobalProduct.objects.filter(global_product_id=gp_id).exists()) else None

        lines.append(f'- {name} (x{qty})')
        parsed_items.append((name, qty, valid_pm_id, valid_sp_id, valid_gp_id))

    if not parsed_items:
        return Response({'error': 'No valid cart items provided.'}, status=status.HTTP_400_BAD_REQUEST)
    if note:
        lines.append(f'Note: {note}')

    formatted_text = '\n'.join(lines)
    with transaction.atomic():
        msg = ChatMessage.objects.create(
            conversation=conv,
            sender_type=sender_type,
            message_type='order',
            text_content=formatted_text,
            order_status='pending',
            expires_at=timezone.now() + timedelta(hours=24),
            is_read=False,
        )
        if conv.end_user_id:
            order = CustomerOrder.objects.create(
                company_id=conv.company_id,
                end_user_id=conv.end_user_id,
                conversation=conv,
                chat_message=msg,
                order_status='pending',
                note=note or None,
                expires_at=msg.expires_at,
            )
            CustomerOrderItem.objects.bulk_create([
                CustomerOrderItem(
                    order=order,
                    product_mapping_id=valid_pm_id,
                    supplier_product_id=valid_sp_id,
                    global_product_id=valid_gp_id,
                    product_name_snapshot=name,
                    quantity=qty,
                )
                for (name, qty, valid_pm_id, valid_sp_id, valid_gp_id) in parsed_items
            ])
        elif conv.supplier_id:
            sup_map = CompanySupplierMap.objects.filter(
                company_id=conv.company_id, supplier_id=conv.supplier_id, is_active=True
            ).first()
            order = SupplierOrder.objects.create(
                company_id=conv.company_id,
                supplier_id=conv.supplier_id,
                company_supplier_map=sup_map,
                executive_id=conv.executive_id,
                conversation=conv,
                chat_message=msg,
                status='Pending',
                note=note or None,
            )
            SupplierOrderItem.objects.bulk_create([
                SupplierOrderItem(
                    order=order,
                    product_mapping_id=valid_pm_id,
                    supplier_product_id=valid_sp_id,
                    global_product_id=valid_gp_id,
                    product_name_snapshot=name,
                    quantity=qty,
                )
                for (name, qty, valid_pm_id, valid_sp_id, valid_gp_id) in parsed_items
            ])

        Conversation.objects.filter(id=conv.id).update(updated_at=timezone.now())

    try:
        notify_new_order(conv, note or '')
    except Exception as _fcm_err:
        print(f'[FCM] Error notifying in send_order_message_view: {_fcm_err}')

    return Response(
        {'success': True, 'conversation_id': conv.id, 'message': _serialize_message(msg, request)},
        status=status.HTTP_200_OK,
    )


def _serialize_customer_order(order):
    comp = order.company
    eu = order.end_user
    msg = order.chat_message
    lines = ['🛍️ New Order']
    for item in order.items.all():
        lines.append(f'- {item.product_name_snapshot} (x{item.quantity})')
    if order.note:
        lines.append(f'Note: {order.note}')
    return {
        'id': order.chat_message_id or order.order_id,
        'order_id': order.order_id,
        'conversation_id': order.conversation_id,
        'company_id': order.company_id,
        'company_name': comp.company_name if comp else '',
        'company_phone': comp.company_phone if comp else '',
        'enduser_id': order.end_user_id,
        'enduser_name': eu.end_user_name if eu else '',
        'enduser_phone': eu.end_user_phone if eu else '',
        'phone': comp.company_phone if comp else '',
        'order_status': msg.order_status if msg else order.order_status,
        'text_content': msg.text_content if msg else '\n'.join(lines),
        'timestamp': order.created_at.isoformat() if order.created_at else None,
    }


@api_view(['GET'])
def enduser_orders_list(request, enduser_id):
    role = getattr(request.user, 'role', None)
    if role not in {'enduser', 'admin'} or (role == 'enduser' and getattr(request.user, 'user_id', None) != enduser_id):
        return Response({'error': 'Not authorized.'}, status=status.HTTP_403_FORBIDDEN)
    orders = (
        CustomerOrder.objects.filter(end_user_id=enduser_id)
        .select_related('company', 'end_user', 'chat_message')
        .prefetch_related('items')
        .order_by('-created_at')
    )
    return Response([_serialize_customer_order(o) for o in orders], status=status.HTTP_200_OK)


@api_view(['GET'])
def company_orders_list(request, company_id):
    role = getattr(request.user, 'role', None)
    if role not in {'company', 'admin'} or (role == 'company' and getattr(request.user, 'company_id', None) != company_id):
        return Response({'error': 'Not authorized.'}, status=status.HTTP_403_FORBIDDEN)
    orders = (
        CustomerOrder.objects.filter(company_id=company_id)
        .select_related('company', 'end_user', 'chat_message')
        .prefetch_related('items')
        .order_by('-created_at')
    )
    return Response([_serialize_customer_order(o) for o in orders], status=status.HTTP_200_OK)


def _update_message_and_order_status(msg, new_status, extra_msg_fields=None):
    with transaction.atomic():
        msg.order_status = new_status
        fields = ['order_status']
        if extra_msg_fields:
            for k, v in extra_msg_fields.items():
                setattr(msg, k, v)
                fields.append(k)
        msg.save(update_fields=fields)
        CustomerOrder.objects.filter(chat_message=msg).update(order_status=new_status)


@api_view(['POST'])
def update_order_status_view(request, message_id):
    msg = ChatMessage.objects.select_related('conversation').filter(id=message_id).first()
    if not msg:
        return Response({'error': 'Message not found.'}, status=status.HTTP_404_NOT_FOUND)
    if not _user_can_access_conversation(request.user, msg.conversation):
        return Response({'error': 'Not authorized.'}, status=status.HTTP_403_FORBIDDEN)
    new_status = (request.data.get('status') or '').strip().lower()
    if not new_status:
        return Response({'error': 'status is required.'}, status=status.HTTP_400_BAD_REQUEST)
    _update_message_and_order_status(msg, new_status)
    try:
        notify_order_status(msg.conversation, new_status)
    except Exception as _fcm_err:
        print(f'[FCM] Error notifying in update_order_status_view: {_fcm_err}')
    return Response({'success': True, 'order_status': new_status}, status=status.HTTP_200_OK)


@api_view(['POST'])
def confirm_order_bill_view(request, message_id):
    msg = ChatMessage.objects.select_related('conversation', 'conversation__company', 'conversation__end_user').filter(id=message_id).first()
    if not msg:
        return Response({'error': 'Order message not found.'}, status=status.HTTP_404_NOT_FOUND)
    conv = msg.conversation
    if not _user_can_access_conversation(request.user, conv):
        return Response({'error': 'Not authorized.'}, status=status.HTTP_403_FORBIDDEN)

    text = msg.text_content or ''
    is_tokens_waived = '[token_lock:waived]' in text or 'Tokens: Waived' in text or 'Tokens: none' in text
    try:
        req_param = request.data.get('required_coins')
        required_coins = int(req_param) if req_param is not None else (0 if is_tokens_waived else 200)
    except (ValueError, TypeError):
        required_coins = 0 if is_tokens_waived else 200
    if is_tokens_waived or required_coins < 0:
        required_coins = 0

    with transaction.atomic():
        msg.order_status = 'confirmed'
        msg.is_customer_confirmed = True
        msg.commitment_coins_locked = required_coins
        msg.save(update_fields=['order_status', 'is_customer_confirmed', 'commitment_coins_locked'])
        CustomerOrder.objects.filter(chat_message=msg).update(
            order_status='confirmed',
            is_customer_confirmed=True,
            commitment_coins_locked=required_coins,
        )

        enduser_balance = 0
        if conv.end_user_id:
            eu = EndUser.objects.select_for_update().filter(end_user_id=conv.end_user_id).first()
            if eu:
                if required_coins > 0:
                    eu.coins_balance = max(0, (eu.coins_balance or 0) - required_coins)
                    eu.save(update_fields=['coins_balance'])
                    CoinTransaction.objects.create(
                        end_user=eu,
                        amount=-required_coins,
                        transaction_type='order_lock',
                        reference_order_id=msg.id,
                        note=f'Locked for pickup order #{msg.id}',
                    )
                enduser_balance = eu.coins_balance or 0

        company_balance = 0
        if conv.company_id:
            comp_obj = Company.objects.select_for_update().filter(companyid=conv.company_id).first()
            if comp_obj:
                if required_coins > 0:
                    comp_obj.coins_balance = (comp_obj.coins_balance or 0) + required_coins
                    comp_obj.save(update_fields=['coins_balance'])
                company_balance = comp_obj.coins_balance or 0

        buyer_sender_type = 'enduser' if conv.end_user_id else ('company' if conv.executive_id else 'enduser')
        lock_text = (
            f'🔒 Order Confirmed & Tokens Locked ({required_coins} Tokens)\nPickup guarantee active.'
            if required_coins > 0
            else '✅ Order Confirmed\nCustomer confirmed order.'
        )
        ChatMessage.objects.create(
            conversation=conv,
            sender_type=buyer_sender_type,
            message_type='order_status',
            text_content=lock_text,
            order_status='confirmed',
            commitment_coins_locked=required_coins,
            is_customer_confirmed=True,
        )
        Conversation.objects.filter(id=conv.id).update(updated_at=timezone.now())

    try:
        notify_order_locked(conv, required_coins)
    except Exception as _fcm_err:
        print(f'[FCM] Error notifying in confirm_order_bill_view: {_fcm_err}')

    return Response({
        'success': True,
        'message_id': msg.id,
        'conversation_id': conv.id,
        'order_status': 'confirmed',
        'is_customer_confirmed': True,
        'coins_locked': required_coins,
        'coins_balance': enduser_balance,
        'company_coins_balance': company_balance,
    }, status=status.HTTP_200_OK)


@api_view(['POST'])
def pack_order_view(request, message_id):
    msg = ChatMessage.objects.select_related('conversation').filter(id=message_id).first()
    if not msg:
        return Response({'error': 'Order message not found.'}, status=status.HTTP_404_NOT_FOUND)
    conv = msg.conversation
    if not _user_can_access_conversation(request.user, conv):
        return Response({'error': 'Not authorized.'}, status=status.HTTP_403_FORBIDDEN)

    text_cnt = (msg.text_content or '').lower()
    is_tokens_waived = (
        '[token_lock:waived]' in text_cnt
        or 'tokens: waived' in text_cnt
        or 'tokens: none' in text_cnt
        or ((msg.commitment_coins_locked or 0) == 0 and msg.is_customer_confirmed)
    )
    now = timezone.now()
    expires = None if is_tokens_waived else (now + timedelta(hours=6))

    with transaction.atomic():
        _update_message_and_order_status(
            msg, 'packed', {'is_pack_confirmed': True, 'pack_confirmed_at': now, 'expires_at': expires}
        )
        CustomerOrder.objects.filter(chat_message=msg).update(
            is_pack_confirmed=True, pack_confirmed_at=now, expires_at=expires
        )
        ChatMessage.objects.create(
            conversation=conv,
            sender_type='company',
            message_type='order_status',
            text_content='📦 Order Packed & Ready for Pickup\nPlease collect within 6 hours.',
            order_status='packed',
            is_pack_confirmed=True,
            is_read=False,
        )
        Conversation.objects.filter(id=conv.id).update(updated_at=now)

    try:
        notify_order_packed(conv)
    except Exception as _fcm_err:
        print(f'[FCM] Error notifying in pack_order_view: {_fcm_err}')

    return Response({'success': True, 'message_id': msg.id, 'conversation_id': conv.id, 'order_status': 'packed'}, status=status.HTTP_200_OK)


@api_view(['POST'])
def complete_order_delivery_view(request, message_id):
    msg = ChatMessage.objects.select_related('conversation').filter(id=message_id).first()
    if not msg:
        return Response({'error': 'Order message not found.'}, status=status.HTTP_404_NOT_FOUND)
    conv = msg.conversation
    if not _user_can_access_conversation(request.user, conv):
        return Response({'error': 'Not authorized.'}, status=status.HTTP_403_FORBIDDEN)

    with transaction.atomic():
        coins_to_refund = msg.commitment_coins_locked or 0
        enduser_balance = 0

        if coins_to_refund > 0 and not msg.is_coins_refunded:
            if conv.company_id:
                comp_obj = Company.objects.select_for_update().filter(companyid=conv.company_id).first()
                if comp_obj:
                    comp_obj.coins_balance = max(0, (comp_obj.coins_balance or 0) - coins_to_refund)
                    comp_obj.save(update_fields=['coins_balance'])
            if conv.end_user_id:
                eu = EndUser.objects.select_for_update().filter(end_user_id=conv.end_user_id).first()
                if eu:
                    eu.coins_balance = (eu.coins_balance or 0) + coins_to_refund
                    eu.save(update_fields=['coins_balance'])
                    enduser_balance = eu.coins_balance
                    CoinTransaction.objects.create(
                        end_user=eu,
                        amount=coins_to_refund,
                        transaction_type='refund',
                        reference_order_id=msg.id,
                        note=f'Pickup completed: Locked deposit refunded for Order #{msg.id}',
                    )

        _update_message_and_order_status(msg, 'delivered', {'is_coins_refunded': True, 'is_picked_up': True})
        CustomerOrder.objects.filter(chat_message=msg).update(is_coins_refunded=True)

        if conv.end_user_id:
            EndUser.objects.filter(end_user_id=conv.end_user_id).update(
                completed_orders_count=F('completed_orders_count') + 1
            )

        deliv_text = (
            f'✅ Order Picked Up Successfully\n{coins_to_refund} Tokens refunded to your wallet.'
            if coins_to_refund > 0
            else '✅ Order Picked Up Successfully\nThank you for shopping!'
        )
        ChatMessage.objects.create(
            conversation=conv,
            sender_type='company',
            message_type='order_status',
            text_content=deliv_text,
            order_status='delivered',
            is_picked_up=True,
            commitment_coins_locked=coins_to_refund,
            is_read=False,
        )
        Conversation.objects.filter(id=conv.id).update(updated_at=timezone.now())

    try:
        notify_order_picked_up(conv, coins_to_refund)
    except Exception as _fcm_err:
        print(f'[FCM] Error notifying in complete_order_delivery_view: {_fcm_err}')

    return Response({
        'success': True,
        'message_id': msg.id,
        'conversation_id': conv.id,
        'order_status': 'delivered',
        'coins_refunded': coins_to_refund,
        'enduser_coins_balance': enduser_balance,
    }, status=status.HTTP_200_OK)


@api_view(['POST'])
def forfeit_order_coins_view(request, message_id):
    msg = ChatMessage.objects.select_related('conversation').filter(id=message_id).first()
    if not msg:
        return Response({'error': 'Order message not found.'}, status=status.HTTP_404_NOT_FOUND)
    conv = msg.conversation
    if not _user_can_access_conversation(request.user, conv):
        return Response({'error': 'Not authorized.'}, status=status.HTTP_403_FORBIDDEN)

    with transaction.atomic():
        forfeit_coins = msg.commitment_coins_locked or 0
        comp = Company.objects.filter(companyid=conv.company_id).first() if conv.company_id else None
        _update_message_and_order_status(msg, 'forfeited')
        return Response({
            'success': True,
            'order_status': 'forfeited',
            'forfeited_coins': forfeit_coins,
            'penalty_forfeited': forfeit_coins,
            'company_coins_balance': comp.coins_balance if comp else 0,
        }, status=status.HTTP_200_OK)


@api_view(['POST'])
def toggle_trusted_customer_view(request, enduser_id):
    role = getattr(request.user, 'role', None)
    if role not in {'company', 'admin'}:
        return Response({'error': 'Not authorized.'}, status=status.HTTP_403_FORBIDDEN)
    qs = Conversation.objects.filter(end_user_id=enduser_id)
    if role == 'company':
        qs = qs.filter(company_id=getattr(request.user, 'company_id', None))
    conv = qs.order_by('-id').first()
    if not conv:
        return Response({'error': 'Conversation not found.'}, status=status.HTTP_404_NOT_FOUND)
    conv.trusted_customer = not bool(conv.trusted_customer)
    conv.save(update_fields=['trusted_customer', 'updated_at'])
    return Response({'success': True, 'trusted_customer': conv.trusted_customer}, status=status.HTTP_200_OK)


# ─── Wallets & Token Histories ──────────────────────────────────────────────

@api_view(['GET'])
def get_enduser_wallet(request, enduser_id):
    eu = EndUser.objects.filter(end_user_id=enduser_id).first()
    if not eu:
        return Response({'error': 'EndUser not found'}, status=status.HTTP_404_NOT_FOUND)
    return Response({
        'enduser_id': eu.end_user_id,
        'enduser_name': eu.end_user_name,
        'coins_balance': eu.coins_balance or 0,
    }, status=status.HTTP_200_OK)


@api_view(['POST'])
def recharge_enduser_wallet(request, enduser_id):
    role = getattr(request.user, 'role', None)
    if role not in {'enduser', 'admin'} or (role == 'enduser' and getattr(request.user, 'user_id', None) != enduser_id):
        return Response({'error': 'Not authorized.'}, status=status.HTTP_403_FORBIDDEN)
    try:
        amount = int(request.data.get('amount') or 0)
    except (TypeError, ValueError):
        amount = 0
    if amount <= 0:
        return Response({'error': 'Amount must be positive'}, status=status.HTTP_400_BAD_REQUEST)
    with transaction.atomic():
        eu = EndUser.objects.select_for_update().filter(end_user_id=enduser_id).first()
        if not eu:
            return Response({'error': 'EndUser not found'}, status=status.HTTP_404_NOT_FOUND)
        eu.coins_balance = (eu.coins_balance or 0) + amount
        eu.save(update_fields=['coins_balance'])
        CoinTransaction.objects.create(
            end_user=eu,
            amount=amount,
            transaction_type='recharge',
            note=f'Frontlly Wallet Recharge (+{amount} Tokens)',
        )
    try:
        notify_token_credit(eu.end_user_id, 'enduser', amount, 'Wallet Recharge', eu.coins_balance)
    except Exception as _fcm_err:
        print(f'[FCM] Error notifying enduser recharge: {_fcm_err}')
    return Response({
        'success': True,
        'enduser_id': eu.end_user_id,
        'coins_balance': eu.coins_balance,
        'recharged': amount,
    }, status=status.HTTP_200_OK)


@api_view(['GET'])
def get_enduser_transactions(request, enduser_id):
    txs = CoinTransaction.objects.filter(end_user_id=enduser_id).order_by('-transaction_id')[:100]
    data = [{
        'id': f'ct_{tx.transaction_id}',
        'amount': tx.amount,
        'type': tx.transaction_type or ('order_lock' if tx.amount < 0 else 'credit'),
        'reason': tx.note or ('Order Commitment Lock' if tx.amount < 0 else 'Token Credit'),
        'reference_id': f'ORD-{tx.reference_order_id}' if tx.reference_order_id else f'TX-{tx.transaction_id}',
        'timestamp': tx.created_at.isoformat() if tx.created_at else None,
        'token_type': 'standard',
    } for tx in txs]
    if not data:
        eu = EndUser.objects.filter(end_user_id=enduser_id).first()
        if eu and (eu.coins_balance or 0) > 0:
            data.append({
                'id': f'init_eu_{enduser_id}',
                'amount': eu.coins_balance,
                'type': 'welcome_bonus',
                'reason': 'Frontlly Welcome Tokens',
                'reference_id': f'WELCOME-{enduser_id}',
                'timestamp': None,
                'token_type': 'standard',
            })
    return Response({'success': True, 'transactions': data}, status=status.HTTP_200_OK)


@api_view(['GET'])
def get_company_wallet(request, company_id):
    role = getattr(request.user, 'role', None)
    if role not in {'company', 'admin'} or (role == 'company' and getattr(request.user, 'company_id', None) != company_id):
        return Response({'error': 'Not authorized for this wallet.'}, status=status.HTTP_403_FORBIDDEN)
    comp = Company.objects.filter(companyid=company_id).first()
    if not comp:
        return Response({'error': 'Company not found'}, status=status.HTTP_404_NOT_FOUND)
    std = comp.coins_balance or 0
    prem = comp.premium_tokens_balance or 0
    return Response({
        'company_id': comp.companyid,
        'company_name': comp.company_name,
        'coins_balance': std,
        'standard_tokens': std,
        'standard_tokens_balance': std,
        'premium_tokens': prem,
        'premium_tokens_balance': prem,
    }, status=status.HTTP_200_OK)


@api_view(['POST'])
def recharge_company_wallet(request, company_id):
    role = getattr(request.user, 'role', None)
    if role not in {'company', 'admin'} or (role == 'company' and getattr(request.user, 'company_id', None) != company_id):
        return Response({'error': 'Not authorized for this wallet.'}, status=status.HTTP_403_FORBIDDEN)
    try:
        amount = int(request.data.get('amount') or 0)
    except (TypeError, ValueError):
        amount = 0
    if amount <= 0:
        return Response({'error': 'Invalid recharge amount.'}, status=status.HTTP_400_BAD_REQUEST)
    with transaction.atomic():
        comp = Company.objects.select_for_update().filter(companyid=company_id).first()
        if not comp:
            return Response({'error': 'Company not found.'}, status=status.HTTP_404_NOT_FOUND)
        comp.coins_balance = (comp.coins_balance or 0) + amount
        comp.save(update_fields=['coins_balance'])
    try:
        notify_token_credit(company_id, 'company', amount, 'Token Recharge', comp.coins_balance)
    except Exception as _fcm_err:
        print(f'[FCM] Error notifying company recharge: {_fcm_err}')
    return Response({
        'success': True,
        'coins_balance': comp.coins_balance,
        'added_amount': amount,
        'message': f'Successfully recharged {amount} Frontlly Tokens!',
    }, status=status.HTTP_200_OK)


@api_view(['POST'])
def recharge_company_premium_wallet(request, company_id):
    role = getattr(request.user, 'role', None)
    if role not in {'company', 'admin'} or (role == 'company' and getattr(request.user, 'company_id', None) != company_id):
        return Response({'error': 'Not authorized for this wallet.'}, status=status.HTTP_403_FORBIDDEN)
    try:
        amount = int(request.data.get('amount') or 0)
    except (TypeError, ValueError):
        amount = 0
    if amount <= 0:
        return Response({'error': 'Invalid recharge amount.'}, status=status.HTTP_400_BAD_REQUEST)
    with transaction.atomic():
        comp = Company.objects.select_for_update().filter(companyid=company_id).first()
        if not comp:
            return Response({'error': 'Company not found.'}, status=status.HTTP_404_NOT_FOUND)
        comp.premium_tokens_balance = (comp.premium_tokens_balance or 0) + amount
        comp.save(update_fields=['premium_tokens_balance'])
        PremiumTokenTransaction.objects.create(
            company=comp,
            amount=amount,
            transaction_type='recharge',
            company_balance_after=comp.premium_tokens_balance,
            note=f'B2B Premium Token Recharge (+{amount} Tokens)',
        )
    try:
        notify_token_credit(company_id, 'company', amount, 'B2B Premium Token Recharge', comp.premium_tokens_balance)
    except Exception as _fcm_err:
        print(f'[FCM] Error notifying company premium recharge: {_fcm_err}')
    return Response({
        'success': True,
        'premium_tokens_balance': comp.premium_tokens_balance,
        'coins_balance': comp.premium_tokens_balance,
        'added_amount': amount,
        'message': f'Successfully recharged {amount} Premium Tokens!',
    }, status=status.HTTP_200_OK)


@api_view(['POST'])
def deduct_company_wallet(request, company_id):
    role = getattr(request.user, 'role', None)
    if role not in {'company', 'admin'} or (role == 'company' and getattr(request.user, 'company_id', None) != company_id):
        return Response({'error': 'Not authorized for this wallet.'}, status=status.HTTP_403_FORBIDDEN)
    try:
        amount = int(request.data.get('amount') or 0)
    except (TypeError, ValueError):
        amount = 0
    reason = request.data.get('reason') or 'Coin deduction'
    if amount <= 0:
        return Response({'error': 'Invalid amount'}, status=status.HTTP_400_BAD_REQUEST)
    with transaction.atomic():
        comp = Company.objects.select_for_update().filter(companyid=company_id).first()
        if not comp:
            return Response({'error': 'Company not found'}, status=status.HTTP_404_NOT_FOUND)
        curr = comp.coins_balance or 0
        if curr < amount:
            return Response({
                'success': False,
                'error': f'Insufficient Frontlly Coins. Required: {amount}, Available: {curr}',
                'coins_balance': curr,
            }, status=status.HTTP_400_BAD_REQUEST)
        comp.coins_balance = curr - amount
        comp.save(update_fields=['coins_balance'])
    try:
        notify_token_debit(company_id, 'company', amount, reason, comp.coins_balance)
    except Exception as _fcm_err:
        print(f'[FCM] Error notifying company wallet deduct: {_fcm_err}')
    return Response({
        'success': True,
        'coins_balance': comp.coins_balance,
        'deducted_amount': amount,
        'reason': reason,
    }, status=status.HTTP_200_OK)


@api_view(['GET'])
def get_company_premium_transactions(request, company_id):
    txs = PremiumTokenTransaction.objects.filter(company_id=company_id).select_related('supplier').order_by('-created_at')[:100]
    data = []
    for tx in txs:
        is_debit = tx.transaction_type in {'due_date_extension', 'commitment_extension', 'deduct'}
        data.append({
            'id': f'ptt_{tx.id}',
            'amount': -abs(tx.amount) if is_debit else abs(tx.amount),
            'type': tx.transaction_type,
            'reason': tx.note or ('Due Date Extension Fee' if is_debit else 'Premium Token Recharge'),
            'bill_no': tx.bill_no,
            'bill_id': tx.bill_id,
            'supplier_id': tx.supplier_id,
            'supplier_name': tx.supplier.supplier_name if tx.supplier else (f'Supplier #{tx.supplier_id}' if tx.supplier_id else 'System'),
            'balance_after': tx.company_balance_after,
            'extension_days': tx.extension_days,
            'reference_id': tx.bill_no or f'PTT-{tx.id}',
            'timestamp': tx.created_at.isoformat() if tx.created_at else None,
            'token_type': 'premium',
        })
    return Response({'success': True, 'transactions': data}, status=status.HTTP_200_OK)


@api_view(['POST'])
@permission_classes([AllowAny])
def update_fcm_token(request):
    """Store or update the FCM device token for any user role."""
    try:
        fcm_token = request.data.get('fcm_token')
        user_id = request.data.get('user_id')
        user_type = (request.data.get('user_type') or '').lower().strip()

        if not fcm_token or not user_id:
            return Response(
                {'error': 'fcm_token and user_id are required'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        uid = int(user_id)
        token_str = str(fcm_token).strip()
        if len(token_str) < 50:
            return Response(
                {'error': 'Invalid FCM token format'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        DeviceFCMToken.objects.filter(fcm_token=token_str).exclude(
            user_id=uid, user_type=user_type
        ).delete()

        DeviceFCMToken.objects.update_or_create(
            user_id=uid,
            user_type=user_type,
            defaults={'fcm_token': token_str},
        )

        if user_type == 'company':
            cu = CompanyUser.objects.filter(company_user_id=uid).first()
            if cu and cu.company_id and cu.company_id != uid:
                DeviceFCMToken.objects.update_or_create(
                    user_id=cu.company_id,
                    user_type='company',
                    defaults={'fcm_token': token_str},
                )
            for sibling in CompanyUser.objects.filter(company_id=uid):
                if sibling.company_user_id != uid:
                    DeviceFCMToken.objects.update_or_create(
                        user_id=sibling.company_user_id,
                        user_type='company',
                        defaults={'fcm_token': token_str},
                    )
        elif user_type in ('supplier', 'supplieruser', 'supplier_user'):
            su = SupplierUser.objects.filter(supplier_user_id=uid).first()
            if su and su.supplier_id and su.supplier_id != uid:
                DeviceFCMToken.objects.update_or_create(
                    user_id=su.supplier_id,
                    user_type='supplier',
                    defaults={'fcm_token': token_str},
                )
            for sibling in SupplierUser.objects.filter(supplier_id=uid):
                if sibling.supplier_user_id != uid:
                    DeviceFCMToken.objects.update_or_create(
                        user_id=sibling.supplier_user_id,
                        user_type='supplier',
                        defaults={'fcm_token': token_str},
                    )

        return Response({'success': True, 'message': 'FCM token saved'})
    except Exception as e:
        return Response({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)


@api_view(['POST'])
@permission_classes([AllowAny])
def delete_fcm_token(request):
    try:
        fcm_token = request.data.get('fcm_token')
        user_id = request.data.get('user_id')
        user_type = request.data.get('user_type')
        deleted_count = 0
        if fcm_token:
            c, _ = DeviceFCMToken.objects.filter(fcm_token=str(fcm_token).strip()).delete()
            deleted_count += c
        elif user_id and user_type:
            c, _ = DeviceFCMToken.objects.filter(user_id=int(user_id), user_type=user_type).delete()
            deleted_count += c
        return Response({'success': True, 'deleted': deleted_count})
    except Exception as e:
        return Response({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)


@api_view(['GET'])
@permission_classes([AllowAny])
def fcm_debug_logs(request):
    try:
        log_path = os.path.join(settings.BASE_DIR, 'fcm_debug.log')
        if not os.path.exists(log_path):
            return Response({'status': 'no_logs_yet', 'logs': []})
        with open(log_path, 'r', encoding='utf-8', errors='ignore') as f:
            lines = f.readlines()
        return Response({'total_lines': len(lines), 'last_50': [line.strip() for line in lines[-50:]]})
    except Exception as e:
        return Response({'error': str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


@api_view(['GET'])
@permission_classes([AllowAny])
def fcm_active_tokens(request):
    try:
        tokens = list(
            DeviceFCMToken.objects.all()
            .values('id', 'user_id', 'user_type', 'fcm_token', 'updated_at')
            .order_by('-updated_at')[:40]
        )
        for t in tokens:
            tok = t.get('fcm_token') or ''
            t['fcm_token_preview'] = tok[:25] + '...' if len(tok) > 25 else tok
            del t['fcm_token']
            t['updated_at'] = str(t['updated_at'])
        return Response({'count': len(tokens), 'tokens': tokens})
    except Exception as e:
        return Response({'error': str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


@api_view(['GET', 'POST'])
@authentication_classes([])
@permission_classes([AllowAny])
def fcm_test_dispatch(request):
    """Directly triggers an FCM push to a given user/role and returns diagnostics."""
    try:
        user_id = request.GET.get('user_id') or request.data.get('user_id') or '1'
        user_type = request.GET.get('user_type') or request.data.get('user_type') or 'enduser'
        title = request.GET.get('title') or request.data.get('title') or 'Lockscreen Test Alert'
        body = request.GET.get('body') or request.data.get('body') or 'Notification test alert'

        tokens = get_recipient_tokens(user_id, user_type)
        if not tokens:
            return Response({
                'status': 'no_tokens',
                'user_id': user_id,
                'user_type': user_type,
                'message': f'No valid FCM tokens found in DB for {user_type} #{user_id}',
            })

        results = []
        for tok in tokens:
            t0 = time.time()
            res = send_push(
                tok,
                title,
                body,
                data={
                    'type': 'test_push',
                    'conversation_id': '1',
                    'sender_name': title,
                    'title_name': title,
                },
            )
            results.append({'token_prefix': tok[:20], 'msg_id': res, 'ms': int((time.time() - t0) * 1000)})
        return Response({'status': 'dispatched', 'results': results})
    except Exception as e:
        return Response({'error': str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


@api_view(['GET'])
def get_company_transactions(request, company_id):
    data = []
    comp = Company.objects.filter(companyid=company_id).first()
    forfeited_msgs = (
        ChatMessage.objects
        .filter(conversation__company_id=company_id, order_status='forfeited', commitment_coins_locked__gt=0)
        .select_related('conversation__end_user')
        .order_by('-id')[:100]
    )
    has_std = False
    for msg in forfeited_msgs:
        has_std = True
        cust_name = msg.conversation.end_user.end_user_name if (msg.conversation and msg.conversation.end_user) else ''
        data.append({
            'id': f'forfeit_tx_{msg.id}',
            'amount': msg.commitment_coins_locked or 0,
            'type': 'forfeit_claim',
            'reason': f'Claimed deposit for uncollected Order #{msg.id}' + (f' ({cust_name})' if cust_name else ''),
            'reference_id': f'ORD-{msg.id}',
            'timestamp': msg.timestamp.isoformat() if msg.timestamp else None,
            'token_type': 'standard',
        })
    if not has_std and comp and (comp.coins_balance or 0) > 0:
        data.append({
            'id': f'init_comp_std_{company_id}',
            'amount': comp.coins_balance,
            'type': 'recharge',
            'reason': 'Frontlly Standard Tokens Recharge',
            'reference_id': f'CMP-{company_id}-STD',
            'timestamp': timezone.now().isoformat(),
            'token_type': 'standard',
        })

    pt_txs = PremiumTokenTransaction.objects.filter(company_id=company_id).select_related('supplier').order_by('-created_at')[:100]
    has_prem = False
    for tx in pt_txs:
        has_prem = True
        is_debit = tx.transaction_type in {'due_date_extension', 'commitment_extension', 'deduct'}
        data.append({
            'id': f'ptt_{tx.id}',
            'amount': -abs(tx.amount) if is_debit else abs(tx.amount),
            'type': tx.transaction_type,
            'reason': tx.note or ('Due Date Extension Fee' if is_debit else 'Premium Token Recharge'),
            'bill_no': tx.bill_no,
            'supplier_id': tx.supplier_id,
            'supplier_name': tx.supplier.supplier_name if tx.supplier else '',
            'balance_after': tx.company_balance_after,
            'reference_id': tx.bill_no or f'PTT-{tx.id}',
            'timestamp': tx.created_at.isoformat() if tx.created_at else None,
            'token_type': 'premium',
        })
    if not has_prem and comp and (comp.premium_tokens_balance or 0) > 0:
        data.append({
            'id': f'init_comp_prem_{company_id}',
            'amount': comp.premium_tokens_balance,
            'type': 'recharge',
            'reason': 'B2B Premium Tokens Balance',
            'reference_id': f'CMP-{company_id}-PREM',
            'timestamp': timezone.now().isoformat(),
            'token_type': 'premium',
        })
    return Response({'success': True, 'transactions': data}, status=status.HTTP_200_OK)


def _resolve_supplier_wallet_target(supplier_id, request=None):
    if request and getattr(request.user, 'role', None) == 'supplier':
        su_id = getattr(request.user, 'supplier_user_id', None)
        sup_id = getattr(request.user, 'supplier_id', None)
        su = SupplierUser.objects.filter(supplier_user_id=su_id).first() if su_id else None
        sup = Supplier.objects.filter(supplierid=sup_id).first() if sup_id else (su.supplier if su else None)
        return sup, su
    su = SupplierUser.objects.select_related('supplier').filter(
        Q(supplier_user_id=supplier_id) | Q(supplier_id=supplier_id)
    ).first()
    sup = Supplier.objects.filter(supplierid=supplier_id).first() or (su.supplier if su else None)
    return sup, su


@api_view(['GET'])
def get_supplier_wallet(request, supplier_id):
    sup, su = _resolve_supplier_wallet_target(supplier_id, request)
    if not sup and not su:
        return Response({'error': 'Supplier not found'}, status=status.HTTP_404_NOT_FOUND)
    std = max(sup.coins_balance if sup else 0, su.coins_balance if su else 0)
    prem = max(sup.premium_tokens_balance if sup else 0, su.premium_tokens_balance if su else 0)
    return Response({
        'supplier_id': sup.supplierid if sup else supplier_id,
        'supplier_name': sup.supplier_name if sup else (su.supplier_user_name if su else ''),
        'coins_balance': std,
        'standard_tokens': std,
        'standard_tokens_balance': std,
        'premium_tokens': prem,
        'premium_tokens_balance': prem,
    }, status=status.HTTP_200_OK)


@api_view(['POST'])
def recharge_supplier_wallet(request, supplier_id):
    try:
        amount = int(request.data.get('amount') or 0)
    except (TypeError, ValueError):
        amount = 0
    if amount <= 0:
        return Response({'error': 'Invalid recharge amount'}, status=status.HTTP_400_BAD_REQUEST)
    sup, su = _resolve_supplier_wallet_target(supplier_id, request)
    if not sup and not su:
        return Response({'error': 'Supplier not found'}, status=status.HTTP_404_NOT_FOUND)
    with transaction.atomic():
        if sup:
            sup.coins_balance = (sup.coins_balance or 0) + amount
            sup.save(update_fields=['coins_balance'])
        if su:
            su.coins_balance = (su.coins_balance or 0) + amount
            su.save(update_fields=['coins_balance'])
    new_bal = sup.coins_balance if sup else su.coins_balance
    try:
        target_sup_id = sup.supplierid if sup else su.supplier_user_id
        notify_token_credit(target_sup_id, 'supplier', amount, 'Wallet Recharge', new_bal)
    except Exception as _fcm_err:
        print(f'[FCM] Error notifying supplier recharge: {_fcm_err}')
    return Response({'success': True, 'coins_balance': new_bal, 'added_amount': amount}, status=status.HTTP_200_OK)


@api_view(['POST'])
def recharge_supplier_premium_wallet(request, supplier_id):
    try:
        amount = int(request.data.get('amount') or 0)
    except (TypeError, ValueError):
        amount = 0
    if amount <= 0:
        return Response({'error': 'Invalid recharge amount'}, status=status.HTTP_400_BAD_REQUEST)
    sup, su = _resolve_supplier_wallet_target(supplier_id, request)
    if not sup and not su:
        return Response({'error': 'Supplier not found'}, status=status.HTTP_404_NOT_FOUND)
    with transaction.atomic():
        if sup:
            sup.premium_tokens_balance = (sup.premium_tokens_balance or 0) + amount
            sup.save(update_fields=['premium_tokens_balance'])
        if su:
            su.premium_tokens_balance = (su.premium_tokens_balance or 0) + amount
            su.save(update_fields=['premium_tokens_balance'])
        new_bal = sup.premium_tokens_balance if sup else su.premium_tokens_balance
        PremiumTokenTransaction.objects.create(
            supplier=sup,
            supplier_user=su,
            amount=amount,
            transaction_type='recharge',
            supplier_balance_after=new_bal,
            note=f'B2B Premium Token Recharge (+{amount} Tokens)',
        )
    try:
        target_sup_id = sup.supplierid if sup else su.supplier_user_id
        notify_token_credit(target_sup_id, 'supplier', amount, 'B2B Premium Token Recharge', new_bal)
    except Exception as _fcm_err:
        print(f'[FCM] Error notifying supplier premium recharge: {_fcm_err}')
    return Response({
        'success': True,
        'premium_tokens_balance': new_bal,
        'coins_balance': new_bal,
        'added_amount': amount,
    }, status=status.HTTP_200_OK)


@api_view(['POST'])
def deduct_supplier_wallet(request, supplier_id):
    try:
        amount = int(request.data.get('amount') or 0)
    except (TypeError, ValueError):
        amount = 0
    if amount <= 0:
        return Response({'error': 'Invalid amount'}, status=status.HTTP_400_BAD_REQUEST)
    sup, su = _resolve_supplier_wallet_target(supplier_id, request)
    if not sup and not su:
        return Response({'error': 'Supplier not found'}, status=status.HTTP_404_NOT_FOUND)
    curr = max(sup.coins_balance if sup else 0, su.coins_balance if su else 0)
    if curr < amount:
        return Response({'success': False, 'error': 'Insufficient coins.', 'coins_balance': curr}, status=status.HTTP_400_BAD_REQUEST)
    with transaction.atomic():
        new_bal = curr - amount
        if sup:
            sup.coins_balance = new_bal
            sup.save(update_fields=['coins_balance'])
        if su:
            su.coins_balance = new_bal
            su.save(update_fields=['coins_balance'])
    try:
        target_sup_id = sup.supplierid if sup else su.supplier_user_id
        notify_token_debit(target_sup_id, 'supplier', amount, 'Wallet Deduction', new_bal)
    except Exception as _fcm_err:
        print(f'[FCM] Error notifying supplier deduct: {_fcm_err}')
    return Response({'success': True, 'coins_balance': new_bal, 'deducted_amount': amount}, status=status.HTTP_200_OK)


@api_view(['GET'])
def get_supplier_premium_transactions(request, supplier_id):
    sup, su = _resolve_supplier_wallet_target(supplier_id, request)
    q_filter = Q(pk__in=[])
    if sup:
        q_filter |= Q(supplier=sup)
    if su:
        q_filter |= Q(supplier_user=su)
    txs = PremiumTokenTransaction.objects.filter(q_filter).select_related('company').distinct().order_by('-created_at')[:100]
    data = []
    for tx in txs:
        is_credit = tx.transaction_type in {'due_date_extension', 'commitment_extension', 'recharge', 'credit'}
        data.append({
            'id': f'ptt_{tx.id}',
            'amount': abs(tx.amount) if is_credit else -abs(tx.amount),
            'type': tx.transaction_type,
            'reason': tx.note or 'Fee received from Company for Extension',
            'bill_no': tx.bill_no,
            'bill_id': tx.bill_id,
            'company_id': tx.company_id,
            'company_name': tx.company.company_name if tx.company else (f'Company #{tx.company_id}' if tx.company_id else 'System'),
            'balance_after': tx.supplier_balance_after,
            'extension_days': tx.extension_days,
            'reference_id': tx.bill_no or f'PTT-{tx.id}',
            'timestamp': tx.created_at.isoformat() if tx.created_at else None,
            'token_type': 'premium',
        })
    return Response({'success': True, 'transactions': data}, status=status.HTTP_200_OK)


@api_view(['POST'])
@permission_classes([AllowAny])
def update_fcm_token(request):
    """Store or update the FCM device token for any user role."""
    try:
        fcm_token = request.data.get('fcm_token')
        user_id = request.data.get('user_id')
        user_type = (request.data.get('user_type') or '').lower().strip()

        if not fcm_token or not user_id:
            return Response(
                {'error': 'fcm_token and user_id are required'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        uid = int(user_id)
        token_str = str(fcm_token).strip()
        if len(token_str) < 50:
            return Response(
                {'error': 'Invalid FCM token format'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        DeviceFCMToken.objects.filter(fcm_token=token_str).exclude(
            user_id=uid, user_type=user_type
        ).delete()

        DeviceFCMToken.objects.update_or_create(
            user_id=uid,
            user_type=user_type,
            defaults={'fcm_token': token_str},
        )

        if user_type == 'company':
            cu = CompanyUser.objects.filter(company_user_id=uid).first()
            if cu and cu.company_id and cu.company_id != uid:
                DeviceFCMToken.objects.update_or_create(
                    user_id=cu.company_id,
                    user_type='company',
                    defaults={'fcm_token': token_str},
                )
            for sibling in CompanyUser.objects.filter(company_id=uid):
                if sibling.company_user_id != uid:
                    DeviceFCMToken.objects.update_or_create(
                        user_id=sibling.company_user_id,
                        user_type='company',
                        defaults={'fcm_token': token_str},
                    )
        elif user_type in ('supplier', 'supplieruser', 'supplier_user'):
            su = SupplierUser.objects.filter(supplier_user_id=uid).first()
            if su and su.supplier_id and su.supplier_id != uid:
                DeviceFCMToken.objects.update_or_create(
                    user_id=su.supplier_id,
                    user_type='supplier',
                    defaults={'fcm_token': token_str},
                )
            for sibling in SupplierUser.objects.filter(supplier_id=uid):
                if sibling.supplier_user_id != uid:
                    DeviceFCMToken.objects.update_or_create(
                        user_id=sibling.supplier_user_id,
                        user_type='supplier',
                        defaults={'fcm_token': token_str},
                    )

        return Response({'success': True, 'message': 'FCM token saved'})
    except Exception as e:
        return Response({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)


@api_view(['POST'])
@permission_classes([AllowAny])
def delete_fcm_token(request):
    try:
        fcm_token = request.data.get('fcm_token')
        user_id = request.data.get('user_id')
        user_type = request.data.get('user_type')
        deleted_count = 0
        if fcm_token:
            c, _ = DeviceFCMToken.objects.filter(fcm_token=str(fcm_token).strip()).delete()
            deleted_count += c
        elif user_id and user_type:
            c, _ = DeviceFCMToken.objects.filter(user_id=int(user_id), user_type=user_type).delete()
            deleted_count += c
        return Response({'success': True, 'deleted': deleted_count})
    except Exception as e:
        return Response({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)


@api_view(['GET'])
@permission_classes([AllowAny])
def fcm_debug_logs(request):
    try:
        log_path = os.path.join(settings.BASE_DIR, 'fcm_debug.log')
        if not os.path.exists(log_path):
            return Response({'status': 'no_logs_yet', 'logs': []})
        with open(log_path, 'r', encoding='utf-8', errors='ignore') as f:
            lines = f.readlines()
        return Response({'total_lines': len(lines), 'last_50': [line.strip() for line in lines[-50:]]})
    except Exception as e:
        return Response({'error': str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


@api_view(['GET'])
@permission_classes([AllowAny])
def fcm_active_tokens(request):
    try:
        tokens = list(
            DeviceFCMToken.objects.all()
            .values('id', 'user_id', 'user_type', 'fcm_token', 'updated_at')
            .order_by('-updated_at')[:40]
        )
        for t in tokens:
            tok = t.get('fcm_token') or ''
            t['fcm_token_preview'] = tok[:25] + '...' if len(tok) > 25 else tok
            del t['fcm_token']
            t['updated_at'] = str(t['updated_at'])
        return Response({'count': len(tokens), 'tokens': tokens})
    except Exception as e:
        return Response({'error': str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


@api_view(['GET', 'POST'])
@authentication_classes([])
@permission_classes([AllowAny])
def fcm_test_dispatch(request):
    """Directly triggers an FCM push to a given user/role and returns diagnostics."""
    try:
        user_id = request.GET.get('user_id') or request.data.get('user_id') or '1'
        user_type = request.GET.get('user_type') or request.data.get('user_type') or 'enduser'
        title = request.GET.get('title') or request.data.get('title') or 'Lockscreen Test Alert'
        body = request.GET.get('body') or request.data.get('body') or 'Notification test alert'

        tokens = get_recipient_tokens(user_id, user_type)
        if not tokens:
            return Response({
                'status': 'no_tokens',
                'user_id': user_id,
                'user_type': user_type,
                'message': f'No valid FCM tokens found in DB for {user_type} #{user_id}',
            })

        results = []
        for tok in tokens:
            t0 = time.time()
            res = send_push(
                tok,
                title,
                body,
                data={
                    'type': 'test_push',
                    'conversation_id': '1',
                    'sender_name': title,
                    'title_name': title,
                },
            )
            results.append({'token_prefix': tok[:20], 'msg_id': res, 'ms': int((time.time() - t0) * 1000)})
        return Response({'status': 'dispatched', 'results': results})
    except Exception as e:
        return Response({'error': str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)