"""Account-scoped scan drafts. Existing operations remain the source of validation."""
from functools import wraps

from django.contrib import messages
from django.db import OperationalError, transaction
from django.db.models import F
from django.http import JsonResponse, HttpResponseForbidden
from django.shortcuts import redirect
from django.utils.cache import add_never_cache_headers

from .models import LiveScanDraft
from .ds_localization import translate_ui

MAX_CODES = 2000
MAX_CODE_LENGTH = 160


class ScanLimit(Exception):
    pass


def live_scan(workflow):
    def decorate(view):
        @wraps(view)
        def wrapped(request, *args, **kwargs):
            if not request.user.is_authenticated or not request.user.is_staff:
                return HttpResponseForbidden()
            drafts = LiveScanDraft.objects.filter(user_id=request.user.pk, workflow=workflow)
            ajax = request.headers.get("X-DS-Live-Scan") == "1"

            def response_json(data, status=200):
                response = JsonResponse(data, status=status)
                add_never_cache_headers(response)
                return response

            def error(message, status=409):
                if ajax:
                    return response_json({"ok": False, "message": translate_ui(request, message)}, status)
                messages.error(request, message)
                return redirect(request.path)

            if request.method == "GET":
                draft = drafts.first()
                request.live_scan_data = draft.data if draft else {}
                request.live_scan_revision = draft.revision if draft else 0
                if request.GET.get("live_scan_state") == "1":
                    return response_json({"ok": True, "revision": request.live_scan_revision})
                response = view(request, *args, **kwargs)
                add_never_cache_headers(response)
                return response

            if request.method != "POST":
                return view(request, *args, **kwargs)

            action = request.POST.get("action", "")
            if action not in {"scan_add", "scan_clear", "remove_scan", "confirm_create", "confirm_sent"}:
                return error("Unknown scan action.", 400)
            if ajax and action != "scan_add":
                return error("Only scan additions are accepted from the scanner.", 400)
            if action == "scan_add":
                codes = [line.strip() for line in request.POST.get("scan_codes", "").splitlines() if line.strip()]
                if not codes or len(codes) > MAX_CODES or any(len(code) > MAX_CODE_LENGTH for code in codes):
                    return error(f"Enter 1–{MAX_CODES} codes, max {MAX_CODE_LENGTH} characters each.", 400)

            try:
                # Create the empty row outside the mutation transaction. For every
                # mutation acquire a DB write lock *before* reading the draft.
                # PostgreSQL row locks and SQLite's serialized writes both work.
                draft, _ = LiveScanDraft.objects.get_or_create(user=request.user, workflow=workflow)
                with transaction.atomic():
                    locked = drafts.filter(pk=draft.pk)
                    if action != "scan_add":
                        try:
                            expected = int(request.POST.get("live_scan_revision", ""))
                        except (TypeError, ValueError):
                            return error("Refresh the page and review scans before continuing.")
                        locked = locked.filter(revision=expected)
                    if not locked.update(revision=F("revision") + 1):
                        return error("The scan list changed on another device. Review the latest list and try again.")
                    draft.refresh_from_db()
                    before_count = sum(len(v) for v in draft.data.values() if isinstance(v, list))
                    request.live_scan_data = draft.data
                    request.live_scan_revision = draft.revision
                    request.live_scan_ajax = ajax
                    request.live_scan_phone = ajax and request.headers.get("X-DS-Phone-Scan") == "1"
                    request.live_scan_feedback = ""
                    response = view(request, *args, **kwargs)
                    if response.status_code >= 400:
                        transaction.set_rollback(True)
                        return response
                    if sum(len(v) for v in draft.data.values() if isinstance(v, list)) > MAX_CODES:
                        raise ScanLimit
                    draft.save(update_fields=["data", "updated_at"])
                    if ajax:
                        return response_json({"ok": True, "revision": draft.revision,
                                              "added": max(0, sum(len(v) for v in draft.data.values() if isinstance(v, list)) - before_count),
                                              "review_error": translate_ui(request, request.live_scan_feedback) if request.live_scan_feedback else ""})
                    add_never_cache_headers(response)
                    return response
            except ScanLimit:
                return error(f"This draft has reached {MAX_CODES} codes. Review or clear it before scanning more.", 400)
            except OperationalError as exc:
                if "locked" not in str(exc).lower():
                    raise
                return error("Database is busy. Your scan was not saved; please retry.", 503)

        return wrapped
    return decorate
