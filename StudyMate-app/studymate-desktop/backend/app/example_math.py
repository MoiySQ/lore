"""Deterministic arithmetic for worked examples and answer keys."""
from __future__ import annotations

import re
from decimal import Decimal, ROUND_HALF_UP, localcontext

NUMBER = re.compile(r"[+-]?\d{1,18}(?:\.\d{1,12})?", re.ASCII)


def check(operation: str, left: str, right: str, expected: str, decimal_places: int | None = None) -> dict:
    values = (left, right, expected)
    if not all(isinstance(value, str) and NUMBER.fullmatch(value) for value in values):
        raise ValueError("数值须为普通十进制字符串，最多 18 位整数和 12 位小数。")
    if decimal_places is not None and (type(decimal_places) is not int or not 0 <= decimal_places <= 12):
        raise ValueError("decimal_places 须为 0 到 12 间的整数。")
    a, b, candidate = map(Decimal, values)
    with localcontext() as ctx:
        ctx.prec = 80
        if operation == "add":
            result = a + b
        elif operation == "subtract":
            result = a - b
        elif operation == "multiply":
            result = a * b
        elif operation == "divide" and b != 0:
            result = a / b
        else:
            raise ValueError("请使用 add、subtract、multiply 或 divide，除数须非零。")
        if decimal_places is not None:
            result = result.quantize(Decimal(1).scaleb(-decimal_places), rounding=ROUND_HALF_UP)
        matches = result == candidate
        if operation == "divide" and decimal_places is None:
            matches = candidate * b == a
    return {"computed": format(result, "f"), "matches": matches}
