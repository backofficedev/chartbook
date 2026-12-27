"""Formulas in a write-up from a store: drawn on the React site, and never a way for its text to be anything but a formula."""

import pytest

from chartbook.writers.stored import inert_markdown


def _shown(text: str) -> str:
    return inert_markdown(text, as_written=True)


@pytest.mark.parametrize("text, shown", [
    ("The rate is $r_t = \\alpha$ now", "The rate is $r_t = \\alpha$ now\n"),
    ("$$\n\\sum_{i=1}^n x_i\n$$", "$$\n\\sum_{i=1}^n x_i\n$$\n"),
    ("- $$\n  y\n  $$", "- $$y$$\n"),
    ("costs $5, or $x$", "costs &#36;5&#44; or $x$\n"),
    ("paid $5 and $10 today", "paid &#36;5 and &#36;10 today\n"),
    ("`$x$`", "`$x$`\n"),
    ("worth $E[r_i](1+g)$ now", "worth $E[r_i]{}(1+g)$ now\n"),
    ("$p = \\$2.50$ now", "$p = \\$2.50$ now\n"),
])
def test_a_formula_is_one_and_money_is_money(text, shown):
    assert _shown(text) == shown


@pytest.mark.parametrize("text", [
    "$<script>alert(1)</script>$",
    "$$\n<img src=x onerror=alert(1)>\n$$",
    "$\\href{javascript:alert(1)}{x}$",
    "$a](http://evil.example)$",
    "$a`<b>`$",
    "$$\na\n\n<b>\n$$",
    "$\\def\\a{\\a\\a}\\a$",
    "$\\rule{9999em}{9999em}$",
    "$\\begin{matrix}a\\\\[9999em]b\\end{matrix}$",
])
def test_no_formula_is_html_a_link_or_a_command_that_is_not_drawn(text):
    shown = _shown(text)
    assert "<" not in shown and "](" not in shown and "![" not in shown
    for command in ("\\href", "\\def", "\\rule", "[9999em]"):
        assert command not in shown


def test_sphinx_and_mkdocs_are_given_its_source():
    assert "$" not in inert_markdown("The rate is $r_t$")
