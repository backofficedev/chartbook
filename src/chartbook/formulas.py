"""The formula of a line of a chart (``y.slope = "dgs10 - dgs2"``): ``+ - * /``, brackets, numbers, and series of one dataframe.

There is no more to it on purpose. A lag, a filter, a mean by group or a join
is made in the script that writes the dataframe, where it can be tested.

A formula says what its result is in, where that follows: two series in
``pct`` differ by ``pp``. Where it does not (``100 * slope`` may be basis
points, and a mean of two series is not), the chart says it (``unit``).

What is certainly in another scale than it says is refused: two terms of one
thing in two scales (a return as a fraction less a yield in percent), and a
result that does not come out in the unit that the chart says. Between two terms
in two scales stands the factor that is between the scales: 1,000 of millions
and billions, 1,200 of a monthly fraction and percent a year, and not a weight
such as 0.25. Of a result, a number such as 1,000 or 0.4 may turn the scale or
weigh, and a product such as dollars times shares has no unit of its own: there
the chart's word stands. A formula to write is offered only where it was
computed to be the same quantity.
"""

from __future__ import annotations

import ast
import functools
import keyword
import math
import re
from collections import Counter
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from decimal import Decimal
from fractions import Fraction
from typing import Any, NamedTuple, Optional

from chartbook import units

#: The longest formula that is read. One that is longer is a computation, and belongs in a script
LONGEST = 300
#: A unit that does not follow from the formula: something was multiplied or divided
UNKNOWN = "?"
#: A number that the formula itself has
_A_NUMBER = "number"

_SIGNS = {ast.Add: "+", ast.Sub: "-", ast.Mult: "*", ast.Div: "/"}
_TAKES = "A formula has series, numbers, + - * / and brackets. Anything else is made in the script that writes the dataframe"


class FormulaError(ValueError):
    """What is wrong with a formula."""


class ScaleError(FormulaError):
    """Two scales of one thing in a formula, or in what it gives and what the chart says. *formula* is the one to write, and *unit* what it is in."""

    def __init__(self, why: str, formula: str, unit: str) -> None:
        super().__init__(why)
        self.formula, self.unit = formula, unit


def parse(text: str) -> ast.expr:
    """Read a formula. :raises FormulaError: Saying what in it is not read."""
    if len(text) > LONGEST:
        raise FormulaError(f"it is {len(text)} characters long, and a formula has at most {LONGEST}. Make the column in the script that writes the dataframe.")
    text = text.strip()
    if "#" in text:  # Python would read no further
        raise FormulaError(f"'#' is not read. {_TAKES}.")
    try:
        tree = ast.parse(text, mode="eval").body
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        taken = next((word for word in re.findall(r"\w+", text) if keyword.iskeyword(word)), None)
        if taken is not None:
            raise FormulaError(f"{taken!r} has a meaning of its own there, and cannot name a column. Give the column another name on its dataframe, such as series.{taken}_ = {{ column = \"{taken}\" }}, and write {taken}_ here.") from None
        raise FormulaError(f"it cannot be read. {_TAKES}.") from None
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):  # as it is typed: Python makes one letter of two that look alike, the micro sign and mu
            node.id = ast.get_source_segment(text, node) or node.id
    for node in ast.walk(tree):
        if isinstance(node, ast.BinOp) and type(node.op) in _SIGNS or isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
            continue
        if isinstance(node, (ast.Name, ast.operator, ast.unaryop, ast.expr_context)) or isinstance(node, ast.Constant) and type(node.value) in (int, float):
            continue
        raise FormulaError(f"{_shown(text, node)!r} is not read. {_TAKES}.")
    if not names(tree):
        raise FormulaError("it names no series.")
    return tree


def _shown(text: str, node: ast.AST) -> str:
    return ast.get_source_segment(text.strip(), node) or text if isinstance(node, ast.expr) else text


def names(tree: ast.expr) -> list[str]:
    """The series a formula names, each once, in order."""
    found = sorted((one for one in ast.walk(tree) if isinstance(one, ast.Name)), key=lambda one: (one.lineno, one.col_offset))
    return list(dict.fromkeys(one.id for one in found))


def value(tree: ast.expr, of: Callable[[str], Any]) -> Any:
    """The result, with *of* giving the numbers of a series: a column of polars, or one number."""
    if isinstance(tree, ast.Name):
        return of(tree.id)
    if isinstance(tree, ast.Constant):
        return tree.value
    if isinstance(tree, ast.UnaryOp):
        found = value(tree.operand, of)
        return -found if isinstance(tree.op, ast.USub) else found
    left, right = value(tree.left, of), value(tree.right, of)
    try:
        return left + right if isinstance(tree.op, ast.Add) else left - right if isinstance(tree.op, ast.Sub) else left * right if isinstance(tree.op, ast.Mult) else left / right
    except (ZeroDivisionError, OverflowError) as error:  # of two numbers that the formula itself has
        raise FormulaError(f"it cannot be computed: {error}.") from None


def divides_by_zero(tree: ast.expr, of: Callable[[str], float]) -> bool:
    """Whether the formula divides by a zero, of one number for each series."""
    import polars as pl

    column = lambda said: pl.Series([of(said)], dtype=pl.Float64)  # noqa: E731
    by = (value(one.right, column) for one in ast.walk(tree) if isinstance(one, ast.BinOp) and isinstance(one.op, ast.Div))
    return any((one[0] if isinstance(one, pl.Series) else one) == 0 for one in by)


def family(unit: Optional[str]) -> Optional[str]:
    """What a unit is drawn beside: percentage points stand on an axis in percent, and any other unit on its own."""
    return re.sub(r"^pp(?=/|$)", "pct", unit) if unit else unit


def unit_of(tree: ast.expr, of: Mapping[str, Optional[str]], said: Optional[str] = None) -> Optional[str]:
    """What the result is in, of the units of the series; None where they have none, and :data:`UNKNOWN` where it does not follow.

    :param said: What the chart says that it is in, if it says it.
    :raises ScaleError: Where it adds two scales of one thing, or comes out in another scale than the chart says, and the formula to write is known.
    :raises FormulaError: Where that is so and it is not known, or where it adds or subtracts two series in two units.
    """
    try:
        found = _quantity(tree, of)
    except _TwoScalesError as two:
        if (offer := _offer(tree, of, said)) is None:
            raise FormulaError(f"{two} Bring them into one.") from None
        raise ScaleError(str(two), offer.formula, offer.unit) from None
    follows, wanted = _follows(tree, of), _quantity_of(said)
    wrong = found is not None and wanted is not None and wanted.kind() == found.kind() and wanted.raw not in found.scales
    offer = _offer(tree, of, said) if wrong or said is None and follows == UNKNOWN else None
    its = " and ".join(dict.fromkeys(filter(None, map(of.get, names(tree)))))
    if offer is None and wrong:
        raise FormulaError(f"as it is written it does not come out in {said}: its series are in {its}. Correct the formula, or its `unit`.")
    if offer is None or offer.times == 1:
        return follows
    if offer.was:
        raise ScaleError(f"it is in {offer.was if follows == UNKNOWN else follows}, and the chart says {said}.", offer.formula, offer.unit)
    off = f"{float(max(offer.times, 1 / offer.times)):,.15g} times too {'large' if offer.times < 1 else 'small'}"
    to_be = f"{off} to be {'a ratio' if offer.unit == 'ratio' else f'in {offer.unit}'}."
    raise ScaleError(f"it has numbers in {its}, and comes out {to_be}{'' if said else ' If it is something else, say so with `unit`.'}", offer.formula, offer.unit)


def _follows(tree: ast.expr, of: Mapping[str, Optional[str]]) -> Optional[str]:
    """:func:`unit_of`, by the names of the units alone."""
    tree = _unsigned(tree)  # of a minus before the whole of it, what it is of
    found, level, numbers = _unit(tree, of)
    if found in (None, UNKNOWN, _A_NUMBER) or not re.match(r"pct(?=/|$)", found):
        return None if found == _A_NUMBER else found
    # A share less another is in points, and so is a share less a number (inflation - 2); a share and points make a
    # share, and so does a number less shares (100 - unemployment). Points less a share may be either
    if level < 0:
        return found if numbers > 0 else UNKNOWN
    return "pp" + found.removeprefix("pct") if level == 0 or level == 1 and numbers < 0 else found


def _unit(tree: ast.expr, of: Mapping[str, Optional[str]]) -> tuple[Optional[str], int, int]:
    """The family of units; how many shares in percent are added up in it, each that is taken away counted off; and how many numbers of the formula's own, counted the same way."""
    if isinstance(tree, ast.Name):
        unit = of.get(tree.id)
        return family(unit), int(unit == family(unit)), 0
    if isinstance(tree, ast.Constant):
        return _A_NUMBER, 0, 1
    if isinstance(tree, ast.UnaryOp):
        unit, level, numbers = _unit(tree.operand, of)
        return (unit, -level, -numbers) if isinstance(tree.op, ast.USub) else (unit, level, numbers)
    (left, up, a), (right, down, b) = _unit(tree.left, of), _unit(tree.right, of)
    if isinstance(tree.op, (ast.Mult, ast.Div)):
        return (left, 0, 1) if left == right == _A_NUMBER else (None, 1, 0) if {left, right} <= {None, _A_NUMBER} else (UNKNOWN, 1, 0)
    down, b = (down, b) if isinstance(tree.op, ast.Add) else (-down, -b)
    if _A_NUMBER in (left, right):
        return right if left == _A_NUMBER else left, up + down, a + b
    if UNKNOWN in (left, right) or (left is None) != (right is None):
        return UNKNOWN, 1, 0
    if left != right:
        done = "adds" if isinstance(tree.op, ast.Add) else "subtracts"
        what = "If both are shares, declare both as decimal." if {left, right} == {"ratio", "decimal"} else "Make the column in the script that writes the dataframe."
        raise FormulaError(f"it {done} numbers in two units, {left} and {right}. {what}")
    return left, up + down, a + b


# ---------------------------------------------------------------------------
# Two scales of one thing: millions and billions, percent and basis points
# ---------------------------------------------------------------------------

#: How many months, weeks or days a year has: these weigh, and turn no scale into another
_IN_A_YEAR = frozenset(map(Fraction, ("12", "13", "26", "52", "250", "252", "260", "360", "365", "365.25", "366")))
_TENS = frozenset(Fraction(10) ** power for power in range(-60, 61))
#: From a hundredth to ten, a number is read as a weight, or as a few times: 0.25, 0.04, 2.5
_A_WEIGHT = (Fraction(1, 100), 10)
#: What shares measure; and a ratio that is declared as one, such as a price over earnings, which is no share of anything
_SHARE, _PLAIN = "ratio", "plain ratio"


class _TwoScalesError(Exception):
    """Two terms of one thing in two scales: each with its node."""

    def __init__(self, why: str, *terms: tuple[ast.expr, _Quantity]) -> None:
        super().__init__(why)
        self.terms = terms


@dataclass(frozen=True)
class _Quantity:
    """What a part of a formula is of: the dimensions of its series and the periods they are by (``/yr``), each with its power; None of numbers alone.

    One of it may be any of *scales*, as its own numbers turn a scale into
    another or weigh: of ``100 * share``, 1 or 1/100. In *likely* a 100 or a
    1/1000 does turn it and a 0.25 does not, as is nearly always meant
    (:func:`_likely_turns`). *raw* is with no number of the formula's own.
    """

    dims: Optional[Counter]
    scales: frozenset[Fraction]
    likely: frozenset[Fraction]
    raw: Fraction

    def kind(self) -> dict:
        """What it has to have in common with what is added to it, or said of it. Shares and ratios are alike, by the year or not."""
        its = {one: power for one, power in (self.dims or {}).items() if power and one not in (_SHARE, _PLAIN)}
        return its if any(one[0] != "/" for one in its) else {}

    def reading(self) -> Optional[Fraction]:
        """The one scale that it is in, where its numbers leave no doubt."""
        its = [one for one in self.likely if _called(self, one)] if _called(self, self.raw) else list(self.likely)
        return its[0] if len(its) == 1 and (_called(self, its[0]) or _called(self, its[0] / self.raw)) else None


class _Offer(NamedTuple):
    """A formula to write and its unit; what the result was multiplied by, and the unit that it was in, if that has a name."""

    formula: str
    unit: str
    times: Fraction
    was: Optional[str]


def _quantity_of(unit: Optional[str]) -> Optional[_Quantity]:
    """What a series in this unit is of. None of a label, which nothing converts, and of hours and days, which no power of ten does."""
    if unit in (None, UNKNOWN, _A_NUMBER):
        return None
    spec = units.parse_unit(str(unit))
    if spec.custom or spec.scale not in _TENS:
        return None
    dims = Counter([_PLAIN if unit == "ratio" else spec.dimension, *([f"/{spec.period}"] if spec.period else [])])
    return _Quantity(dims, frozenset({spec.scale}), frozenset({spec.scale}), spec.scale)


def _called(found: _Quantity, scale: Fraction) -> Optional[str]:
    """The name of the unit of which one is *scale* of this."""
    dims = {one: power for one, power in (found.dims or {}).items() if power or found.kind()}
    if not found.kind() and _SHARE not in dims:
        return {Fraction(1): "ratio", Fraction(1, 100): "pct", Fraction(1, 10_000): "bps"}.get(scale)
    period = "".join(sorted(one for one in dims if one[0] == "/"))
    what = "".join(one for one in dims if one[0] != "/")
    if any(power != 1 for power in dims.values()):  # dollars times shares over dollars are no shares
        return None
    base = what.removeprefix("currency:")
    named = ("decimal", "pct", "bps") if what == _SHARE else (base, *(f"{base}:{suffix}" for suffix in "kMBT"))
    return next((one + period for one in named if (its := _quantity_of(one + period)) and its.dims == found.dims and its.raw == scale), None)


@functools.lru_cache(maxsize=1024)
def _turns(number: Fraction) -> frozenset[Fraction]:
    """The powers of ten by which a number of a formula may turn one scale into another: 1 where it weighs, as 2 and 252 do; 100 too of 100, 1,200 and 60 (0.6 of a hundred)."""
    number, one = abs(number), Fraction(1)
    if number in _TENS:
        return frozenset({one, number})
    if not number or number in _IN_A_YEAR:
        return frozenset({one})
    by_the_year = {ten for ten in _TENS if number / ten in _IN_A_YEAR and (number >= 10 or number / ten % 10)}  # 0.12 may be 12 hundredths, and 0.25 is no 250 thousandths
    if 1 < number < 10:
        return frozenset({one, *by_the_year})
    its = {ten for ten in _TENS if (ten > 1) is (number > 1)}
    whole = {ten for ten in its if (number / ten).denominator == 1 and (number > 1 or number / ten % 10)} if not _A_WEIGHT[0] <= number < 1 else ()
    return frozenset({one, *by_the_year, *whole, *(ten for ten in its if 0.1 <= number / ten < 10)})


def _likely_turns(number: Fraction) -> frozenset[Fraction]:
    """:func:`_turns`, where a number that looks like a weight is one, and a power of ten such as 100 and 1/1000 is none: what stands between two terms in two scales has to turn one into the other for certain."""
    sure = _turns_surely(number)
    if sure is not None:
        return frozenset({sure})
    if _A_WEIGHT[0] < abs(number) < _A_WEIGHT[1]:  # a hundredth may be one percent of it, or turn percent into a fraction
        return frozenset({Fraction(1)})
    small = {ten for ten in _TENS if 0.01 <= abs(number) / ten < 0.1} if abs(number) not in _IN_A_YEAR else ()
    return _turns(number) | frozenset(small)  # 50 may be 0.05 of a thousand


def _turns_surely(number: Fraction) -> Optional[Fraction]:
    """The number itself where it is a power of ten that turns a scale nearly always, such as 100 and 1/1000."""
    return abs(number) if abs(number) in _TENS and not 0.005 < abs(number) < 50 else None


def _exact(number: float) -> Fraction:
    return Fraction(Decimal(repr(number))) if math.isfinite(number) else Fraction(1)


def _quantity(node: ast.expr, of: Mapping[str, Optional[str]]) -> Optional[_Quantity]:
    """What a part of a formula is of; None where one of its series has no unit that is known.

    :raises _TwoScalesError: Where it adds two scales of one thing.
    """
    if isinstance(node, ast.Name):
        return _quantity_of(family(of.get(node.id)))
    if isinstance(node, ast.UnaryOp):
        return _quantity(node.operand, of)
    if isinstance(node, ast.Constant) or not names(node) and _is_a_sum(node):
        number = _exact(value(node, lambda _: None))
        return _Quantity(None, frozenset(1 / one for one in _turns(number)), frozenset(1 / one for one in _likely_turns(number)), Fraction(1))
    assert isinstance(node, ast.BinOp)
    left, right = _quantity(node.left, of), _quantity(node.right, of)
    if left is None or right is None:
        return None
    if not _is_a_sum(node):
        over = -1 if isinstance(node.op, ast.Div) else 1
        dims = None if left.dims is right.dims is None else Counter(left.dims)
        for one, power in (right.dims or {}).items():
            dims[one] += over * power
        scales, likely = (frozenset(a * b**over for a in x for b in y) for x, y in ((left.scales, right.scales), (left.likely, right.likely)))
        return _Quantity(dims, scales, likely, left.raw * right.raw**over)
    if left.dims is None or right.dims is None:  # inflation - 2 is of what inflation is
        return right if left.dims is None else left
    if left.kind() != right.kind() or (_PLAIN in left.dims) is not (_PLAIN in right.dims):
        return None
    # Of one scale, a number may be any weight. Of two, one of them has to be turned into the other
    apart = left.raw != right.raw
    likely = left.likely & right.likely
    scales = likely if apart else likely | left.scales & right.scales
    if not scales or apart and _weighs(node):
        its = [" or ".join(filter(None, (_called(one, scale) for scale in sorted(one.likely, reverse=True)))) or _called(one, one.raw) or "another" for one in (left, right)]
        raise _TwoScalesError(f"it {'adds' if isinstance(node.op, ast.Add) else 'subtracts'} numbers in two units, {its[0]} and {its[1]}.", (node.left, left), (node.right, right))
    both = replace(left, scales=scales, likely=likely)
    return replace(both, raw=both.reading() or both.raw)


def _weighs(node: ast.expr) -> bool:
    """Whether the numbers of a sum add up to one, or to a hundred, as they stand, such as 60 and 40: then they weigh, and none of them turns a scale."""
    found, waiting = Fraction(0), [(node, Fraction(1))]
    while waiting:
        one, by = waiting.pop()
        if _is_a_sum(one) and isinstance(one.op, ast.Add) and names(one):
            waiting += [(one.left, by), (one.right, by)]
        elif isinstance(one, ast.BinOp) and bool(names(one.left)) is not bool(names(one.right)):
            its, number = (one.left, one.right) if names(one.left) else (one.right, one.left)
            number = _number(number)
            if not number or _is_a_sum(one) or isinstance(one.op, ast.Div) and its is one.right:
                return False
            waiting.append((its, by / number if isinstance(one.op, ast.Div) else by * number))
        elif names(one) and not _is_a_sum(one):
            found += by
        else:
            return False
    return found in (1, 100)


def _number(node: ast.expr) -> Optional[Fraction]:
    """What a part with no series comes to; None where it cannot be computed."""
    try:
        return _exact(value(node, lambda _: None))
    except FormulaError:
        return None


def _is_a_sum(node: ast.expr) -> bool:
    return isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub))


def _offer(tree: ast.expr, of: Mapping[str, Optional[str]], said: Optional[str]) -> Optional[_Offer]:
    """The same quantity in the unit that the chart says, or in the one that is nearest where it says none. None where its numbers leave open what it is, or the two do not come out the same."""
    wanted, typed = _quantity_of(said), tree
    for _ in range(LONGEST):
        try:
            found = _quantity(tree, of)
            break
        except _TwoScalesError as two:
            readings = [(node, one.reading()) for node, one in two.terms]
            if None in (one for _, one in readings):
                return None
            to = wanted.raw if wanted and wanted.kind() == two.terms[0][1].kind() else max(one for _, one in readings if one)
            tree = _times(tree, {id(node): one / to for node, one in readings if one})
    else:
        return None
    its = found.reading() if found else None
    if found is None or its is None or said and (wanted is None or wanted.kind() != found.kind()):
        return None
    was = _called(found, its)
    unit = said or was or _called(found, its / found.raw)  # a hundred of its own makes percent, whatever its series are in
    if unit is None or (to := _quantity_of(unit)) is None:
        return None
    if not said and unit.startswith("pct") and _is_in_points(typed, of):
        unit = "pp" + unit.removeprefix("pct")
    written = _times(tree, {id(tree): its / to.raw})
    for start in (3.0, 7.0):  # both are computed, of numbers that are nobody's
        numbers = {name: start + 1.7 * at**2 for at, name in enumerate(names(tree))}
        meant = _meant(typed, of, numbers)
        if meant is None or not math.isclose(value(written, numbers.__getitem__) * to.raw, meant, rel_tol=1e-9, abs_tol=1e-12):
            return None
    text = ast.unparse(written)
    return _Offer(text, unit, its / to.raw, was) if len(text) <= LONGEST else None


def _meant(node: ast.expr, of: Mapping[str, Optional[str]], numbers: Mapping[str, float]) -> Optional[float]:
    """The quantity that a formula is of, in dollars and fractions: each series in its unit, and no number that turns one scale into another."""
    if isinstance(node, ast.Name):
        return numbers[node.id] * float(found.raw) if (found := _quantity(node, of)) else None
    if isinstance(node, ast.Constant):
        return float(node.value / (_turns_surely(_exact(node.value)) or 1))
    if isinstance(node, ast.UnaryOp):
        its = _meant(node.operand, of, numbers)
        return -its if its is not None and isinstance(node.op, ast.USub) else its
    assert isinstance(node, ast.BinOp)
    left, right = (_meant(one, of, numbers) for one in (node.left, node.right))
    if _is_a_sum(node) and bool(names(node.left)) is not bool(names(node.right)):
        return None  # the 2 of inflation - 2 is in what inflation is in
    return None if left is None or right is None or not right else value(ast.BinOp(ast.Constant(left), node.op, ast.Constant(right)), lambda _: None)


def _unsigned(node: ast.expr) -> ast.expr:
    while isinstance(node, ast.UnaryOp):
        node = node.operand
    return node


def _is_in_points(node: ast.expr, of: Mapping[str, Optional[str]]) -> bool:
    """Whether it is one share less another, however it is weighed."""
    node = _unsigned(node)
    while isinstance(node, ast.BinOp) and not _is_a_sum(node) and bool(names(node.left)) != bool(names(node.right)):
        node = _unsigned(node.left if names(node.left) else node.right)
    return str(_follows(node, {name: "pct" for name in of})).startswith("pp")


def _times(root: ast.expr, times: Mapping[int, Fraction]) -> ast.expr:
    """The formula *root* with some of its parts multiplied, each by the power of ten that *times* has for it, or divided where that is less than one."""
    def put(node: ast.expr) -> ast.expr:
        new = node
        if isinstance(node, ast.BinOp):
            new = ast.BinOp(put(node.left), node.op, put(node.right))
        elif isinstance(node, ast.UnaryOp):
            new = ast.UnaryOp(node.op, put(node.operand))
        by = times.get(id(node), Fraction(1))
        if by == 1:
            return new
        return ast.BinOp(new, ast.Div(), ast.Constant(int(1 / by))) if by < 1 else ast.BinOp(ast.Constant(int(by)), ast.Mult(), new)

    return put(root)


def likely_unit(tree: ast.expr, of: Mapping[str, Optional[str]]) -> Optional[str]:
    """What a formula that multiplies or divides is in as it stands, where its units and its own numbers leave one answer: 100 times a share is in percent. For a message, which a person then writes; None where there is none."""
    try:
        _quantity(tree, of)
    except _TwoScalesError:
        return None
    offer = _offer(tree, of, None)
    return offer.unit if offer is not None and offer.times == 1 else None
