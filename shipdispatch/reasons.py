"""Authoritative quick reasons; stored in Khmer as requested by dispatch."""
from datetime import date, timedelta
from zoneinfo import ZoneInfo
from django.utils import timezone
from .services import DispatchError

KH_DIGITS = str.maketrans("0123456789", "០១២៣៤៥៦៧៨៩")
REASONS = {
    "unreachable": "ភ្ញៀវខលមិនចូល",
    "no_answer": "ភ្ញៀវខលមិនលើក",
    "wrong_number": "លេខមិនត្រឹមត្រូវ",
    "refused": "ឈប់យកហើយ",
    "location": "ភ្ញៀវប្តូរទីតាំង",
}

def local_today():
    return timezone.localdate(timezone=ZoneInfo("Asia/Phnom_Penh"))

def pickup_reason(day):
    return f"យក{day.day}ខែ{day.month}".translate(KH_DIGITS)

def build_reason(values, *, required=False):
    choice = str(values.get("reason_choice") or "").strip()
    additional = str(values.get("note") or "").strip()
    if choice == "tomorrow":
        base = pickup_reason(local_today() + timedelta(days=1))
    elif choice == "date":
        try:
            chosen = date.fromisoformat(str(values.get("reason_date") or ""))
            if chosen < local_today():
                raise ValueError
        except ValueError:
            raise DispatchError("Choose a valid delivery date.")
        base = pickup_reason(chosen)
    elif choice in REASONS:
        base = REASONS[choice]
    elif choice in ("", "other"):
        base = ""
    else:
        raise DispatchError("Choose a valid reason.")
    note = (base + (" ព្រោះ " + additional if additional else "")) if base else additional
    if (required or choice == "other") and not note:
        raise DispatchError("Enter a reason or remark.")
    if len(note) > 500:
        raise DispatchError("Maximum 500 characters.")
    return note
