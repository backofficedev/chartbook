"""A formula of two thousand, over units and numbers, with what each is worked out here and not by ChartBook.

None that is right is refused, none that is certainly wrong is drawn, and each
formula that a message says to write is the quantity that was typed.
"""

import itertools
import math
import random
from fractions import Fraction as Q

import pytest

from chartbook import formulas

MONEY = {"USD": Q(1), "USD:k": Q(10**3), "USD:M": Q(10**6), "USD:B": Q(10**9), "USD:T": Q(10**12)}
COUNT = {"count": Q(1), "count:k": Q(10**3), "count:M": Q(10**6), "count:B": Q(10**9)}
SHARE = {"decimal": Q(1), "pct": Q(1, 100), "bps": Q(1, 10_000)}
RATIO = {"ratio": Q(1), **SHARE}
ONE_OF = {**MONEY, **COUNT, **RATIO, "pp": Q(1, 100)}
#: Numbers that only weigh: none of them has a power of ten in it
WEIGHTS = (1, 2, 4, 12, 52, 252, 365)
#: What each series is, whatever unit it is written in
HELD = {"a": 3.0, "b": 7.0, "c": 1.5, "n": 11.0}


def _written(number: Q) -> str:
    return str(number.numerator) if number.denominator == 1 else repr(float(number))


def _turned(formula: str, by: Q) -> list[str]:
    """The formula times a number, as people write it."""
    if by == 1:
        return [formula]
    return [f"{_written(by)} * ({formula})", f"({formula}) * {_written(by)}" if by > 1 else f"({formula}) / {_written(1 / by)}"]


def _ratios():
    """One amount over another: turnover, leverage, debt to GDP, interest over debt, vacancies over unemployment."""
    for family, kinds in (("USD", MONEY), ("count", COUNT)):
        for one, its in kinds.items():
            for other, beside in kinds.items():
                for k in WEIGHTS[:6]:
                    plain = "a / b" if k == 1 else f"{k} * a / b"
                    for said, share in RATIO.items():
                        yield {"a": one, "b": other}, plain, said, its / beside / share, k * HELD["a"] * float(its) / (HELD["b"] * float(beside))


def _levels():
    """One series in another unit, weighed: an annual rate, a run rate, a dividend by the quarter."""
    for kinds in (MONEY, COUNT, SHARE):
        for one, its in kinds.items():
            for said, wanted in kinds.items():
                for k in WEIGHTS:
                    for plain, weight in {"a" if k == 1 else f"{k} * a": k, f"a / {k}": 1 / k}.items():
                        yield {"a": one}, plain, said, its / wanted, weight * HELD["a"] * float(its)


def _differences():
    """An excess return, a real rate, a spread, a butterfly: each term in a unit of its own."""
    for one, its in SHARE.items():
        for other, beside in SHARE.items():
            for k in WEIGHTS:
                yield {"a": one, "b": other}, ("a", f"b / {k}"), (its, beside), lambda a, b, k=k: a - b / k
                yield {"a": one, "b": other}, (f"{k} * a", "b"), (its, beside), lambda a, b, k=k: k * a - b
                yield {"a": one, "b": other, "c": other}, (f"{k} * a", "b - c"), (its, beside), lambda a, b, c, k=k: k * a - b + c


def _check(of: dict, formula: str, said, right: bool, meant: float) -> None:
    what = f"{formula} of {of} [{said}]"
    try:
        found = formulas.unit_of(formulas.parse(formula), of, said)
    except formulas.ScaleError as error:
        assert not right, f"{what} is right, and is refused: {error}"
        value = formulas.value(formulas.parse(error.formula), HELD.__getitem__) * float(ONE_OF[error.unit])
        assert math.isclose(value, meant, rel_tol=1e-9), f"{what}: {error.formula} [{error.unit}] is another number, {value} for {meant}"
        assert said in (None, error.unit)
        assert formulas.unit_of(formulas.parse(error.formula), of, error.unit) is not None
        return
    except formulas.FormulaError as error:
        assert not right, f"{what} is right, and is refused: {error}"
        return
    if said is None and found == formulas.UNKNOWN and (unit := formulas.likely_unit(formulas.parse(formula), of)) is not None:
        value = formulas.value(formulas.parse(formula), HELD.__getitem__) * float(ONE_OF[unit])
        assert math.isclose(value, meant, rel_tol=1e-9), f"{what} is said to be in {unit}"
    assert right or said is None, f"{what} is certainly wrong, and is drawn"


def test_two_thousand_formulas():
    seen = set()

    def check(of, formula, said, right, meant):
        if (key := (*of.items(), formula, said)) not in seen:
            seen.add(key)
            _check(of, formula, said, right, meant)

    for of, plain, said, by, meant in [*_ratios(), *_levels()]:
        check(of, plain, said, by == 1, meant)
        check(of, plain, None, False, meant)
        for formula in _turned(plain, by):
            check(of, formula, said, True, meant)
    for of, (left, right), (one, other), meant in _differences():
        its = meant(*(HELD[name] * float(SHARE[unit]) for name, unit in of.items()))
        check(of, f"{left} - ({right})", None, False, its)
        for said, share in SHARE.items():
            check(of, f"{left} - ({right})", said, one == other == share, its)
            for a, b in zip(_turned(left, one / share), _turned(right, other / share)):
                check(of, f"{a} - ({b})", said, True, its)
    assert len(seen) > 2000


#: A series' unit, a formula, the unit that the chart says, and whether it is right. The units of a compound, and those of one's own, are the author's to say
KNOWN = [
    ("prc * shrout / earn", {"prc": "USD", "shrout": "count:M", "earn": "USD:M"}, "ratio"),
    ("1000 * be / (prc * shrout)", {"prc": "USD", "shrout": "count:k", "be": "USD:M"}, "ratio"),
    ("100 * dvc / (prc * csho)", {"prc": "USD", "csho": "count:M", "dvc": "USD:M"}, "pct"),
    ("price / (ni / shares)", {"price": "USD", "ni": "USD:M", "shares": "count:M"}, "ratio"),
    ("(at - ceq + prc * csho) / at", {"at": "USD:M", "ceq": "USD:M", "prc": "USD", "csho": "count:M"}, "ratio"),
    ("claims / pop", {"claims": "count:k", "pop": "count:M"}, "per 1,000 people"),
    ("deaths / pop / 10", {"deaths": "count", "pop": "count:M"}, "per 100,000 people"),
    ("1000 * gdp / pop", {"gdp": "USD:B", "pop": "count:M"}, "USD"),
    ("100 * debt / (4 * gdp)", {"debt": "USD:B", "gdp": "USD:B/qtr"}, "pct"),
    ("0.4 * capex / gdp", {"capex": "USD:M", "gdp": "USD:B"}, "pct"), ("4 * capex / gdp / 10", {"capex": "USD:M", "gdp": "USD:B"}, "pct"),
    ("50 * (a + b)", {"a": "decimal", "b": "decimal"}, "pct"), ("25 * (a + b + c + d)", dict.fromkeys("abcd", "decimal"), "pct"), ("60 * a + 40 * b", {"a": "decimal", "b": "decimal"}, "pct"),
    ("0.12 * r", {"r": "pct"}, "decimal"), ("1200 * r - rf", {"r": "decimal", "rf": "pct"}, "pct"), ("100 * (i - p) / (1 + p)", {"i": "decimal", "p": "decimal"}, "pct"),
    ("a * b / 100", {"a": "pct", "b": "pct"}, "pct"), ("-dur * dy / 100", {"dur": "yr", "dy": "bps"}, "pct"), ("vol * px / 100", {"vol": "USD:M", "px": "pct"}, "USD:M"), ("hours / days", {"hours": "hr", "days": "day"}, "ratio"),
    ("2 + p + 0.5 * (p - 2) + 0.5 * gap", {"p": "pct", "gap": "pct"}, "pct"), ("res / eps", {"res": "USD:M", "eps": "USD"}, "shares:M"),
]


@pytest.mark.parametrize("formula, of, said", KNOWN)
def test_what_finance_writes_is_drawn(formula, of, said):
    """Price times shares over earnings in millions was refused, and the formula offered for it was a million times too small."""
    formulas.unit_of(formulas.parse(formula), of, said)


@pytest.mark.parametrize("formula, of, said, offered", [
    ("ret - rf / 12", {"ret": "decimal", "rf": "pct"}, "decimal", "ret - rf / 12 / 100"), ("2 * a - b - c", dict.fromkeys("abc", "pct"), "bps", "100 * (2 * a - b - c)"), ("252 * r", {"r": "decimal"}, "pct", "100 * (252 * r)"),
    ("100 * i / gdp", {"i": "USD:B", "gdp": "USD:B"}, "bps", "100 * (100 * i / gdp)"), ("100 * m / b", {"m": "USD:M", "b": "USD:B"}, "bps", "100 * m / b / 10"), ("10000 * s", {"s": "decimal"}, "pct", "10000 * s / 100"), ("m + b", {"m": "USD:M", "b": "USD:B"}, "USD:M", "m + 1000 * b"),
    ("0.6 * a + 0.4 * b", {"a": "pct", "b": "pct"}, "decimal", "(0.6 * a + 0.4 * b) / 100"),
])
def test_what_is_certainly_wrong_is_refused_with_what_is_right(formula, of, said, offered):
    """252 times a daily return, a fraction, was drawn as percent, and a butterfly of yields in percent as basis points."""
    with pytest.raises(formulas.ScaleError) as error:
        formulas.unit_of(formulas.parse(formula), of, said)
    assert (error.value.formula, error.value.unit) == (offered, said)


def test_no_unit_is_offered_for_dollars_times_shares_over_dollars():
    """They were said to be a count."""
    of = {"prc": "USD", "shrout": "count:M", "earn": "USD:M"}
    assert formulas.unit_of(formulas.parse("prc * shrout / earn"), of) == formulas.UNKNOWN
    assert formulas.likely_unit(formulas.parse("prc * shrout / earn"), of) is None


@pytest.mark.parametrize("formula, unit", [("700 * a", "decimal"), ("0.01 * m / b", "pct"), ("10 * m / b", "decimal"), ("a * a", "pct"), ("1200 * m / b", "decimal"), ("33000 * b", "USD:k"), ("700 * s - a / 1000", "bps")])
def test_no_formula_is_offered_where_its_numbers_may_be_read_in_two_ways(formula, unit):
    with pytest.raises(formulas.FormulaError, match="Correct the formula, or its `unit`|Bring them into one") as error:
        formulas.unit_of(formulas.parse(formula), {"a": "pct", "s": "decimal", "m": "USD:M", "b": "USD:B"}, unit)
    assert not isinstance(error.value, formulas.ScaleError)


#: Weights of a portfolio, and the numbers that make a year of a day, a week, a month and a quarter
PARTS = [Q(at, 100) for at in range(1, 100)]
TIMES = [Q(one) for one in (1, 2, 4, 12, 52, 252, 365)]


def _sums(at: random.Random):
    """A sum of two or three series in one family of units, its unit, whether it is right, and what it is of; its numbers are weights or parts of a year, with the factor to one unit beside them, in them, upside down, or forgotten."""
    kinds = at.choice([MONEY, COUNT, SHARE])
    names, said = "abc"[:at.choice([2, 2, 3])], at.choice(list(kinds))
    of = {name: at.choice(list(kinds)) for name in names}
    if at.random() < 0.5:
        first = at.sample(PARTS[1:], len(names) - 1)
        weights = [*first, 1 - sum(first)] if sum(first) < Q(99, 100) else [*first, at.choice(PARTS[1:])]
    else:
        weights = [at.choice(PARTS[1:] + TIMES * 8) for _ in names]  # of 0.01 nobody can tell what it was for
    written, right, folded = [], True, False
    for name, weight in zip(names, weights):
        factor, how = kinds[of[name]] / kinds[said], at.choice(["beside", "in it", "upside down", "forgotten", "forgotten"])
        its = f"{_written(weight)} * {name}" if weight != 1 else name
        if factor == 1 or how == "forgotten":
            right = right and factor == 1
        elif how == "beside":
            its = at.choice(_turned(its, factor))
        elif how == "in it":
            folded = folded or weight != 1 and (Q(1, 100) <= weight * factor < 10 or weight * factor in (*TIMES, 13, 26, 250, 260, 360, 366, 99) or weight in (Q(1, 10), Q(1, 100)))
            its = f"{_written(weight * factor)} * {name}"
        else:
            its, right = at.choice(_turned(its, 1 / factor)), False
        written.append(its)
    meant = sum(float(weight) * HELD[name] * float(kinds[of[name]]) for name, weight in zip(names, weights))
    formula = "".join(one if not i else at.choice([" + ", " - "]) + one for i, one in enumerate(written))
    signs = [1, *(1 if one == "+" else -1 for one in formula.split() if one in "+-")]
    return of, formula, said, right, folded, sum(sign * float(weight) * HELD[name] * float(kinds[of[name]]) for sign, name, weight in zip(signs, names, weights)) if meant else 0.0


def test_a_weight_is_no_bridge_between_two_scales():
    """0.75 of a bond in billions and 0.25 of a loan in millions were added as they stood: 0.25 was taken for 250 thousandths."""
    of = {"a": "USD:B", "b": "USD:M", "r": "decimal", "y": "pct"}
    for weight in PARTS:
        for formula, said, right in (
            (f"{_written(1 - weight)} * a + {_written(weight)} * b", "USD:B", f"{_written(1 - weight)} * a + {_written(weight)} * b / 1000"),
            (f"r / {_written(weight)} - y", "pct", f"100 * (r / {_written(weight)}) - y"), (f"{_written(weight)} * y - r", "decimal", f"{_written(weight)} * y / 100 - r"),
        ):
            if weight == Q(1, 100) and formula.startswith(("0.01 * y", "r / 0.01")):
                continue  # which is the factor between them
            with pytest.raises(formulas.FormulaError) as error:
                formulas.unit_of(formulas.parse(formula), of, said)
            assert isinstance(error.value, formulas.ScaleError) and error.value.formula == right
            formulas.unit_of(formulas.parse(right), of, said)


def test_a_random_sum_is_drawn_where_it_is_right_and_refused_where_it_is_not():
    """Each is worked out here, in dollars or fractions. What is right is refused only where a weight and a factor are in one number that looks like a weight or a year (0.02, for 2 of a hundredth; 26, for 0.26 of a hundred; 100, for a tenth of a thousand)."""
    at, drawn, refused = random.Random(7), 0, 0
    for of, formula, said, right, folded, meant in itertools.islice(iter(lambda: _sums(at), None), 12_000):
        if len(set(of.values())) == 1:
            continue
        what = f"{formula} of {of} [{said}]"
        try:
            formulas.unit_of(formulas.parse(formula), of, said)
        except formulas.ScaleError as error:
            value = formulas.value(formulas.parse(error.formula), HELD.__getitem__) * float(ONE_OF[error.unit])
            assert error.unit == said and formulas.unit_of(formulas.parse(error.formula), of, said) is not None, what
            assert not right or folded, f"{what} is right, and is refused"
            refused += 1
        except formulas.FormulaError:
            assert not right or folded, f"{what} is right, and is refused"
            refused += 1
        else:
            value = formulas.value(formulas.parse(formula), HELD.__getitem__) * float(ONE_OF[said])
            assert right, f"{what} is wrong, and is drawn: {value} for {meant}"
            assert math.isclose(value, meant, rel_tol=1e-9, abs_tol=1e-12), what
            drawn += 1
    assert min(drawn, refused) > 1000


@pytest.mark.parametrize("formula, unit", [("a / b", "bps"), ("a / b * (a / b)", "bps"), ("b / a * (b / a)", "decimal"), ("a / b * (a / b) * (a / b)", "ratio"), ("a / b * (a / b) * (a / b) * (a / b)", "pct")])
def test_a_formula_with_a_very_large_factor_is_read_when_it_is_written(formula, unit):
    """Of 1e18 and up, the formula that was offered was refused in its turn."""
    of = {"a": "USD:T", "b": "USD"}
    with pytest.raises(formulas.ScaleError) as error:
        formulas.unit_of(formulas.parse(formula), of, unit)
    assert formulas.unit_of(formulas.parse(error.value.formula), of, unit) == formulas.UNKNOWN


def test_no_formula_is_offered_that_is_too_long_to_be_read():
    of = {f"a_rather_long_name_{at}": "USD:M" if at % 2 else "USD:B" for at in range(13)}
    long = " + ".join(of)
    assert len(long) <= formulas.LONGEST
    with pytest.raises(formulas.FormulaError) as error:
        formulas.unit_of(formulas.parse(long), of, "USD:M")
    assert len(getattr(error.value, "formula", "")) <= formulas.LONGEST
