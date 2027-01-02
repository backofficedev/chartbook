"""Names in the data that the formula of a chart cannot have as they are: ``US 10-year``, ``T&T``, ``10Y``, ``in``, and ``10107``, which is a number there.

Each goes by a short name that is said beside the formula. What is found here
is for a message, which a person pastes (:mod:`chartbook.textcharts`): where it
cannot be told which part of a formula is a name, nothing is.
"""

from __future__ import annotations

import ast
import keyword
import re
import unicodedata
from collections.abc import Collection, Iterable
from decimal import Decimal
from typing import NamedTuple, Optional


class Found(NamedTuple):
    """A name where it stands in a formula, with its quotes if it has any."""

    begins: int
    ends: int
    name: str


#: A number as a formula has it
_A_NUMBER = re.compile(r"(?<![\w.])(?:\d[\d_]*(?:\.[\d_]*)?|\.\d[\d_]*)(?:[eE][+-]?\d+)?(?![\w.])")
#: What somebody means by these is no name: a call (``log(x)``, and not ``CPI(YoY)``), a comparison, another sign of Python's
_CODE = re.compile(r"^#|\s#\s|(?<![^\W_])[a-z_][a-z0-9_]*\(|\w\(\s*\)|\w\[|\s(?:%|[=!<>]=|[<>|@])\s|\blambda\b|\bif\b.*\belse\b")
_SIGNS = "+-*/"
#: Letters that have no plain one under their accent
_PLAIN = str.maketrans({"ß": "ss", "æ": "ae", "œ": "oe", "ø": "o", "ł": "l", "đ": "d", "ð": "d", "þ": "th", "ı": "i"})


def fits(name: str) -> bool:
    """Whether a formula can have this name as it is."""
    return name.isidentifier() and not keyword.iskeyword(name)


def short(name: str, taken: Collection[str] = ()) -> str:
    """A name as a formula and an address can have it: ``united_states`` for United States, ``sao_tome`` for São Tomé. One of other letters than these is ``name``.

    :param taken: Names that it must not be.
    """
    plain = unicodedata.normalize("NFKD", name.lower().translate(_PLAIN)).encode("ascii", "ignore").decode("ascii")
    plain = re.sub(r"[^a-z0-9]+", "_", re.sub(r"(?<=\w)['’](?=\w)", "", plain)).strip("_") or "name"
    plain = plain if fits(plain) else f"s_{plain}"
    return next(one for one in (plain, *(f"{plain}_{number}" for number in range(2, len(taken) + 3))) if one not in taken)


def put_in(formula: str, names: Iterable[tuple[Found, str]]) -> str:
    """The formula with another name in the place of each."""
    for found, other in sorted(names, reverse=True):
        formula = formula[:found.begins] + other + formula[found.ends:]
    return formula


def is_one_name(formula: str) -> bool:
    """Whether the whole of what stands for a formula is one name that it cannot have, such as 10-year yield."""
    found = _names_in(formula)
    return len(found) == 1 and formula.strip() == formula[found[0].begins:found[0].ends] and not fits(found[0].name)


def unread(formula: str) -> list[Found]:
    """The names in a formula that is not read because of them, in order; none where something else is wrong with it, or where the whole of it is one name.

    A name goes on to a sign that has a space beside it, or to the end: in
    ``US 10-year - US 2-year`` are two. A bracket after a letter is a part of it, as in ``GDP (real)``.
    """
    return [] if is_one_name(formula) else [one for one in _names_in(formula) if formula[one.begins] in "'\"`" or not fits(one.name)]


def _names_in(formula: str) -> list[Found]:
    """Every name in a formula, as somebody meant them; none where that cannot be told."""
    found, at, open_ = [], 0, 0
    while True:
        while at < len(formula) and (formula[at].isspace() or formula[at] in "+-("):
            open_ += formula[at] == "("
            at += 1
        if at == len(formula) or formula[at] in "*/)":
            return []
        if formula[at] in "'\"`":
            closed = re.compile(re.escape(formula[at]) + r"(?=\s*(?:[-+*/)]|$))").search(formula, at + 2)
            if closed is None:
                return []
            found.append(Found(at, closed.end(), formula[at + 1:closed.start()]))
            at = closed.end()
        else:
            ends = _end_of_a_name(formula, at)
            its = _in_one_piece(formula, at, ends)
            if its is None:
                return []
            found += its
            at = ends
        while at < len(formula) and (formula[at].isspace() or formula[at] == ")"):
            open_ -= formula[at] == ")"
            at += 1
        if at == len(formula):
            break
        if open_ < 0 or formula[at] not in _SIGNS:
            return []
        at += 1
    return [] if open_ else found


def _end_of_a_name(formula: str, begins: int) -> int:
    """Where what begins at *begins* ends: before a sign that has a space beside it, a bracket that was opened before it, or a sign with a bracket after it."""
    inside, at = 0, begins
    while at < len(formula):
        one = formula[at]
        if one == "(":
            if at > begins and formula[:at].rstrip()[-1] in _SIGNS:
                at = len(formula[:at].rstrip()) - 1
                break
            inside += 1
        elif one == ")":
            if not inside:
                break
            inside -= 1
        elif one in _SIGNS and not inside and at > begins and (formula[at - 1].isspace() or formula[at + 1:at + 2].isspace()):
            break
        at += 1
    return len(formula[:at].rstrip())


def _in_one_piece(formula: str, begins: int, ends: int) -> Optional[list[Found]]:
    """The names between two signs with spaces: one, or those of ``10Y-2Y``, which has no space to say so; None where it is code.

    In ``3M-LIB - A`` it has one, and 3M-LIB is a name.
    """
    text = formula[begins:ends]
    if not text or _CODE.search(text):
        return None
    if re.search(r"\s", text):  # 100*United States, and United States/100
        before, after = re.match(r"(?:\d+(?:\.\d+)?[*/])+(?=[^\W\d])", text), re.search(r"(?<=\w)(?:[*/]\d+(?:\.\d+)?)+$", text)
        begins, ends = begins + (before.end() if before else 0), ends - (len(after[0]) if after else 0)
        return [Found(begins, ends, formula[begins:ends])]
    parts = [Found(begins + one.start(), begins + one.end(), one[0]) for one in re.finditer(rf"{_A_NUMBER.pattern}|[^-+*/]+", text)]
    words = [one for one in parts if not _is_a_number(one.name)]
    around = formula[:begins], formula[ends:]
    alone = not re.search(r"\s[-+*/]|[-+*/]\s", " ".join(around)) or around[0].rstrip().endswith("(") and around[1].lstrip().startswith(")")
    if all(one.name.isidentifier() or re.fullmatch(r"\w+", one.name) for one in words) and (alone or all(fits(one.name) for one in words)):
        return words
    return [Found(begins, ends, text)]


def _is_a_number(text: str) -> bool:
    if not _A_NUMBER.fullmatch(text):
        return False
    try:
        return type(ast.literal_eval(text)) in (int, float)
    except (SyntaxError, ValueError):  # 007, which Python does not read
        return False


def has_a_sign(name: str) -> bool:
    """Whether a sign with no space beside it is a part of a name: it may have been meant as the formula's."""
    return re.search(r"(?<=\S)[-+*/](?=\S)", name) is not None


def _value(text: str) -> Optional[Decimal]:
    """The number that a name is, however it is written; None of any other name."""
    return Decimal(text) if re.fullmatch(r"[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d{1,3})?", text, re.ASCII) else None


def numbers_in(formula: str) -> dict[Found, Decimal]:
    """The numbers that a formula itself has. One with a minus before it, where that takes it from nothing, is here with its minus too."""
    found = {}
    for one in _A_NUMBER.finditer(formula):
        number = Decimal(repr(ast.literal_eval(one[0])))
        found[Found(one.start(), one.end(), one[0])] = number
        before = re.search(r"(?:^|[-+*/(])\s*(-)\s*$", formula[:one.start()])
        if before:
            found[Found(before.start(1), one.end(), formula[before.start(1):one.end()])] = -number
    return found


def like_a_number(name: str) -> bool:
    """Whether a formula may have this name and read it as a number, or as what numbers come to: ``10``, and ``10-2``."""
    return re.fullmatch(r"[\d.\s+*/()eE-]*\d[\d.\s+*/()eE-]*", name, re.ASCII) is not None


def numbers_that_are_names(formula: str, names: Iterable[str]) -> list[Found]:
    """Where a formula has a number that is also one of *names*, whichever way each is written (``10``, ``10.0``): with that name, and none of them over another."""
    numbers, found = numbers_in(formula), []
    for name in filter(like_a_number, names):
        number = _value(name)
        if number is None and re.search(r"[-+*/]", name):
            found += [Found(one.start(), one.end(), name) for one in re.finditer(rf"(?<![\w.]){re.escape(name)}(?![\w.])", formula)]
        found += [Found(one.begins, one.ends, name) for one, its in numbers.items() if its == number or one.name == name]
    kept: list[Found] = []
    # The longest, and of two as long the one that is written as it is
    for one in sorted(found, key=lambda one: (one.begins - one.ends, formula[one.begins:one.ends] != one.name, one)):
        if all(one.ends <= other.begins or other.ends <= one.begins for other in kept):
            kept.append(one)
    return sorted(kept)


def in_two(number: str, names: Collection[str]) -> Optional[str]:
    """A number of a formula as a sum of two that are none of *names*, for whoever means the number: ``(5 + 5)``. None where there is no such sum that comes to the same."""
    its = ast.literal_eval(number)
    taken = {value for one in names if (value := _value(one)) is not None}
    for part in (*((its // 2, its // 3, its // 5, its // 7) if isinstance(its, int) else ()), its / 2, its / 4, its / 8):
        other = its - part
        if part > 0 and other > 0 and part + other == its and not {Decimal(repr(part)), Decimal(repr(other))} & taken:
            return f"({part!r} + {other!r})"
    return None


def signs_in_names(formula: str, names: Iterable[str], lacking: Collection[str]) -> list[Found]:
    """The names with a sign in them that a formula has, and reads as more than one: each with one of *lacking* in it, which the data do not have. Of two in one place, the longer."""
    found: list[Found] = []
    for name in sorted((one for one in names if not fits(one) and one in formula), key=lambda one: (-len(one), one)):
        for one in re.finditer(rf"(?<!\w){re.escape(name)}(?!\w)", formula):
            its = Found(one.start(), one.end(), name)
            if any(word in name for word in lacking) and all(its.ends <= other.begins or other.ends <= its.begins for other in found):
                found.append(its)
    return sorted(found)


def unread_numbers(formula: str) -> list[Found]:
    """The numbers of a formula that has nothing else, each as the name that it may be."""
    return [one for one, its in numbers_in(formula).items() if its >= 0]
