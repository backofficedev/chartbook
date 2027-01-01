"""The formula of a line of a chart (``y.slope = "dgs10 - dgs2"``): ``+ - * /``, brackets, numbers, and series of one dataframe.

There is no more to it on purpose. A lag, a filter, a mean by group or a join
is made in the script that writes the dataframe, where it can be tested.

A formula says what its result is in, where that follows: two series in
``pct`` differ by ``pp``. Where it does not (``100 * slope`` may be basis
points, and a mean of two series is not), the chart says it (``unit``).
"""

from __future__ import annotations

import ast
import re
from collections.abc import Callable, Mapping
from typing import Any, Optional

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


def parse(text: str) -> ast.expr:
    """Read a formula. :raises FormulaError: Saying what in it is not read."""
    if len(text) > LONGEST:
        raise FormulaError(f"it is {len(text)} characters long, and a formula has at most {LONGEST}. Make the column in the script that writes the dataframe.")
    try:
        tree = ast.parse(text.strip(), mode="eval").body
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        raise FormulaError(f"it cannot be read. {_TAKES}.") from None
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


def family(unit: Optional[str]) -> Optional[str]:
    """What a unit is drawn beside: percentage points stand on an axis in percent, and any other unit on its own."""
    return re.sub(r"^pp(?=/|$)", "pct", unit) if unit else unit


def unit_of(tree: ast.expr, of: Mapping[str, Optional[str]]) -> Optional[str]:
    """What the result is in, of the units of the series; None where they have none, and :data:`UNKNOWN` where it does not follow.

    :raises FormulaError: Where it adds or subtracts two series in two units.
    """
    found, level = _unit(tree, of)
    if found in (None, UNKNOWN, _A_NUMBER) or not re.match(r"pct(?=/|$)", found):
        return None if found == _A_NUMBER else found
    # A share less another is in points, and so is a difference of differences; a share and points make a share
    return found if level else "pp" + found.removeprefix("pct")


def _unit(tree: ast.expr, of: Mapping[str, Optional[str]]) -> tuple[Optional[str], int]:
    """The family of units, and how many shares in percent are added up in it, each that is taken away counted off."""
    if isinstance(tree, ast.Name):
        unit = of.get(tree.id)
        return family(unit), int(unit == family(unit))
    if isinstance(tree, ast.Constant):
        return _A_NUMBER, 1
    if isinstance(tree, ast.UnaryOp):
        unit, level = _unit(tree.operand, of)
        return unit, -level if isinstance(tree.op, ast.USub) else level
    (left, up), (right, down) = _unit(tree.left, of), _unit(tree.right, of)
    if isinstance(tree.op, (ast.Mult, ast.Div)):
        return (left, 1) if left == right == _A_NUMBER else (None, 1) if {left, right} <= {None, _A_NUMBER} else (UNKNOWN, 1)
    down = down if isinstance(tree.op, ast.Add) else -down
    if _A_NUMBER in (left, right):
        return right if left == _A_NUMBER else left, up + down
    if UNKNOWN in (left, right) or (left is None) != (right is None):
        return UNKNOWN, 1
    if left != right:
        done = "adds" if isinstance(tree.op, ast.Add) else "subtracts"
        raise FormulaError(f"it {done} numbers in two units, {left} and {right}. Bring one into the unit of the other first, such as `series / 100`.")
    return left, up + down
