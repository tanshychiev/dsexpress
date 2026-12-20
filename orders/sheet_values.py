"""Deterministic spreadsheet arithmetic: no eval, imports, references or functions."""
import re
from fractions import Fraction
from decimal import Decimal

KHMER = str.maketrans("០១២៣៤៥៦៧៨៩", "0123456789")


def ascii_digits(value):
    return str(value).translate(KHMER)


def literal(value):
    value = ascii_digits(value).strip()
    if len(value) > 64:
        raise ValueError("number is too long")
    if re.fullmatch(r"[0-9]{1,3}(?:,[0-9]{3})+(?:\.[0-9]+)?", value):
        value = value.replace(",", "")
    elif re.fullmatch(r"[0-9]{1,3}(?:\.[0-9]{3})+,[0-9]+", value):
        value = value.replace(".", "").replace(",", ".")
    elif re.fullmatch(r"(?:[0-9]+(?:[.,][0-9]+)?|[.,][0-9]+)", value):
        value = value.replace(",", ".")
    else:
        raise ValueError("must be a valid number")
    return bounded(Fraction(value))


def bounded(value):
    if (value.numerator.bit_length() > 512 or value.denominator.bit_length() > 512
            or abs(value) > 10**15):
        raise ValueError("calculation is too large")
    return value


def arithmetic(value):
    """Parse +, -, *, /, unary signs, parentheses, decimal/grouped literals."""
    source = ascii_digits(value).strip()
    if not source.startswith("=") or len(source) > 256:
        raise ValueError("invalid or too long formula")
    source = source[1:]
    tokens = []
    pos = 0
    while pos < len(source):
        if source[pos].isspace():
            pos += 1
            continue
        match = re.match(r"[0-9.,]+|[()+*/-]", source[pos:])
        if not match:
            raise ValueError("formula supports only numbers, + - * / and parentheses")
        tokens.append(match[0])
        pos += len(match[0])
        if len(tokens) > 128:
            raise ValueError("formula is too long")
    i = 0

    def peek():
        return tokens[i] if i < len(tokens) else None

    def atom(depth):
        nonlocal i
        if depth > 32:
            raise ValueError("formula is too deeply nested")
        token = peek()
        if token is None:
            raise ValueError("incomplete formula")
        i += 1
        if token in ("+", "-"):
            result = atom(depth + 1)
            return result if token == "+" else -result
        if token == "(":
            result = expression(depth + 1)
            if peek() != ")":
                raise ValueError("missing closing parenthesis")
            i += 1
            return result
        return literal(token)

    def term(depth):
        nonlocal i
        result = atom(depth)
        while peek() in ("*", "/"):
            op = peek()
            i += 1
            right = atom(depth)
            if op == "/" and right == 0:
                raise ValueError("cannot divide by zero")
            result = bounded(result * right if op == "*" else result / right)
        return result

    def expression(depth):
        nonlocal i
        result = term(depth)
        while peek() in ("+", "-"):
            op = peek()
            i += 1
            right = term(depth)
            result = bounded(result + right if op == "+" else result - right)
        return result

    result = expression(0)
    if i != len(tokens):
        raise ValueError("invalid formula")
    return result


def round_units(value, places):
    scaled = abs(value) * 10**places
    result = scaled.numerator // scaled.denominator
    if 2 * (scaled.numerator % scaled.denominator) >= scaled.denominator:
        result += 1
    return -result if value < 0 else result


def fixed(value, places):
    units = round_units(value, places)
    sign = "-" if units < 0 else ""
    digits = str(abs(units)).zfill(places + 1)
    return sign + (digits[:-places] + "." + digits[-places:] if places else digits)


def money(value):
    raw = ascii_digits(value).strip()
    formula = raw.startswith("=")
    if formula:
        number = arithmetic(raw)
    else:
        raw = raw.removeprefix("$").removesuffix("$").strip()
        number = literal(raw)
    if number < 0 or number > Fraction("99999999.99"):
        raise ValueError("must be a non-negative amount no greater than 99,999,999.99")
    if not formula and (number * 100).denominator != 1:
        raise ValueError("must have no more than 2 decimal places")
    return Decimal(fixed(number, 2))


def quantity(value):
    raw = ascii_digits(value).strip()
    number = arithmetic(raw) if raw.startswith("=") else literal(raw)
    if number.denominator != 1 or not 1 <= number <= 1_000_000:
        raise ValueError("must be a whole number from 1 to 1,000,000")
    return int(number)


def text_value(value):
    if not value.startswith("="):
        return value
    result = fixed(arithmetic(value), 12).rstrip("0").rstrip(".")
    return result if result not in ("", "-0") else "0"
