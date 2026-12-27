"""Formulas in a write-up from a store: drawn on the React site, and never a way for its text to be anything but a formula."""

import re
import time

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
    ("worth $E[r_i](1+g)$ now", "worth $E[r_i] (1+g)$ now\n"),
    ("$\\sqrt[3]{x}$", "$\\sqrt[3] {x}$\n"),  # a space, which TeX passes over: braces became what the root is of
    ("$\\text{if x > 0 and y<b}$", "$\\text{if x > 0 and y< b}$\n"),
    # With no dollars, as a project's own site draws it: its brackets were a link and its stars emphasis
    ("\\begin{align}\na &= b [c](d) \\\\\ne &= f^{*} g^{*}\n\\end{align}", "$$\n\\begin{align} a &= b [c] (d) \\\\ e &= f^{*} g^{*} \\end{align}\n$$\n"),
    ("It is $5 [margins](margins) in US$, or more", "It is &#36;5 margins in US&#36;&#44; or more\n"),
    ("$E[x](s:t)$", "$E[x] (s:t)$\n"),
    ("$a % b$", "&#36;a &#37; b&#36;\n"),
    ("$" + "x" * 2_001 + "$", "&#36;" + "x" * 2_001 + "&#36;\n"),
    # One with its label, and one that ends on its last line: the next formula is still one
    ("$$\na = b\n$$ (eq-one)\n\nProse\n\n$$\nc = d\n$$", "$$\na = b\n$$\n\nProse\n\n$$\nc = d\n$$\n"),
    ("$$\nx\n= 1 $$\n\nProse\n\n$$\nc = d\n$$", "$$\nx = 1\n$$\n\nProse\n\n$$\nc = d\n$$\n"),
    ("[z](https://e.example/$y)", '<a href="https://e.example/&#36;y">z</a>\n'),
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
    "$\\begin{matrix}a\\\\[+ 9999em]b\\end{matrix}$",
    "$a \\above 9999em b$",
    "$\\genfrac{}{}{9999em}{}{a}{b}$",
    "$a![b][c]:d$",
])
def test_no_formula_is_html_a_link_or_a_command_that_is_not_drawn(text):
    shown = _shown(text)
    assert not re.search(r"<\S", shown) and not re.search(r"\][\[({:]", shown) and "![" not in shown
    for command in ("\\href", "\\def", "\\rule", "[9999em]", "\\above", "\\genfrac", "[+ 9999em]"):
        assert command not in shown


def test_sphinx_and_mkdocs_are_given_its_source():
    assert "$" not in inert_markdown("The rate is $r_t$")


@pytest.mark.parametrize("formula", [r"$\mathbb{1}[2008 \le t]$", "$P[2008]$", "$Y_{[1000,2000]}$"])
def test_a_year_in_brackets_is_no_height_of_a_row(formula):
    assert _shown(formula) == formula + "\n"


def test_a_block_may_begin_beside_its_dollars_and_a_long_one_is_read_at_once():
    assert _shown("$$a = b\n+ c$$").split() == ["$$", "a", "=", "b", "+", "c", "$$"]
    assert _shown("$$x = \\text{in \\$}\n+ 1$$").startswith("$$\nx =")
    started = time.perf_counter()
    _shown("\\begin{align}\n" * 4000)
    assert time.perf_counter() - started < 5
