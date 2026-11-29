"""Money helpers. All amounts are stored and computed as integer paise."""
from __future__ import annotations

from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

MAX_AMOUNT_PAISE = 10_00_000 * 100  # Rs 10,00,000 per entry: sanity cap for a kirana prototype


class AmountError(ValueError):
    pass


def rupees_to_paise(value: str | int | float | Decimal) -> int:
    """Convert a rupee amount (e.g. "250", "250.5") to integer paise.

    Uses Decimal so binary floating point error never enters the ledger.
    Rejects zero, negatives, more than two decimals and absurdly large values.
    """
    try:
        d = Decimal(str(value).strip())
    except (InvalidOperation, ValueError) as exc:
        raise AmountError("Amount is not a valid number") from exc
    if not d.is_finite():
        raise AmountError("Amount is not a valid number")
    if d <= 0:
        raise AmountError("Amount must be greater than zero")
    if d != d.quantize(Decimal("0.01")):
        raise AmountError("Amount can have at most 2 decimal places")
    paise = int((d * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    return validate_paise(paise)


def validate_paise(paise: int) -> int:
    if not isinstance(paise, int) or isinstance(paise, bool):
        raise AmountError("Amount must be a whole number of paise")
    if paise <= 0:
        raise AmountError("Amount must be greater than zero")
    if paise > MAX_AMOUNT_PAISE:
        raise AmountError("Amount is larger than ₹10,00,000 — please check it")
    return paise


def _indian_group(n: int) -> str:
    s = str(n)
    if len(s) <= 3:
        return s
    head, tail = s[:-3], s[-3:]
    parts: list[str] = []
    while len(head) > 2:
        parts.insert(0, head[-2:])
        head = head[:-2]
    if head:
        parts.insert(0, head)
    return ",".join(parts) + "," + tail


def format_inr(paise: int) -> str:
    """Format paise as rupees with Indian digit grouping, e.g. ₹1,25,000 or ₹250.50."""
    sign = "-" if paise < 0 else ""
    rupees, rem = divmod(abs(paise), 100)
    out = f"₹{_indian_group(rupees)}"
    if rem:
        out += f".{rem:02d}"
    return sign + out
