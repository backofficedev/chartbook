"""The formula of a line of a chart (``y.slope = "dgs10 - dgs2"``): ``+ - * /``, brackets, numbers, and series of one dataframe.

There is no more to it on purpose. A lag, a filter, a mean by group or a join
is made in the script that writes the dataframe, where it can be tested.

A formula says what its result is in, where that follows: two series in
``pct`` differ by ``pp``. Where it does not (``100 * slope`` may be basis
points, and a mean of two series is not), the chart says it (``unit``).

Two scales of one thing, ``USD:M`` and ``USD:B``, are not added or divided as
they stand. That is refused with the formula that brings them together: nothing
is converted unseen.
"""

from __future__ import annotations

import ast
import keyword
import math
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from fractions import Fraction
from typing import Any, Optional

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
    """Two scales of one thing in a formula, or in what it gives and what the chart says. *formula* is the one to write, and *unit* what it is in, where that is known."""

    def __init__(self, why: str, formula: str, unit: Optional[str]) -> None:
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
    :raises ScaleError: Where two scales of one thing are put together as they stand, or the result is in another scale than the chart says.
    :raises FormulaError: Where it adds or subtracts two series in two units.
    """
    measured = _measured(tree, tree, of, said)
    follows = _follows(tree, of)
    wanted = _thing_and_scale(said)
    if measured is not None and wanted is not None and (measured.thing == wanted[0] or {measured.thing, wanted[0]} == {_PLAIN, "ratio"}):
        apart = measured.scale / wanted[1]
        if apart != 1 and _without(measured.numbers, apart) is None and not _brought(measured.numbers, apart):
            # Its own numbers may have turned it already: 100 * (dgs10 - dgs2) is in bps, and only a hundredth of that in pct
            meant = _meant(measured, of)
            if meant is None:
                raise FormulaError(f"its numbers do not turn {measured.unit} into {said}, which is what the chart says. Check them, and the `unit`: one {measured.unit} is {float(apart):,.12g} {said}.")
            by = _scale_of(meant) / wanted[1]
            raise ScaleError(f"it is in {meant if measured.numbers or follows == UNKNOWN else follows}, and the chart says {said}.", _written(tree, {id(measured.node if by == apart else tree): by}), said)
    return follows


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

#: What a unit of ``ratio`` measures, such as a price over earnings: no share of anything, and not put with one, though it is written in percent as one is
_PLAIN = "plain ratio"


@dataclass(frozen=True)
class _Measured:
    """What a part of a formula is of: dollars by the million (*thing*, *scale*, *unit*), in *node*, times *numbers* of the formula's own."""

    thing: str
    scale: Fraction
    unit: str
    node: ast.expr
    numbers: list[float] = field(default_factory=list)


def _thing_and_scale(unit: Optional[str]) -> Optional[tuple[str, Fraction]]:
    """What a unit measures, and how much one of it is. None of a label, which nothing converts."""
    if unit in (None, UNKNOWN, _A_NUMBER):
        return None
    if unit == "ratio":
        return _PLAIN, Fraction(1)
    spec = units.parse_unit(str(unit))
    return None if spec.custom else (spec.dimension, spec.scale)


def _unsigned(node: ast.expr) -> ast.expr:
    while isinstance(node, ast.UnaryOp):
        node = node.operand
    return node


def _is_a_sum(node: ast.expr) -> bool:
    return isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub))


def _parts(node: ast.expr, over: bool = True) -> tuple[list[tuple[ast.expr, bool]], list[float]]:
    """What a product is made of: each part with a series in it, and whether it is multiplied by or divided by; and what each number multiplies the whole by."""
    node = _unsigned(node)
    if isinstance(node, ast.BinOp) and not _is_a_sum(node):
        (left, a), (right, b) = _parts(node.left, over), _parts(node.right, over if isinstance(node.op, ast.Mult) else not over)
        return left + right, a + b
    if names(node):
        return [(node, over)], []
    try:
        number = abs(float(value(node, lambda _: None)))
    except (FormulaError, OverflowError):
        return [], []
    return [], [number if over else 1 / number] if 1e-300 < number < 1e300 else []


def _near(a: float, b: float) -> bool:
    return abs(a - b) < 1e-9


#: How many quarters, months, weeks or days a year has, by which a rate is made an annual one
_IN_A_YEAR = (4, 12, 52, 250, 252, 260, 360, 365, 365.25, 366)


def _is_a_weight(number: float) -> bool:
    """Whether a number is in a formula for its own sake, such as 2, 0.6 or 252, and does not turn one unit into another, as 100 and 1/1000 do."""
    return 0.1 < number < 100 and not math.isclose(number, 0.1, rel_tol=1e-9) or _is_of_a_year(number)


def _is_of_a_year(number: float) -> bool:
    return any(math.isclose(one, number, rel_tol=1e-9) for year in _IN_A_YEAR for one in (year, 1 / year))


def _without(numbers: list[float], apart: Fraction) -> Optional[list[float]]:
    """The numbers of a formula but for the one that two scales are *apart*, by which they were brought together; None where it is not there."""
    at = next((i for i, one in enumerate(numbers) if math.isclose(one, apart, rel_tol=1e-9)), None)
    return None if at is None else numbers[:at] + numbers[at + 1:]


def _brought(numbers: list[float], apart: Fraction, share: Optional[Fraction] = Fraction(1)) -> bool:
    """Whether the numbers of a formula, all together, bring two scales together, one of which is *apart* times the other.

    There may be others among them, such as 4 for an annual rate. So they are
    to be nearer to what it takes than to what they would be if nobody had
    thought of it. 252 alone makes a daily rate an annual one and no fraction
    a percentage, and 10,000 makes a fraction basis points and not percent.

    :param share: What a share is multiplied by in the unit that the chart says, 100 for percent; None where it says none.
    """
    whole, scales = math.fsum(math.log10(one) for one in numbers), math.log10(apart)
    if share is None:
        return any(_near(whole, scales + hundreds) for hundreds in (0, 2, 4))
    takes = scales + math.log10(share)
    rest = abs(whole - takes)
    if _near(takes, 0):  # basis points over percent are in percent as they are
        return not (_near(rest, 2) or _near(rest, 4))
    if _near(rest, 0):
        return True
    if _is_of_a_year(10**whole) or any(_near(abs(whole), tens) for tens in (2, 4)) or rest > 1.5 and _near(rest, round(rest)):
        return False
    return rest < min(abs(whole - takes + scales), abs(whole)) - 1e-9


def _measured(node: ast.expr, root: ast.expr, of: Mapping[str, Optional[str]], said: Optional[str]) -> Optional[_Measured]:
    """What a part of the formula *root* is of, where that is known.

    :param said: What the chart says that the whole of it is in.
    :raises ScaleError: Where two scales of one thing are put together in it as they stand.
    """
    whole, node = node is root, _unsigned(node)
    if isinstance(node, ast.Name):
        unit = family(of.get(node.id))
        found = _thing_and_scale(unit)
        return None if found is None or unit is None else _Measured(*found, unit, node)
    if not isinstance(node, ast.BinOp):
        return None
    return (_of_a_sum if _is_a_sum(node) else _of_a_product)(node, root, of, said, whole)


def _period(unit: str) -> Optional[str]:
    return None if unit == "ratio" else units.parse_unit(unit).period


def _of_a_sum(node: ast.BinOp, root: ast.expr, of: Mapping[str, Optional[str]], said: Optional[str], whole: bool) -> Optional[_Measured]:
    left, right = (_measured(one, root, of, None) for one in (node.left, node.right))
    if left is None or right is None:  # inflation - 2 is of what inflation is
        one, beside = (right, node.left) if left is None else (left, node.right)
        return None if one is None or one.numbers or names(beside) else _Measured(one.thing, one.scale, one.unit, node)
    if (left.thing, _period(left.unit)) != (right.thing, _period(right.unit)):
        return None
    if left.scale == right.scale:
        # 2 * dgs5 - dgs2 - dgs10 is in percent as they are. 60 * a + 40 * b may be too, or have brought two fractions to it
        weighed = all(have == 1 or have < 10 and _is_a_weight(have) for have in (math.prod(one.numbers) for one in (left, right)))
        return _Measured(left.thing, left.scale, left.unit, node) if weighed else None
    apart, numbers = left.scale / right.scale, [*left.numbers, *(1 / one for one in right.numbers)]
    if _without(numbers, apart) is None and not _brought(numbers, apart):
        done = "adds" if isinstance(node.op, ast.Add) else "subtracts"
        its_unit = {id(one): _meant(one, of) if one.numbers else one.unit for one in (left, right)}  # 100 * share is in percent by now
        if None in its_unit.values():
            raise FormulaError(f"it {done} numbers in two units, {left.unit} and {right.unit}, and its own numbers do not turn one into the other. Check them: one {left.unit} is {float(apart):,.12g} {right.unit}.")
        scales = {one: _scale_of(str(unit)) for one, unit in its_unit.items()}
        wanted, (fine, coarse) = _thing_and_scale(said), sorted((left, right), key=lambda one: scales[id(one)])
        to, unit = scales[id(coarse)], None
        if whole and wanted is not None and (wanted[0] == left.thing or {wanted[0], left.thing} == {_PLAIN, "ratio"}):
            to, unit = wanted[1], said
        elif whole:
            # Of two shares in percent, percentage points
            its = {**of, **dict.fromkeys(names(fine.node), _follows(coarse.node, of))}
            unit = said or (its_unit[id(coarse)] if (found := _follows(root, its)) == UNKNOWN else found)
        # What its own numbers have turned is turned again as a whole; what they only weigh, where it stands
        times = {id(one.node if scales[id(one)] == one.scale else side): scales[id(one)] / to for one, side in ((left, node.left), (right, node.right))}
        raise ScaleError(f"it {done} numbers in two units, {its_unit[id(left)]} and {its_unit[id(right)]}.", _written(root, times), unit)
    kept = next((one for one in (left, right) if not one.numbers), None)  # the other was brought into the unit of this one
    return None if kept is None else _Measured(kept.thing, kept.scale, kept.unit, node)


def _of_a_product(node: ast.BinOp, root: ast.expr, of: Mapping[str, Optional[str]], said: Optional[str], whole: bool) -> Optional[_Measured]:
    parts, numbers = _parts(node)
    kinds: dict[str, list[tuple[_Measured, bool]]] = {}
    for part, over in parts:
        one = _measured(part, root, of, None)
        kinds.setdefault(f"{id(part)}" if one is None else one.thing, []).append((one or _Measured("", Fraction(1), "", part), over))
    apart, stays, swaps, pair, money = Fraction(1), [], {}, None, False
    for held in kinds.values():
        if sum(over for _, over in held) * 2 != len(held):
            stays.append(held)
            continue
        coarse = max(one.scale for one, _ in held)
        for one, over in held:
            apart *= one.scale if over else 1 / one.scale
            swaps[id(one.node)] = one.scale / coarse
        pair = pair or next(((a.unit, b.unit) for a, up in held for b, down in held if up and not down and a.scale != b.scale), None)
        money = money or held[0][0].thing.startswith("currency:")
    wanted = _thing_and_scale(said)
    share = 1 / wanted[1] if whole and not stays and wanted is not None and wanted[0] in (_PLAIN, "ratio") else None
    if apart != 1 and (rest := _without(numbers, apart)) is not None:
        apart, numbers = Fraction(1), rest
    if apart != 1 and whole and not stays and wanted is not None and share is None:  # the chart says it is no share: USD:M of earnings over USD a share are count:M
        return None
    if apart != 1 and not _brought(numbers, apart, share):
        have = math.prod(numbers)
        unit, hundreds = said, Fraction(1)
        off = f"{float(max(apart, 1 / apart)):,.0f} times too {'large' if apart < 1 else 'small'}"
        a, b = pair or ("one unit", "another")
        if whole and not stays and (share is not None or said is None):
            still = _hundreds(have, apart, share)
            if still is None:
                raise FormulaError(f"it divides numbers in {a} by numbers in {b}, which come out {off}, and its own numbers do not make up for it. Check them, and say with `unit` what it is in.")
            hundreds = still
            if said is None:
                unit = next((name for name, one in _SHARES.items() if math.isclose(have, one, rel_tol=1e-9)), None)
        each = f" If one of them is of each share or person, declare its unit so: {a.partition(':')[0]}/share." if share is None and money else ""
        raise ScaleError(f"it divides numbers in {a} by numbers in {b}, which come out {off}.{each}", _written(root, {**swaps, **({id(root): hundreds} if hundreds != 1 else {})}), unit if whole else None)
    if not stays:
        return _Measured("ratio", apart, "ratio", node, numbers) if apart == 1 or said is None else None
    if apart != 1:
        return None
    ((one, over), *more), *others = stays
    return _Measured(one.thing, one.scale, one.unit, one.node, numbers) if over and one.thing and not more and not others else None


#: What a share is multiplied by, in each of its units
_SHARES = {"ratio": 1, "pct": 100, "bps": 10_000}


def _hundreds(have: float, apart: Fraction, share: Optional[Fraction]) -> Optional[Fraction]:
    """What a share is still to be multiplied by, once its two sides are in one unit, to be in the unit that the chart says; None where its own numbers leave that open.

    :param have: The numbers of the formula, all together.
    :param apart: What one side is times the other.
    :param share: What a share is multiplied by in the unit that the chart says; None where it says none, and the formula is left as it is.
    """
    its = any(math.isclose(have, made, rel_tol=1e-9) for one in _SHARES.values() for made in (one, one * float(apart)))
    weighs = _is_a_weight(have)
    if share is None:
        return Fraction(1) if its or weighs or _is_a_weight(have / 100) else None
    if its and weighs and not math.isclose(have, 1, rel_tol=1e-9):
        return None  # 10 * a / b may be ten times a share, or in basis points
    if its:
        return Fraction(10) ** round(math.log10(float(share) / have))
    return share if weighs else Fraction(1) if have >= share and _is_a_weight(have / float(share)) else None


def _written(root: ast.expr, times: Mapping[int, Fraction]) -> str:
    """The formula *root* with some of its parts multiplied, each by what *times* has for it, or divided where that is less than one."""
    def put(node: ast.expr) -> ast.expr:
        new = node
        if isinstance(node, ast.BinOp):
            new = ast.BinOp(put(node.left), node.op, put(node.right))
        elif isinstance(node, ast.UnaryOp):
            new = ast.UnaryOp(node.op, put(node.operand))
        by = times.get(id(node), Fraction(1))
        if by == 1:
            return new
        number = max(by, 1 / by)
        said = ast.Constant(int(number) if number.denominator == 1 else float(number))
        if by < 1:
            return ast.BinOp(new, ast.Div(), said)
        return ast.BinOp(said, ast.Mult(), new)

    return ast.unparse(put(root))


def likely_unit(tree: ast.expr, of: Mapping[str, Optional[str]]) -> Optional[str]:
    """What a formula that multiplies or divides is in, where its units and its own numbers leave one answer: 100 times a share is in percent. For a message, which a person then writes; None where there is none."""
    found = _measured(tree, tree, of, None)
    return None if found is None else _meant(found, of)


def _scale_of(unit: str) -> Fraction:
    its = _thing_and_scale(unit)
    assert its is not None
    return its[1]


def _meant(found: _Measured, of: Mapping[str, Optional[str]]) -> Optional[str]:
    """What *found* is in with its numbers: of a share times 100, percent. None where they leave it open, as 700 does."""
    have = math.prod(found.numbers)
    if have == 1 and _scale_of(found.unit) == found.scale:
        follows = found.unit if found.unit == "ratio" else _follows(found.node, of)
        return found.unit if follows in (None, UNKNOWN) else follows
    base, _, period = found.unit.partition("/")
    per = f"/{period}" if period else ""
    kinds = ("decimal", "pct", "bps") if found.thing in (_PLAIN, "ratio") else [base.partition(":")[0] + scale for scale in ("", ":k", ":M", ":B", ":T")]
    for one in kinds:
        its = _thing_and_scale(one + per)
        if its is not None and math.isclose(have * float(its[1]), float(found.scale), rel_tol=1e-9):
            return one + per
    return _meant(replace(found, numbers=[]), of) if have != 1 and _is_a_weight(have) else None
