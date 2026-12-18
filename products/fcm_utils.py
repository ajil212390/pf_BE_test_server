import os
import re
import sys
import time
import threading

try:
    import firebase_admin
    from firebase_admin import credentials, messaging, exceptions
    FIREBASE_AVAILABLE = True
except ImportError:
    firebase_admin = None
    credentials = None
    messaging = None
    exceptions = None
    FIREBASE_AVAILABLE = False

from django.conf import settings

from .models import (
    CompanyUser,
    DeviceFCMToken,
    SupplierManager,
    SupplierUser,
)

# ---------------------------------------------------------------------------
# Firebase Admin - initialise once at import time
# ---------------------------------------------------------------------------
KEY_PATHS = [
    os.path.join(os.path.dirname(__file__), 'serviceAccountKey.json'),
    os.path.join(os.path.dirname(os.path.dirname(__file__)), 'serviceAccountKey.json'),
]

if FIREBASE_AVAILABLE and not firebase_admin._apps:
    _initialized = False
    for kp in KEY_PATHS:
        if os.path.exists(kp):
            try:
                cred = credentials.Certificate(kp)
                firebase_admin.initialize_app(cred)
                print(f'[FCM] Firebase Admin initialized with {kp}')
                _initialized = True
                break
            except Exception as _e:
                print(f'[FCM] Warning initializing Firebase Admin: {_e}')
    if not _initialized:
        try:
            from .fcm_credentials import FIREBASE_SERVICE_ACCOUNT
            cred = credentials.Certificate(FIREBASE_SERVICE_ACCOUNT)
            firebase_admin.initialize_app(cred)
            print('[FCM] Firebase Admin successfully initialized with embedded credentials!')
            _initialized = True
            FIREBASE_AVAILABLE = True
        except Exception as _e:
            FIREBASE_AVAILABLE = False
            print(f'[FCM] ERROR: serviceAccountKey.json not found and embedded credentials failed: {_e}')


def _safe_log(msg):
    text = str(msg)
    try:
        sys.stdout.buffer.write((text + '\n').encode('utf-8'))
        sys.stdout.buffer.flush()
    except Exception:
        try:
            print(text.encode('ascii', 'replace').decode('ascii'))
        except Exception:
            pass
    try:
        log_path = os.path.join(settings.BASE_DIR, 'fcm_debug.log')
        ts = time.strftime('%Y-%m-%d %H:%M:%S')
        with open(log_path, 'a', encoding='utf-8') as f:
            f.write(f'[{ts}] {text}\n')
    except Exception:
        pass


def get_recipient_tokens(user_id, user_type):
    """Return a deduplicated list of valid FCM tokens for the given user/role."""
    if not user_id:
        return []
    try:
        u_type = str(user_type).lower().strip()
        u_ids = [int(user_id)]
        target_types = [u_type]

        if u_type == 'company':
            target_types = ['company', 'user']
            company_user_ids = list(
                CompanyUser.objects.filter(company_id=int(user_id)).values_list('company_user_id', flat=True)
            )
            u_ids.extend(company_user_ids)
            cu = CompanyUser.objects.filter(company_user_id=int(user_id)).first()
            if cu and cu.company_id:
                u_ids.append(cu.company_id)

        elif u_type in ('supplier', 'supplieruser', 'supplier_user', 'manager'):
            target_types = ['supplier', 'supplieruser', 'supplier_user', 'manager', 'user']
            sup_user_ids = list(
                SupplierUser.objects.filter(supplier_id=int(user_id)).values_list('supplier_user_id', flat=True)
            )
            u_ids.extend(sup_user_ids)
            mgr_ids = list(
                SupplierManager.objects.filter(supplier_id=int(user_id)).values_list('manager_id', flat=True)
            )
            u_ids.extend(mgr_ids)
            su = SupplierUser.objects.filter(supplier_user_id=int(user_id)).first()
            if su and su.supplier_id:
                u_ids.append(su.supplier_id)
            mgr = SupplierManager.objects.filter(manager_id=int(user_id)).first()
            if mgr and mgr.supplier_id:
                u_ids.append(mgr.supplier_id)

        elif u_type in ('executive', 'company_executive'):
            target_types = ['executive', 'company_executive', 'user']

        elif u_type in ('enduser', 'customer', 'end_user'):
            target_types = ['enduser', 'customer', 'end_user', 'user']

        tokens = list(
            DeviceFCMToken.objects.filter(
                user_id__in=list(set(u_ids)),
                user_type__in=target_types,
            ).values_list('fcm_token', flat=True)
        )
        return list(set(t.strip() for t in tokens if t and len(t.strip()) > 50))
    except Exception as e:
        _safe_log(f'[FCM] Error fetching tokens for {user_type} #{user_id}: {e}')
        return []


def send_push(fcm_token, title, body, data=None):
    if not FIREBASE_AVAILABLE:
        _safe_log('[FCM] send_push skipped - Firebase not initialized.')
        return None
    token_str = str(fcm_token or '').strip()
    if len(token_str) < 50:
        return None

    t0 = time.time()
    token_preview = token_str[:20]
    try:
        data_payload = {k: str(v) for k, v in (data or {}).items() if v is not None}
        data_payload['title'] = str(title or '')
        data_payload['body'] = str(body or '')

        message = messaging.Message(
            data=data_payload,
            android=messaging.AndroidConfig(
                priority='high',
            ),
            apns=messaging.APNSConfig(
                headers={
                    'apns-priority': '10',
                    'apns-push-type': 'alert',
                },
                payload=messaging.APNSPayload(
                    aps=messaging.Aps(
                        alert=messaging.ApsAlert(
                            title=str(title or ''),
                            body=str(body or ''),
                        ),
                        sound='notification_sound.mp3',
                        badge=1,
                        content_available=True,
                    )
                ),
            ),
            token=token_str,
        )
        res = messaging.send(message)
        latency_ms = int((time.time() - t0) * 1000)
        _safe_log(
            f'[FCM] SENT token={token_preview}... title="{title}" '
            f'latency={latency_ms}ms msg_id={res}'
        )
        return res

    except Exception as e:
        latency_ms = int((time.time() - t0) * 1000)
        if exceptions and isinstance(e, exceptions.FirebaseError):
            err_msg = str(e).lower()
            if any(k in err_msg for k in ('not-registered', 'notregistered', 'invalid-registration-token')):
                _safe_log(
                    f'[FCM] Token {token_preview}... expired/invalid - removing from DB. '
                    f'latency={latency_ms}ms'
                )
                try:
                    DeviceFCMToken.objects.filter(fcm_token=token_str).delete()
                except Exception:
                    pass
            else:
                _safe_log(
                    f'[FCM] Firebase error token={token_preview}... '
                    f'latency={latency_ms}ms err={e}'
                )
            return None
        _safe_log(f'[FCM] Error token={token_preview}... latency={latency_ms}ms err={e}')
        return None


def _do_send_push_to_user(user_id, user_type, title, body, data):
    try:
        tokens = get_recipient_tokens(user_id, user_type)
        if not tokens:
            _safe_log(f'[FCM] No tokens for {user_type} #{user_id} - title="{title}"')
            return
        _safe_log(f'[FCM] Dispatching to {len(tokens)} token(s) for {user_type} #{user_id}')
        sub_threads = []
        for tok in tokens:
            t = threading.Thread(target=send_push, args=(tok, title, body, data), daemon=True)
            t.start()
            sub_threads.append(t)
        for t in sub_threads:
            t.join(timeout=10)
    except Exception as e:
        _safe_log(f'[FCM] _do_send_push_to_user error: {e}')


def send_push_to_user(user_id, user_type, title, body, data=None):
    t = threading.Thread(
        target=_do_send_push_to_user,
        args=(user_id, user_type, title, body, data),
        daemon=True,
    )
    t.start()


def _company_name(conversation):
    return (conversation.company.company_name if conversation and conversation.company else '') or 'Store'


def _enduser_name(conversation):
    return (conversation.end_user.end_user_name if conversation and conversation.end_user else '') or 'Customer'


def _supplier_name(conversation):
    if not conversation:
        return 'Supplier'
    if getattr(conversation, 'supplier', None) and conversation.supplier.supplier_name:
        return conversation.supplier.supplier_name
    if getattr(conversation, 'supplier_user', None) and conversation.supplier_user.supplier_user_name:
        return conversation.supplier_user.supplier_user_name
    if getattr(conversation, 'executive', None) and conversation.executive.executive_name:
        return conversation.executive.executive_name
    return 'Supplier'


def notify_chat_message(conversation, sender_type, text_content=None, has_audio=False, has_image=False):
    try:
        if not conversation:
            return

        preview = (text_content or '').strip()
        if preview.startswith('[reply:'):
            parts = preview.split('\n', 1)
            preview = parts[1].strip() if len(parts) > 1 else ''
        if preview.startswith('[SUPPLIER_CONNECTION_REQUEST]'):
            preview = 'Sent a supplier connection request'
        elif preview.startswith('[SUPPLIER_ACCEPTED]'):
            preview = 'Accepted your connection request'
        elif preview.startswith('[SUPPLIER_DECLINED]'):
            preview = 'Declined connection request'
        elif preview.startswith('[SUPPLIER_DISCONNECTED]'):
            preview = 'Supplier disconnected'
        preview = re.sub(r'\[ref:#[0-9]+\]', '', preview).strip()

        if has_audio:
            msg_type = 'voice'
            body = 'Voice message'
        elif has_image:
            msg_type = 'image'
            body = 'Photo'
        else:
            msg_type = 'chat'
            body = preview if preview else 'Sent a message'

        if len(body) > 120:
            body = body[:117] + '...'

        base_data = {
            'type': msg_type,
            'conversation_id': str(conversation.id),
            'conversation_type': str(getattr(conversation, 'conversation_type', '') or ''),
            'connection_status': str(getattr(conversation, 'connection_status', '') or ''),
            'company_id': str(conversation.company_id or ''),
            'enduser_id': str(conversation.end_user_id or '') if conversation.end_user_id else '',
            'executive_id': str(conversation.executive_id or '') if conversation.executive_id else '',
            'supplier_id': str(conversation.supplier_id or '') if conversation.supplier_id else '',
            'supplier_user_id': str(conversation.supplier_user_id or '') if conversation.supplier_user_id else '',
            'sender_type': str(sender_type),
            'is_voice': 'true' if has_audio else 'false',
            'has_image': 'true' if has_image else 'false',
        }

        s_type = str(sender_type).strip().lower()
        if s_type == 'company':
            sender_name = _company_name(conversation)
            base_data.update({'sender_name': sender_name, 'title_name': sender_name})
            if conversation.executive_id:
                send_push_to_user(conversation.executive_id, 'executive', sender_name, body, base_data)
            elif conversation.supplier_id or conversation.supplier_user_id:
                target_sup = conversation.supplier_id or conversation.supplier_user_id
                send_push_to_user(target_sup, 'supplier', sender_name, body, base_data)
            elif conversation.end_user_id:
                send_push_to_user(conversation.end_user_id, 'enduser', sender_name, body, base_data)

        elif s_type in ('enduser', 'customer', 'end_user'):
            sender_name = _enduser_name(conversation)
            base_data.update({'sender_name': sender_name, 'title_name': sender_name})
            if conversation.company_id:
                send_push_to_user(conversation.company_id, 'company', sender_name, body, base_data)

        elif s_type == 'executive':
            sender_name = (
                conversation.executive.executive_name if conversation.executive else 'Executive'
            )
            base_data.update({'sender_name': sender_name, 'title_name': sender_name})
            if conversation.company_id:
                send_push_to_user(conversation.company_id, 'company', sender_name, body, base_data)

        elif s_type in ('supplier', 'manager'):
            sender_name = _supplier_name(conversation)
            base_data.update({'sender_name': sender_name, 'title_name': sender_name})
            if conversation.company_id:
                send_push_to_user(conversation.company_id, 'company', sender_name, body, base_data)

    except Exception as e:
        _safe_log(f'[FCM] notify_chat_message error: {e}')


def notify_new_order(conversation, cart_summary=''):
    try:
        if not conversation:
            return
        if conversation.executive_id:
            company_name = _company_name(conversation)
            order_data = {
                'type': 'order',
                'conversation_id': str(conversation.id),
                'company_id': str(conversation.company_id or ''),
                'executive_id': str(conversation.executive_id),
                'sender_name': company_name,
                'title_name': company_name,
                'sender_type': 'company',
            }
            send_push_to_user(
                conversation.executive_id,
                'executive',
                company_name,
                'Placed a new order\nTap to view details and accept.',
                order_data,
            )
            return

        if conversation.supplier_id or conversation.supplier_user_id:
            company_name = _company_name(conversation)
            target_sup = conversation.supplier_id or conversation.supplier_user_id
            order_data = {
                'type': 'order',
                'conversation_id': str(conversation.id),
                'conversation_type': str(getattr(conversation, 'conversation_type', '') or ''),
                'company_id': str(conversation.company_id or ''),
                'supplier_id': str(conversation.supplier_id or ''),
                'supplier_user_id': str(conversation.supplier_user_id or ''),
                'sender_name': company_name,
                'title_name': company_name,
                'sender_type': 'company',
            }
            send_push_to_user(
                target_sup,
                'supplier',
                company_name,
                'Placed a new order\nTap to view details and accept.',
                order_data,
            )
            return

        if not conversation.company_id:
            return
        buyer_name = _enduser_name(conversation)
        order_data = {
            'type': 'order',
            'conversation_id': str(conversation.id),
            'company_id': str(conversation.company_id),
            'enduser_id': str(conversation.end_user_id or ''),
            'sender_name': buyer_name,
            'title_name': buyer_name,
            'sender_type': 'enduser',
        }
        send_push_to_user(
            conversation.company_id,
            'company',
            buyer_name,
            'Placed a new order\nTap to view details and accept.',
            order_data,
        )
    except Exception as e:
        _safe_log(f'[FCM] notify_new_order error: {e}')


def notify_order_status(conversation, status_val):
    try:
        if not conversation:
            return
        status_clean = str(status_val or '').strip().lower()
        notif_type = f'order_{status_clean}' if status_clean else 'order_status'
        body_map = {
            'accepted': 'Accepted your order\nThe store is preparing your invoice.',
            'declined': 'Declined your order.',
            'cancelled': 'Order was cancelled.',
            'confirmed': 'Order confirmed.',
        }
        body = body_map.get(status_clean, f'Order status updated: {status_clean}')

        if conversation.executive_id:
            exec_name = conversation.executive.executive_name if conversation.executive else 'Executive'
            status_data = {
                'type': notif_type,
                'conversation_id': str(conversation.id),
                'company_id': str(conversation.company_id or ''),
                'executive_id': str(conversation.executive_id),
                'sender_type': 'executive',
                'sender_name': exec_name,
                'title_name': exec_name,
                'order_status': status_clean,
            }
            if conversation.company_id:
                send_push_to_user(conversation.company_id, 'company', exec_name, body, status_data)
            return

        if conversation.supplier_id or conversation.supplier_user_id or getattr(conversation, 'conversation_type', '') == 'supplier':
            supplier_name = _supplier_name(conversation)
            status_data = {
                'type': notif_type,
                'conversation_id': str(conversation.id),
                'conversation_type': 'supplier',
                'company_id': str(conversation.company_id or ''),
                'supplier_id': str(conversation.supplier_id or ''),
                'supplier_user_id': str(conversation.supplier_user_id or ''),
                'sender_type': 'supplier',
                'sender_name': supplier_name,
                'title_name': supplier_name,
                'order_status': status_clean,
            }
            if conversation.company_id:
                send_push_to_user(conversation.company_id, 'company', supplier_name, body, status_data)
            return

        if not conversation.end_user_id:
            return
        company_name = _company_name(conversation)
        status_data = {
            'type': notif_type,
            'conversation_id': str(conversation.id),
            'company_id': str(conversation.company_id or ''),
            'enduser_id': str(conversation.end_user_id),
            'sender_type': 'company',
            'sender_name': company_name,
            'title_name': company_name,
            'order_status': status_clean,
        }
        send_push_to_user(conversation.end_user_id, 'enduser', company_name, body, status_data)
    except Exception as e:
        _safe_log(f'[FCM] notify_order_status error: {e}')


def notify_bill_sent(conversation, text_content=None, sender_type='company'):
    try:
        if not conversation:
            return
        raw_text = str(text_content or '')
        amt_match = re.search(r'([0-9]+(?:\.[0-9]+)?)', raw_text)
        amt_str = amt_match.group(1) if amt_match else ''
        body = (
            f'Order Accepted & Bill Sent: {amt_str} Tokens\nLock with tokens to confirm pickup.'
            if amt_str
            else 'Order Accepted & Bill Ready\nLock with tokens to confirm pickup.'
        )

        if sender_type == 'company':
            company_name = _company_name(conversation)
            bill_data = {
                'type': 'bill',
                'is_bill': 'true',
                'conversation_id': str(conversation.id),
                'company_id': str(conversation.company_id or ''),
                'enduser_id': str(conversation.end_user_id or '') if conversation.end_user_id else '',
                'executive_id': str(conversation.executive_id or '') if conversation.executive_id else '',
                'sender_type': 'company',
                'sender_name': company_name,
                'title_name': company_name,
                'text_content': text_content or '',
                'amount': amt_str,
            }
            if conversation.executive_id:
                send_push_to_user(conversation.executive_id, 'executive', company_name, body, bill_data)
            elif conversation.end_user_id:
                send_push_to_user(conversation.end_user_id, 'enduser', company_name, body, bill_data)
        else:
            sender_name = _supplier_name(conversation)
            bill_data = {
                'type': 'bill',
                'is_bill': 'true',
                'conversation_id': str(conversation.id),
                'conversation_type': str(getattr(conversation, 'conversation_type', '') or ''),
                'company_id': str(conversation.company_id or ''),
                'supplier_id': str(conversation.supplier_id or '') if conversation.supplier_id else '',
                'supplier_user_id': str(conversation.supplier_user_id or '') if conversation.supplier_user_id else '',
                'sender_type': str(sender_type),
                'sender_name': sender_name,
                'title_name': sender_name,
                'text_content': text_content or '',
                'amount': amt_str,
            }
            if conversation.company_id:
                send_push_to_user(conversation.company_id, 'company', sender_name, body, bill_data)
    except Exception as e:
        _safe_log(f'[FCM] notify_bill_sent error: {e}')


def notify_order_locked(conversation, coins_locked):
    try:
        if not conversation or not conversation.company_id:
            return
        buyer_name = _enduser_name(conversation)
        store_name = _company_name(conversation)

        data = {
            'type': 'order_locked',
            'conversation_id': str(conversation.id),
            'company_id': str(conversation.company_id),
            'enduser_id': str(conversation.end_user_id or ''),
            'sender_type': 'enduser',
            'sender_name': buyer_name,
            'title_name': buyer_name,
            'coins_locked': str(coins_locked),
        }
        send_push_to_user(
            conversation.company_id,
            'company',
            buyer_name,
            f'Order Locked ({coins_locked} Tokens)\nCustomer confirmed pickup guarantee.',
            data,
        )

        if conversation.end_user_id and coins_locked and int(coins_locked) > 0:
            cust_data = {
                'type': 'order_locked',
                'conversation_id': str(conversation.id),
                'company_id': str(conversation.company_id or ''),
                'enduser_id': str(conversation.end_user_id),
                'sender_type': 'company',
                'sender_name': store_name,
                'title_name': store_name,
                'coins_locked': str(coins_locked),
            }
            send_push_to_user(
                conversation.end_user_id,
                'enduser',
                store_name,
                f'Order Confirmed ({coins_locked} Tokens Locked)\nPickup guarantee active.',
                cust_data,
            )
    except Exception as e:
        _safe_log(f'[FCM] notify_order_locked error: {e}')


def notify_order_packed(conversation):
    try:
        if not conversation or not conversation.end_user_id:
            return
        store_name = _company_name(conversation)
        data = {
            'type': 'order_packed',
            'conversation_id': str(conversation.id),
            'company_id': str(conversation.company_id or ''),
            'enduser_id': str(conversation.end_user_id),
            'sender_type': 'company',
            'sender_name': store_name,
            'title_name': store_name,
        }
        send_push_to_user(
            conversation.end_user_id,
            'enduser',
            store_name,
            'Order Packed & Ready for Pickup\nPlease collect within 6 hours.',
            data,
        )
    except Exception as e:
        _safe_log(f'[FCM] notify_order_packed error: {e}')


def notify_order_picked_up(conversation, coins_refunded=0):
    try:
        if not conversation or not conversation.end_user_id:
            return
        store_name = _company_name(conversation)
        buyer_name = _enduser_name(conversation)
        body = (
            f'Order Picked Up Successfully\n{coins_refunded} Tokens refunded to your wallet.'
            if coins_refunded and int(coins_refunded) > 0
            else 'Order Picked Up Successfully\nThank you for shopping!'
        )
        data = {
            'type': 'order_picked_up',
            'conversation_id': str(conversation.id),
            'company_id': str(conversation.company_id or ''),
            'enduser_id': str(conversation.end_user_id),
            'sender_type': 'company',
            'sender_name': store_name,
            'title_name': store_name,
            'coins_refunded': str(coins_refunded),
        }
        send_push_to_user(conversation.end_user_id, 'enduser', store_name, body, data)

        if conversation.company_id and coins_refunded and int(coins_refunded) > 0:
            comp_data = {
                'type': 'order_picked_up',
                'conversation_id': str(conversation.id),
                'company_id': str(conversation.company_id),
                'enduser_id': str(conversation.end_user_id or ''),
                'sender_type': 'company',
                'sender_name': buyer_name,
                'title_name': buyer_name,
                'coins_refunded': str(coins_refunded),
            }
            send_push_to_user(
                conversation.company_id,
                'company',
                buyer_name,
                f'Order Picked Up\n{coins_refunded} Tokens refunded to customer.',
                comp_data,
            )
    except Exception as e:
        _safe_log(f'[FCM] notify_order_picked_up error: {e}')


def notify_token_credit(user_id, user_type, tokens, reason='Tokens credited', balance=None):
    try:
        title = 'Tokens Credited'
        body = (
            f'+{tokens} Tokens credited to your wallet (Balance: {balance}).'
            if balance is not None
            else f'+{tokens} Tokens credited: {reason}.'
        )
        data = {
            'type': 'token_credit',
            'tokens': str(tokens),
            'amount': str(tokens),
            'reason': str(reason),
            'balance': str(balance or ''),
            'title_name': title,
        }
        send_push_to_user(user_id, user_type, title, body, data)
    except Exception as e:
        _safe_log(f'[FCM] notify_token_credit error: {e}')


def notify_token_debit(user_id, user_type, tokens, reason='Tokens debited', balance=None):
    try:
        title = 'Tokens Debited'
        body = (
            f'{tokens} Tokens debited from your wallet (Balance: {balance}).'
            if balance is not None
            else f'{tokens} Tokens debited: {reason}.'
        )
        data = {
            'type': 'token_debit',
            'tokens': str(tokens),
            'amount': str(tokens),
            'reason': str(reason),
            'balance': str(balance or ''),
            'title_name': title,
        }
        send_push_to_user(user_id, user_type, title, body, data)
    except Exception as e:
        _safe_log(f'[FCM] notify_token_debit error: {e}')
