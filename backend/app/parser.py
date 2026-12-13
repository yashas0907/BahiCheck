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
from datetime import date
from decimal import Decimal

from .dates import blank, find_date
from .money import MAX_AMOUNT_PAISE
from .translit import has_kannada, phonetic_key, same_script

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
    # "2 days ago" is not ₹2
    "day", "days", "din", "dino", "dina", "dinagalu", "week", "weeks", "month", "months",
}
NUMBER_WORDS = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
    "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13,
    "fourteen": 14, "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18,
    "nineteen": 19, "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60,
    "seventy": 70, "eighty": 80, "ninety": 90,
    # Hinglish fractions used before sau/hazaar ("dhai sau" = 250)
    "dedh": Decimal("1.5"), "dhai": Decimal("2.5"), "dhaai": Decimal("2.5"),
    # Hindi (romanised)
    "ek": 1, "teen": 3, "char": 4, "chaar": 4, "paanch": 5, "panch": 5, "chhe": 6, "chhah": 6,
    "saat": 7, "aath": 8, "nau": 9, "das": 10, "gyarah": 11, "barah": 12, "pandrah": 15,
    "bees": 20, "pachees": 25, "pachchis": 25, "tees": 30, "chalis": 40, "chaalis": 40,
    "pachas": 50, "pachaas": 50, "sattar": 70, "pachattar": 75, "assi": 80, "nabbe": 90,
    # Kannada (romanised)
    "ondu": 1, "eradu": 2, "mooru": 3, "nalku": 4, "naalku": 4, "aidu": 5, "aaru": 6, "elu": 7,
    "entu": 8, "ombattu": 9, "hattu": 10, "ippattu": 20, "muvattu": 30, "moovattu": 30,
    "nalavattu": 40, "nalvattu": 40, "aivattu": 50, "ayvattu": 50, "aravattu": 60,
    "eppattu": 70, "embattu": 80, "tombattu": 90,
    "innooru": 200, "munnooru": 300, "naanooru": 400, "nanooru": 400, "ainooru": 500,
    "aidunooru": 500, "aarnooru": 600, "elnooru": 700, "entunooru": 800, "ombainooru": 900,
    "aarunooru": 600, "elunooru": 700, "elnoora": 700, "entnooru": 800, "entnoora": 800,
    "eradsaavira": 2000, "moorsaavira": 3000, "naalsaavira": 4000, "aidsaavira": 5000,
    # ...and their joining forms, said before a smaller number ("innoora aivattu" = 250)
    "innoora": 200, "munnoora": 300, "naanoora": 400, "ainoora": 500, "aarunoora": 600,
    "elunoora": 700, "entunoora": 800, "ombainoora": 900,
    # 11-19
    "hannondu": 11, "hanneradu": 12, "hadimooru": 13, "hadinaalku": 14, "hadinaidu": 15,
    "hadinaaru": 16, "hadinelu": 17, "hadinentu": 18, "hattombattu": 19,
    # "one and a half" / "two and a half", said before nooru / saavira
    "onduvare": Decimal("1.5"), "ondoovare": Decimal("1.5"), "eraduvare": Decimal("2.5"),
    # Kannada script
    "ಒಂದು": 1, "ಎರಡು": 2, "ಮೂರು": 3, "ನಾಲ್ಕು": 4, "ಐದು": 5, "ಹತ್ತು": 10, "ಇಪ್ಪತ್ತು": 20,
    "ಐವತ್ತು": 50, "ಇನ್ನೂರು": 200, "ಮುನ್ನೂರು": 300, "ಐನೂರು": 500,
}
# Kannada 21-99 as one word: ippattaidu (25), aivattondu (51), tombattombattu (99)
_KN_TENS = {"ippatt": 20, "moovatt": 30, "nalavatt": 40, "aivatt": 50, "aravatt": 60, "eppatt": 70,
            "embatt": 80, "tombatt": 90}
_KN_UNITS = {"ondu": 1, "eradu": 2, "mooru": 3, "naalku": 4, "aidu": 5, "aaru": 6, "elu": 7, "entu": 8,
             "ombattu": 9}
for _t, _tv in _KN_TENS.items():
    for _u, _uv in _KN_UNITS.items():
        NUMBER_WORDS.setdefault(_t + _u, _tv + _uv)
    NUMBER_WORDS.setdefault(_t, _tv)  # "moovatt aidu": the tens said apart from the units
# Parts of Kannada number words. An unknown word containing one (a form we have not listed)
# may be part of the amount: then the amount is asked for, never guessed from the rest.
_KN_NUMBER_PARTS = ("ನೂರ", "ನೂರು", "ಸಾವಿರ", "ವತ್ತ", "nooru", "noora", "saavir", "vattu")
# Words that are numbers only next to another number: "do sau" = 200, but "de do" = "give".
CONTEXT_NUMBER_WORDS = {"do": 2}
# "saadhe teen sau" = 350: adds a half to the number that follows
HALF_MORE_WORDS = {"saadhe", "saade", "sadhe", "sade"}
# Words that make any amount approximate: never record those without asking.
UNCERTAIN_AMOUNT_WORDS = {
    "about", "around", "approx", "approximately", "roughly", "nearly", "almost", "lagbhag",
    "takriban", "sumaru", "andaaju", "paune", "sava", "savva", "kuch", "something",
}
NEGATIVE_WORDS = {"minus", "negative", "maainas"}
SCALES = {
    "hundred": 100, "sau": 100, "nooru": 100, "noora": 100, "ನೂರು": 100, "ನೂರ": 100,
    "thousand": 1000, "hazaar": 1000, "hazar": 1000, "hajar": 1000, "saavira": 1000,
    "saavirada": 1000, "ಸಾವಿರ": 1000, "ಸಾವಿರದ": 1000,
    "lakh": 100000, "lakhs": 100000, "lac": 100000, "lacs": 100000,
}
# A scale word with no number before it ("sau rupaye") means one of it, but only when the
# word before it is clearly not a number we failed to understand.
ONE_WORDS = {"a", "one", "ek", "ondu"}

REPAYMENT_WORDS = {
    "repayment", "repaid", "repay", "repays", "returned", "settled", "cleared", "jama", "jamaa",
    "wapas", "vapas", "vaapas", "waapas", "chukaya", "chukaye", "lautaya", "lautaye",
    "kotta", "kottaru", "kottidaru", "kottidane", "kottidale", "kottiddare", "teerisida",
    "teerisidaru", "tirisida", "kottiddane", "kottiddale", "kottidru", "kotru", "kottru",
    "ವಾಪಸ್", "ಕೊಟ್ಟ",
    "ಕೊಟ್ಟರು", "ಕೊಟ್ಟಿದ್ದಾರೆ",
    "ಕೊಟ್ಟಿದ್ದಾನೆ", "ಜಮಾ",
    "ತೀರಿಸಿದ", "वापस",
}
REPAYMENT_PHRASES = ("paid back", "pay back", "gave back", "given back", "received from", "got from",
                     "chuka diya", "chuka diye", "chuka di", "wapas diya", "wapas diye", "vapas diya", "jama kiya", "jama kar")
CREDIT_WORDS = {
    "credit", "udhaar", "udhar", "udhaari", "udhari", "udaar", "udar", "udari", "udri", "udhri",
    "khata", "khaata", "khaate", "baaki", "baki", "bakki", "saala", "loan", "borrowed",
    "likh", "likho", "likhdo", "haaku", "haaki", "haakbidi", "haakbidu", "haakri", "bari", "bariri",
    "barkolli", "barkoli", "barko",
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
              "tagondiddare", "tagondidane", "tagondiddane", "tagondidale", "ತಗೊಂಡ", "ತಗೊಂಡರು",
              "ತಗೊಂಡಿದ್ದಾರೆ"}
# Money going from the shop to the customer ("I gave Ramesh 200", "Ramesh ko 200 diya",
# "Ramesh ge 200 kotte"): a loan, a refund or change. Never a repayment.
GIVE_VERBS = {"gave", "given", "give", "paid", "pay", "sent", "transferred", "lent", "loaned",
              "diya", "diye", "de", "dediya", "bheja", "bheje", "kotte", "kottidini", "kottini",
              "kottidivi", "kotta", "kottu", "ಕೊಟ್ಟೆ", "ಕೊಟ್ಟಿದ್ದೀನಿ", "ಕೊಟ್ಟ", "ಕೊಟ್ಟು"}
SHOP_SUBJECTS = {"i", "we", "maine", "humne", "main", "naanu", "naan", "nanu", "naavu", "ನಾನು",
                 "ನಾವು", "मैंने"}
# First-person Kannada verb forms already say "I gave".
SHOP_GAVE_VERBS = {"kotte", "kottidini", "kottini", "kottidivi", "lent", "loaned", "ಕೊಟ್ಟೆ",
                   "ಕೊಟ್ಟಿದ್ದೀನಿ"}
RECIPIENT_MARKERS = {"ko", "ge", "ಗೆ"}
NEGATION_WORDS = {"not", "never", "didn't", "didnt", "doesn't", "doesnt", "hasn't", "hasnt",
                  "haven't", "havent", "don't", "dont", "won't", "wont", "nahi", "nahin", "nai",
                  "illa", "illla", "ಇಲ್ಲ", "नहीं", "नही"}
UPI_WORDS = {"upi", "gpay", "googlepay", "phonepe", "phonepay", "paytm", "bhim", "online", "qr", "scan", "scanner",
             "ಯುಪಿಐ", "यूपीआई"}
UPI_PHRASES = ("google pay", "phone pe", "phone pay", "g pay", "u p i")
CASH_WORDS = {"cash", "nagad", "naqad", "nakad", "nagadu", "nagdu", "ನಗದು",
              "नकद", "कैश", "ಕ್ಯಾಶ್"}
YESTERDAY_WORDS = {"yesterday", "ninne", "ನಿನ್ನೆ"}
# Money that has not changed hands yet: a promise is never an entry.
FUTURE_WORDS = {"will", "shall", "tomorrow", "naale", "nale", "ನಾಳೆ", "later", "promised", "promise",
                "dega", "degi", "denge", "dedega", "kodtini", "kodthini", "kodtane", "kodthane",
                "kodtare", "kodthare", "kodtale", "kodbeku", "kodbekagide", "ಕೊಡ್ತಾನೆ", "ಕೊಡ್ತಾರೆ",
                "ಕೊಡ್ತೀನಿ", "ಕೊಡಬೇಕು"}
FUTURE_PHRASES = ("has to", "have to", "needs to", "need to", "going to", "dena hai", "dene hai",
                  "dena padega", "baad mein", "next week", "next month")
# "took 300 on credit, will pay tomorrow": something did happen, so it is not only a promise
PAST_ACTION_WORDS = (REPAYMENT_WORDS | {"took", "taken", "paid", "gave", "given", "bought", "sold",
                                        "received", "got", "sent", "transferred", "liya", "liye",
                                        "diya", "diye", "tagondru", "tagondu", "kotta", "kottu"}
                     ) - {"repay", "repays"}
# 10 or more digits in one word is a phone number, not an amount
PHONE_RE = re.compile(r"\+?\d{10,13}")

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
    "naanu", "nanna", "avanu", "avalu", "yes", "no", "hello", "hi", "um", "uh", "hmm", "ಗೆ",
}
# words that sit right after a customer's name and point at it
NAME_FOLLOWERS = {"took", "taken", "paid", "pays", "has", "had", "gave", "returned", "bought",
                  "repaid", "settled", "owes", "ge", "ko", "ne", "ka", "ki", "ke", "se", "kotta",
                  "kottaru", "kottidaru", "kottidane", "kottidale", "tagondru", "tagondu", "liya",
                  "diya", "sent", "transferred", "cleared", "purchased", "will", "is", "wants", "ಗೆ"}
NAME_PRECEDERS = {"from", "to", "for", "by", "customer"}
KN_SUFFIXES = ("ಅವರಿಗೆ", "ಅವರಿಂದ", "ರಿಂದ", "ಗೆ")  # avarige, avarinda, -rinda, -ge
# "Ramesha" + n + ige: ರಮೇಶನಿಗೆ / ರಮೇಶಂಗೆ / ರಮೇಶನಿಂದ. Only after a bare consonant (no vowel
# sign), so ಶ್ರೀನಿಗೆ (to Srini) stays ಶ್ರೀನಿ.
KN_LINK_SUFFIXES = ("ನಿಗೆ", "ಂಗೆ", "ನಿಂದ", "ನಿಗ")
LATIN_SUFFIXES = ("'s", "ge", "ko", "ne")
LATIN_LOOSE_SUFFIXES = ("anige", "aninda", "ninda", "nige", "ani", "inda")

QUERY_STARTERS = (
    "how", "who", "whom", "what", "which", "show", "list", "tell", "give me", "display", "kitna",
    "kitne", "kaun", "kaunse", "kya", "dikhao", "batao", "eshtu", "yestu", "yaaru", "yaru", "elli",
    "did", "does",
    "ಎಷ್ಟು", "ಯಾರು", "ತೋರಿಸು",
    "कितना", "कौन", "दिखाओ",
)
# Question words that may appear anywhere in a spoken question ("Ivattu yaar yaar credit
# tagondiddare" = who all took credit today). "yaar" alone is also Hindi for "friend", so it only
# marks a question when the sentence has no amount.
INTERROGATIVES = {"who", "whom", "yaar", "yaaru", "yaru", "kaun", "kis", "kisne", "eshtu", "yestu",
                  "kitna", "kitne", "ಯಾರು", "ಯಾರ್", "ಎಷ್ಟು", "कौन", "कितना"}
QUERY_WORDS = set(QUERY_STARTERS) | INTERROGATIVES | {"balance", "owe", "outstanding", "pending", "due", "summary",
                                     "report", "history", "statement", "transactions", "entries",
                                     "total", "kul", "overall", "ottu"}
# "today's sales", "aaj ki bikri": a period with no amount and no action is a question
PERIOD_WORDS = {"today", "today's", "todays", "aaj", "ivattu", "indu", "yesterday", "yesterday's",
                "ninne", "week", "week's", "month", "month's", "hafte", "mahine", "vaara", "tingalu"}


# ------------------------------------------------- Kannada-script words --
# In Kannada mode Chrome writes every word in Kannada script, including English loanwords
# ("ಕ್ರೆಡಿಟ್") and words we know in romanised form ("ಹಾಕು" = haaku, "ಉದಾರ್" = udhaar).
# normalise() rewrites such words to the romanised form the lexicon knows. Names are left as
# they are (they never sound like a lexicon word), so ರಮೇಶ್ is still matched as a name.
KN_LOANWORDS = {
    "ಕ್ರೆಡಿಟ್": "credit", "ಕ್ರೆಡಿಟ": "credit", "ರಿಪೇಮೆಂಟ್": "repayment", "ಸೇಲ್": "sale",
    "ಸೇಲ್ಸ್": "sales", "ಪೇಮೆಂಟ್": "payment", "ಪೇಡ್": "paid", "ಪೇಯ್ಡ್": "paid", "ಪೇ": "pay",
    "ಲೋನ್": "loan", "ಯೆಸ್": "yes", "ಎಸ್": "yes", "ಓಕೆ": "ok", "ಒಕೆ": "ok", "ಓಕೇ": "ok",
    "ಹೂಂ": "yes", "ಹೂ": "yes", "ಹಾಂ": "haan", "ಹಾ": "haan", "ನೋ": "no", "ಕ್ಯಾನ್ಸಲ್": "cancel",
    "ಕನ್ಫರ್ಮ್": "confirm", "ಕನ್ಫರ್ಮ": "confirm", "ಸೇವ್": "save", "ಡನ್": "done",
    "ಕರೆಕ್ಟ್": "correct", "ಅನ್ಡು": "undo", "ಅನ್ಡೂ": "undo", "ಅಂಡು": "undo", "ಅಂಡೂ": "undo",
    "ಲಾಸ್ಟ್": "last", "ಎಂಟ್ರಿ": "entry", "ಡಿಲೀಟ್": "delete", "ಗೂಗಲ್": "google",
    "ಫೋನ್": "phone", "ಫೋನ್ಪೇ": "phonepe", "ಜಿಪೇ": "gpay", "ಪೇಟಿಎಂ": "paytm",
    "ಆನ್ಲೈನ್": "online", "ಕ್ಯಾಶ್": "cash", "ಕ್ಯಾಷ್": "cash", "ಯುಪಿಐ": "upi",
    "ರುಪೀಸ್": "rupees", "ಹಂಡ್ರೆಡ್": "hundred", "ಥೌಸಂಡ್": "thousand", "ಬ್ಯಾಲೆನ್ಸ್": "balance",
    "ಟುಡೇ": "today", "ಒಟ್ಟು": "total", "ಒಟ್ಟಿಗೆ": "total",
}
# Romanised answer words that conversation.py knows ("haudu", "beda")
_KN_REPLY_WORDS = {"haudu", "howdu", "sari", "aaytu", "beda", "illa", "haan"}


def _build_kn_alias() -> dict[str, str]:
    groups = [CREDIT_WORDS, REPAYMENT_WORDS, SALE_WORDS, CASH_WORDS, UPI_WORDS, CURRENCY,
              TOOK_WORDS, GIVE_VERBS, PAID_WORDS, YESTERDAY_WORDS, NEGATION_WORDS, ITEMS,
              HONORIFICS, SHOP_SUBJECTS, INTERROGATIVES, set(NUMBER_WORDS), set(SCALES),
              _KN_REPLY_WORDS, set(QUERY_STARTERS), {w for w in FILLERS if len(w) > 3}]
    alias: dict[str, str] = {}
    clash: set[str] = set()
    for g in groups:
        for w in g:
            if not (w.isascii() and w.isalpha()):
                continue
            key = phonetic_key(w)
            if len(key) < 3:
                continue
            prev = alias.setdefault(key, w)
            if prev != w and not any(prev in g2 and w in g2 for g2 in groups):
                clash.add(key)  # two meanings share one sound: don't guess
    for key in clash:
        del alias[key]
    return alias


KN_ALIAS = _build_kn_alias()
_KN_DIRECT = {"ಹೌದು", "ಸರಿ", "ಆಯ್ತು", "ಬೇಡ", "ಇಲ್ಲ"}  # already known to conversation.py
_KN_RUN = re.compile(r"[ಀ-೿]+")


def _kn_word(word: str) -> str:
    """ಹಾಕು -> haaku, ಕ್ರೆಡಿಟ್ -> credit; anything else (a name) is unchanged."""
    if word in KN_LOANWORDS:
        return KN_LOANWORDS[word]
    if word in _KN_DIRECT or is_keyword(word):
        return word
    return KN_ALIAS.get(phonetic_key(word), word)


# ---------------------------------------------------------------- results --

@dataclass
class ParsedDraft:
    type: str | None = None
    amount_paise: int | None = None
    method: str | None = None
    customer_name: str | None = None
    description: str | None = None
    date_status: str = "none"   # "none" | "date" | "unclear" (see dates.py)
    day: date | None = None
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
    if has_kannada(text):
        # "Rameshaniಗೆ" / "500ರೂಪಾಯಿ": Chrome sometimes glues Latin and Kannada together
        text = re.sub(r"(?<=[A-Za-z0-9])(?=[ಀ-೿])|(?<=[ಀ-೿])(?=[A-Za-z0-9])",
                      " ", text)
        text = _KN_RUN.sub(lambda m: _kn_word(m.group(0)), text)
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
    bare_scale: bool = False  # began with "sau"/"saavira" and no number before it


def _plain_value(tokens: list[Token], i: int) -> tuple[Decimal, str] | None:
    """Value and kind of a non-scale number token at position i."""
    low = tokens[i].low
    if re.fullmatch(r"\d+(\.\d+)?", low):
        return Decimal(low), "digit"
    if low in NUMBER_WORDS:
        return Decimal(NUMBER_WORDS[low]), "word"
    if low in CONTEXT_NUMBER_WORDS and i + 1 < len(tokens) and tokens[i + 1].low in SCALES:
        return Decimal(CONTEXT_NUMBER_WORDS[low]), "word"
    return None


def _can_follow(last_val: Decimal, val: Decimal) -> bool:
    """'twenty five', 'ainooru aivattu' (500 + 50), 'ainooru 50': a smaller number filling
    the zeros of the previous one. 'five 50' or 'twenty twenty' start a new number."""
    if last_val < 20 or val >= last_val or val != val.to_integral_value() \
            or last_val != last_val.to_integral_value():
        return False
    return int(last_val) % (10 ** len(str(int(val)))) == 0


def find_numbers(tokens: list[Token]) -> list[NumberSpan]:
    """Group number tokens into amounts.

    "two hundred and fifty" -> 250, "2 thousand 500" -> 2500, "ek hazaar 200" -> 1200,
    "eradu saavira 500" -> 2500, "paanch sau pachaas" -> 550, "saadhe teen sau" -> 350.
    """
    spans: list[NumberSpan] = []
    i = 0
    while i < len(tokens):
        low = tokens[i].low
        half = low in HALF_MORE_WORDS
        if not (half or low in SCALES or _plain_value(tokens, i)):
            i += 1
            continue
        start = i
        if half:
            i += 1
        first = i
        bare = i < len(tokens) and tokens[i].low in SCALES \
            and (tokens[i - 1].low if i > 0 else "") not in ONE_WORDS
        total = Decimal(0)
        current = Decimal(0)
        last_kind = None  # "digit" | "word" | "scale"
        last_val = Decimal(0)
        while i < len(tokens):
            low = tokens[i].low
            if low == "and" and last_kind == "scale" and i + 1 < len(tokens) \
                    and (_plain_value(tokens, i + 1) or tokens[i + 1].low in SCALES):
                i += 1
                continue
            if low in SCALES:
                if last_kind is None and i != first:
                    break
                scale = SCALES[low]
                if current == 0:
                    current = Decimal(1)
                if scale >= 1000:
                    total += current * scale
                    current = Decimal(0)
                else:
                    current *= scale
                last_kind, last_val = "scale", Decimal(scale)
                i += 1
                continue
            pv = _plain_value(tokens, i)
            if pv is None:
                break
            val, kind = pv
            if last_kind == "digit":
                break
            if last_kind == "word" and not _can_follow(last_val, val):
                break
            if half:
                val += Decimal("0.5")
                half = False
            current += val
            last_val, last_kind = val, kind
            i += 1
        value = total + current
        if value and last_kind is not None:
            spans.append(NumberSpan(value, start, i, bare_scale=bare))
        i = max(i, start + 1)
    return spans


def _phrase_in(text: str, phrases) -> bool:
    return any(re.search(r"(?<!\w)" + re.escape(p) + r"(?!\w)", text) for p in phrases)


def _strip_suffix(word: str) -> str:
    """Drop a Kannada case suffix: ರಮೇಶ್ಗೆ -> ರಮೇಶ್, ರಮೇಶನಿಗೆ -> ರಮೇಶ (to Ramesh)."""
    for suf in KN_LINK_SUFFIXES:
        base = word[: -len(suf)]
        if word.endswith(suf) and len(base) >= 2 and "ಕ" <= base[-1] <= "ಹ":
            return base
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
        or low in NAME_FOLLOWERS or low in NAME_PRECEDERS or low in NEGATION_WORDS
        or low in GIVE_VERBS or low in SHOP_SUBJECTS or low in UNCERTAIN_AMOUNT_WORDS
        or low in NEGATIVE_WORDS or low in HALF_MORE_WORDS or low in CONTEXT_NUMBER_WORDS
        or low in INTERROGATIVES
    )


def _name_forms(raw: str) -> set[str]:
    """A spoken word with any case suffix removed: Rameshge / ರಮೇಶ್ಗೆ -> Ramesh / ರಮೇಶ್."""
    forms = {raw, _strip_suffix(raw)}
    for suf in LATIN_SUFFIXES:
        if raw.casefold().endswith(suf) and len(raw) > len(suf) + 2:
            forms.add(raw[: -len(suf)])
    return forms


def _loose_name_forms(raw: str) -> set[str]:
    """Less certain suffix forms, used only to MATCH a saved customer (always with a note):
    Kannada heard half in Latin ("Rameshani" + ಗೆ, "Rameshanige") or a genitive (ರಮೇಶನ)."""
    forms = set()
    low = raw.casefold()
    for suf in LATIN_LOOSE_SUFFIXES:
        if low.endswith(suf) and len(raw) - len(suf) >= 3:
            forms.add(raw[: -len(suf)])
    for suf in ("ನ", "ನು"):
        base = raw[: -len(suf)]
        if raw.endswith(suf) and len(base) >= 2 and "ಕ" <= base[-1] <= "ಹ":
            forms.add(base)
    return forms - {raw}


def match_known_customers(tokens: list[Token], known: list[str], notes: list[str] | None = None) -> list[str]:
    """Return customer names mentioned in the tokens (longest first).

    Besides exact matches this returns:
    - a saved customer whose name sounds the same in the other script (ರಮೇಶ್ -> Ramesh);
      several such matches are all returned, so the caller asks which one;
    - a longer spoken name ("Ramesh Kumar") next to a saved shorter one ("Ramesh"), so the
      caller asks instead of silently charging the saved customer.
    Every non-exact match adds an explanation to ``notes``.
    """
    lows = [t.low for t in tokens]
    found: list[str] = []
    used: set[int] = set()
    exact: list[tuple[str, int, int]] = []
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
                exact.append((name, i, n))
                used.update(range(i, i + n))
                break

    # Same name, other script
    for i, t in enumerate(tokens):
        if i in used or is_keyword(t.low) or not _looks_like_name(t.raw):
            continue
        loose = _loose_name_forms(t.raw)
        keys = {phonetic_key(f) for f in _name_forms(t.raw) | loose}
        loose_low = {f.casefold() for f in loose}
        hits = [
            name for name in known
            if name not in found and len(name.split()) == 1 and (
                (not same_script(name, t.raw) and len(phonetic_key(name)) >= 3
                 and phonetic_key(name) in keys)
                # same script: only an exact name under a Kannada ending ("Rameshani" + ಗೆ)
                or name.casefold() in loose_low)
        ]
        if hits:
            used.add(i)
            found.extend(hits)
            if notes is not None:
                for h in hits:
                    notes.append(f"I heard “{t.raw}” and matched it to your customer {h}. "
                                 "Check that this is the same person.")

    # A longer spoken name than the saved one
    known_parts = {p for n in known for p in n.casefold().split()}
    for name, i, n in exact:
        j = i + n
        if j >= len(tokens) or j in used:
            continue
        nxt = tokens[j]
        if nxt.raw[:1].isupper() and _looks_like_name(nxt.raw) and not is_keyword(nxt.low) \
                and nxt.low not in known_parts:
            longer = " ".join(t.raw for t in tokens[i:j + 1])
            found.append(longer)
            used.add(j)
            if notes is not None:
                notes.append(f"I heard “{longer}”. Is that your customer {name}, or a different person?")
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


def _is_negated(lows: list[str]) -> bool:
    return any(
        w in NEGATION_WORDS or (w.isascii() and len(w) > 4 and w.endswith("illa")) or w.endswith("ಿಲ್ಲ")
        for w in lows
    )


def _shop_gives(tokens: list[Token], lowset: set[str], known_parts: set[str]) -> bool:
    """True when the sentence says the SHOP gave money to the customer."""
    lows = [t.low for t in tokens]
    gives = bool(lowset & GIVE_VERBS)
    if lowset & SHOP_GAVE_VERBS:
        return True  # "kotte" = I gave, "lent"
    if gives and lowset & SHOP_SUBJECTS and "from" not in lowset:
        return True  # "I gave Ramesh 200", "maine Ramesh ko 200 diye"
    if not (gives or lowset & PAID_WORDS):
        return False
    for i, w in enumerate(lows):
        prev_is_name = i > 0 and _looks_like_name(tokens[i - 1].raw) and not is_keyword(lows[i - 1])
        if w in RECIPIENT_MARKERS and prev_is_name:
            return True  # "Ramesh ko 200 diya", "Ramesh ge 200 kotte"
        if w.endswith("ಗೆ") and _looks_like_name(tokens[i].raw) and not is_keyword(w):
            return True  # "ರಮೇಶ್‌ಗೆ 200 ಕೊಟ್ಟೆ"
        if w.isascii() and w.endswith("ge") and w[:-2] in known_parts:
            return True  # "Rameshge 200 kotte"
        if w == "to" and gives and i + 1 < len(lows) and not is_keyword(lows[i + 1]) \
                and _looks_like_name(tokens[i + 1].raw):
            return True  # "gave 200 to Ramesh"
    return False


def parse_transaction(text: str, known_customers: list[str]) -> ParsedDraft:
    d = ParsedDraft()
    norm = normalise(text)
    low_text = norm.casefold()
    # The date is read first and its words removed, so "3 December" never becomes ₹3.
    when = find_date(norm)
    d.date_status, d.day = when.status, when.day
    if when.status == "unclear" and when.note:
        d.notes.append(when.note)
    tokens = tokenize(blank(norm, when.spans))
    lows = [t.low for t in tokens]
    lowset = set(lows)
    known_parts = {p for n in known_customers for p in n.casefold().split()}
    known_keys = {phonetic_key(p) for p in known_parts}

    # ----- amount
    spans = find_numbers(tokens)
    skip: set[int] = set()
    marked, plain = [], []
    negative = any(re.fullmatch(r"[-−]\d+(\.\d+)?", w) for w in lows)
    unsure_part = spans and any(
        any(part in t.raw for part in _KN_NUMBER_PARTS) and t.low not in NUMBER_WORDS
        and t.low not in SCALES and not is_keyword(t.low) for t in tokens)
    phone = False
    for s in spans:
        skip.update(range(s.start, s.end))
        before = lows[s.start - 1] if s.start > 0 else ""
        after = lows[s.end] if s.end < len(lows) else ""
        if any(PHONE_RE.fullmatch(w) for w in lows[s.start:s.end]):
            phone = True
            continue
        # "2 kg", "3 packets", "2 soaps" are quantities, not money
        if after in QUANTITY_UNITS or after in ITEMS or after.rstrip("s") in ITEMS:
            continue
        if before in NEGATIVE_WORDS:
            negative = True
            continue
        # "chhabbis sau": a scale word after a word we don't know may be part of a bigger
        # number we failed to understand. Never record the smaller number we did catch.
        if s.bare_scale and before and not is_keyword(before) and before not in known_parts \
                and not any(f.casefold() in known_parts or phonetic_key(f) in known_keys
                            for f in _name_forms(tokens[s.start - 1].raw)):
            unsure_part = True
            continue
        (marked if (after in CURRENCY or before in CURRENCY) else plain).append(s)
    # Any other stray number makes the amount ambiguous: ask rather than guess.
    chosen = [s.value for s in sorted(marked + plain, key=lambda s: s.start)]
    uniq: list[Decimal] = []
    for v in chosen:
        if v not in uniq:
            uniq.append(v)
    valid = [v for v in uniq if v > 0 and v == v.quantize(Decimal("0.01"))]
    if negative:
        d.missing.append("amount")
        d.notes.append("Amounts can't be negative. To reduce what a customer owes, record a "
                       "repayment, or cancel the wrong entry in History.")
    elif unsure_part:
        d.missing.append("amount")
        d.notes.append("I may have missed part of the amount, so I won't guess it.")
    elif len(uniq) == 1:
        v = uniq[0]
        if not valid:
            d.missing.append("amount")
            d.notes.append("The amount was not a valid rupee value.")
        elif v * 100 > MAX_AMOUNT_PAISE:
            d.missing.append("amount")
            d.notes.append("Amount is larger than ₹10,00,000 — please check it.")
        elif lowset & UNCERTAIN_AMOUNT_WORDS:
            d.missing.append("amount")
            d.amount_candidates = [int(v * 100)]
            d.notes.append("That sounded like an approximate amount. Please confirm the exact amount.")
        else:
            d.amount_paise = int(v * 100)
    elif len(uniq) > 1:
        d.amount_candidates = [int(v * 100) for v in valid]
        d.missing.append("amount")
    else:
        d.missing.append("amount")
        if phone:
            d.notes.append("That looked like a phone number, not an amount.")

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
    shop_gives = _shop_gives(tokens, lowset, known_parts)
    promised = bool(lowset & FUTURE_WORDS) or _phrase_in(low_text, FUTURE_PHRASES)
    future = promised and not lowset & PAST_ACTION_WORDS
    if _is_negated(lows):
        d.notes.append("I heard “not”, so I won't record this as said. Tell me what did happen, "
                       "or choose the entry type below.")
        d.missing.append("type")
    elif future:
        d.notes.append("That sounds like money that will be paid later. I only record money that "
                       "has actually been given or taken. Choose the type only if it already happened.")
        d.missing.append("type")
    elif len(uniq) > 1 and (cred or took) and (rep or paid or sale):
        d.notes.append("That sounds like two entries. Please say them one at a time.")
        d.missing.append("type")
    elif shop_gives and not cred:
        d.notes.append("It sounded like you gave money to the customer. That is not a repayment. "
                       "If it was a loan, choose Udhaar.")
        d.missing.append("type")
    elif shop_gives:
        d.type = "credit"  # "Ramesh ko 500 udhaar diya", "I gave Ramesh 500 on credit"
    elif rep:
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
    known = match_known_customers(tokens, known_customers, d.notes)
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

    # ----- description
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
    if has_amount:
        return False
    words = set(tokens)
    if words & {"cleared", "settled"} and not _is_negated(tokens) and tokens[0] not in {"has", "have", "is", "was"}:
        return False  # "cleared half her balance": something was paid, so ask how much
    if words & QUERY_WORDS:
        return True
    actions = TOOK_WORDS | PAID_WORDS | GIVE_VERBS | REPAYMENT_WORDS | {"add", "record", "likh", "likho",
                                                                      "haaku", "haaki", "bari", "write"}
    return bool(words & PERIOD_WORDS) and not words & actions


# ------------------------------------------------------- add a customer only --
# "Add a new customer named Ravi", "Create customer Suresh", "naya customer Ravi jodo",
# "hosa grahaka Ravi serisi", "ಹೊಸ ಗ್ರಾಹಕ ರವಿ ಸೇರಿಸಿ", "open a khata for Ravi".
CUSTOMER_WORDS = {"customer", "customers", "grahak", "grahaka", "graahak", "graahaka", "ಗ್ರಾಹಕ",
                  "ಗ್ರಾಹಕರು", "ಗ್ರಾಹಕರನ್ನು", "ಗ್ರಾಹಕರಾಗಿ", "ಗ್ರಾಹಕನಾಗಿ", "ಗ್ರಾಹಕಳಾಗಿ", "grahakaragi",
                  "ಕಸ್ಟಮರ್", "ग्राहक", "khata", "khaata", "khaate",
                  "khate", "ಖಾತೆ", "account"}
CREATE_WORDS = {"add", "create", "new", "naya", "naye", "nayi", "nayaa", "hosa", "ಹೊಸ", "serisi",
                "serisu", "serisbidi", "ಸೇರಿಸಿ", "ಸೇರಿಸು", "ಸೇರಿಸ್ಬಿಡಿ", "register", "banao", "bana",
                "banado", "jodo", "jod", "open", "kholo", "khol", "tegi", "tegeyiri", "ತೆಗಿ", "ತೆರೆ",
                "start", "make", "ಆಡ್"}
_CUSTOMER_FILLER = {"named", "called", "name", "naam", "naamka", "hesaru", "hesarina", "ಹೆಸರು",
                    "ಹೆಸರಿನ", "as", "a", "an", "for", "my", "to", "of", "ka", "ki", "ke", "ko", "the",
                    "please", "do", "karo", "kar", "maadi", "madi", "maadu", "bidi", "ಮಾಡಿ", "ಮಾಡು",
                    "ಬಿಡಿ", "ji", "ek", "ondu", "ಒಂದು", "in", "khata", "with", "person"}
_KN_OBJECT_SUFFIXES = ("ಅವರನ್ನು", "ಯನ್ನು", "ವನ್ನು", "ನನ್ನು", "ಅನ್ನು", "ನ್ನು")


def parse_new_customer(text: str) -> tuple[bool, list[str]]:
    """(is_add_customer_command, names). Only when no amount and no entry word is present."""
    norm = normalise(text)
    tokens = tokenize(norm)
    lows = [t.low for t in tokens]
    words = set(lows)
    if not (words & CUSTOMER_WORDS and words & CREATE_WORDS):
        return False, []
    if find_numbers(tokens):
        return False, []
    entry_words = CREDIT_WORDS | REPAYMENT_WORDS | SALE_WORDS | PAID_WORDS | TOOK_WORDS | GIVE_VERBS
    if words & (entry_words - CUSTOMER_WORDS) or words & QUERY_WORDS - {"new"}:
        return False, []
    names: list[str] = []
    for t in tokens:
        if t.low in CUSTOMER_WORDS or t.low in CREATE_WORDS or t.low in _CUSTOMER_FILLER:
            continue
        word = t.raw[:-2] if t.low.endswith("'s") else t.raw
        for suf in _KN_OBJECT_SUFFIXES:
            if word.endswith(suf) and len(word) > len(suf) + 1:
                word = word[: -len(suf)]
                break
        word = _strip_suffix(word)
        if is_keyword(word.casefold()) or not _looks_like_name(word):
            continue
        names.append(word)
    # "Ravi Kumar" is one name; "Ravi and Suresh" are two
    if "and" in words or "mattu" in words or "aur" in words:
        return True, names
    return True, [" ".join(names)] if names else []
