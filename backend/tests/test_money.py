import pytest

from app.money import AmountError, format_inr, rupees_to_paise


@pytest.mark.parametrize("value,paise", [("250", 25000), ("250.5", 25050), ("0.01", 1), ("99.99", 9999), (1500, 150000)])
def test_rupees_to_paise(value, paise):
    assert rupees_to_paise(value) == paise


@pytest.mark.parametrize("value", ["0", "-5", "abc", "1.234", "nan", "inf", "10000001"])
def test_rupees_to_paise_rejects_invalid(value):
    with pytest.raises(AmountError):
        rupees_to_paise(value)


def test_no_float_drift():
    # 0.1 + 0.2 style errors never reach the ledger
    assert rupees_to_paise("0.10") + rupees_to_paise("0.20") == rupees_to_paise("0.30")


@pytest.mark.parametrize("paise,text", [
    (25000, "₹250"), (25050, "₹250.50"), (150000, "₹1,500"),
    (12500000, "₹1,25,000"), (-30000, "-₹300"), (0, "₹0"),
])
def test_format_inr_indian_grouping(paise, text):
    assert format_inr(paise) == text
