"""The formula of a line of a chart: ``dgs10 - dgs2``, ``cpi.pct_change('1y')``.

A small language of ChartBook's own for series over time: series of one
dataframe, numbers, ``+ - * / **``, brackets, and a closed list of methods
(:data:`METHODS`). The words are polars' where polars has one. The numbers are
by ChartBook's own rules (:mod:`chartbook.spans`), whichever polars is
installed: polars counts rows, and here a length of time, ``'1y'`` or
``'3mo'``, goes by the calendar.

What is wrong with a formula is refused. What happens in the data, a month that
is missing or a price below zero, is a gap in the line, and is told.

A filter, a mean by group or a join is made in the script that writes the
dataframe, where it can be tested.

A formula says what its result is in, where that follows: two series in
``pct`` differ by ``pp``. Where it does not (``100 * slope`` may be basis
points, and a mean of two series is not), the chart says it (``unit``). A
percent change is a fraction, as in polars (:data:`CHANGE`), so that ``1 + x``
means what it says, and is drawn and cited in percent (:func:`drawn_in`).
"""

from __future__ import annotations

import ast
import keyword
import math
import re
import statistics
from collections.abc import Callable, Mapping
from typing import Any, Optional, Union

from chartbook.spans import ADVERB, HOWS, Series, Span, SpanError, read_span

#: The longest formula that is read. One that is longer is a computation, and belongs in a script
LONGEST = 300
#: A unit that does not follow from the formula: something was multiplied or divided
UNKNOWN = "?"
#: What a percent change is, and a change of a log: a fraction, 0.02, that is drawn as 2 percent
CHANGE = "change"
#: What the log of a level is in
LOG = "natural log"
#: What a product of 1 + returns is: how much 1 has become
GROWTH = "Growth of 1"
#: A number that the formula itself has
_A_NUMBER = "number"

_SIGNS = {ast.Add: "+", ast.Sub: "-", ast.Mult: "*", ast.Div: "/", ast.Pow: "**"}
_ROLLING: dict[str, tuple[Callable[[list], Optional[float]], str]] = {
    "rolling_mean": (statistics.fmean, "average"), "rolling_sum": (math.fsum, "total"), "rolling_min": (min, "low"), "rolling_max": (max, "high"),
    "rolling_median": (statistics.median, "median"),
    "rolling_std": (lambda inside: statistics.stdev(inside) if len(inside) > 1 else None, "standard deviation"),
}
_GO_BACK = ("shift", "diff", "pct_change")
_OF_EACH = ("log", "exp", "abs")
_SO_FAR: dict[str, tuple[Callable[[float, float], float], str]] = {"cum_sum": (lambda total, one: total + one, "running total"), "cum_prod": (lambda total, one: total * one, "compounded")}
#: One value a month, and so on: how often, by the word for it
_LESS_OFTEN = {word: every for every, word in ADVERB.items()}
#: The methods that are read, each as it is written
METHODS = {
    "shift": "shift('1y')", "diff": "diff('1y')", "pct_change": "pct_change('1y')", "annualized": "pct_change('3mo').annualized()", "log": "log()", "exp": "exp()", "abs": "abs()",
    **{name: f"{name}('12mo')" for name in _ROLLING}, "at": "at('2019-12')",
    **{name: f"{name}()" for name in _SO_FAR}, **{name: f"{name}('mean')" for name in _LESS_OFTEN},
}
#: What somebody who knows another library would type, and what it is here
_MEANT = {
    "lag": "shift", "yoy": "pct_change", "pct": "pct_change", "pctchange": "pct_change", "growth": "pct_change", "change": "diff", "difference": "diff", "delta": "diff", "ln": "log", "annualised": "annualized",
    "annualize": "annualized", "moving_average": "rolling_mean", "ma": "rolling_mean", "mean": "rolling_mean", "rolling": "rolling_mean", "sum": "rolling_sum", "index": "at", "rebase": "at",
    "median": "rolling_median", "std": "rolling_std", "min": "rolling_min", "max": "rolling_max", "cumsum": "cum_sum", "cumprod": "cum_prod", "resample": "monthly", "annual": "yearly",
}
_TAKES = "A formula has series, numbers, + - * / **, brackets, and methods such as .pct_change('1y'). Anything else is made in the script that writes the dataframe"


class FormulaError(ValueError):
    """What is wrong with a formula."""


class EndlessError(FormulaError):
    """A part of it has no number in one row, which is divided by zero there or is too large: *row* says which."""

    def __init__(self, row: int) -> None:
        super().__init__("it divides by zero, or has a number that is too large.")
        self.row = row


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
        raise FormulaError(f"it cannot be read. {_TAKES}. A column whose name has more in it than letters, digits and '_' has a short one on its dataframe: series.short = {{ column = \"its name\" }}.") from None
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):  # as it is typed: Python makes one letter of two that look alike, the micro sign and mu
            node.id = ast.get_source_segment(text, node) or node.id
    _check(tree, text)
    if not names(tree):
        raise FormulaError("it names no series.")
    if isinstance(tree, ast.Call) and _method(tree) == "at":
        raise FormulaError(f"it is one number, the value at a date, and a line needs one for each. For an index, write 100 * {_source(text, tree.func.value)} / {_source(text, tree)}.")  # type: ignore[attr-defined]
    return tree


def _check(node: ast.expr, text: str) -> None:
    """Refuse what in a formula is not read."""
    if isinstance(node, ast.BinOp) and type(node.op) in _SIGNS:
        _check(node.left, text)
        _check(node.right, text)
        if isinstance(node.op, ast.Pow) and names(node.right):
            raise FormulaError(f"{_source(text, node)!r} has a series as its power, and a power is a number.")
    elif isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
        _check(node.operand, text)
    elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitXor):
        raise FormulaError("'^' is not read. A power is written **, as in Python.")
    elif isinstance(node, ast.Call):
        _check_call(node, text)
    elif not (isinstance(node, ast.Name) or isinstance(node, ast.Constant) and type(node.value) in (int, float)):
        raise FormulaError(f"{_source(text, node)!r} is not read. {_TAKES}.")


def _check_call(node: ast.Call, text: str) -> None:
    if isinstance(node.func, ast.Name):  # yoy(cpi), log(cpi)
        name = node.func.id
        meant = name if name in METHODS else _MEANT.get(name.lower())
        of = _source(text, node.args[0]) if node.args else "series"
        of = of if re.fullmatch(r"\w+", of) else f"({of})"
        raise FormulaError(f"{name}() is not read. " + (f"Write it after the series: {of}.{METHODS[meant]}." if meant else f"{_TAKES}."))
    if not isinstance(node.func, ast.Attribute):
        raise FormulaError(f"{_source(text, node)!r} is not read. {_TAKES}.")
    name, of = node.func.attr, node.func.value
    if isinstance(of, ast.Name) and of.id == "pl":
        raise FormulaError("`pl.` is not written here: a column is its name alone, such as cpi.pct_change('1y').")
    if name not in METHODS:
        before = _method(of)
        if before in ("resample", "rolling", "group_by_dynamic"):  # pandas: dgs10.rolling(200).mean()
            inside = _source(text, of.args[0]) if of.args else "..."  # type: ignore[attr-defined]
            write = f".rolling_{name}({inside})" if before == "rolling" and f"rolling_{name}" in METHODS else f".monthly({name!r})" if before != "rolling" and name in HOWS else None
            if write:
                raise FormulaError(f".{before}().{name}() is one method here. Write {write}" + (", or .weekly, .quarterly or .yearly." if before != "rolling" else "."))
        if name.lower() == "lead":
            raise FormulaError(".lead() is not read: a chart looks back. A lead is a column that your build makes.")
        meant = _MEANT.get(name.lower())
        raise FormulaError(f".{name}() is not read. " + (f"Write .{METHODS[meant]}." if meant else f"These are: {', '.join(f'.{one}()' for one in METHODS)}."))
    _check(of, text)
    if not names(of):
        raise FormulaError(f"{_source(text, node)!r} is of no series.")
    if _method(of) == "at":
        raise FormulaError(f"{_source(text, of)!r} is one number, which has no .{name}(). Write .{name}() before it.")
    given, keywords = node.args, {one.arg: one.value for one in node.keywords}
    usual = f"Write .{METHODS[name]}."
    if "min_periods" in keywords and name in _ROLLING:
        raise FormulaError(f".{name}() has polars' word for `min_periods`. Write min_samples = {_source(text, keywords['min_periods'])}.")
    if set(keywords) - ({"min_samples"} if name in _ROLLING else set()):
        raise FormulaError(f".{name}() does not take `{next(one for one in keywords if one != 'min_samples' or name not in _ROLLING)}`. {usual}")
    if name in (*_OF_EACH, *_SO_FAR, "annualized"):
        if given:
            raise FormulaError(f".{name}() takes nothing in its brackets. {usual}" + (" It is the natural log." if name == "log" else ""))
        if name == "annualized" and _change_in(of) is None:
            raise FormulaError("`.annualized()` is of a change, and comes right after it: .pct_change('3mo').annualized(), or .log().diff('3mo').annualized().")
        return
    if name in _LESS_OFTEN:
        how = given[0].value if len(given) == 1 and isinstance(given[0], ast.Constant) else None
        if how not in HOWS:
            raise FormulaError(f".{name}() takes one word in quotes, for how its values become one: {', '.join(repr(one) for one in HOWS)}. {usual}")
        return
    if len(given) != 1 and not (name in _GO_BACK and not given):
        raise FormulaError(f".{name}() takes one {'date' if name == 'at' else 'length of time'}. {usual}")
    for one in given:
        said = one.value if isinstance(one, ast.Constant) else None
        if name == "at":
            if not isinstance(said, str):
                raise FormulaError(f".at() takes a date in quotes. {usual}")
        elif isinstance(said, str):
            try:
                read_span(said)
            except SpanError as error:
                raise FormulaError(str(error)) from None
        elif type(said) is not int or said < 1:
            raise FormulaError(f".{name}() takes a length of time in quotes, back from each date. {usual}")
    least = keywords.get("min_samples")
    if least is not None and not (isinstance(least, ast.Constant) and type(least.value) is int and least.value >= 1):
        raise FormulaError("`min_samples` is how many values are enough, a number from 1 up.")


def _source(text: str, node: ast.expr) -> str:
    return ast.get_source_segment(text.strip(), node) or text


def _method(node: ast.expr) -> Optional[str]:
    return node.func.attr if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) else None


def _of(node: ast.expr) -> ast.expr:
    """What a method is of."""
    assert isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
    return node.func.value


def _given(node: ast.expr) -> Union[Span, int, str, None]:
    """What is in a method's brackets: a length of time, a number of rows, or the date of ``.at()``; None for nothing."""
    assert isinstance(node, ast.Call)
    if not node.args:
        return None
    said = node.args[0].value  # type: ignore[attr-defined]
    return read_span(said) if isinstance(said, str) and _method(node) in (*_GO_BACK, *_ROLLING) else said


def _change_in(node: ast.expr) -> Optional[str]:
    """Whether it is a change that has an annual rate: ``pct_change``, which compounds, or ``log``, a change of a log, which adds up."""
    return "pct_change" if _method(node) == "pct_change" else "log" if _method(node) == "diff" and _method(_of(node)) == "log" else None


def names(tree: ast.expr) -> list[str]:
    """The series a formula names, each once, in order."""
    found = sorted((one for one in ast.walk(tree) if isinstance(one, ast.Name)), key=lambda one: (one.lineno, one.col_offset))
    return list(dict.fromkeys(one.id for one in found))


def over_time(tree: ast.expr) -> bool:
    """Whether a point of it is worked out from other rows than its own."""
    return any(_method(one) not in (None, *_OF_EACH) for one in ast.walk(tree) if isinstance(one, ast.expr))


# ---------------------------------------------------------------------------
# Its numbers
# ---------------------------------------------------------------------------


def value(tree: ast.expr, of: Callable[[str], Series], left_out: Optional[dict] = None) -> Any:
    """The result: a :class:`~chartbook.spans.Series`, or a number for a part of a formula that names none.

    A number divided by zero is infinite, or not a number, and never None.

    :param of: The numbers of a series, by its name.
    :param left_out: Given the count of the values that have no percent change or no log, by why: they are gaps.
    :raises FormulaError: Where a length of time does not fit the series.
    """
    try:
        return _value(tree, of, left_out if left_out is not None else {})
    except SpanError as error:
        raise FormulaError(str(error)) from None


def _value(tree: ast.expr, of: Callable[[str], Series], left_out: dict) -> Any:
    found = _worked_out(tree, of, left_out)
    if isinstance(found, Series):  # here, and not of the whole: the least of three values passes over an endless one
        row = next((row for row, one in enumerate(found.values) if one is not None and not math.isfinite(one)), None)
        if row is not None:
            raise EndlessError(row)
    return found


def _worked_out(tree: ast.expr, of: Callable[[str], Series], left_out: dict) -> Any:
    if isinstance(tree, ast.Name):
        return of(tree.id)
    if isinstance(tree, ast.Constant):
        return float(tree.value)  # type: ignore[arg-type] # of whole numbers Python would work out 9 ** 9 ** 9 to its last digit
    if isinstance(tree, ast.UnaryOp):
        found = _value(tree.operand, of, left_out)
        return found if isinstance(tree.op, ast.UAdd) else found.each(lambda one: -one) if isinstance(found, Series) else -found
    if isinstance(tree, ast.BinOp):
        left, right = _value(tree.left, of, left_out), _value(tree.right, of, left_out)
        if isinstance(left, Series):
            return left.beside(right, lambda a, b: _done(tree.op, a, b))
        if isinstance(right, Series):
            return right.each(lambda one: _done(tree.op, left, one))
        found = _done(tree.op, left, right)
        if not math.isfinite(found):  # of two numbers that the formula itself has
            raise FormulaError("it cannot be computed: it divides a number by zero, or has one that is too large.")
        return found
    try:
        return _called(tree, _value(_of(tree), of, left_out), left_out)
    except SpanError as error:
        raise FormulaError(f".{_method(tree)}(): {error}") from None


def _done(sign: ast.operator, a: float, b: float) -> float:
    """Two numbers put together; infinite where that divides by zero."""
    try:
        return a + b if isinstance(sign, ast.Add) else a - b if isinstance(sign, ast.Sub) else a * b if isinstance(sign, ast.Mult) else a / b if isinstance(sign, ast.Div) else _power(a, b)
    except (ZeroDivisionError, OverflowError):
        return math.nan if a == 0 else math.inf


def _power(a: float, b: float) -> float:
    found = a ** b
    return math.nan if isinstance(found, complex) else found


def _called(node: ast.expr, series: Series, left_out: dict) -> Union[Series, float]:
    name, given = _method(node), _given(node)
    assert name is not None and isinstance(node, ast.Call)
    if name == "at":
        return series.at(str(given))
    if name == "abs":
        return series.each(abs)
    if name == "exp":
        return series.each(lambda one: math.exp(one) if one < 700 else math.inf)
    if name == "log":
        return series.each(lambda one: math.log(one) if one > 0 else _gap(left_out, "has no log where its value is zero or below"))
    if name in _LESS_OFTEN:
        return series.less_often(_LESS_OFTEN[name], str(given))
    if name in _SO_FAR:
        holes = series.holes()
        if holes:
            left_out[f"goes on over what is missing (one that begins on {holes[0]}) as if nothing had happened in it"] = len(holes)
        return series.so_far(_SO_FAR[name][0])
    if name in _ROLLING:
        done = _ROLLING[name][0]
        enough = next((one.value.value for one in node.keywords), None)  # type: ignore[attr-defined]
        if isinstance(given, Span):
            return series.rolling(given, done, enough)
        assert isinstance(given, int)
        return series.over(given, done, enough if enough is not None else given)
    if name == "annualized":
        times = _a_year(_of(node), series)
        if _change_in(_of(node)) == "log":
            return series.each(lambda one: one * times)
        # What fell by all it was, or from a gain to a loss, has nothing that could go on for a year
        return series.each(lambda one: _done(ast.Sub(), _done(ast.Pow(), 1 + one, times), 1) if one > -1 else _gap(left_out, "has no annual rate where it falls by 100 percent or more"))
    before = series.shift(given) if isinstance(given, Span) else series.before(given) if isinstance(given, int) else series.one_before()
    if name == "shift":
        return before
    if name == "diff":
        return series.beside(before, lambda now, then: now - then)
    # Of zero or less there is no percent change: from -2 to 1 is no fall of 150 percent, as the division has it
    return series.beside(before, lambda now, then: now / then - 1 if then > 0 else _gap(left_out, "has no percent change from a value that is zero or below"))


def _gap(left_out: dict, why: str) -> None:
    left_out[why] = left_out.get(why, 0) + 1


def _a_year(change: ast.expr, series: Series) -> float:
    """How many of a change there are in a year: 4 of one over ``'3mo'``."""
    given = _given(change)
    if isinstance(given, Span) and given.unit != "d":
        return 12 / given.months if given.months else 52 / given.count
    every = series.every()
    if isinstance(given, Span) or every == "day":
        raise SpanError("a change over days has no one annual rate: a year has 365 of them, and about 252 on which markets are open. Write a longer time, such as '1mo'.")
    return {"week": 52, "month": 12, "quarter": 4, "year": 1}[every] / int(given or 1)


# ---------------------------------------------------------------------------
# What it is in
# ---------------------------------------------------------------------------


def family(unit: Optional[str]) -> Optional[str]:
    """What a unit is drawn beside: percentage points stand on an axis in percent, and any other unit on its own."""
    return re.sub(r"^pp(?=/|$)", "pct", unit) if unit else unit


def drawn_in(follows: Optional[str], said: Optional[str]) -> tuple[Optional[str], int]:
    """The unit a line is drawn and cited in, and what its numbers are multiplied by for it: a change is a fraction, and is drawn in percent.

    :param follows: What :func:`unit_of` gives.
    :param said: The unit that the chart says, if it says one.
    :raises FormulaError: Where a change is said to be in what it is not.
    """
    if follows is None or not re.match(rf"{CHANGE}(?=:|$)", follows):
        return said or follows, 1
    unit = said or follows.partition(":")[2] or "pct"
    times = {"pct": 100, "pp": 100, "bps": 10000, "decimal": 1, "ratio": 1}.get(unit)
    if times is None:
        raise FormulaError(f"is a percent change, and the chart says {unit}. It is in pct, pp, bps or decimal.")
    return unit, times


def unit_of(tree: ast.expr, of: Mapping[str, Optional[str]]) -> Optional[str]:
    """What the result is in, of the units of the series; None where they have none, and :data:`UNKNOWN` where it does not follow.

    Of a percent change, :data:`CHANGE` and what it is drawn in: ``change:pct``, or ``change:pp`` of two that are subtracted.

    :raises FormulaError: Where it adds or subtracts two series in two units, or a method is of what it has no meaning for.
    """
    while isinstance(tree, ast.UnaryOp):  # of a minus before the whole of it, what it is of
        tree = tree.operand
    if isinstance(tree, ast.BinOp) and isinstance(tree.op, ast.Mult) and (_number(tree.left) or 0) < 0:  # and of -100 *, what 100 * is
        tree = ast.BinOp(ast.Constant(-(_number(tree.left) or 0)), tree.op, tree.right)
    base = _index_base(tree)
    if base is not None:
        _unit(tree, of)  # for what it refuses
        return f"Index, {base} = 100"
    found, level, numbers = _unit(tree, of)
    if found == CHANGE:
        return f"{CHANGE}:{'pp' if level == 0 or level == 1 and numbers < 0 else 'pct'}"
    if found in (None, UNKNOWN, _A_NUMBER) or not re.match(r"pct(?=/|$)", found):
        return None if found == _A_NUMBER else found
    # A share less another is in points, and so is a share less a number (inflation - 2); a share and points make a
    # share, and so does a number less shares (100 - unemployment). Points less a share may be either
    if level < 0:
        return found if numbers > 0 else UNKNOWN
    return "pp" + found.removeprefix("pct") if level == 0 or level == 1 and numbers < 0 else found


def _index_base(tree: ast.expr) -> Optional[str]:
    """The date at which a formula is 100: ``100 * x / x.at('2019-12')``, in the ways that is written."""
    def parts(node: ast.expr, up: bool) -> list[tuple[ast.expr, bool]]:
        if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Mult, ast.Div)):
            return parts(node.left, up) + parts(node.right, up if isinstance(node.op, ast.Mult) else not up)
        return [(node, up)]

    found = parts(tree, True)
    hundred = [one for one, up in found if up and isinstance(one, ast.Constant) and one.value == 100]
    then = [one for one, up in found if not up and _method(one) == "at"]
    now = [one for one, up in found if up and not isinstance(one, ast.Constant)]
    if len(found) == 3 and len(hundred) == len(then) == len(now) == 1 and ast.dump(_of(then[0])) == ast.dump(now[0]):
        return str(_given(then[0]))
    return None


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
    if isinstance(tree, ast.Call):
        return _unit_of_a_method(tree, of)
    assert isinstance(tree, ast.BinOp)
    (left, up, a), (right, down, b) = _unit(tree.left, of), _unit(tree.right, of)
    if isinstance(tree.op, ast.Pow):
        return (CHANGE, 1, 0) if left == CHANGE else (_A_NUMBER, 0, 1) if left == _A_NUMBER else (UNKNOWN, 1, 0) if left is not None else (None, 1, 0)
    if isinstance(tree.op, ast.Div) and _over_itself_before(tree):
        return CHANGE, 1, 0  # x / x.shift('1y') is 1 and the change, whatever x is in
    if isinstance(tree.op, (ast.Mult, ast.Div)):
        over, hundred = _but_for_a_hundred(tree.left)  # 100 * a / b is a hundred times a, over b
        if hundred != 1 and isinstance(tree.op, ast.Div) and _over_itself_before(ast.BinOp(over, ast.Div(), tree.right)):
            return "pct" if hundred == 100 else "bps", 1, 0
        its = left if over is tree.left else _unit(over, of)[0]
        apart = None if isinstance(tree.op, ast.Mult) else _times_apart(its, right)
        if apart is not None:
            raise FormulaError(f"it divides numbers in {its} by numbers in {right}, which would come out {_plainly(max(apart, 1 / apart))} times too {'large' if apart < 1 else 'small'}. {_bring(over, apart)}")
        number = next((one for one in map(_number, (tree.left, tree.right)) if one is not None), None)
        if GROWTH in (left, right) and number is not None and isinstance(tree.op, ast.Mult):
            return f"Growth of {number:,g}", 1, 0
        if CHANGE in (left, right):
            return _times_a_change(tree, left, right, up + down, a if left == CHANGE else b)
        if number is not None and (isinstance(tree.op, ast.Mult) or right == _A_NUMBER):  # a fraction in percent, and percent as a fraction
            rate = right if left == _A_NUMBER else left
            by = number if isinstance(tree.op, ast.Mult) else 1 / number if number else 0.0
            to = next((unit for (one, unit), times in _AS_A_SHARE.items() if one == rate and math.isclose(by, times)), None)
            if to is not None:
                return to, up + down, a if left == rate else b
        return (left, 0, 1) if left == right == _A_NUMBER else (None, 1, 0) if {left, right} <= {None, _A_NUMBER} else (UNKNOWN, 1, 0)
    if left == GROWTH and isinstance(tree.op, ast.Sub) and isinstance(tree.right, ast.Constant) and tree.right.value == 1:
        return CHANGE, 1, 0
    if str(left).startswith("Growth of ") and isinstance(tree.op, ast.Sub) and isinstance(tree.right, ast.Constant) and left == f"Growth of {tree.right.value:,g}" and tree.right.value == 100:
        return "pct", 1, 0  # 100 times what 1 has grown to, less the 100
    if left == "pct" and isinstance(tree.op, ast.Sub) and _number(tree.right) == 100 and _gross(_hundred_times(tree.left)):
        return "pct", 1, 0  # 100 * x / x.shift('1y') - 100
    down, b = (down, b) if isinstance(tree.op, ast.Add) else (-down, -b)
    if {left, right} == {CHANGE, "decimal"}:  # a rate that is declared as a fraction is one
        left = right = CHANGE
        up, down = 1, down or (1 if isinstance(tree.op, ast.Add) else -1)
    if CHANGE in (left, right):
        if left != right and _A_NUMBER not in (left, right):
            other = right if left == CHANGE else left
            what = {None: "a series with no unit", UNKNOWN: "what has no unit that follows", LOG: "a log"}.get(other, f"one in {other}")
            raise FormulaError(f"it puts a percent change, which is a fraction such as 0.02, together with {what}. To have the change in percent, write 100 * before it, or declare the unit of the other where its dataframe is declared.")
        number = next((one.value for one in (tree.left, tree.right) if isinstance(one, ast.Constant)), 0)
        if abs(number) > 1:
            raise FormulaError(f"it puts a percent change together with {number}, and a change is a fraction there: {number} percent is {number / 100:g}. Write that, or 100 * before the change.")
        # 1 + x, and x - 1 after it, are how growth is put together, and no points
        whole = any(isinstance(one, ast.Constant) and one.value == 1 for one in (tree.left, tree.right))
        return CHANGE, up + down, 0 if whole else a + b
    if _A_NUMBER in (left, right):
        return right if left == _A_NUMBER else left, up + down, a + b
    if UNKNOWN in (left, right) or (left is None) != (right is None):
        return UNKNOWN, 1, 0
    if left != right:
        done = "adds" if isinstance(tree.op, ast.Add) else "subtracts"
        apart = _times_apart(left, right)
        raise FormulaError(f"it {done} numbers in two units, {left} and {right}. " + (_bring(tree.left, apart) if apart is not None else "One of them has to be brought into the unit of the other first."))
    if left == LOG:  # of one series it is how far it has moved; of two, the log of one over the other
        return (CHANGE if isinstance(tree.op, ast.Sub) and names(tree.left) == names(tree.right) else UNKNOWN), 1, 0
    return left, up + down, a + b


#: What a rate is multiplied by to be in another unit, where nobody would mean anything else by it
_AS_A_SHARE = {("decimal", "pct"): 100, ("decimal", "bps"): 10000, ("pct", "decimal"): 0.01, ("bps", "decimal"): 0.0001}
#: How many of the smallest of its kind a unit is: thousands, millions; and a hundredth of a percent
_SCALES = {"k": 1e3, "M": 1e6, "B": 1e9, "T": 1e12}
_PARTS = {"bps": 1.0, "pct": 100.0}


def _times_apart(left: Optional[str], right: Optional[str]) -> Optional[float]:
    """What the numbers of one unit are multiplied by to be in another of the same thing: 0.001 of ``USD:M`` beside ``USD:B``. None of one unit, and of two things."""
    def read(unit: Optional[str]) -> tuple[Optional[str], float]:
        whole = re.sub(r"/(yr|qtr|mo|wk|day)$", "", unit or "")  # a year's GDP, USD:B/yr, is in billions of dollars too; USD/EUR is a price
        thing, _, scale = whole.partition(":")
        return ("a share", _PARTS[whole]) if whole in _PARTS else (thing, _SCALES.get(scale, 1.0)) if not scale or scale in _SCALES else (None, 1.0)

    (one, of), (other, by) = read(left), read(right)
    return of / by if one and one == other and of != by else None


def _hundred_times(node: ast.expr) -> ast.expr:
    """What 100 times is written as: of ``100 * a / b`` the ``a / b``."""
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        return ast.BinOp(_but_for_a_hundred(node.left)[0], node.op, node.right)
    return _but_for_a_hundred(node)[0]


def _but_for_a_hundred(node: ast.expr) -> tuple[ast.expr, float]:
    """What is multiplied by 100 or 10000, which is how a share is written in percent or in basis points, and by which."""
    times = 1.0
    while isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mult):
        rest = [one for one in (node.left, node.right) if _number(one) not in (100, 10000)]
        if len(rest) != 1:
            break
        times *= _number(node.right if rest[0] is node.left else node.left) or 1
        node = rest[0]
    return node, times


def _plainly(number: float) -> str:
    return f"{number:,.0f}"


def _bring(node: ast.expr, times: float) -> str:
    """How the series on the left is brought into the unit of the other."""
    said = node.id if isinstance(node, ast.Name) else "the first"
    return f"Bring one into the unit of the other first: {said} {'*' if times > 1 else '/'} {max(times, 1 / times):.0f}, in brackets."


def _times_a_change(tree: ast.BinOp, left: Optional[str], right: Optional[str], level: int, numbers: int) -> tuple[Optional[str], int, int]:
    """Of a change that is multiplied or divided: by 100 it is in percent, by 400 too (a quarter's, at an annual rate), and by 4 or by a half it is a fraction still."""
    times = isinstance(tree.op, ast.Mult)
    if left == right:  # (1 + a) / (1 + b) is growth, and a / b how many times the one is the other
        return (CHANGE if _gross(tree.right) or times and _gross(tree.left) else UNKNOWN), 1, 0
    if _A_NUMBER not in (left, right) or not times and left == _A_NUMBER:
        return UNKNOWN, 1, 0
    number = _number(tree.left if left == _A_NUMBER else tree.right)
    if not number:
        return UNKNOWN, 1, 0
    by = abs(number if times else 1 / number)
    level, numbers = (-level, -numbers) if number < 0 else (level, numbers)
    for unit, hundred in ((CHANGE, 1), ("pct", 100), ("bps", 10000)):
        if any(math.isclose(by, hundred * one) for one in _IN_A_YEAR) or unit == CHANGE and by < 100 and not math.isclose(by, 100):
            return unit, level, numbers
    return UNKNOWN, 1, 0  # 150 times it may be either


#: What a change is multiplied by to be one over a year: of quarters, months, weeks, and the days of a year or those on which markets are open
_IN_A_YEAR = (1, 2, 3, 4, 6, 12, 13, 26, 52, 250, 252, 260, 360, 365)


def _number(node: ast.expr) -> Optional[float]:
    """A number of the formula's own, also as ``-100`` or ``100 * 12``; None of anything that names a series."""
    if names(node):
        return None
    try:
        found = _worked_out(node, lambda _: Series(None, []), {})
    except FormulaError:
        return None
    return found if math.isfinite(found) else None


def _gross(node: ast.expr) -> bool:
    """Whether it is 1 and a change: ``1 + x``, ``x / x.shift('1y')``, and what is put together of those."""
    if isinstance(node, ast.BinOp):
        if isinstance(node.op, ast.Add):
            return 1 in (_number(node.left), _number(node.right))
        if isinstance(node.op, ast.Div) and _over_itself_before(node):
            return ast.dump(node.left) == ast.dump(_of(node.right))  # type: ignore[arg-type] # and not the change alone, over what it was
        if isinstance(node.op, (ast.Mult, ast.Div)):
            return _gross(node.left) and _gross(node.right)
        return isinstance(node.op, ast.Pow) and _gross(node.left)
    return False


def _over_itself_before(tree: ast.BinOp) -> bool:
    """Whether it is ``x / x.shift('1y')``, or ``x.diff('1y')`` or ``(x - x.shift('1y'))`` over ``x.shift('1y')``: a percent change, written out."""
    now, then = tree.left, tree.right
    if _method(then) != "shift":
        return False
    of = ast.dump(_of(then))
    if isinstance(now, ast.BinOp) and isinstance(now.op, ast.Sub):
        return ast.dump(now.left) == of and ast.dump(now.right) == ast.dump(then)
    return ast.dump(now) == of or _method(now) == "diff" and ast.dump(_of(now)) == of and _given(now) == _given(then)


def _unit_of_a_method(tree: ast.expr, of: Mapping[str, Optional[str]]) -> tuple[Optional[str], int, int]:
    name = _method(tree)
    unit, level, numbers = _unit(_of(tree), of)
    # A return that is declared as a fraction is a rate too, and 1 + it is none
    fraction = unit == "decimal" and not _has_a_one(_of(tree))
    rate = unit is not None and re.match(r"(pct|bps)(?=/|$)", unit) is not None
    by = {"pct": " / 100", "bps": " / 10000"}.get((unit or "").partition("/")[0], "")
    if name == "pct_change":
        if rate or fraction or unit == CHANGE:
            was = "a percent change" if unit == CHANGE else f"in {unit}"
            points = {"pct": ", which is in percentage points", "bps": ", which is in basis points"}.get((unit or "").partition("/")[0], "")
            raise FormulaError(f"`.pct_change()` is of something that is {was} already, and readers take a percent of a percent for points. Write .diff(){points or (', which is in percentage points' if unit == CHANGE else '')}" + ("." if unit == CHANGE else "; or x / x.shift('1y') - 1, if a percent of it is meant." + (" If it is no rate, and a ratio such as a price over earnings, declare it with unit = \"ratio\"." if fraction else "")))
        if unit == LOG:
            raise FormulaError("`.pct_change()` is of a log. Write .diff(): the change of a log is near the percent change.")
        return CHANGE, 1, 0
    if name == "annualized":
        return CHANGE, 1, 0
    if name == "diff":
        return (CHANGE, 1, 0) if unit == LOG else (unit, 0, 0)
    if name == "log":
        if unit == LOG:
            raise FormulaError("`.log()` is of a log already.")
        if unit == CHANGE and not _has_a_one(_of(tree)) and not _gross(_of(tree)):
            raise FormulaError("`.log()` is of a percent change, which has one only where it rises. For a log return, write (1 + change).log(), or series.log().diff('1y').")
        if rate or fraction:
            raise FormulaError(f"`.log()` is of something in {unit}, and the log of a rate says nothing to a reader. For a log return, write (1 + series{by}).log()." + (" If it is no rate, and a ratio such as a price over earnings, declare it with unit = \"ratio\"." if fraction else ""))
        return (CHANGE if unit == CHANGE or unit == "decimal" and _gross(_of(tree)) else LOG), 1, 0  # the log of 1 + a return is one
    if name == "exp":
        return (None if unit is None else UNKNOWN), 1, 0
    if name == "rolling_std":
        return unit, 0, 0
    if name == "cum_prod" or name in _LESS_OFTEN and _given(tree) == "product":
        if rate:
            raise FormulaError(f"`.{name}()` multiplies what is in {unit}. Write 1 + series{by} in brackets before it, which is how much 1 becomes.")
        if (unit == CHANGE and _method(_of(tree)) is not None and not _has_a_one(_of(tree))) or unit == "decimal" and isinstance(_of(tree), ast.Name):
            raise FormulaError(f"`.{name}()` multiplies changes such as 0.02, which soon makes 0. What 1 has grown to is (1 + change).{name}({'' if name == 'cum_prod' else repr('product')}).")
        return (None if unit is None else GROWTH if unit in (CHANGE, UNKNOWN, "decimal") else UNKNOWN), 1, 0
    if name in ("rolling_sum", "cum_sum") or name in _LESS_OFTEN and _given(tree) == "sum":
        if rate or unit == LOG:
            raise FormulaError(f"`.{name}()` adds up what is {'a log' if unit == LOG else f'in {unit}'}, and a sum of rates is no rate. " + ("Write .rolling_mean()." if name == "rolling_sum" else "Write 'mean' or 'last'." if name in _LESS_OFTEN else "Leave it out."))
        return (UNKNOWN if unit is not None and "/" in unit else unit), level, numbers
    return unit, level, numbers


def _has_a_one(tree: ast.expr) -> bool:
    """Whether a number stands in it, as in ``1 + x``."""
    return any(isinstance(one, ast.BinOp) and any(isinstance(side, ast.Constant) for side in (one.left, one.right)) for one in ast.walk(tree))


# ---------------------------------------------------------------------------
# What it is called
# ---------------------------------------------------------------------------


def words(tree: ast.expr, name_of: Callable[[str], str], *, daily: bool = False) -> Optional[str]:
    """What a formula of one series does to it: ``CPI, percent change from a year earlier``. None for one that puts several together, which the chart names.

    :param daily: Whether the series is a daily one, whose last 200 values are 200 days on a market.
    """
    if isinstance(tree, ast.BinOp) and isinstance(tree.op, ast.Mult) and CHANGE == _unit_or_none(tree):
        hundred = [one for one in (tree.left, tree.right) if isinstance(one, ast.Constant) and one.value == 100]
        if hundred:
            return words(tree.right if hundred[0] is tree.left else tree.left, name_of, daily=daily)
    if _index_base(tree) is not None:
        found = names(tree)
        return name_of(found[0]) if len(found) == 1 and isinstance(_now(tree), ast.Name) else None
    steps: list[str] = []
    while _method(tree) is not None:
        name = _method(tree)
        if name == "annualized":
            tree = _of(tree)
            steps.insert(0, _in_words(tree, daily) + ", annual rate")
        else:
            steps.insert(0, _in_words(tree, daily))
        if _method(tree) == "diff" and _method(_of(tree)) == "log":
            tree = _of(tree)  # "log change" is of both
        tree = _of(tree)
    return ", ".join([name_of(tree.id), *steps]) if isinstance(tree, ast.Name) and steps else None


def _now(tree: ast.expr) -> ast.expr:
    """What an index is of."""
    return next(_of(one) for one in ast.walk(tree) if isinstance(one, ast.expr) and _method(one) == "at")


def _unit_or_none(tree: ast.BinOp) -> Optional[str]:
    return CHANGE if any(_unit_is_a_change(one) for one in (tree.left, tree.right)) else None


def _unit_is_a_change(node: ast.expr) -> bool:
    return _method(node) in ("pct_change", "annualized") or _change_in(node) is not None


def _in_words(node: ast.expr, daily: bool = False) -> str:
    name, given = _method(node), _given(node)
    assert name is not None
    if name in _LESS_OFTEN:
        whole = {"weekly": "week", "monthly": "month", "quarterly": "quarter", "yearly": "year"}[name]
        return {"last": f"end of {whole}", "first": f"start of {whole}"}.get(str(given)) or f"{name} " + {"mean": "average", "sum": "total", "min": "low", "max": "high", "product": "product"}[str(given)]
    if name in _SO_FAR:
        return _SO_FAR[name][1]
    if name in _ROLLING:
        what = _ROLLING[name][1]
        if isinstance(given, Span):
            # "200-day average" is, to everyone who reads markets, of 200 days on which they are open
            return f"{what} over {given.count} calendar days" if given.unit == "d" else f"{given.words.replace(' ', '-').removesuffix('s')} {what}"
        return f"{given}-day {what}" if daily else f"{what} of {given} values"
    if name == "shift":
        return ("the value before" if given in (None, 1) else f"{given} values before") if not isinstance(given, Span) else f"{_a(given)} earlier"
    if name in ("diff", "pct_change"):
        what = "percent change" if name == "pct_change" else "log change" if _method(_of(node)) == "log" else "change"
        if isinstance(given, Span):
            return f"{what} from {_a(given)} earlier"
        return what if given in (None, 1) else f"{what} over {given} values"
    return {"log": "natural log", "exp": "exponential", "abs": "absolute value"}[name]


def _a(span: Span) -> str:
    """``a year``, ``3 months``."""
    return f"a {span.words[2:]}" if span.count == 1 else span.words
