"""A dollar sign before a linked number: with another further on, the text between the two was read as mathematics, and the number in it by nobody."""

from __future__ import annotations

import pytest

from chartbook import crosslinks

HERE, THERE = "[31.20](cb:claim/pay#now)", "[30.10](cb:claim/pay#before)"


@pytest.mark.parametrize("text", [
    f"It is ${HERE}/${THERE} an hour.",
    f"Between ${HERE}-${THERE}.",
    f"Pay (US${HERE}; US${THERE}).",
    f"| now | before |\n|---|---|\n|${HERE}|${THERE}|\n",
    f"It is ${HERE}$ and ${THERE}$.",
])
def test_each_amount_is_read(text):
    assert [link.label for link in crosslinks.extract_links(text)] == ["31.20", "30.10"]
    blanked = crosslinks.blank_non_prose(text)
    assert HERE in blanked and THERE in blanked


def test_in_a_claims_own_text():
    links = crosslinks.extract_links("Pay is $[31.20](#now)/$[30.10](#before).", owner_claim="pay")
    assert [link.label for link in links] == ["31.20", "30.10"]


def test_mathematics_is_none_of_the_text_as_before():
    text = f"With $x_1 [a](b) + 5$ and $\\beta = 2$, it is {HERE}."
    assert crosslinks.blank_non_prose(text).split() == ["With", "and", ",", "it", "is", f"{HERE}."]
