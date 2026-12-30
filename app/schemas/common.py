"""Shared Pydantic base config, exact USD decimal validation, and display formatting."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

USD_QUANTUM = Decimal("0.01")
ZERO_USD = Decimal("0.00")
MAX_REQUEST_AMOUNT_USD = Decimal("1000000.00")  # $1,000,000.00 safety ceiling

EntityId = Annotated[int, Field(gt=0)]


def format_usd(amount_usd: Decimal) -> str:
    """Format exact Decimal USD as a display string (e.g. Decimal('300.00') -> '$300.00')."""
    quantized = amount_usd.quantize(USD_QUANTUM)
    return f"-${abs(quantized):,.2f}" if quantized < ZERO_USD else f"${quantized:,.2f}"


def parse_usd_amount(amount_usd: str | Decimal) -> Decimal:
    """Parse and validate a positive USD amount using exact ``Decimal`` arithmetic.

    Rejects floats/bools and enforces:
    - non-empty string or ``Decimal`` input
    - at most 2 decimal places
    - strictly positive value (``> 0``)
    - ceiling of ``$1,000,000.00``
    """
    if isinstance(amount_usd, bool) or isinstance(amount_usd, float):
        raise ValueError("amount_usd must be a decimal string or Decimal, never a float or bool.")

    if isinstance(amount_usd, Decimal):
        decimal_amount = amount_usd
    elif isinstance(amount_usd, str):
        cleaned = amount_usd.strip().removeprefix("$").replace(",", "")
        if not cleaned:
            raise ValueError("amount_usd cannot be empty.")
        try:
            decimal_amount = Decimal(cleaned)
        except InvalidOperation as error:
            raise ValueError(
                f"amount_usd must be a valid decimal amount (got {amount_usd!r})."
            ) from error
    else:
        raise ValueError("amount_usd must be a decimal string such as '300.00'.")

    if not decimal_amount.is_finite():
        raise ValueError("amount_usd must be a finite decimal amount.")

    exponent = decimal_amount.as_tuple().exponent
    if isinstance(exponent, int) and exponent < -2:
        raise ValueError("amount_usd must have at most 2 decimal places.")

    if decimal_amount <= ZERO_USD:
        raise ValueError("Amount must be greater than zero.")

    if decimal_amount > MAX_REQUEST_AMOUNT_USD:
        raise ValueError(f"amount_usd cannot exceed {format_usd(MAX_REQUEST_AMOUNT_USD)}.")

    return decimal_amount.quantize(USD_QUANTUM)


class StrictInput(BaseModel):
    """Base input model rejecting unknown keys (e.g. injected role/nonprofit_id)."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
