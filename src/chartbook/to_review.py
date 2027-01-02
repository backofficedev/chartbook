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

from chartbook import _say, jsonfile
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
    #: The reviews that hold, of who has said what they have to say already: each reviewer's latest. And those of them that a rule counts
    given: list[Mapping[str, Any]] = field(default_factory=list)
    counted: list[Mapping[str, Any]] = field(default_factory=list)
    #: What each of those rules asks of the review that meets it, its ``match``
    asks: list[Mapping[str, Any]] = field(default_factory=list)

    def by_a_program(self) -> Optional[tuple[str, ...]]:
        """What a program says of itself in the line that records it (:data:`NAME_YOURSELF`), and what else the rules ask a review to say; None where no review of a program meets them: one asks for a person, or for somebody by name."""
        said: dict[str, Any] = {"reviewer": "NAME", "reviewer_type": "ai"}
        for match in self.asks:
            for key, wanted in match.items():
                options = wanted if isinstance(wanted, list) else [wanted]
                if key == "role":
                    continue  # in the line already (to_type)
                if key == "verdict" and "approved" in options:
                    continue
                if key in ("reviewer", "verdict"):
                    return None
                if key == "reviewer_type":
                    options = [one for one in options if isinstance(one, str) and one.strip().casefold() != "human"]
                if said.get(key) in options:
                    continue
                if not options or not isinstance(options[0], (str, int, float)) or (key in said and key != "reviewer_type"):
                    return None
                said[key] = options[0]
        return tuple(word for key, one in said.items() for word in (("--set", f"{key}={one}") if isinstance(one, str) else ("--set-toml", f"{key}={jsonfile.dumps(one)}")))

    def asks_for(self) -> str:
        """Whose review the rules ask for, where no program can give it."""
        names = [one for match in self.asks for one in ([match["reviewer"]] if isinstance(match.get("reviewer"), str) else match.get("reviewer") or ())]
        return f"the rule asks for a review by {_say.a_few([_say.printable(str(one)) for one in names])}" if names else "the rule asks for a person's review, which is typed at a terminal"

    @property
    def waits(self) -> bool:
        """Whether the author has something to do before anyone can review it."""
        return self.state == WRONG or (self.state == REFUSED and self.scope == "text")

    def is_for(self, fields: Mapping[str, Any]) -> bool:
        """Whether who reviews with these *fields* can review it now: a method that was not approved is for who said so, since each has a word of their own, and what one has approved already waits for somebody else."""
        names = [reviews_mod.reviewer_of(one.get("fields")) for one in self.earlier]
        return not self.waits and not self.approved_by(fields) and (self.state != REFUSED or None in names or reviews_mod.reviewer_of(fields) in names)

    def approved_by(self, fields: Mapping[str, Any]) -> bool:
        """Whether who reviews with these *fields* approved it as it is now: a rule counts that, or the review would be the one that is written already."""
        who = reviews_mod.reviewer_of(fields)
        if who is None or self.state == REFUSED:
            return False
        if any((reviews_mod.reviewer_of(one.get("fields")) or ("",))[0] == who[0] for one in self.counted):  # min_count counts a name once
            return True
        typed = {**({"role": self.role} if self.role else {}), **{key: value for key, value in fields.items() if key not in ("reviewer", "verdict", "reviewed_at")}}
        return any(
            reviews_mod.reviewer_of(said := one.get("fields") or {}) == who and reviews_mod.approves(said.get("verdict")) and typed.items() <= said.items()
            for one in self.given
        )

    @property
    def group(self) -> str:
        if self.state in (WRONG, REFUSED):
            return GROUPS["", self.state]
        return GROUPS["signoff" if self.scope == "text" and self.kind != "claim" else self.scope, self.state]

    def to_type(self, root: str, there: str = "", who: Sequence[str] = ()) -> str:
        """The line that records it, with *who* as what it says of the reviewer; of a number to type, the one that says where it is, or that pins a dependency's text once it is mended there."""
        from chartbook.audit import _here
        from chartbook.missing import _quoted

        if self.state == WRONG:
            whose = _here(self.asset, root).rpartition(":")[0]
            return f"chartbook lock inputs --update {_quoted(whose)}{there}" if whose else f"chartbook run --check{there}"
        words = ["chartbook", "review", "add", _here(self.asset, root), "--scope", self.scope, "--verdict", "approved"]
        return " ".join(_quoted(word) for word in [*words, *(["--set", f"role={self.role}"] if self.role else []), *who]) + there


#: What a line to type has for who reviews, where it is read by a program: one that names nobody is refused away from a terminal
NAME_YOURSELF = ("--set", "reviewer=NAME", "--set", "reviewer_type=ai")


def role_asked(rule: Mapping[str, Any]) -> Optional[str]:
    """The role that a rule's ``match`` names: the first, of several."""
    role = (rule.get("match") or {}).get("role")
    role = role[0] if isinstance(role, list) and role else role
    return role if isinstance(role, str) and role else None


def since(review: Mapping[str, Any], dated: bool = False) -> str:
    """What became of what a review was given for: ``since sam approved: it said “175,000” and says “142,000”``."""
    fields = review.get("fields") or {}
    on = f" ({str(fields.get('reviewed_at'))[:10]})" if dated and fields.get("reviewed_at") else ""
    why = re.sub(r" (changed|named) since", r" \1", str(review.get("why") or "it changed")).rstrip(".")
    found = "approved" if reviews_mod.approves(fields.get("verdict")) else "rejected it" if is_a_rejection(fields.get("verdict")) else "reviewed it"
    return f"since {_reviewer(review)} {found}{on}: {why}"


def _reviewer(review: Mapping[str, Any]) -> str:
    return reviews_mod.named(review.get("fields"))


def is_a_rejection(verdict: Any) -> bool:
    return " ".join(str(verdict or "").split()).casefold() in ("rejected", "reject")


def _is_to_change_first(review: Mapping[str, Any]) -> bool:
    """Whether what a review did not approve is changed before anyone looks again: a rejection, or any such word of a person. A program's other words (``needs a person``) leave it to be reviewed."""
    fields = review.get("fields") or {}
    return is_a_rejection(fields.get("verdict")) or reviews_mod.is_a_persons(fields)


def _not_approved_said(revs: Sequence[Mapping[str, Any]]) -> str:
    """Who did not approve, in what words, and why: ``sam rejected it: “May is a preliminary figure”``."""
    said = []
    for review in revs:
        fields = review.get("fields") or {}
        verdict = " ".join(str(fields.get("verdict") or "").split())
        found = "rejected it" if is_a_rejection(verdict) else f"says “{_say.printable(verdict)}”" if verdict else "gave no verdict"
        why = reviews_mod.reason_of(fields)
        said.append(f"{_reviewer(review)} {found}" + (f": “{_short(why, 200)}”" if why else ""))
    return "; ".join(said)


def _whose_is_it(refused: Sequence[Mapping[str, Any]], revs: Sequence[Mapping[str, Any]]) -> str:
    """What ends it where a review that does not say who gave it, a program or a person, refuses what a program of that name has approved.

    ``chartbook review add`` of ChartBook 0.9.1 asked for no ``reviewer_type``.
    Such a review is taken for a person's, whose word no program takes back:
    only who knows that it was the program can say so, in the file.
    """
    for review in refused:
        fields = review.get("fields") or {}
        who = reviews_mod.reviewer_of(fields)
        if who is None or fields.get("reviewer_type"):
            continue
        for other in revs:
            said = other.get("fields") or {}
            if reviews_mod.reviewer_of(said) == (who[0], False) and reviews_mod.approves(said.get("verdict")):
                return (
                    f". {reviews_mod.named(said)} approved it, and the earlier review does not say that it was a program's. "
                    f"If it was, write reviewer_type = {jsonfile.dumps(str(said['reviewer_type']), ensure_ascii=False)} in it, in {_say.printable(str(review.get('source_path') or 'its file').removeprefix('./'))}"
                )
    return ""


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
    from chartbook.audit import _by_reviewer, _counts_but_for_its_verdict, _guess_kind, _reviewer_of, _stale_pipeline_said

    violations = [one for one in violations if one.review_rule is not None]
    of_each = {of.asset_id: of for of in summaries}
    found: dict[tuple, ToReview] = {}

    def refused(item: ToReview, revs: Sequence[Mapping[str, Any]], among: Sequence[Mapping[str, Any]]) -> None:
        item.state, item.earlier = REFUSED, [r for r in revs if not reviews_mod.approves((r.get("fields") or {}).get("verdict"))] or list(revs)
        item.why = _not_approved_said(item.earlier) + _whose_is_it(item.earlier, among)

    def again(item: ToReview, revs: Sequence[Mapping[str, Any]]) -> None:
        item.earlier = reviews_mod.newest_first(revs)
        item.state, item.why = AGAIN, since(item.earlier[0])

    for one in violations:
        rule = one.review_rule
        of, scope, role = of_each.get(one.asset), rule["scope"], role_asked(rule)
        key = (one.asset, scope, role)
        now = _by_reviewer(of.current[scope]) if of is not None else []
        counted = [r for r in now if reviews_mod.match_review_rule(r, rule)]
        if key in found:
            found[key].rules.append(one.rule)
            found[key].asks.append(rule.get("match") or {})
            found[key].counted = [r for r in found[key].counted if r in counted]  # of each rule that is not met
            continue
        item = found[key] = ToReview(one.asset, str(of.kind if of is not None else _guess_kind(one.asset)).lower(), scope, rules=[one.rule], role=role, given=now, counted=counted, asks=[rule.get("match") or {}])
        if of is None:
            continue
        said = [r for r in now if _counts_but_for_its_verdict(r, rule)]
        since_said = {_reviewer_of(r) for r in now}  # what they said before is not what the list waits for
        before = [r for r in of.stale[scope] if _reviewer_of(r) not in since_said and (reviews_mod.match_review_rule({**r, "current": True}, rule) or _counts_but_for_its_verdict({**r, "current": True}, rule))]
        if said:
            refused(item, said, now)
        elif before:
            again(item, before)
        else:
            whole = [r for r in of.stale_pipeline if reviews_mod.match_review_rule({**r, "current": True}, rule)]
            by = f"approved by {_say.a_few([_reviewer(r) for r in counted])}, and the rule asks for {int(rule.get('min_count', 1))}" if counted else None
            item.why = by or _approved_otherwise(now, rule) or next(iter(_stale_pipeline_said(whole[:1])), None)
    # A rule that names no role is met by a review that another rule asks for in one
    for (asset, scope, role), item in list(found.items()):
        others = [key for key in found if key[:2] == (asset, scope) and key[2] is not None]
        if role is None and others:
            without = found.pop((asset, scope, role))
            found[others[0]].rules += without.rules
            found[others[0]].asks += without.asks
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
            there = {key: item for key, item in found.items() if key[:2] == (of.asset_id, word)}
            said = [r for r in _by_reviewer(of.current[word]) if not reviews_mod.approves((r.get("fields") or {}).get("verdict"))]
            if there and not any(item.state == REFUSED for item in there.values()) and not any(_is_to_change_first(r) for r in said):
                for item in there.values():  # it is to be reviewed all the same, and who does is told the word of who looked
                    item.why = "; ".join(filter(None, (item.why, _not_approved_said(said))))
                continue
            kept = next((item for item in there.values() if item.state == REFUSED), None)
            if kept is None:
                refused(kept := ToReview(of.asset_id, of.kind.lower(), word, role=_role_in(said)), said, of.current[word])
            # One line for it, where it was asked for in two roles too: what was rejected is changed first
            kept.rules = list(dict.fromkeys([*kept.rules, *(rule for item in there.values() for rule in item.rules)]))
            kept.asks = [*kept.asks, *(match for item in there.values() if item is not kept for match in item.asks)]
            for key in there:
                del found[key]
            found[of.asset_id, word, kept.role] = kept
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


def lines(root: str, summaries: Sequence[Any], todo: Sequence[ToReview], there: str = "", who: Sequence[str] = ()) -> list:
    """The list as ``chartbook review ls`` prints it, each line with how far the rest of a folded one is set in; *who* as :meth:`ToReview.to_type` takes it."""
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
        said.append((f"{title}: " + (f"{wrong:,} in {_say.count(len(these), 'text')}" if these[0].state == WRONG and wrong != len(these) else f"{len(these):,}"), 0))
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
                said += [(f"    {item.to_type(root, there, who and (item.by_a_program() or ()))}", None) for item in mended[:3]]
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


def waiting_said(todo: Sequence[ToReview], root: str, there: str, reviewer: Mapping[str, Any]) -> list[str]:
    """What the walk of *reviewer*, by the fields of their reviews, leaves out: a line for each thing it waits for, with what to type.

    Somebody else, who rejected it or has yet to approve it too; a role that
    nobody said they have; and a number to type again.
    """
    from chartbook.audit import _here
    from chartbook.missing import _quoted

    roles: dict[str, int] = {}
    for item in todo:
        if item.role and item.is_for(reviewer):
            roles[item.role] = roles.get(item.role, 0) + 1
    said = []
    if roles:
        said.append(f"Left for a role: {', '.join(f'{count:,} as {role}' for role, count in roles.items())}. If that is you:")
        said += [f"  chartbook review add --set {_quoted(f'role={role}')}{there}" for role in roles]
    yours = [item for item in todo if item.approved_by(reviewer)]
    if yours:
        said.append(f"{len(yours):,} that you approved already wait{'s' if len(yours) == 1 else ''} for someone else: {_say.a_few([_here(item.asset, root) for item in yours])}.")
    refused = [item for item in todo if item.state == REFUSED and not item.waits and not item.is_for(reviewer)]
    said += _say.first([f"{_here(item.asset, root)}: {item.why}, and it waits for {_who_refused([item])}." for item in refused], 3)
    wrong = [item for item in todo if item.state == WRONG]
    if wrong:
        said.append(f"Left until {'its number is' if len(wrong) == 1 else 'their numbers are'} typed again: {_say.count(len(wrong), 'text')}.")
        where = _typed_again_said(wrong, root, there, "To see where:")
        if where[0] == "To see where:":
            said[-1] += f" {where.pop(0)}"
        said += where
    return said


def to_begin(root: str, summaries: Sequence[Any], there: str = "", who: Sequence[str] = ()) -> list:
    """What is said where nothing is reviewed and no rule asks for a review: the line that records the first, of a claim's text where there is a claim."""
    first = next((of for of in summaries if of.kind == "Claim"), summaries[0])
    return [
        (f"{root}: nothing is reviewed, and no rule asks for a review. To begin with one:", 0),
        (f"  {ToReview(first.asset_id, first.kind.lower(), reviews_mod.scopes_of(first.kind.lower())[-1]).to_type(root, there, who)}", None),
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
        method = {name: one for name, one in (reviewed.method_in(definition) or {}).items() if name not in ("kind", "depends_on", "data_format")}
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
