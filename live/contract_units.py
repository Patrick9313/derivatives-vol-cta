"""Pure unit conversion for USDT linear futures. No API or account access."""
from decimal import Decimal, ROUND_FLOOR, ROUND_HALF_UP


def format_price_to_step(price, step, rounding=ROUND_FLOOR):
    """Format a price to exchange tick size.

    Args:
        price: float or str price
        step:  order_price_round from gate futures_contract
               (BTC=0.1, ETH=0.01, SOL=0.01)
        rounding: ROUND_FLOOR (never exceeds limit price, safer for maker)
                  ROUND_HALF_UP (closest tick)

    Returns:
        str: formatted price string (e.g. "80000.0" not "80000.0001")

    Example:
        format_price_to_step(79999.999, 0.1)  → "79999.9"   # BTC tick=0.1
        format_price_to_step(2499.999, 0.01) → "2499.99"   # ETH tick=0.01
    """
    if not step or step <= 0:
        return str(price)
    p = Decimal(str(price))
    s = Decimal(str(step))
    floored = (p / s).to_integral_value(rounding=rounding) * s
    # Format: preserve as many decimals as step has
    dec_places = len(str(step).split('.')[-1]) if '.' in str(step) else 0
    return f"{float(floored):.{dec_places}f}"


def notional_to_contracts(notional, price, multiplier, minimum=1, maximum=0, lot_size=1):
    """Convert USDT notional to exchange contract count, respecting exchange precision.

    Args:
        notional:  entry USDT amount (strategy risk budget in USDT, not contract count)
        price:     current mark price (USDT per coin)
        multiplier: quanto_multiplier from gate futures_contract API
                   (BTC=0.0001, ETH=0.01, SOL=1.0)
        minimum:   order_size_min from gate (1 for BTC, 0.1 for ETH/SOL)
        maximum:   order_size_max from gate (0 = no limit)
        lot_size:  exchange lot precision (1.0 = integer only like BTC, 0.1 = 0.1 lot like ETH/SOL)

    Returns:
        str: contract count string (integer or "0.x" depending on lot_size)

    Rule: FLOOR to nearest lot_size. Never round up (never exceeds risk budget).
    """
    n, p, m = map(lambda x: Decimal(str(x)), (notional, price, multiplier))
    if not all(x.is_finite() and x > 0 for x in (n, p, m)):
        raise ValueError('Notional, price and multiplier must be finite and positive')

    raw_lots = n / (p * m)
    ls = Decimal(str(lot_size))
    # FLOOR to nearest lot_size boundary: e.g. 9.5238 with lot_size=0.1 → 9.5
    lots = (raw_lots / ls).to_integral_value(rounding=ROUND_FLOOR) * ls

    if lots <= 0 or lots < Decimal(str(minimum)):
        raise ValueError('Risk budget is below minimum contract size')
    if Decimal(str(maximum)) > 0 and lots > Decimal(str(maximum)):
        raise ValueError('Contract size exceeds exchange maximum')

    # Normalize string: "9" not "9.0" if lot_size is integer
    if lot_size >= 1:
        return str(int(lots))
    else:
        # Preserve meaningful decimals: 0.1 → "9.5", 0.01 → "9.52"
        dec_places = len(str(lot_size).split('.')[-1]) if '.' in str(lot_size) else 0
        return f"{float(lots):.{dec_places}f}"
