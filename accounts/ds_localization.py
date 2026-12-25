"""DS Express UI localization. Never translates stored record values."""
import json
import re
from pathlib import Path
from functools import lru_cache

COOKIE_NAME = "ds_language"


def get_language(request):
    cookies = getattr(request, "COOKIES", {})
    preference = cookies.get(COOKIE_NAME)
    if preference in ("en", "km"):
        return preference
    # Preserve the pre-existing shipper app's Khmer default.
    match = getattr(request, "resolver_match", None)
    if getattr(match, "namespace", "") == "shipdispatch" and not getattr(getattr(request, "user", None), "is_staff", False):
        return "en" if cookies.get("ds_shipper_lang") == "en" else "km"
    return "en"


def normalize(value):
    return re.sub(r"\s+", " ", str(value)).strip().casefold()


@lru_cache(maxsize=1)
def catalogue():
    raw = json.loads(Path(__file__).with_name("ds_khmer_catalog.json").read_text(encoding="utf-8"))
    return {normalize(key): text for key, text in raw.items()}


def translate_ui(request, value):
    """Only use for UI labels, system-generated notices, and displayed status text."""
    text = str(value)
    if get_language(request) != "km":
        return text
    data = catalogue()
    hit = data.get(normalize(text))
    if hit is not None:
        return hit
    # Numeric parts of known messages are kept verbatim.
    patterns = [
        (r"^Added (\d+) (?:tracking )?code\(s\)\.$", "បានបន្ថែមលេខកូដ {}។"),
        (r"^Removed (.+)\.$", "បានដក {} ចេញ។"),
        (r"^Created (.+)$", "បានបង្កើត {}"),
        (r"^Status (\w+) not allowed$", "ស្ថានភាព {} មិនអនុញ្ញាត"),
        (r"^Enter (.+) codes, max (\d+) characters each\.$", "បញ្ចូលលេខកូដ {} អតិបរមា {} តួអក្សរក្នុងមួយលេខ។"),
    ]
    for pattern, fmt in patterns:
        m = re.fullmatch(pattern, text)
        if m:
            return fmt.format(*m.groups())
    return text
