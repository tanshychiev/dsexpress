"""Parse the actual incoming ABA/ABA KHQR alert style; reject unknown formats."""
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
import hashlib
import re
import unicodedata
from zoneinfo import ZoneInfo

LOCAL = ZoneInfo("Asia/Phnom_Penh")
PATTERN = re.compile(
    r"(?P<currency>\$|៛|USD\s*|KHR\s*)\s*"
    r"(?P<amount>(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d{1,2})?)\s+paid\s+by\s+"
    r"(?P<payer>[^\r\n]{1,200}?)\s*\(\s*\*\s*(?P<suffix>\d{2,8})\s*\)\s+on\s+"
    r"(?P<date>[A-Za-z]{3}\s+\d{1,2}(?:,?\s+\d{4})?,\s*\d{1,2}:\d{2}\s*[AP]M)\s+"
    r"via\s+(?P<route>.{1,180}?)\s+at\s+(?P<merchant>.{1,180}?)\.?\s*"
    r"Trx\.?\s*ID\s*:\s*(?P<txn>[A-Za-z0-9_-]{5,80})\s*(?:,\s*APV\s*:\s*[A-Za-z0-9_-]+)?",
    re.IGNORECASE
)

def normal(value):
    # Exact normalized name, not fuzzy identity guessing.
    return " ".join(unicodedata.normalize("NFKC",str(value or "")).casefold().split()).strip(" .")

def payer_key(name, suffix, route):
    return hashlib.sha256("|".join([normal(name),str(suffix),normal(route)]).encode()).hexdigest()

def parse_time(value, observed_at):
    observed = observed_at.astimezone(LOCAL)
    value = re.sub(r"\s+", " ", value.strip()).replace(", ",", ").upper()
    # Force month parsing independent of OS locale.
    m = re.fullmatch(r"([A-Z]{3}) (\d{1,2})(?:,? (\d{4}))?,\s*(\d{1,2}):(\d{2}) ?([AP]M)",value)
    if not m:
        raise ValueError("Unsupported transfer time")
    mo,day,year,h,minute,ampm = m.groups()
    months = {name:i for i,name in enumerate("JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split(),1)}
    if mo not in months or not 1<=int(h)<=12 or not 0<=int(minute)<=59:
        raise ValueError("Invalid transfer time")
    hour = int(h)%12 + (12 if ampm=="PM" else 0)
    dates = []
    for y in ([int(year)] if year else [observed.year-1,observed.year,observed.year+1]):
        try:dates.append(datetime(y,months[mo],int(day),hour,int(minute),tzinfo=LOCAL))
        except ValueError:continue
    if not dates: raise ValueError("Invalid transfer date")
    paid = min(dates,key=lambda d:abs(d-observed))
    if paid > observed + timedelta(hours=1): raise ValueError("Transfer date is in the future")
    return paid

def parse_alerts(text, observed_at, merchant):
    # Telegram may insert line breaks in copied text. Whitespace normalization
    # never changes the decimal amount, transaction ID or account suffix.
    text = " ".join(str(text).split())
    parsed, rejected = [], 0
    matches = list(PATTERN.finditer(text))
    for match in matches:
        d = match.groupdict()
        try:
            if normal(d["merchant"]) != normal(merchant): raise ValueError("Not the configured merchant")
            currency = "USD" if d["currency"].strip().upper() in ("USD","$") else "KHR"
            amount = Decimal(d["amount"].replace(",",""))
            if amount<=0 or amount>=Decimal("1000000000000") or (currency=="KHR" and amount!=amount.to_integral_value()):
                raise ValueError("Invalid currency amount")
            paid = parse_time(d["date"],observed_at)
            parsed.append(dict(transaction_id=d["txn"], currency=currency, amount=amount,
                               payer_name=d["payer"].strip(), account_suffix=d["suffix"],
                               route=d["route"].strip(), merchant=d["merchant"].strip(" ."), paid_at=paid))
        except (ValueError, InvalidOperation):
            rejected += 1
    # Unmatched transfer-like records are signalled; never silently accepted.
    transaction_markers = len(re.findall(r"Trx\.?\s*ID\s*:",text,re.I))
    rejected += max(0,transaction_markers-len(matches))
    if not matches and not rejected: rejected=1
    return parsed,rejected
