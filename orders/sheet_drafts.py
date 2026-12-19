"""Server-side validation and optimistic three-way merging for shared worksheets."""
import re
import uuid

MAX_ROWS = 1000
COLUMNS = 13
ID_RE = re.compile(r"[a-f0-9]{32}")


class SheetConflict(ValueError):
    pass


def blank_state(count=20):
    return {"ids": [uuid.uuid4().hex for _ in range(count)],
            "rows": [[""] * COLUMNS for _ in range(count)]}


def clean_state(value):
    if not isinstance(value, dict):
        raise ValueError("Invalid worksheet data.")
    ids, rows = value.get("ids"), value.get("rows")
    if (not isinstance(ids, list) or not isinstance(rows, list) or
            not 1 <= len(ids) == len(rows) <= MAX_ROWS):
        raise ValueError(f"Worksheet must contain 1–{MAX_ROWS} rows.")
    if any(not isinstance(key, str) or not ID_RE.fullmatch(key) for key in ids) or len(set(ids)) != len(ids):
        raise ValueError("Invalid row identifiers.")
    cleaned = []
    for row in rows:
        if not isinstance(row, list) or len(row) != COLUMNS:
            raise ValueError("Invalid worksheet columns.")
        if any(not isinstance(cell, str) or len(cell) > 2000 for cell in row):
            raise ValueError("Each cell must contain text of at most 2,000 characters.")
        row = list(row)
        cleaned.append(row)
    return {"ids": list(ids), "rows": cleaned}


def merge_state(base, proposed, current):
    """Merge distinct cell edits; refuse competing edits or structural changes."""
    old, new, now = base["ids"], proposed["ids"], current["ids"]
    local_structure = old != new
    remote_structure = old != now
    if local_structure and remote_structure and new != now:
        raise SheetConflict("Another user inserted or deleted rows while you were editing.")
    target = new if local_structure else now
    b, p, c = (dict(zip(x["ids"], x["rows"])) for x in (base, proposed, current))
    for key in set(old) - set(new):
        if key in c and c[key] != b[key]:
            raise SheetConflict("Another user edited a row you deleted.")
    for key in set(old) - set(now):
        if key in p and p[key] != b[key]:
            raise SheetConflict("Another user deleted a row you edited.")
    result = []
    for key in target:
        if key not in b:
            if key in p and key in c and p[key] != c[key]:
                raise SheetConflict("A newly inserted row changed on another device.")
            result.append(list(p[key] if key in p else c[key]))
            continue
        if key not in p or key not in c:
            raise SheetConflict("Row structure changed on another device.")
        row = []
        for idx, (before, mine, theirs) in enumerate(zip(b[key], p[key], c[key])):
            if mine != before and theirs != before and mine != theirs:
                raise SheetConflict(f"Another user changed row {target.index(key)+1}, column {chr(65+idx)}.")
            row.append(mine if mine != before else theirs)
        result.append(row)
    return {"ids": list(target), "rows": result}


def counts(state):
    orders = [r for r in state["rows"] if any(v.strip() for i, v in enumerate(r) if i not in (0, 2))]
    return len(orders), len({r[0].strip().lower() for r in orders if r[0].strip()})


def shop_title(names, fallback="Orders", max_length=160):
    """First five distinct shops (caller de-duplicates by seller identity)."""
    names = [" ".join(str(name).split()) or "Unnamed shop" for name in names]
    if not names:
        return fallback[:max_length]
    shown = names[:5]
    other = len(names) - len(shown)
    suffix = f" + {other} other shop{'s' if other != 1 else ''}" if other else ""
    budget = max_length - len(suffix) - 2 * (len(shown)-1)
    # Keep all five labels visible even when one seller has an unusually long name.
    if sum(map(len, shown)) > budget:
        allocation = [min(len(name), budget // len(shown)) for name in shown]
        free = budget-sum(allocation)
        for i, name in enumerate(shown):
            increment = min(len(name)-allocation[i], free)
            allocation[i] += increment
            free -= increment
        shown = [name if len(name)<=limit else name[:max(0,limit-1)]+"…" for name,limit in zip(shown,allocation)]
    return ", ".join(shown)+suffix


def worksheet_shop_names(state, sellers):
    """Resolve distinct real seller codes in worksheet row order, even if a row is not yet complete."""
    codes = list(dict.fromkeys(row[0].strip() for row in state["rows"] if row[0].strip()))
    known = {seller.code: seller.name for seller in sellers.filter(code__in=codes)}
    return [known[code] or code for code in codes if code in known]
