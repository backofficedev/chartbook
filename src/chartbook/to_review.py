"""What is left to review in a project, and in what order: what ``chartbook review ls`` lists and ``chartbook review add`` walks through.

To do is a review that is out of date with none current in its place, and
what a rule of ``[policy]`` asks for and lacks. What nobody reviewed and no
rule asks for is not to do. What a reviewer did not approve is listed last:
it is its author's to put right, and comes back once it is another.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping, Optional, Sequence

from chartbook import _say
from chartbook import reviews as reviews_mod

AGAIN, NEW, REFUSED = "out of date", "none", "not approved"
#: How the list is grouped, in its order: by what the review is of (`signoff` the text of a note or a file) and how it stands
GROUPS = {
    ("method", AGAIN): "Method, to review again", ("method", NEW): "Method, not yet reviewed",
    ("text", AGAIN): "Text, to read again", ("text", NEW): "Text, not yet read",
    ("signoff", AGAIN): "Sign-off, to give again", ("signoff", NEW): "Sign-off, not yet given",
}


@dataclass
class ToReview:
    """One review to give: of what, how it stands, why, and who asks for it."""

    asset: str
    kind: str
    scope: str
    state: str = NEW
    why: Optional[str] = None
    #: The labels of the rules of the policy that ask for it, and the role they name
    rules: list[str] = field(default_factory=list)
    role: Optional[str] = None
    #: The reviews that are out of date, or that do not approve, the newest first
    earlier: list[Mapping[str, Any]] = field(default_factory=list)

    @property
    def group(self) -> str:
        if self.state == REFUSED:
            return "Not approved"
        return GROUPS["signoff" if self.scope == "text" and self.kind != "claim" else self.scope, self.state]

    def to_type(self, root: str, there: str = "") -> str:
        """The line that records it."""
        from chartbook.audit import _here
        from chartbook.missing import _quoted

        words = ["chartbook", "review", "add", _here(self.asset, root), "--scope", self.scope, "--verdict", "approved"]
        return " ".join(_quoted(word) for word in [*words, *(["--set", f"role={self.role}"] if self.role else [])]) + there


def role_asked(rule: Mapping[str, Any]) -> Optional[str]:
    """The role that a rule's ``match`` names: the first, of several."""
    role = (rule.get("match") or {}).get("role")
    role = role[0] if isinstance(role, list) and role else role
    return role if isinstance(role, str) and role else None


def since(review: Mapping[str, Any], dated: bool = False) -> str:
    """What became of what a review was given for: ``since sam approved: it said “175,000” and says “142,000”``."""
    from chartbook.audit import _by_reviewer

    fields = _by_reviewer([review])[0].get("fields") or {}
    who = fields.get("reviewer") if isinstance(fields.get("reviewer"), str) and fields["reviewer"].strip() else "someone unnamed"
    on = f" ({str(fields.get('reviewed_at'))[:10]})" if dated and fields.get("reviewed_at") else ""
    why = re.sub(r" (changed|named) since", r" \1", str(review.get("why") or "it changed")).rstrip(".")
    return f"since {who} {'approved' if reviews_mod.approves(fields.get('verdict')) else 'reviewed it'}{on}: {why}"


def to_review(summaries: Iterable[Any], violations: Iterable[Any]) -> list[ToReview]:
    """The reviews to give, in the order to give them.

    :param summaries: How the reviews of each asset stand (:class:`chartbook.audit.AssetReviewSummary`).
    :param violations: What the policy finds; those of a rule for reviews are used.
    """
    from chartbook.audit import _by_reviewer, _counts_but_for_its_verdict, _format_review_tags, _guess_kind

    of_each = {of.asset_id: of for of in summaries}
    found: dict[tuple, ToReview] = {}

    def refused(item: ToReview, revs: Sequence[Mapping[str, Any]]) -> None:
        item.state, item.why, item.earlier = REFUSED, _format_review_tags(revs), list(revs)

    def again(item: ToReview, revs: Sequence[Mapping[str, Any]]) -> None:
        item.earlier = reviews_mod.newest_first(revs)
        item.state, item.why = AGAIN, since(item.earlier[0])

    for one in violations:
        rule = one.review_rule
        if rule is None:
            continue
        of, scope, role = of_each.get(one.asset), rule["scope"], role_asked(rule)
        key = (one.asset, scope, role)
        if key in found:
            found[key].rules.append(one.rule)
            continue
        item = found[key] = ToReview(one.asset, str(of.kind if of is not None else _guess_kind(one.asset)).lower(), scope, rules=[one.rule], role=role)
        if of is None:
            continue
        said = [r for r in _by_reviewer(of.current[scope]) if _counts_but_for_its_verdict(r, rule)]
        before = [r for r in of.stale[scope] if reviews_mod.match_review_rule({**r, "current": True}, rule)]
        if said:
            refused(item, said)
        elif before:
            again(item, before)
    # A rule that names no role is met by a review that another rule asks for in one
    for (asset, scope, role), item in list(found.items()):
        others = [key for key in found if key[:2] == (asset, scope) and key[2] is not None]
        if role is None and others:
            found[others[0]].rules += found.pop((asset, scope, role)).rules
    for of in of_each.values():
        for word in of.lapsed:
            scope = "method" if word == "numbers" else word  # the numbers, reviewed before 0.9.2, are the method's now
            there = [item for key, item in found.items() if key[:2] == (of.asset_id, scope)]
            if any(item.state != NEW for item in there):
                continue
            again(there[0] if there else found.setdefault((of.asset_id, scope, None), ToReview(of.asset_id, of.kind.lower(), scope)), of.stale[word])
        for word in of.not_approved:
            if not any(key[:2] == (of.asset_id, word) and item.state == REFUSED for key, item in found.items()):
                refused(found.setdefault((of.asset_id, word, REFUSED), ToReview(of.asset_id, of.kind.lower(), word)), [
                    r for r in _by_reviewer(of.current[word]) if not reviews_mod.approves((r.get("fields") or {}).get("verdict"))
                ])
    order = {**{title: at for at, title in enumerate(GROUPS.values())}, "Not approved": len(GROUPS)}
    place = {asset: at for at, asset in enumerate(of_each)}
    return sorted(found.values(), key=lambda item: (order[item.group], place.get(item.asset, len(place)), item.asset))


def holding(summaries: Iterable[Any], todo: Sequence[ToReview]) -> str:
    """How many reviews hold and approve: ``20 methods, 56 texts``; empty where none does."""
    left = {(item.asset, item.scope) for item in todo}
    held = [word for of in summaries for word, revs in of.current.items() if revs and word not in of.not_approved and (of.asset_id, word) not in left]
    counts = [(held.count("method"), "method", ""), (held.count("text"), "text", ""), (held.count("numbers"), "set of numbers", "sets of numbers")]
    return ", ".join(_say.count(number, what, many) for number, what, many in counts if number)


def lines(root: str, summaries: Sequence[Any], todo: Sequence[ToReview]) -> list:
    """The list as ``chartbook review ls`` prints it, each line with how far the rest of a folded one is set in."""
    from chartbook.audit import _here

    holds = holding(summaries, todo)
    asked = [item for item in todo if item.state != REFUSED]
    if not todo:
        return [(f"Nothing to review: {holds.replace(', ', ' and ')} hold{'s' if re.fullmatch('1 [a-z]+', holds) else ''}." if holds else "Nothing to review.", 0)]
    said: list = [(f"{root}: {f'{len(asked):,} to review' if asked else 'nothing to review'}", None)]
    for title in dict.fromkeys(item.group for item in todo):
        these = [item for item in todo if item.group == title]
        said.append((f"{title}: {len(these):,}", 0))
        widest = max(len(_here(item.asset, root)) for item in these[:10])
        rows = [
            f"  {'·' if item.state == NEW else '!'} {_here(item.asset, root).ljust(widest)}   {'; '.join(filter(None, (item.why, f'as {item.role}' if item.role else None)))}".rstrip()
            for item in these
        ]
        said += [(row, widest + 7) for row in _say.first(rows)]
    if holds:
        said.append((f"Holding: {holds}.", 0))
    return said


def of_a_project(project_dir: Path) -> tuple:
    """What :func:`chartbook.audit.reviews_of` gives, and the list of what is left to review."""
    from chartbook import audit

    root, summaries, problems, violations = audit.reviews_of(project_dir)
    return root, summaries, problems, to_review(summaries, violations)
