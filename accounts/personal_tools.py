"""Account-scoped sidebar pins and short-lived, single-use QR authentication."""
import base64
import hashlib
import json
import re
import secrets
from datetime import timedelta
from io import BytesIO
from urllib.parse import urlsplit

import qrcode
from django.conf import settings
from django.contrib.auth import login, get_user_model
from django.contrib.auth.decorators import login_required
from django.db import transaction, OperationalError
from django.http import HttpResponseForbidden, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import resolve, Resolver404, reverse
from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_http_methods
from .models import NavigationPin, OneTimeLoginCode

QR_MINUTES = 2
User = get_user_model()
TOKEN_RE = re.compile(r'^[A-Za-z0-9_-]{43}$')


def active_staff(user):
    a = getattr(user, 'account', None)
    return bool(user.is_authenticated and user.is_active and user.is_staff and
                (a is None or (not a.is_archived and a.account_type == 'staff')))


def destination(user):
    if not user.is_active:
        return None
    a = getattr(user, 'account', None)
    if a and a.is_archived:
        return None
    if active_staff(user):
        return '/orders/'
    if user.is_staff or not a:
        return None
    if a.account_type == 'shipper':
        from shipdispatch.views import shipper_of
        if shipper_of(user):
            return reverse('shipdispatch:home')
    if a.account_type == 'seller' and a.seller_id and a.seller.is_active:
        return reverse('portal:dashboard')
    return None


def fingerprint(user):
    a = getattr(user, 'account', None)
    # Password reset, account reassignment, archiving or role/status changes
    # invalidate outstanding credentials, including newly elevated accounts.
    values = [user.pk, user.password, user.is_active, user.is_staff, user.is_superuser,
              getattr(a, 'account_type', None), getattr(a, 'is_archived', None),
              getattr(a, 'seller_id', None), getattr(a, 'shipper_id', None),
              getattr(a, 'seller_role_id', None), getattr(a, 'is_seller_owner', None),
              list(user.groups.order_by('pk').values_list('pk', flat=True)),
              list(user.user_permissions.order_by('pk').values_list('pk', flat=True)),
              sorted(user.get_all_permissions())]
    return salted_hmac('ds-single-login-v1', json.dumps(values, default=str), algorithm='sha256').hexdigest()


def can_issue(issuer, target):
    return active_staff(issuer) and bool(destination(target)) and (
        issuer.pk == target.pk or (issuer.is_superuser and not target.is_superuser)
    )


def pin_path(value):
    if not isinstance(value, str) or len(value) > 250 or not value.startswith('/') or value.startswith('//') or '\\' in value or any(ord(c)<32 for c in value):
        return None
    try:
        url = urlsplit(value)
        if url.scheme or url.netloc or url.fragment or '..' in url.path.split('/'):
            return None
        match = resolve(url.path)
        if match.url_name in ('login', 'logout', 'qr_login', 'qr_login_generate', 'navigation_pins'):
            return None
    except (ValueError, Resolver404):
        return None
    return value


@never_cache
@login_required
@require_http_methods(['GET', 'POST'])
def navigation_pins(request):
    if not active_staff(request.user):
        return HttpResponseForbidden()
    rows = NavigationPin.objects.filter(user=request.user)
    if request.method == 'POST':
        try:
            body = json.loads(request.body)
            path = pin_path(body.get('path'))
            pinned = body.get('pinned')
        except (ValueError, AttributeError, TypeError):
            path, pinned = None, None
        if not path or not isinstance(pinned, bool):
            return JsonResponse({'error': 'Invalid shortcut.'}, status=400)
        try:
            if pinned:
                if rows.count() >= 40 and not rows.filter(path=path).exists():
                    return JsonResponse({'error': 'Maximum 40 pinned shortcuts.'}, status=400)
                NavigationPin.objects.get_or_create(user=request.user, path=path)
            else:
                rows.filter(path=path).delete()
        except OperationalError:
            return JsonResponse({'error': 'Please try again.'}, status=409)
    return JsonResponse({'pins': list(rows.values_list('path', flat=True))})


@never_cache
@login_required
@require_http_methods(['GET', 'POST'])
def qr_login_generate(request, user_id):
    target = get_object_or_404(User, pk=user_id)
    if not can_issue(request.user, target):
        return HttpResponseForbidden()
    context = {'target': target, 'minutes': QR_MINUTES}
    if request.method == 'POST':
        # The logged-in issuer must reauthenticate before minting a credential.
        if not request.user.check_password(request.POST.get('password', '')):
            context['error'] = 'Incorrect current password.'
            return render(request, 'accounts/qr_login_generate.html', context, status=400)
        if not request.is_secure() and request.get_host().split(':')[0] not in ('localhost', '127.0.0.1', 'testserver'):
            return HttpResponseForbidden('HTTPS required.')
        try:
            with transaction.atomic():
                # Revoking earlier codes for this target is deliberate.
                now = timezone.now()
                OneTimeLoginCode.objects.filter(target=target, used_at__isnull=True, revoked_at__isnull=True, expires_at__gt=now).update(revoked_at=now)
                raw = secrets.token_urlsafe(32)
                code = OneTimeLoginCode.objects.create(
                    digest=hashlib.sha256(raw.encode()).hexdigest(), target=target, issuer=request.user,
                    fingerprint=fingerprint(target), issuer_fingerprint=fingerprint(request.user),
                    expires_at=now+timedelta(minutes=QR_MINUTES))
                # Fragment keeps the bearer out of server request URLs, referrers
                # and normal link previews. Redemption is a CSRF-protected POST.
                url = request.build_absolute_uri(reverse('qr_login')) + '#' + raw
                img = qrcode.make(url)
                buffer = BytesIO()
                img.save(buffer, format='PNG')
                context.update(qr_image=base64.b64encode(buffer.getvalue()).decode('ascii'), expires=code.expires_at)
        except OperationalError:
            context['error'] = 'Please try again.'
            return render(request, 'accounts/qr_login_generate.html', context, status=409)
    response = render(request, 'accounts/qr_login_generate.html', context)
    response['Referrer-Policy'] = 'no-referrer'
    return response


@never_cache
@ensure_csrf_cookie
@require_http_methods(['GET', 'POST'])
def qr_login(request):
    if not request.is_secure() and request.get_host().split(':')[0] not in ('localhost','127.0.0.1','testserver'):
        return HttpResponseForbidden('HTTPS required.')
    if request.method == 'GET':
        response=render(request,'accounts/qr_login.html',{'redeem':True})
        response['Referrer-Policy']='same-origin'
        return response
    raw=request.POST.get('token','')
    error='QR code expired, already used or invalid. Generate a new one.'
    status=400
    target=None
    dest=None
    if TOKEN_RE.fullmatch(raw):
        digest=hashlib.sha256(raw.encode()).hexdigest()
        try:
            with transaction.atomic():
                code=OneTimeLoginCode.objects.select_related('target','issuer').filter(
                    digest=digest,used_at__isnull=True,revoked_at__isnull=True,expires_at__gt=timezone.now()).first()
                if code and can_issue(code.issuer,code.target) and constant_time_compare(code.fingerprint,fingerprint(code.target)) and constant_time_compare(code.issuer_fingerprint,fingerprint(code.issuer)):
                    if request.user.is_authenticated and request.user.pk!=code.target_id:
                        error='Another account is already signed in. Sign out and request a new QR code.'
                        status=409
                    else:
                        # This conditional UPDATE is the single-use gate even on SQLite.
                        now=timezone.now()
                        if OneTimeLoginCode.objects.filter(pk=code.pk,used_at__isnull=True,revoked_at__isnull=True,expires_at__gt=now).update(used_at=now)==1:
                            target=code.target
                            dest=destination(target)
                            if dest:
                                account=getattr(target,'account',None)
                                if account and account.account_type=='seller':
                                    from customerportal.models import SellerPortalSession
                                    from customerportal.views import get_client_ip
                                    SellerPortalSession.objects.create(
                                        seller=account.seller,user=target,login_at=now,last_activity_at=now,
                                        ip_address=get_client_ip(request),user_agent=request.META.get('HTTP_USER_AGENT','')[:1000])
        except OperationalError:
            # The transaction rolled back; do not authenticate a losing request.
            target=None;dest=None
            error='Please scan a newly generated code.'
    if target and dest:
        login(request,target,backend='django.contrib.auth.backends.ModelBackend')
        if getattr(getattr(target,'account',None),'account_type',None)=='seller':
            request.session.set_expiry(settings.SESSION_COOKIE_AGE)
        response=redirect(dest)
    else:
        response=render(request,'accounts/qr_login.html',{'error':error},status=status)
    response['Referrer-Policy']='same-origin'
    return response
