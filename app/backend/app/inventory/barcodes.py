"""Retail barcodes (EAN-13, EAN-8, UPC-A, UPC-E): checked digits and one comparable form.

The same product can carry one number in several spellings: UPC-A 036000291452 is
EAN-13 0036000291452, and UPC-E is a UPC-A with zeros left out. The digits are kept
as they were read; products are compared by the 13-digit number behind them.
"""
import re
from typing import NamedTuple

TYPES = {"ean13": 13, "ean8": 8, "upca": 12, "upce": 8}


class Reading(NamedTuple):
    type: str
    digits: str
    number: str   # 13 digits, the same for every spelling of it


def _checked(digits: str) -> bool:
    """The last digit proves the others."""
    return sum(int(digit) * (3 if place % 2 else 1) for place, digit in enumerate(reversed(digits))) % 10 == 0


def _unpacked(upce: str) -> str:
    """UPC-E with the zeros that it leaves out: the UPC-A with the same check digit."""
    system, body, check = upce[0], upce[1:7], upce[7]
    if body[5] in "012":
        middle = body[:2] + body[5] + "0000" + body[2:5]
    elif body[5] == "3":
        middle = body[:3] + "00000" + body[3:5]
    elif body[5] == "4":
        middle = body[:4] + "00000" + body[4]
    else:
        middle = body[:5] + "0000" + body[5]
    return system + middle + check


def readings(text: str, type: str = "") -> list[Reading]:
    """What these digits can be. Eight digits can be valid as EAN-8 and as UPC-E, so there can be two answers."""
    digits = re.sub(r"[ -]", "", text)
    found = []
    if not re.fullmatch(r"[0-9]{8}|[0-9]{12,13}", digits):
        return found
    for kind, length in TYPES.items():
        if len(digits) != length or type not in ("", kind):
            continue
        if kind == "upce":
            if digits[0] not in "01":
                continue
            full = _unpacked(digits)
        else:
            full = digits
        if _checked(full):
            found.append(Reading(kind, digits, full.zfill(13)))
    return found
