"""Deterministic, rule-based understanding of shopkeeper speech.

No paid APIs and no model calls: the same transcript always yields the same
result, which makes the behaviour testable and auditable. Understands
English (India), common Hinglish and romanised Kannada bookkeeping words, and
a small set of Kannada-script keywords.

The parser never invents values. Anything it cannot determine is reported in
``missing`` together with a clarification question, and the API refuses to
save until the shopkeeper supplies it.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from decimal import Decimal

_DIGITS = str.maketrans("೦೧೨೩೪೫೬೭೮೯"
                        "०१२३४५६७८९",
                        "01234567890123456789")
_ZW = dict.fromkeys(map(ord, "‌‍﻿"), None)

# ------------------------------------------------------------------ lexicon --

CURRENCY = {
    "rs", "rs.", "rupees", "rupee", "rupaye", "rupaiye", "rupay", "rupaya", "rupaayi", "rupayi",
    "rupai", "inr", "₹", "ರೂಪಾಯಿ", "ರೂ",
    "रुपये", "रुपए",
}
QUANTITY_UNITS = {
    "kg", "kgs", "kilo", "kilos", "kilogram", "kilograms", "g", "gm", "gms", "gram", "grams",
    "litre", "litres", "liter", "liters", "ltr", "l", "ml", "packet", "packets", "pack", "packs",
    "dozen", "pcs", "pieces", "piece", "bottle", "bottles", "box", "boxes", "bag", "bags",
    "items", "item", "loaves", "eggs", "kilo", "kejis", "kg.",
}
NUMBER_WORDS = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
    "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13,
    "fourteen": 14, "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18,
    "nineteen": 19, "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60,
    "seventy": 70, "eighty": 80, "ninety": 90,
    # Hinglish fractions used before sau/hazaar ("dhai sau" = 250)
    "dedh": Decimal("1.5"), "dhai": Decimal("2.5"), "dhaai": Decimal("2.5"),
}
SCALES = {
    "hundred": 100, "sau": 100, "nooru": 100,
    "thousand": 1000, "hazaar": 1000, "hazar": 1000, "hajar": 1000, "saavira": 1000,
    "lakh": 100000, "lakhs": 100000, "lac": 100000, "lacs": 100000,
}

REPAYMENT_WORDS = {
    "repayment", "repaid", "repay", "repays", "returned", "settled", "cleared", "jama", "jamaa",
    "wapas", "vapas", "vaapas", "waapas", "chukaya", "chukaye", "lautaya", "lautaye",
    "kotta", "kottaru", "kottidaru", "kottidane", "kottidale", "kottiddare", "teerisida",
    "teerisidaru", "tirisida", "ವಾಪಸ್", "ಕೊಟ್ಟ",
    "ಕೊಟ್ಟರು", "ಕೊಟ್ಟಿದ್ದಾರೆ",
    "ಕೊಟ್ಟಿದ್ದಾನೆ", "ಜಮಾ",
    "ತೀರಿಸಿದ", "वापस",
}
REPAYMENT_PHRASES = ("paid back", "pay back", "gave back", "given back", "received from", "got from",
                     "wapas diya", "wapas diye", "vapas diya", "jama kiya", "jama kar")
CREDIT_WORDS = {
    "credit", "udhaar", "udhar", "udhaari", "udhari", "udaar", "udar", "udari", "udri", "udhri",
    "khata", "khaata", "khaate", "baaki", "baki", "bakki", "saala", "loan", "borrowed",
    "likh", "likho", "likhdo", "haaku", "haaki", "haakbidi", "bari", "bariri",
    "ಉದ್ರಿ", "ಸಾಲ", "ಬಾಕಿ",
    "ಖಾತೆ", "उधार", "बाकी",
}
CREDIT_PHRASES = ("on credit", "on udhaar", "on khata", "in khata", "write down", "put on")
SALE_WORDS = {
    "sale", "sales", "sold", "sell", "sells", "bought", "buys", "purchase", "purchased",
    "becha", "bechi", "beche", "bikri", "maaride", "maaridini", "maratha",
    "ಮಾರಾಟ", "ಮಾರಿದೆ",
}
PAID_WORDS = {"paid", "pays", "pay", "payment", "credited", "sent", "transferred", "received", "got",
              "gave", "given", "diya", "diye", "bheja", "bheje", "mila", "kottu", "ಕೊಟ್ಟು"}
ENGLISH_PAID = {"paid", "pays", "payment", "credited", "transferred"}
TOOK_WORDS = {"took", "taken", "takes", "liya", "liye", "le", "tagondu", "tagondru", "tagondidare",
              "ತಗೊಂಡ"}
UPI_WORDS = {"upi", "gpay", "googlepay", "phonepe", "paytm", "bhim", "online", "qr", "scan", "scanner",
             "ಯುಪಿಐ", "यूपीआई"}
UPI_PHRASES = ("google pay", "phone pe", "g pay", "u p i")
CASH_WORDS = {"cash", "nagad", "naqad", "nakad", "nagadu", "nagdu", "ನಗದು",
              "नकद", "कैश", "ಕ್ಯಾಶ್"}
YESTERDAY_WORDS = {"yesterday", "ninne", "ನಿನ್ನೆ"}

ITEMS = {
    "groceries", "grocery", "rice", "akki", "chawal", "sugar", "sakkare", "cheeni", "chini", "milk",
    "haalu", "doodh", "oil", "enne", "tel", "dal", "daal", "bele", "atta", "flour", "wheat", "soap",
    "vegetables", "sabzi", "tarkari", "biscuits", "biscuit", "eggs", "egg", "bread", "tea", "chai",
    "coffee", "salt", "uppu", "namak", "ghee", "masala", "snacks", "chips", "detergent", "shampoo",
    "toothpaste", "curd", "mosaru", "dahi", "butter", "paneer", "onions", "onion", "potatoes",
    "potato", "tomatoes", "tomato", "ragi", "jaggery", "bella", "gur", "items", "stuff", "goods",
    "saamaan", "samaan", "saman", "provisions", "ration",
}
HONORIFICS = {"bhai", "bhaiya", "anna", "akka", "amma", "ji", "sir", "madam", "uncle", "aunty",
              "avaru", "avru", "saar", "saab", "sahab", "didi", "appa"}
FILLERS = {
    "i", "me", "my", "mine", "we", "us", "our", "the", "a", "an", "of", "worth", "add", "record",
    "entry", "enter", "note", "please", "has", "have", "had", "is", "was", "were", "be", "to",
    "from", "for", "by", "via", "through", "thru", "on", "in", "with", "and", "or", "using",
    "today", "now", "just", "also", "today's", "some", "rupees", "his", "her", "their", "he",
    "she", "they", "it", "this", "that", "new", "ge", "ko", "ne", "ka", "ki", "ke", "se",
    "hai", "tha", "kiya", "kar", "karo", "do", "de", "dena", "aaj", "ivattu", "indu",
    "mattu", "nu", "anta", "illi", "agide", "aaytu", "maadi", "maadu", "beku", "bidi",
    "account", "amount", "money", "total", "only", "back", "worth", "rs", "okay", "ok",
    "repayment", "upi", "cash", "via", "mode", "received", "take", "wala", "waala", "naan",
    "naanu", "nanna", "avanu", "avalu", "yes", "no", "hello", "hi", "um", "uh", "hmm",
}
# words that sit right after a customer's name and point at it
NAME_FOLLOWERS = {"took", "taken", "paid", "pays", "has", "had", "gave", "returned", "bought",
                  "repaid", "settled", "owes", "ge", "ko", "ne", "ka", "ki", "ke", "se", "kotta",
                  "kottaru", "kottidaru", "kottidane", "kottidale", "tagondru", "tagondu", "liya",
                  "diya", "sent", "transferred", "cleared", "purchased", "will", "is", "wants"}
NAME_PRECEDERS = {"from", "to", "for", "by", "customer"}
KN_SUFFIXES = ("ಅವರಿಗೆ", "ರಿಂದ", "ಗೆ")  # avarige, -rinda, -ge
LATIN_SUFFIXES = ("'s", "ge", "ko", "ne")

QUERY_STARTERS = (
    "how", "who", "whom", "what", "which", "show", "list", "tell", "give me", "display", "kitna",
    "kitne", "kaun", "kaunse", "kya", "dikhao", "batao", "eshtu", "yestu", "yaaru", "yaru", "elli",
    "ಎಷ್ಟು", "ಯಾರು", "ತೋರಿಸು",
    "कितना", "कौन", "दिखाओ",
)
QUERY_WORDS = set(QUERY_STARTERS) | {"balance", "owe", "outstanding", "pending", "due", "summary",
                                     "report", "history", "statement", "transactions", "entries"}


# ---------------------------------------------------------------- results --

@dataclass
class ParsedDraft:
    type: str | None = None
    amount_paise: int | None = None
    method: str | None = None
    customer_name: str | None = None
    description: str | None = None
    yesterday: bool = False
    type_reason: str | None = None  # "payment" when only "paid" was heard
    amount_candidates: list[int] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    name_candidates: list[str] = field(default_factory=list)


@dataclass
class Token:
    raw: str     # original casing, punctuation trimmed
    low: str     # casefolded


def normalise(text: str) -> str:
    text = unicodedata.normalize("NFC", text).translate(_ZW).translate(_DIGITS)
    text = text.replace("₹", " rs ")
    text = re.sub(r"(?<=\d),(?=\d)", "", text)          # 1,500 / 1,50,000
    text = re.sub(r"\brs\.(?=\s|\d|$)", "rs ", text, flags=re.I)
    text = re.sub(r"(?<=\d)(rs|rupees?)\b", r" \1", text, flags=re.I)
    text = re.sub(r"\b(rs)(?=\d)", r"\1 ", text, flags=re.I)
    text = re.sub(r"(\d+(?:\.\d+)?)\s?k\b", lambda m: str(Decimal(m.group(1)) * 1000), text, flags=re.I)
    return re.sub(r"\s+", " ", text).strip()


def tokenize(text: str) -> list[Token]:
    out = []
    for piece in text.split(" "):
        raw = piece.strip(".,!?;:\"()[]{}।").replace("’", "'")
        if raw:
            out.append(Token(raw, raw.casefold().replace("’", "'")))
    return out


def _is_number_token(low: str) -> bool:
    return bool(re.fullmatch(r"\d+(\.\d+)?", low)) or low in NUMBER_WORDS or low in SCALES


@dataclass
class NumberSpan:
    value: Decimal
    start: int
    end: int  # exclusive token index


def find_numbers(tokens: list[Token]) -> list[NumberSpan]:
    """Group number tokens: "two hundred and fifty" -> 250, "2 thousand 500" -> 2500."""
    spans: list[NumberSpan] = []
    i = 0
    while i < len(tokens):
        if not _is_number_token(tokens[i].low) or tokens[i].low in SCALES:
            i += 1
            continue
        start = i
        total = Decimal(0)
        current = Decimal(0)
        last_kind = None  # "digit" | "word" | "scale"
        last_val = Decimal(0)
        while i < len(tokens):
            low = tokens[i].low
            if low == "and" and last_kind in ("scale", "word", "digit") and i + 1 < len(tokens) \
                    and _is_number_token(tokens[i + 1].low) and last_kind == "scale":
                i += 1
                continue
            if low in SCALES:
                if last_kind is None:
                    break
                scale = SCALES[low]
                if current == 0:
                    current = Decimal(1)
                if scale >= 1000:
                    total += current * scale
                    current = Decimal(0)
                else:
                    current *= scale
                last_kind = "scale"
                i += 1
                continue
            if re.fullmatch(r"\d+(\.\d+)?", low):
                if last_kind in ("digit", "word"):
                    break
                val, kind = Decimal(low), "digit"
            elif low in NUMBER_WORDS:
                val, kind = Decimal(NUMBER_WORDS[low]), "word"
                if last_kind == "digit":
                    break
                if last_kind == "word" and not (last_val % 10 == 0 and 20 <= last_val <= 90 and val < 10):
                    break
            else:
                break
            current += val
            last_val = val
            last_kind = kind
            i += 1
        spans.append(NumberSpan(total + current, start, i))
    return spans


def _phrase_in(text: str, phrases) -> bool:
    return any(re.search(r"(?<!\w)" + re.escape(p) + r"(?!\w)", text) for p in phrases)


def _strip_suffix(word: str) -> str:
    """Drop a Kannada case suffix: ರಮೇಶ್ಗೆ -> ರಮೇಶ್ (to Ramesh)."""
    for suf in KN_SUFFIXES:
        if word.endswith(suf) and len(word) > len(suf) + 1:
            return word[: -len(suf)]
    return word


def _looks_like_name(word: str) -> bool:
    if len(word) < 2 or len(word) > 30:
        return False
    return all(unicodedata.category(c)[0] in ("L", "M") or c in "'-" for c in word)


def is_keyword(low: str) -> bool:
    return (
        low in FILLERS or low in CURRENCY or low in REPAYMENT_WORDS or low in CREDIT_WORDS
        or low in SALE_WORDS or low in PAID_WORDS or low in TOOK_WORDS or low in UPI_WORDS
        or low in CASH_WORDS or low in YESTERDAY_WORDS or low in ITEMS or low in HONORIFICS
        or low in NUMBER_WORDS or low in SCALES or low in QUANTITY_UNITS or low in QUERY_WORDS
        or low in NAME_FOLLOWERS or low in NAME_PRECEDERS
    )


def match_known_customers(tokens: list[Token], known: list[str]) -> list[str]:
    """Return known customer names mentioned in the tokens (longest first)."""
    lows = [t.low for t in tokens]
    found: list[str] = []
    used: set[int] = set()
    for name in sorted(known, key=lambda n: -len(n)):
        parts = name.casefold().split()
        n = len(parts)
        for i in range(len(lows) - n + 1):
            if any(j in used for j in range(i, i + n)):
                continue
            window = lows[i:i + n]
            last = window[-1]
            last_ok = last == parts[-1] or any(
                last == parts[-1] + suf for suf in LATIN_SUFFIXES + KN_SUFFIXES
            ) or _strip_suffix(last) == parts[-1]
            if window[:-1] == parts[:-1] and last_ok:
                found.append(name)
                used.update(range(i, i + n))
                break
    return found


def extract_name_candidates(tokens: list[Token], skip: set[int]) -> list[str]:
    """Find likely customer names by sentence position and relational words."""
    cands: list[str] = []

    def take(i: int) -> None:
        if i in skip or i < 0 or i >= len(tokens):
            return
        word = tokens[i].raw
        if word.casefold().endswith("'s"):
            word = word[:-2]
        word = _strip_suffix(word)
        if is_keyword(word.casefold()) or not _looks_like_name(word):
            return
        # two-word names: "Ramesh Kumar took ..."
        prev = tokens[i - 1] if i > 0 else None
        if prev and (i - 1) not in skip and prev.raw[:1].isupper() and word[:1].isupper() \
                and not is_keyword(prev.low) and _looks_like_name(prev.raw):
            word = prev.raw + " " + word
        if word.casefold() not in [c.casefold() for c in cands]:
            cands.append(word)

    for i, t in enumerate(tokens):
        if i + 1 < len(tokens) and tokens[i + 1].low in NAME_FOLLOWERS:
            take(i)
        if t.low in NAME_PRECEDERS and i + 1 < len(tokens):
            take(i + 1)
        if t.low.endswith("'s") or any(t.low.endswith(s) for s in KN_SUFFIXES):
            take(i)
    if cands:
        return cands
    # Fallback: a capitalised non-keyword word, or the single leftover word.
    leftovers = [i for i, t in enumerate(tokens)
                 if i not in skip and not is_keyword(t.low) and _looks_like_name(t.raw)]
    caps = [i for i in leftovers if tokens[i].raw[:1].isupper()]
    pool = caps or leftovers
    for i in pool:
        take(i)
    return cands


def parse_transaction(text: str, known_customers: list[str]) -> ParsedDraft:
    d = ParsedDraft()
    norm = normalise(text)
    low_text = norm.casefold()
    tokens = tokenize(norm)
    lows = [t.low for t in tokens]
    lowset = set(lows)

    # ----- amount
    spans = find_numbers(tokens)
    skip: set[int] = set()
    marked, plain = [], []
    for s in spans:
        skip.update(range(s.start, s.end))
        before = lows[s.start - 1] if s.start > 0 else ""
        after = lows[s.end] if s.end < len(lows) else ""
        # "2 kg", "3 packets", "2 soaps" are quantities, not money
        if after in QUANTITY_UNITS or after in ITEMS or after.rstrip("s") in ITEMS:
            continue
        (marked if (after in CURRENCY or before in CURRENCY) else plain).append(s)
    # Any other stray number makes the amount ambiguous: ask rather than guess.
    chosen = [s.value for s in sorted(marked + plain, key=lambda s: s.start)]
    uniq: list[Decimal] = []
    for v in chosen:
        if v not in uniq:
            uniq.append(v)
    if len(uniq) == 1:
        v = uniq[0]
        if v <= 0 or v != v.quantize(Decimal("0.01")):
            d.missing.append("amount")
            d.notes.append("The amount was not a valid rupee value.")
        else:
            d.amount_paise = int(v * 100)
    elif len(uniq) > 1:
        d.amount_candidates = [int(v * 100) for v in uniq if v > 0 and v == v.quantize(Decimal("0.01"))]
        d.missing.append("amount")
    else:
        d.missing.append("amount")

    # ----- payment method
    upi = bool(lowset & UPI_WORDS) or _phrase_in(low_text, UPI_PHRASES)
    cash = bool(lowset & CASH_WORDS)
    method = None
    if upi and not cash:
        method = "upi"
    elif cash and not upi:
        method = "cash"
    elif upi and cash:
        d.notes.append("I heard both cash and UPI.")

    # ----- transaction type
    rep = bool(lowset & REPAYMENT_WORDS) or _phrase_in(low_text, REPAYMENT_PHRASES)
    cred = bool(lowset & CREDIT_WORDS) or _phrase_in(low_text, CREDIT_PHRASES)
    sale = bool(lowset & SALE_WORDS)
    paid = bool(lowset & PAID_WORDS)
    eng_paid = bool(lowset & ENGLISH_PAID)
    took = bool(lowset & TOOK_WORDS)
    if rep:
        d.type = "repayment"
    elif cred and eng_paid:
        d.type = "repayment"  # "Ramesh paid 200 of his udhaar"
    elif cred:
        d.type = "credit"
    elif sale:
        d.type = "sale"
    elif paid or (method and not took):
        d.type_reason = "payment"  # resolved against the balance by the caller
    elif took:
        d.type = "credit"
        d.notes.append("“Took” without a payment was understood as udhaar.")
    else:
        d.missing.append("type")

    if d.type == "credit":
        d.method = "credit"
    else:
        d.method = method
        if method is None and (d.type in ("repayment", "sale") or d.type_reason == "payment"):
            d.missing.append("method")

    # ----- customer name
    known = match_known_customers(tokens, known_customers)
    if known:
        d.name_candidates = known
    else:
        d.name_candidates = extract_name_candidates(tokens, skip)
    if len(d.name_candidates) == 1:
        d.customer_name = d.name_candidates[0]
    elif len(d.name_candidates) > 1:
        d.missing.append("customer")
    elif d.type in ("credit", "repayment"):
        d.missing.append("customer")

    # ----- date & description
    d.yesterday = bool(lowset & YESTERDAY_WORDS)
    items = []
    for t in tokens:
        if t.low in ITEMS and t.low not in ("items", "stuff", "goods") and t.low not in items:
            items.append(t.low)
    if items:
        d.description = ", ".join(items).capitalize()
    return d


def looks_like_query(text: str) -> bool:
    norm = normalise(text).casefold()
    tokens = [t.low for t in tokenize(norm)]
    if not tokens:
        return False
    if norm.rstrip().endswith("?"):
        return True
    first_two = " ".join(tokens[:2])
    if tokens[0] in QUERY_STARTERS or first_two in QUERY_STARTERS:
        return True
    has_amount = bool(find_numbers(tokenize(norm)))
    return (not has_amount) and bool(set(tokens) & QUERY_WORDS)
