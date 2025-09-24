from decimal import Decimal, ROUND_HALF_UP, getcontext

getcontext().prec = 28  # Set a high precision for financial calculations

def quantize_amount(amount: Decimal):
    """Quantize the amount to 2 decimal places using ROUND_HALF_UP."""
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

