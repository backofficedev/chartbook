"""What is left to review in a project, and in what order: what ``chartbook review ls`` lists and ``chartbook review add`` walks through.

To do is a review that is out of date with none current in its place, and
what a rule of ``[policy]`` asks for and lacks. What nobody reviewed and no
rule asks for is not to do. Two things are the author's to do first, so the
list has them and the walk does not: a typed number that is not the stored
one, and a text that a reviewer did not approve, until it is another. A method
that was not approved is offered again to who did not approve it: nothing says
here that it was mended where its code is not named, and nobody else takes
their word back.
"""

from __future__ import annotations

import contextlib
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping, Optional, Sequence

from chartbook import _say
from chartbook import reviews as reviews_mod

AGAIN, NEW, REFUSED, WRONG = "out of date", "none", "not approved", "number to type"
#: How the list is grouped, in its order: by what the review is of (`signoff` the text of a note or a file) and how it stands
GROUPS = {
    ("", WRONG): "Typed numbers that are not the stored ones",
    ("method", AGAIN): "Method, to review again", ("method", NEW): "Method, not yet reviewed",
    ("text", AGAIN): "Text, to read again", ("text", NEW): "Text, not yet read",
    ("signoff", AGAIN): "Sign-off, to give again", ("signoff", NEW): "Sign-off, not yet given",
    ("", REFUSED): "Not approved, to change first",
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
    def waits(self) -> bool:
        """Whether the author has something to do before anyone can review it."""
        return self.state == WRONG or (self.state == REFUSED and self.scope == "text")

    def is_for(self, reviewer: str) -> bool:
        """Whether *reviewer* can review it now: a method that was not approved is for who said so, since each has a word of their own."""
        names = [str((one.get("fields") or {}).get("reviewer") or "").strip().casefold() for one in self.earlier]
        return not self.waits and (self.state != REFUSED or not all(names) or reviewer.strip().casefold() in names)

    @property
    def group(self) -> str:
        if self.state in (WRONG, REFUSED):
            return GROUPS["", self.state]
        return GROUPS["signoff" if self.scope == "text" and self.kind != "claim" else self.scope, self.state]

    def to_type(self, root: str, there: str = "") -> str:
        """The line that records it; of a number to type, the one that says where it is, or that pins a dependency's text once it is mended there."""
        from chartbook.audit import _here
        from chartbook.missing import _quoted

        if self.state == WRONG:
            whose = _here(self.asset, root).rpartition(":")[0]
            return f"chartbook lock inputs --update {_quoted(whose)}{there}" if whose else f"chartbook run --check{there}"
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
    found = "approved" if reviews_mod.approves(fields.get("verdict")) else "rejected it" if is_a_rejection(fields.get("verdict")) else "reviewed it"
    return f"since {who} {found}{on}: {why}"


def _reviewer(review: Mapping[str, Any]) -> str:
    name = (review.get("fields") or {}).get("reviewer")
    return name if isinstance(name, str) and name.strip() else "someone unnamed"


def is_a_rejection(verdict: Any) -> bool:
    return " ".join(str(verdict or "").split()).casefold() in ("rejected", "reject")


def _not_approved_said(revs: Sequence[Mapping[str, Any]]) -> str:
    """Who did not approve, in what words, and why: ``sam rejected it: “May is a preliminary figure”``."""
    said = []
    for review in revs:
        fields = review.get("fields") or {}
        verdict = " ".join(str(fields.get("verdict") or "").split())
        found = "rejected it" if is_a_rejection(verdict) else f"says “{_say.printable(verdict)}”" if verdict else "gave no verdict"
        why = next((fields[key] for key in ("notes", "note", "reason", "comment") if isinstance(fields.get(key), str) and fields[key].strip()), "")
        said.append(f"{_reviewer(review)} {found}" + (f": “{_short(why, 200)}”" if why else ""))
    return "; ".join(said)


def _who_refused(these: Sequence[ToReview]) -> str:
    return _say.a_few(dict.fromkeys(_reviewer(one) for item in these for one in item.earlier))


def _role_in(revs: Sequence[Mapping[str, Any]]) -> Optional[str]:
    """The role that the newest of *revs* was given in: another review takes its place only in the same one."""
    role = (revs[0].get("fields") or {}).get("role") if revs else None
    return role if isinstance(role, str) and role else None


def _approved_otherwise(revs: Sequence[Mapping[str, Any]], rule: Mapping[str, Any]) -> Optional[str]:
    """That a review approves and is not the one a rule asks for, since it names no role, or does not say it was a person's: ``approved by lee, not as lead``."""
    role, match = role_asked(rule), rule.get("match") or {}
    for review in revs:
        fields = review.get("fields") or {}
        if not reviews_mod.approves(fields.get("verdict")):
            continue
        if role and not fields.get("role"):
            return f"approved by {_reviewer(review)}, not as {role}"
        if match.get("reviewer_type") == "human" and fields.get("reviewer_type") != "human" and fields.get("role") == role:
            if not fields.get("reviewer_type"):  # as a review from before 0.9.2, which a person may have given
                return f"approved by {_reviewer(review)}, in a review that does not say it was by a person: one typed at a terminal says it"
            return f"approved by {_reviewer(review)}, not by a person"
    return None


def to_review(summaries: Iterable[Any], violations: Iterable[Any]) -> list[ToReview]:
    """The reviews to give, in the order to give them.

    :param summaries: How the reviews of each asset stand (:class:`chartbook.audit.AssetReviewSummary`).
    :param violations: What the policy finds; those of a rule for reviews are used.
    """
    from chartbook import reviewed
    from chartbook.audit import _by_reviewer, _counts_but_for_its_verdict, _guess_kind, _stale_pipeline_said

    violations = [one for one in violations if one.review_rule is not None]
    of_each = {of.asset_id: of for of in summaries}
    found: dict[tuple, ToReview] = {}

    def refused(item: ToReview, revs: Sequence[Mapping[str, Any]]) -> None:
        item.state, item.earlier = REFUSED, [r for r in revs if not reviews_mod.approves((r.get("fields") or {}).get("verdict"))] or list(revs)
        item.why = _not_approved_said(item.earlier)

    def again(item: ToReview, revs: Sequence[Mapping[str, Any]]) -> None:
        item.earlier = reviews_mod.newest_first(revs)
        item.state, item.why = AGAIN, since(item.earlier[0])

    for one in violations:
        rule = one.review_rule
        of, scope, role = of_each.get(one.asset), rule["scope"], role_asked(rule)
        key = (one.asset, scope, role)
        if key in found:
            found[key].rules.append(one.rule)
            continue
        item = found[key] = ToReview(one.asset, str(of.kind if of is not None else _guess_kind(one.asset)).lower(), scope, rules=[one.rule], role=role)
        if of is None:
            continue
        said = [r for r in _by_reviewer(of.current[scope]) if _counts_but_for_its_verdict(r, rule)]
        before = [r for r in of.stale[scope] if reviews_mod.match_review_rule({**r, "current": True}, rule) or _counts_but_for_its_verdict({**r, "current": True}, rule)]
        if said:
            refused(item, said)
        elif before:
            again(item, before)
        else:
            whole = [r for r in of.stale_pipeline if reviews_mod.match_review_rule({**r, "current": True}, rule)]
            item.why = _approved_otherwise(_by_reviewer(of.current[scope]), rule) or next(iter(_stale_pipeline_said(whole[:1])), None)
    # A rule that names no role is met by a review that another rule asks for in one
    for (asset, scope, role), item in list(found.items()):
        others = [key for key in found if key[:2] == (asset, scope) and key[2] is not None]
        if role is None and others:
            found[others[0]].rules += found.pop((asset, scope, role)).rules
    for of in of_each.values():
        for word in of.lapsed:
            scope = "method" if word == "numbers" else word  # the numbers, reviewed before 0.9.2, are the method's now
            if scope not in reviews_mod.scopes_of(of.kind.lower()):
                continue  # an old review of a note's definition: history, which no review can take the place of
            there = [item for key, item in found.items() if key[:2] == (of.asset_id, scope)]
            if any(item.state != NEW for item in there):
                continue
            role = _role_in(reviews_mod.newest_first(of.stale[word]))
            again(there[0] if there else found.setdefault((of.asset_id, scope, role), ToReview(of.asset_id, of.kind.lower(), scope, role=role)), of.stale[word])
        for word in of.not_approved:
            if not any(key[:2] == (of.asset_id, word) and item.state == REFUSED for key, item in found.items()):
                said = [r for r in _by_reviewer(of.current[word]) if not reviews_mod.approves((r.get("fields") or {}).get("verdict"))]
                refused(found.setdefault((of.asset_id, word, REFUSED), ToReview(of.asset_id, of.kind.lower(), word, role=_role_in(said))), said)
        if of.not_as_stored:  # nobody can review the text before its number is typed again
            for key in [key for key in found if key[:2] == (of.asset_id, "text")]:
                del found[key]
            found[of.asset_id, "text", WRONG] = ToReview(of.asset_id, of.kind.lower(), "text", state=WRONG, why=reviewed.not_as_stored_said(of.not_as_stored))
    order = {title: at for at, title in enumerate(GROUPS.values())}
    place = {asset: at for at, asset in enumerate(of_each)}
    return sorted(found.values(), key=lambda item: (order[item.group], place.get(item.asset, len(place)), item.asset))


def holding(summaries: Iterable[Any], todo: Sequence[ToReview]) -> str:
    """How many reviews hold and approve: ``20 methods, 56 texts``; empty where none does."""
    left = {(item.asset, item.scope) for item in todo}
    held = [word for of in summaries for word, revs in of.current.items() if revs and word not in of.not_approved and (of.asset_id, word) not in left]
    counts = [(held.count("method"), "method", ""), (held.count("text"), "text", ""), (held.count("numbers"), "set of numbers", "sets of numbers")]
    return ", ".join(_say.count(number, what, many) for number, what, many in counts if number)


def lines(root: str, summaries: Sequence[Any], todo: Sequence[ToReview], there: str = "") -> list:
    """The list as ``chartbook review ls`` prints it, each line with how far the rest of a folded one is set in."""
    from chartbook.audit import _here

    holds = holding(summaries, todo)
    if not todo:
        return [(f"Nothing to review: {holds.replace(', ', ' and ')} hold{'s' if re.fullmatch('1 [a-z]+', holds) else ''}." if holds else "Nothing to review.", 0)]
    states = [item.state for item in todo]
    wrong = sum(len(of.not_as_stored) for of in summaries)
    counts = [(wrong, _say.count(wrong, "number") + " to type again"), (len([one for one in states if one not in (WRONG, REFUSED)]), "to review"), (states.count(REFUSED), "to change")]
    said: list = [(f"{root}: " + ", ".join(what if what[0].isdigit() else f"{number:,} {what}" for number, what in counts if number), None)]
    for title in dict.fromkeys(item.group for item in todo):
        these = [item for item in todo if item.group == title]
        said.append((f"{title}: {len(these):,}", 0))
        widest = max(len(_here(item.asset, root)) for item in these[:11])
        rows = [
            f"  {'·' if item.state == NEW else '!'} {_here(item.asset, root).ljust(widest)}   "
            + "; ".join(filter(None, (item.why, f"as {item.role}" if item.role and not (item.why or "").endswith(f"not as {item.role}") else None)))
            for item in these
        ]
        said += [(row.rstrip(), widest + 7) for row in _say.first(rows)]
        if these[0].state == WRONG:
            first = "Type each again, and then the text can be reviewed. To see where they are:"
            said += [(f"  {line}", None if line.startswith("  ") else 2) for line in _typed_again_said(these, root, there, first)]
        if these[0].state == REFUSED:
            mended = [item for item in these if not item.waits]
            if len(mended) < len(these):
                said.append(("  Whoever writes it changes it, and then it is reviewed again.", 2))
            if mended:
                said.append((f"  Once {'the method is' if len(mended) == 1 else 'a method is'} changed, {_who_refused(mended)} {'reviews it' if len(mended) == 1 else 'review theirs'} again:", 2))
                said += [(f"    {item.to_type(root, there)}", None) for item in mended[:3]]
    if holds:
        said.append((f"Holding: {holds}.", 0))
    return said


def _typed_again_said(these: Sequence[ToReview], root: str, there: str, own_first: str) -> list[str]:
    """What comes of numbers that are not the stored ones: *own_first* and where the project's own are, and that a dependency types its own."""
    from chartbook.audit import _here

    theirs: dict[str, ToReview] = {}
    for item in these:
        theirs.setdefault(_here(item.asset, root).rpartition(":")[0], item)
    own = theirs.pop("", None)
    said = [own_first, f"  {own.to_type(root, there)}"] if own else []
    for whose, item in theirs.items():
        said += [f"Once {whose} has typed its own again, pin that:", f"  {item.to_type(root, there)}"]
    return said


def waiting_said(todo: Sequence[ToReview], root: str, there: str = "") -> list[str]:
    """What the walk leaves out, a line for each thing it waits for, with what to type: a role that nobody said they have, and a number to type again."""
    from chartbook.missing import _quoted

    roles: dict[str, int] = {}
    for item in todo:
        if item.role and not item.waits:
            roles[item.role] = roles.get(item.role, 0) + 1
    said = []
    if roles:
        said.append(f"Left for a role: {', '.join(f'{count:,} as {role}' for role, count in roles.items())}. If that is you:")
        said += [f"  chartbook review add --set {_quoted(f'role={role}')}{there}" for role in roles]
    refused = [item for item in todo if item.state == REFUSED and not item.waits and not item.role]
    if refused:
        said.append(f"Left for {_who_refused(refused)}, who did not approve {'it' if len(refused) == 1 else 'them'}: {_say.count(len(refused), 'method')}.")
    wrong = [item for item in todo if item.state == WRONG]
    if wrong:
        said.append(f"Left until {'its number is' if len(wrong) == 1 else 'their numbers are'} typed again: {_say.count(len(wrong), 'text')}.")
        where = _typed_again_said(wrong, root, there, "To see where:")
        if where[0] == "To see where:":
            said[-1] += f" {where.pop(0)}"
        said += where
    return said


def to_begin(root: str, summaries: Sequence[Any], there: str = "") -> list:
    """What is said where nothing is reviewed and no rule asks for a review: the line that records the first, of a claim's text where there is a claim."""
    first = next((of for of in summaries if of.kind == "Claim"), summaries[0])
    return [
        (f"{root}: nothing is reviewed, and no rule asks for a review. To begin with one:", 0),
        (f"  {ToReview(first.asset_id, first.kind.lower(), reviews_mod.scopes_of(first.kind.lower())[-1]).to_type(root, there)}", None),
    ]


def of_a_project(project_dir: Path) -> tuple:
    """What :func:`chartbook.audit.reviews_of` gives, and the list of what is left to review."""
    from chartbook import audit

    root, summaries, problems, violations = audit.reviews_of(project_dir)
    return root, summaries, problems, to_review(summaries, violations)


# One of them, as a reviewer is shown it ------------------------------------------------------------------------------


_CALLED = {"docs": "Write-up", "key_cols": "Key", "key_col": "Key", "date_col": "Date column", "verified_by": "Tests"}


def _short(value: Any, longest: int = 300) -> str:
    """A part of a definition in one line, each number that it leaves out as its key (:func:`chartbook.reviewed.with_keys`)."""
    from chartbook.reviewed import with_keys

    if isinstance(value, Mapping):
        value = ", ".join(f"{key}: {_short(one, 80)}" for key, one in value.items())
    elif isinstance(value, (list, tuple)):
        value = ", ".join(_short(one, 80) for one in value)
    said = " ".join(with_keys(str(value)).split())
    return said if len(said) <= longest else f"{said[:longest].rstrip()}…"


def shown(item: ToReview, root: str, what: Any, summaries: Mapping[str, Any], base: Path) -> list[str]:
    """What a reviewer is shown of *item* before a verdict is asked for: what is written, or how it is made, and what changed since.

    :param what: Its record, its definition and its files of code (:func:`chartbook.reviews.what_is_reviewed`).
    :param summaries: How the reviews of each asset stand, by its ID.
    :param base: The project's folder.
    """
    from chartbook import reviewed, units
    from chartbook.audit import _by_reviewer, _here
    from chartbook.indexdiff import _leaves
    from chartbook.missing import _quoted

    record, definition, files = what
    if item.kind == "claim" and "body" not in record:  # a pin has the hash of its text: the text is in the version pinned
        from chartbook import claims

        with contextlib.suppress(Exception):  # not at hand: what the pin has of it is shown
            pinned = claims.load(item.asset, project_dir=base)
            record = {**record, "body": pinned.body, "values": pinned.values_for_index()}
    said: list[str] = []
    body = record.get("body")
    if isinstance(body, str):  # of a claim's method too: what it is that is made so
        said += body.strip().splitlines()
        values = record.get("values")
        for name, leaf in _leaves(dict(values)).items() if isinstance(values, Mapping) else ():
            leaf = leaf if isinstance(leaf, Mapping) else {"value": leaf}
            number = leaf.get("value", leaf.get("values"))
            number = f"{number:,}" if isinstance(number, int) and not isinstance(number, bool) else _short(units.as_stored(number), 80)
            said.append(f"{name} = {number} {leaf.get('unit') or ''}".rstrip())
    if item.scope == "text" and reviews_mod.kind_in(item.asset) in ("claim", "note"):
        from chartbook import check

        unchecked = check.not_compared(base, item.asset.removeprefix(f"{root}:"))
        if unchecked:  # a text shown with no word of it reads as one whose numbers are right
            said.append(f"{_say.count(len(unchecked), 'number')} in it could not be checked: {unchecked[0]}")
    if item.scope == "text" and isinstance(body, str):
        pass
    elif item.scope == "text":
        where = record.get("location") if isinstance(record.get("location"), Mapping) else {}
        said.append(f"To read: {where.get('path') or _here(item.asset, root)}")
    elif definition is None:
        said.append(f"To read it: chartbook get-docs {_quoted(item.asset)}")
    else:
        method = {name: one for name, one in (reviewed.method_in(definition, record) or {}).items() if name not in ("kind", "depends_on", "data_format")}
        said += [f"{_CALLED.get(name, name.replace('_', ' ').capitalize())}: {_short(one)}" for name, one in method.items() if one not in (None, "", [], {})]
    if item.state == REFUSED:
        said.append(f"{item.why}.")
    elif item.earlier:
        since_then = since(item.earlier[0], dated=True)
        said.append(f"{since_then[:1].upper()}{since_then[1:]}.")
    if item.scope == "method" and definition is not None:
        then = item.earlier[0].get(reviewed.CODE) if item.earlier else None
        changed = {name for name in files if isinstance(then, Mapping) and then.get(name) != files[name]}
        if files:
            said.append("Code: " + _say.a_few([f"{name}{' (changed)' if name in changed else ''}" for name in files], 6))
    diff = reviews_mod.see_the_change(item.earlier[0], files, base, record) if item.earlier and item.state != REFUSED else None
    said += [diff] if diff else []
    made_from = []
    for ref in record.get("inputs") or ():
        of = summaries.get(str(ref))
        by = [r["fields"] for r in _by_reviewer(of.current["method"]) if reviews_mod.approves(r["fields"].get("verdict"))] if of is not None else []
        names = _say.a_few([str(fields.get("reviewer") or "someone unnamed") for fields in by])
        made_from.append(_here(str(ref), root) + (f" (method reviewed by {names})" if by else ""))
    if made_from:
        said.append(f"Made from {_say.a_few(made_from, 6)}.")
    return said
