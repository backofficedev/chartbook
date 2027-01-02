"""Append-only, hash-bound, free-form ``[[review]]`` logs across all ChartBook assets.

Implements Sections 2 and 6 of ``docs_src/design/reviews-and-audit.md``:

- Reviews live in separate git-committed TOML files outside any asset's hashed
  bytes (default ``./reviews/*.toml``, customizable via ``[project] reviews``).
- ChartBook Core validates only ``asset``, ``target_hash`` and ``scope``:
  ``"method"``, how a thing is made, or ``"text"``, what is written
  (:data:`SCOPES`). Every other key is 100% free-form TOML, preserved
  verbatim in ``index.json`` and sanitized before rendering.
- A review recorded before 0.9.2 says ``"definition"``, read as ``method``,
  or ``"value"``, or nothing (:func:`word_of`). Each holds by the rule it was
  recorded under.
- Every review gets a deterministic, single-colon ID:
  ``<pipeline_id>:review/<16-hex>``.
"""

from __future__ import annotations

import contextlib
import dataclasses
import datetime as _dt
import hashlib
import json
import math
import re
import uuid
import warnings
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Collection, Iterable, Mapping, Optional, Sequence, Union

import tomlkit

from chartbook import jsonfile, looking, reviewed, tomlfile
from chartbook.hashing import escapes
from chartbook.refs import KIND_TABLES, AssetRef, parse_asset_ref
from chartbook.replacing import rewrite_when_let
from chartbook.snapshot import safe_relative

#: Default directory scanned for ``*.toml`` review files when ``[project] reviews`` is omitted.
DEFAULT_REVIEWS_DIR = "reviews"

#: What a review file may say as its ``scope``: the two words, and the two that ChartBook wrote before 0.9.2
REVIEW_SCOPES = ("method", "text", "definition", "value")
#: The first ChartBook that reads ``method`` and ``text``
SINCE = "0.9.2"
#: And the first that reads a chart written as text, and a claim's `shown_by`
SINCE_TEXT_CHARTS = "0.9.3"

#: The scope of a review of a whole dependency at one commit (``pipeline`` and ``commit`` in the file).
PIPELINE_SCOPE = "pipeline"

#: Fields validated by ChartBook Core (cannot be overridden via ``--set`` in ``review add``).
RESERVED_REVIEW_KEYS = frozenset({"asset", "target_hash", "scope", "pipeline", "commit", "snapshot", "spec_hash", "definition_hash", "scores_hash", *reviewed.KEPT_KEYS})

_FULL_COMMIT_RE = re.compile(r"^[0-9a-f]{40}\Z")

#: Hash format expected in ``target_hash`` (e.g. ``sha256:<64-hex>``).
_HASH_RE = re.compile(r"^[a-z][a-z0-9_-]*:[0-9a-f]{8,128}\Z")


@dataclass(frozen=True)
class ReviewEntry:
    """One validated ``[[review]]`` entry from a git-committed TOML file."""

    id: str
    pipeline: str
    asset: str
    raw_asset: str
    target_hash: str
    scope: str
    source_path: str
    fields: dict[str, Any] = field(default_factory=dict)
    current: bool = False
    status: str = "unmatched"
    #: Read from a dependency's own review files ([policy.dependencies] reviews = "adopt")
    adopted: bool = False
    #: A value review's record of the definition it saw, so that a new definition of the same
    #: data (a unit changed) makes it stale too (``spec_hash`` in its file; 0.6 wrote ``definition_hash``)
    spec_hash: Optional[str] = None
    #: A model's scores when it was reviewed: their hash (:func:`scores_hash`), and the scores where they are few
    scores_hash: Optional[str] = None
    scores: Optional[dict] = None
    #: What it was given for, as its file keeps it (:mod:`chartbook.reviewed`): the numbers, the rows, or the definition
    kept: dict[str, Any] = field(default_factory=dict)
    #: Why a review that is not current is not: what was what when it was given, where that is known
    why: Optional[str] = None
    #: Set by :func:`add_review` where the file held this review already, as its reviewer's newest: nothing was written
    already: bool = False
    #: And what the manifest's ``requires_chartbook`` was raised to for it, or was to be (:class:`chartbook.lock.Floor`)
    raised: Any = None

    def to_record(self) -> dict[str, Any]:
        """Serialize as a ``chartbook/v1`` ``Review`` index record."""
        record = {
            "kind": "Review",
            "version": "chartbook/v1",
            "id": self.id,
            "pipeline": self.pipeline,
            "asset": self.asset,
            "target_hash": self.target_hash,
            "scope": self.scope,
            "current": self.current,
            "status": self.status,
            "source_path": self.source_path,
            "fields": dict(self.fields),
        }
        if self.adopted:
            record["adopted"] = True
        if self.spec_hash:
            record["spec_hash"] = self.spec_hash
        if self.scores_hash:
            record["scores_hash"] = self.scores_hash
        if self.scores is not None:
            record["scores"] = dict(self.scores)
        record.update(self.kept)
        if self.why:
            record["why"] = self.why
        return record


def utc_now_iso() -> str:
    """Current UTC timestamp in RFC 3339 format with trailing ``Z``."""
    return _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")


def _normalize_datetime(value: _dt.datetime) -> str:
    """*value* in UTC, with a ``Z``; one that names no zone as it was written, since a ``Z`` would say what its writer did not."""
    zone = "" if value.tzinfo is None else "Z"
    said = value if value.tzinfo is None else value.astimezone(_dt.timezone.utc)
    if said.microsecond:
        return said.strftime("%Y-%m-%dT%H:%M:%S.%f").rstrip("0") + zone
    return said.strftime("%Y-%m-%dT%H:%M:%S") + zone


_LONG_AGO, _NOT_YET = (moment.replace(tzinfo=_dt.timezone.utc) for moment in (_dt.datetime.min, _dt.datetime.max))
_TIME_RE = re.compile(
    r"(\d{4})-(\d\d)-(\d\d)(?:[Tt ](\d\d):(\d\d)(?::(\d\d)(?:\.(\d+))?)?(?:\s*([Zz])|([+-])([01]\d|2[0-3]):?([0-5]\d))?)?", re.ASCII,
)
#: What an approval is said as, by the first words of a verdict. A site colours a verdict by the same (web/src/snapshotWords.ts)
_APPROVES = r"^(approved?|accept(ed)?|pass(ed)?|verified|confirmed|checked|replicated|reproduced|cleared|signed off|ok(ay)?|lgtm)( |$)"


_OBJECTS = (
    r"^(reject(ed)?|refus(e|ed)|fail(ed)?|disapproved?|denied|refuted|wrong|incorrect|not (approved|accepted|verified|cleared))( |$)"
    r"|^((minor |major |more |some )?(changes?|revisions?|corrections?|work)( (requested|required|needed))?|request(ed|s)? changes|needs .*|revise( .*)?"
    r"|approved with (changes|conditions|comments).*|conditional(ly)?.*|questioned|disputed|on hold)$"
)


#: What a verdict may say with a ``no`` or an ``error`` and still approve: that it asks for nothing and found nothing,
#: and the errors that are no mistakes (``within rounding error``, ``standard errors``). Read before the two below
_ASKS_NOTHING = (
    r"(^| )(with no|without|no)( any| further| more| other)?"
    r" (changes?|conditions?|comments?|revisions?|corrections?|reservations?|caveats?|exceptions?|objections?|issues?|problems?|concerns?|errors?|mistakes?"
    r"|discrepanc(y|ies)|differences?|mismatch(es)?|bugs?)(?= |$)"
    r"|(^| )(within (the |a )?(rounding|margin of)|standard) errors?(?= |$)"
)
#: After a word of approval, a word that negates it, wherever it stands: in the verdict or in a comment behind a
#: colon, a dash or a comma, or in brackets. A site reads a verdict by the same (web/src/snapshotWords.ts), and
#: web/test/verdict_cases.json holds both to one table of cases
_NEGATES = (
    r"(^| )(not|no|never|none|nothing|nor|neither|without|wrong(ly)?|incorrect(ly)?|false|untrue|invalid|inaccurate|mistaken|mistakes?"
    r"|fail(ed|s|ing|ure)?|reject(ed|s|ion)?|refus(e|ed|al)|denied|disapproved?|refuted|errors?|bugs?|broken|flawed|bad|doubt(s|ful)?"
    r"|unsure|unclear|unverified|problems?|issues?|concerns?|mismatch(es|ed)?|discrepanc(y|ies)|inconsistent|differs?|missing"
    r"|withdrawn|revoked|retracted|cannot|\S+n't|cant|dont|doesnt|didnt|isnt|wasnt|wont|arent|couldnt|shouldnt|wouldnt)( |$)"
)
#: And what qualifies it: the changes, conditions or reservations it comes with, in any of the words for them
_QUALIFIES = (
    r"(^| )(with (\S+ ){0,2}(changes?|conditions?|comments?|revisions?|corrections?|reservations?|caveats?|exceptions?)"
    r"|but|pending|subject to|conditional(ly)?|provisional(ly)?|tentative(ly)?|preliminar(y|ily)|in principle|in part|partly|partially|mostly|largely"
    r"|(changes?|conditions?|comments?|revisions?|corrections?) (are |is )?(requested|required|needed)|revise|to be (revised|corrected|fixed|changed)"
    r"|if|once|until|unless|when|provided|providing|assuming|as long as|except|apart from|other than|however|though|although|for now|so far"
    r"|needs?|must|should|please|fix|todo)( |$)"
)


#: What sets a comment off in a verdict (a hyphen does with a space before and after it), and what is a space in it: written
#: out, since what a pattern's ``\\s`` takes is not the same in Python and in a browser
_MARKS = r"[ _]-+ |[–—:;,.!()\[\]{}\"“”/|]"
_BLANKS = r"[\s\u001c-\u001f\u0085\ufeff]"


def _parts(verdict: Any) -> str:
    """A verdict as its words are read, in small letters with one space between them, and ``|`` where a mark sets a comment off; a question mark is a word of its own."""
    if not isinstance(verdict, str):
        return ""
    said = re.sub(_BLANKS, " ", verdict.lower().replace("’", "'").replace("?", " ? "))
    return re.sub(r"[ _-]+", " ", re.sub(_MARKS, " | ", said)).strip(" ")


def _words(verdict: Any) -> str:
    """A verdict as its words are read: small letters, and one space for ``_``, blanks and the marks that set a comment off (``: - , . ! ( )``); a question mark is a word of its own."""
    return re.sub(r"[ |]+", " ", _parts(verdict)).strip(" ")


def taken_back_by(verdict: Any) -> Optional[str]:
    """The words of *verdict* that take back the approval it begins with; None where it begins with none, or nothing does.

    ``in principle`` of ``approved in principle``, ``wrong`` of ``checked and
    wrong``, ``not`` of ``approved - not the footnote``, and ``?`` of
    ``approved?``. What says that nothing is asked (``with no changes``,
    ``no comments``) takes nothing back, where it is said in one breath:
    ``Verified: no. Errors in table 2`` says no.
    """
    said = _words(verdict)
    if re.match(_APPROVES, said) is None:
        return None
    if "?" in said:
        return "?"
    rest = re.sub(r"[ |]+", " ", re.sub(_ASKS_NOTHING, "", _parts(verdict)))
    found = [m for m in (re.search(_NEGATES, rest), re.search(_QUALIFIES, rest)) if m]
    return min(found, key=lambda m: m.start()).group(2) if found else None


def objects(verdict: Any) -> bool:
    """Whether *verdict* is a word known for a refusal or for changes asked for: read where a verdict stands under another name (:func:`misspelled`)."""
    return re.match(_OBJECTS, _words(verdict)) is not None or taken_back_by(verdict) is not None


def approves(verdict: Any) -> bool:
    """Whether *verdict*, the reviewer's own word, is one that is known for an approval.

    It begins with a word of approval, and nothing in it negates or
    qualifies that (:func:`taken_back_by`): ``approved``, ``Approved: all
    good``, ``approved (second pass)``. ``approved in principle``, ``checked
    and wrong``, ``accepted with changes`` and ``Approved: but fix the unit``
    are none. In doubt, it is none.
    """
    return re.match(_APPROVES, _words(verdict)) is not None and taken_back_by(verdict) is None


def _time_said(review: Mapping[str, Any]) -> tuple[_dt.datetime, _dt.datetime]:
    """The first and the last moment a review's ``reviewed_at`` may mean.

    A second, where it is a time in a zone; the hours that a day, or a
    time with no zone, may be anywhere on earth (UTC+14 to UTC-12); and any
    time at all where it says none that can be read.
    """
    said = (review.get("fields") or {}).get("reviewed_at")
    read = _TIME_RE.fullmatch(said.strip()) if isinstance(said, str) else None
    if read is None:
        return _LONG_AGO, _NOT_YET
    year, month, day, hour, minute, second, fraction, utc, sign, hours, minutes = read.groups()
    try:
        first = _dt.datetime(
            int(year), int(month), int(day), int(hour or 0), int(minute or 0), int(second or 0),
            int((fraction or "0")[:6].ljust(6, "0")), tzinfo=_dt.timezone.utc,
        )
        lasts = _dt.timedelta(microseconds=1) if fraction else _dt.timedelta(seconds=1) if second else _dt.timedelta(minutes=1)
        last = first + (lasts if hour else _dt.timedelta(days=1)) - _dt.timedelta(microseconds=1)
        if utc:
            return first, last
        if sign:
            ahead = _dt.timedelta(hours=int(hours), minutes=int(minutes)) * (-1 if sign == "-" else 1)
            return first - ahead, last - ahead
        return first - _dt.timedelta(hours=14), last + _dt.timedelta(hours=12)
    except (OverflowError, ValueError):
        return _LONG_AGO, _NOT_YET


def no_date_said(reviewed_at: Any) -> Optional[str]:
    """What to say of a review's ``reviewed_at`` that is no date; None where it is one, a day or a day and a time, or there is none.

    TOML's own dates and times, or a text in their form (``2026-12-01``,
    ``2026-12-01T10:00:00Z``). ``yesterday`` told nobody when, and left which
    of a person's reviews is the last to a guess.
    """
    if reviewed_at is None or isinstance(reviewed_at, _dt.date):  # a datetime is a date too
        return None
    if isinstance(reviewed_at, str) and _time_said({"fields": {"reviewed_at": reviewed_at}}) != (_LONG_AGO, _NOT_YET):
        return None
    shown = jsonfile.dumps(normalize_review_value(reviewed_at), ensure_ascii=False)
    return f"reviewed_at = {shown} is no date. Write the day, 2026-12-01, or a time with its zone, 2026-12-01T10:00:00Z."


def when_said(revs: Sequence[Mapping[str, Any]]) -> list[_dt.datetime]:
    """When each of *revs*, records in the order of their files, was said; of two of one moment, the later in the list is the later.

    By ``reviewed_at``, whatever its zone. It may leave the moment open:
    none is given, or a day alone, or a time with no zone. A review file is
    only added to, so such a review is after the ones above it in its
    file and before the ones below, as far as their times allow. What is
    still open, against a review in another file, is settled against the
    approval: an approval counts from the first moment it may have been
    said, and any other word from the last.
    """
    files: dict[Any, list[int]] = {}
    for i, review in enumerate(revs):
        files.setdefault((review.get("pipeline"), review.get("source_path")), []).append(i)
    may_be = [_time_said(review) for review in revs]
    found = [first for first, _ in may_be]
    for places in files.values():
        above = _LONG_AGO
        for n, i in enumerate(places):
            first, last = may_be[i]
            if first <= above <= last:
                first = above
            if not approves((revs[i].get("fields") or {}).get("verdict")):
                first = min([last, *(may_be[j][1] for j in places[n + 1:] if may_be[j][1] >= first)])
            found[i] = first
            above = max(above, first)
    return found


def newest_first(revs: Sequence[Mapping[str, Any]]) -> list:
    """*revs*, records in the order of their files, the last said first (:func:`when_said`)."""
    return [revs[i] for i in reversed(_in_order(revs))]


def _in_order(revs: Sequence[Mapping[str, Any]]) -> list[int]:
    """The places of *revs*, the first said first (:func:`when_said`)."""
    at = when_said(revs)
    return sorted(range(len(revs)), key=lambda i: (at[i], i))


def normalize_review_value(value: Any, *, where: str = "review") -> Any:
    """Normalize a free-form TOML review value into strict JSON-compatible data (UTC ``Z`` datetimes)."""
    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError(f"{where}: non-finite float {value!r} is not allowed in a review.")
        return value
    if isinstance(value, _dt.datetime):
        return _normalize_datetime(value)
    if isinstance(value, _dt.date):
        return value.isoformat()
    if isinstance(value, _dt.time):
        return value.isoformat()
    if isinstance(value, (list, tuple)):
        return [normalize_review_value(item, where=where) for item in value]
    if isinstance(value, Mapping):
        return {
            str(k): normalize_review_value(v, where=f"{where}.{k}")
            for k, v in value.items()
        }
    return str(value)


def normalize_review_fields(raw_fields: Mapping[str, Any], *, where: str = "review") -> dict[str, Any]:
    """Normalize all free-form review keys verbatim, formatting datetimes as UTC ``Z``."""
    return {
        str(k): normalize_review_value(v, where=f"{where}.{k}")
        for k, v in raw_fields.items()
        if k not in RESERVED_REVIEW_KEYS
    }


def shown_on_sites(manifest: Mapping[str, Any]) -> bool:
    """Whether a site of *manifest*, a pipeline or a catalog, shows reviews: yes, unless its ``[project] show_reviews`` or the settings' ``[site] show_reviews`` says no."""
    from chartbook.config import get_site_show_reviews

    project = manifest.get("project")
    return not (isinstance(project, Mapping) and project.get("show_reviews") is False) and get_site_show_reviews()


def hide_from_site(index: dict, manifest: Mapping[str, Any]) -> dict:
    """*index*, less the reviews its site is not to show: they are in no page of it and not in its ``index.json``.

    All of them where the site shows none (:func:`shown_on_sites`). In a
    catalog, those a pipeline recorded, and those of its assets, where that
    pipeline says ``show_reviews = false``.
    """
    records = index.get("records", [])
    hidden = None if not shown_on_sites(manifest) else {
        r.get("id") for r in records if isinstance(r, dict) and r.get("kind") == "Pipeline" and r.get("show_reviews") is False
    }
    if hidden is None or hidden:
        def is_hidden(record: Any) -> bool:
            if not isinstance(record, dict) or record.get("kind") != "Review":
                return False
            asset = record.get("asset")
            return hidden is None or record.get("pipeline") in hidden or (
                isinstance(asset, str) and (asset in hidden or asset.rpartition(":")[0] in hidden)
            )

        for record in records:  # nor which reviews a policy still asks for
            if isinstance(record, dict) and (hidden is None or record.get("pipeline") in hidden):
                record.pop("review_rules_not_met", None)
        index["records"] = [record for record in records if not is_hidden(record)]
    return index


def discover_review_files(
    raw_manifest: Mapping[str, Any],
    base_dir: Union[str, Path],
    *,
    source: str = "chartbook.toml",
) -> list[Path]:
    """Return sorted absolute paths of review TOML files for a pipeline.

    - When ``[project] reviews`` is declared, expands those globs/paths safely
      via :func:`chartbook.manifest.expand_project_globs`.
    - When ``[project] reviews`` is omitted, discovers ``./reviews/*.toml``
      if that directory exists.
    """
    from chartbook.manifest import expand_project_globs

    base = Path(base_dir).resolve()
    project = raw_manifest.get("project") if isinstance(raw_manifest.get("project"), Mapping) else {}
    declared = project.get("_reviews_declared") if isinstance(project, Mapping) else None
    patterns = project.get("reviews") if isinstance(project, Mapping) else None
    if declared is True or (declared is None and patterns is not None):
        return expand_project_globs(patterns or [], base, field="reviews", source=source)

    default_dir = base / DEFAULT_REVIEWS_DIR
    if not default_dir.is_dir():
        return []
    if escapes(default_dir, base) is not None:
        return []
    found: list[Path] = []
    for candidate in sorted(default_dir.glob("*.toml"), key=lambda p: p.name):
        if not candidate.is_file():
            continue
        if escapes(candidate, base) is not None:
            raise ValueError(
                f"{source}: review file {candidate} escapes the pipeline directory {base}."
            )
        found.append(candidate.resolve())
    return found


#: Where reviews were read from before 0.7.0 (in development, never released): ``claims/reviews/*.toml``
OLD_REVIEWS_DIR = "claims/reviews"
#: The review files a dependency's commit from before 0.7.0 holds, read where it holds none in ``reviews/``
OLD_REVIEWS_GLOB = f"{OLD_REVIEWS_DIR}/*.toml"


def unread_old_reviews(raw_manifest: Mapping[str, Any], base_dir: Union[str, Path]) -> Optional[str]:
    """A warning when ``claims/reviews/`` holds review files this pipeline does not read; None when it does not.

    Reviews were read from ``./claims/reviews/`` before 0.7.0 and from
    ``./reviews/`` (or ``[project] reviews``) since. A file left in the
    old folder counts for nothing, silently: said, with how to move it.
    """
    base = Path(base_dir).resolve()
    old = base / OLD_REVIEWS_DIR
    if not old.is_dir() or escapes(old, base) is not None:
        return None
    holding = []
    for candidate in sorted(old.glob("*.toml"), key=lambda p: p.name):
        try:
            if candidate.is_file() and "review" in tomlfile.read(candidate):
                holding.append(candidate.resolve())
        except (OSError, ValueError):
            continue
    if not holding:
        return None
    try:
        read = {p.resolve() for p in discover_review_files(raw_manifest, base)}
    except ValueError:
        read = set()
    unread = [p for p in holding if p not in read]
    if not unread:
        return None
    names = ", ".join(p.relative_to(base).as_posix() for p in unread[:3]) + (f" and {len(unread) - 3} more" if len(unread) > 3 else "")
    return (
        f"{names}: {'a review file' if len(unread) == 1 else f'{len(unread)} review files'} in {OLD_REVIEWS_DIR}/, "
        f"which this pipeline does not read: reviews are read from ./{DEFAULT_REVIEWS_DIR}/*.toml (or [project] reviews). "
        f"Make the folder {DEFAULT_REVIEWS_DIR}/ if there is none, and move {'it' if len(unread) == 1 else 'them'} there."
    )


def canonical_asset_id(
    asset_ref_text: str,
    pipeline_id: str,
    dependencies: Optional[Mapping[str, Any]] = None,
    *,
    where: str = "review",
    require_kind: bool = False,
) -> str:
    """Normalize a review's ``asset`` reference to canonical ``<pipeline>:<asset>`` form.

    A dependency's asset is named as ``chartbook.lock`` and the index name it:
    by the dependency's key in ``[dependencies]``, whether the reference gave
    that key or the dependency's pipeline ID.
    """
    if not isinstance(asset_ref_text, str) or not asset_ref_text.strip():
        raise ValueError(f"{where}: 'asset' must be a non-empty ChartBook asset reference.")
    try:
        ref = parse_asset_ref(asset_ref_text.strip(), require_kind=require_kind)
    except ValueError as err:
        raise ValueError(f"{where}: invalid asset reference {asset_ref_text!r}: {err}") from err
    if ref.part is not None:
        raise ValueError(
            f"{where}: review asset {asset_ref_text!r} must target a whole asset (no '#{ref.part}' part)."
        )
    if ref.rev is not None:
        raise ValueError(
            f"{where}: review asset {asset_ref_text!r} cannot include '@{ref.rev}'; bind hashes via 'target_hash'."
        )
    if ref.registry is not None:
        raise ValueError(f"{where}: review asset {asset_ref_text!r} cannot include a registry prefix.")

    if ref.is_local:
        owner = pipeline_id
    else:
        owner = ref.pipeline_id or ""
        deps = dependencies or {}
        if owner not in deps:
            for key, entry in deps.items():
                if isinstance(entry, Mapping) and entry.get("id") == owner:
                    owner = key
                    break
            else:
                # The dependency's name without its scope (rates for acme/rates), as derived_from takes it,
                # where only one dependency goes by it
                unscoped = [
                    key
                    for key, entry in deps.items()
                    if owner and owner in (key.rpartition("/")[2], str((entry.get("id") if isinstance(entry, Mapping) else None) or key).rpartition("/")[2])
                ]
                if len(unscoped) == 1:
                    owner = unscoped[0]

    if "/" in owner:
        scope_part, pipe_part = owner.split("/", 1)
    else:
        scope_part, pipe_part = None, owner

    canonical = AssetRef(
        registry=None,
        scope=scope_part,
        pipeline=pipe_part,
        kind=ref.kind,
        name=ref.name,
    )
    return str(canonical)


def deterministic_review_id(
    pipeline_id: str,
    source_path: str,
    asset_id: str,
    target_hash: str,
    scope: str,
    fields: Mapping[str, Any],
    seq: int = 0,
) -> str:
    """Compute single-colon deterministic ``Review.id``: ``<pipeline_id>:review/<16-hex>``."""
    payload = {
        "source_path": source_path,
        "asset": asset_id,
        "target_hash": target_hash,
        "scope": scope,
        "fields": fields,
        "seq": seq,
    }
    encoded = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=True).encode("utf-8")
    digest = hashlib.sha256(encoded).hexdigest()[:16]
    return f"{pipeline_id}:review/{digest}"


#: How many significant digits of a score are compared. A float holds 15 to 17, and the last few are what the
#: sum was added up in: ``0.1 + 0.2`` is ``0.30000000000000004``, and another machine's ``0.3``
SCORE_DIGITS = 12


def _without_noise(value: Any) -> Any:
    """*value* with each number that has a fraction at :data:`SCORE_DIGITS` significant digits, and each whole one as a whole number; in a list or a table too."""
    if isinstance(value, float) and math.isfinite(value):
        if not value.is_integer() and abs(value) < 10 ** (SCORE_DIGITS - 1):
            value = float(f"{value:.{SCORE_DIGITS}g}")
        return int(value) if value.is_integer() else value
    if isinstance(value, Mapping):
        return {str(name): _without_noise(item) for name, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_without_noise(item) for item in value]
    return value


def _score_said(value: Any) -> str:
    """One score as a text that is the same however its file writes it, and whatever binary noise it was computed with.

    ``0.50`` and ``0.5``, ``5120`` and ``5120.0``, ``NaN`` and ``NaN``; and
    ``0.3`` and ``0.30000000000000004``: a number with a fraction is read at
    :data:`SCORE_DIGITS` significant digits (:func:`_without_noise`). No
    digit of a whole number is dropped, however long it is, nor of a number
    whose whole part is that long; and a text is the text it is.
    """
    value = _without_noise(jsonfile.in_words(value))
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return repr(value)
    return json.dumps(value, sort_keys=True, default=str, allow_nan=True)  # for a hash, and its numbers are in words by now


def same_scores(then: Any, now: Any) -> bool:
    """Whether two sets of a model's scores are the same, by name and by value as :func:`scores_hash` reads them."""
    return isinstance(then, Mapping) and isinstance(now, Mapping) and scores_hash(then) == scores_hash(now)


def scores_hash(metrics: Optional[Mapping[str, Any]]) -> str:
    """The hash of a model's scores, by name and value and not by how the file has them; a model with none has the hash of none."""
    text = "\n".join(sorted(f"{json.dumps(str(name), allow_nan=True)}: {_score_said(value)}" for name, value in (metrics or {}).items()))
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


def _inline(scores: Mapping[str, Any]):
    table = tomlkit.inline_table()
    for name, value in scores.items():
        table.append(name, _inline(value) if isinstance(value, Mapping) else value)
    return table


def _scores_changed(then: Mapping[str, Any], now: Mapping[str, Any]) -> list[str]:
    """What differs between two sets of scores, a few words for each: ``rmse was 0.214 and is 0.198``."""
    from chartbook.identity import plain_line
    from chartbook.writers.values import cell_text

    def same(a: Any, b: Any) -> bool:
        # A catalog has a whole number past what a page's reader holds as text
        return _score_said(a) == _score_said(b) or (str(a) == str(b) and not isinstance(a, bool) and not isinstance(b, bool))

    return reviewed.changes(then, now, same, lambda value: plain_line(cell_text(jsonfile.in_words(value)), 40))


def _method_holds(review: Mapping[str, Any], target: Mapping[str, Any]) -> str:
    """Of how it is made: while the definition is the one reviewed (:func:`chartbook.reviewed.is_of_method`), and the code it names, if any. A refresh of the data is no change of it."""
    if not reviewed.names_of_definition(target) or _not_said_in(review, target):
        return "unbuilt"
    same_code = review.get(reviewed.CODE_HASH) == target.get(reviewed.CODE_HASH)
    is_of = reviewed.is_of_method if review.get("scope") == "method" else reviewed.is_of_definition
    return "fresh" if same_code and is_of(review.get("target_hash"), target) else "stale"


def _not_said_in(review: Mapping[str, Any], target: Mapping[str, Any]) -> bool:
    """Whether *review* is of the method of a claim or a table whose pin, from before 0.9.2, does not say it, and whose snapshot is not at hand: nothing is known to have changed.

    The record of a table of the project's own says it only where it is another than its ``spec_hash``.
    """
    unsaid = target.get("kind") == "Claim" or (target.get("kind") == "Table" and _is_of_a_pin(review))
    return unsaid and review.get("scope") == "method" and not target.get("method_hash") and not reviewed.is_of_definition(review.get("target_hash"), target)


def _text_holds(review: Mapping[str, Any], target: Mapping[str, Any]) -> str:
    """Of what is written: while it is as it was, each typed number too."""
    now, named = text_hash_of(target), review.get("target_hash")
    if not now:
        return "unbuilt"
    return "fresh" if now == named or (target.get("kind") != "Claim" and reviewed.is_of_content(named, target)) else "stale"


def text_hash_of(record: Mapping[str, Any]) -> Optional[str]:
    """The hash of what is written, which a review of a text names: a claim's text as it is typed (its pin has the hash, its record the text), and any other's file."""
    from chartbook import hashing

    if record.get("kind") != "Claim":
        found = record.get("content_hash")
    else:
        body = record.get("body")
        found = record.get("text_hash") or (hashing.text_hash(body) if isinstance(body, str) and body.strip() else None)
    return found if isinstance(found, str) and found else None


def note_the_same_text(record: Mapping[str, Any], named: Any, other_forms: Callable[[], Iterable[str]]) -> None:
    """Note on the *record* of a note or a file that *named*, which a review of it has, is the hash of the same text with its lines ended otherwise, where it is.

    Git writes a text with CRLF on Windows and with LF elsewhere, so one
    file has two hashes of its bytes. A review names the one with LF, or,
    where a ChartBook from before 0.9.2 recorded it there, the one with CRLF.

    :param other_forms: Gives the hashes of the file as a text (:func:`chartbook.hashing.path_as_text`). Not asked where the bytes are the ones reviewed.
    """
    if not isinstance(record, dict) or record.get("kind") not in ("Note", "File") or not record.get("content_hash") or reviewed.is_of_content(named, record):
        return
    with contextlib.suppress(OSError):
        if named in other_forms():
            record[reviewed.SAME_TEXT] = [*(record.get(reviewed.SAME_TEXT) or ()), named]


def _as_text_here(record: Mapping[str, Any]) -> tuple[str, ...]:
    """The hashes of the file of a note or a file of this project as a text, with LF first; empty where it is none, or is not here."""
    from chartbook import hashing

    location = record.get("location")
    path = location.get("resolved_path") if isinstance(location, Mapping) and record.get("kind") in ("Note", "File") else None
    with contextlib.suppress(OSError):
        return hashing.path_as_text(path) if isinstance(path, str) else ()
    return ()


def _value_holds(review: Mapping[str, Any], target: Mapping[str, Any]) -> str:
    """The rule of a review from before 0.9.2 that says ``value``: while the files and, where it names one, the definition are the ones reviewed. Of a model's scores :func:`judged` asks besides."""
    now = target.get("content_hash")
    status = "unbuilt" if not isinstance(now, str) or not now else "fresh" if reviewed.is_of_content(review.get("target_hash"), target) else "stale"
    seen = review.get("spec_hash") or review.get("definition_hash")
    return "stale" if status == "fresh" and seen and reviewed.names_of_definition(target) and not reviewed.is_of_definition(seen, target) else status


@dataclass(frozen=True)
class Scope:
    """One kind of review: its word, the kinds of asset it is of, whether ``chartbook review add`` offers it, and when a review of it holds."""

    word: str
    kinds: tuple[str, ...]
    #: ``fresh``, ``stale`` or ``unbuilt``, of a review's record and the record of what it is of
    holds: Callable[[Mapping[str, Any], Mapping[str, Any]], str]
    offered: bool = True


#: The kinds of review, in the order that every line, badge and list has them. A third is one entry here
SCOPES = (
    Scope("method", ("dataframe", "table", "chart", "model", "notebook", "claim"), _method_holds),
    Scope("text", ("claim", "note", "file"), _text_holds),
    # Of the data itself: what a review of a table, a dataframe, a chart or a model said before 0.9.2, unless it said `definition`
    Scope("numbers", ("dataframe", "table", "chart", "model", "notebook"), _value_holds, offered=False),
)
WORDS = tuple(scope.word for scope in SCOPES)


def scopes_of(kind: str) -> list[str]:
    """The kinds of review an asset of *kind* takes, by their words."""
    return [scope.word for scope in SCOPES if scope.offered and kind in scope.kinds]


def word_of(scope: Any, kind: str) -> str:
    """The kind of review that *scope*, as a file or a rule says it, is of an asset of *kind*: ``value``, or nothing, is of a claim's, a note's or a file's text, and of any other's numbers."""
    if scope in ("method", "definition"):
        return "method"
    return "text" if scope == "text" or kind in SCOPES[1].kinds else "numbers"


def kind_in(asset_id: Any) -> str:
    """The kind that an asset's ID names, in small letters: a dataframe's names none."""
    kind, slash, _ = str(asset_id or "").rpartition(":")[2].partition("/")
    return kind if slash else "dataframe"


def is_of(review: Mapping[str, Any]) -> str:
    """What the record of a review is of: one of :data:`WORDS`, or :data:`PIPELINE_SCOPE`."""
    return PIPELINE_SCOPE if review.get("scope") == PIPELINE_SCOPE else word_of(review.get("scope"), kind_in(review.get("asset")))


def called(word: str, kind: str) -> str:
    """What a line calls a kind of review of an asset of *kind*: a file's text, and what an old review of a chart is of, are its ``file``."""
    return "file" if word != "method" and kind in ("file", "chart", "notebook") else word


def see_the_change(review: Mapping[str, Any], files: Mapping[str, str], base: Path, target: Mapping[str, Any]) -> Optional[str]:
    """The ``git diff`` that shows what became of the code a review of a method read, or of the file of a note; None where the review names no commit.

    :param files: The files of code there are now, each with its hash.
    :param base: The project's folder, which the line names where it is typed in another.
    :param target: The record of what was reviewed.
    """
    seen, commit = review.get(reviewed.CODE), review.get(reviewed.COMMIT)
    if not isinstance(commit, str) or not re.fullmatch("[0-9a-f]{7,64}", commit):
        return None
    from chartbook.missing import _quoted
    from chartbook.run import in_its_folder

    if isinstance(seen, Mapping):
        changed = [name for name in seen if files.get(name) != seen[name]]
    else:
        changed = [path] if (path := _file_of(target)) else []
    there = in_its_folder(base).replace(" --project-dir", " -C", 1)
    return f"To see the change: git{there} diff {commit[:7]} -- {' '.join(map(_quoted, changed))}" if changed else None


def _file_of(record: Mapping[str, Any]) -> Optional[str]:
    """The file of a note or a file, by its path in the project; None of any other, and of one whose path is no such."""
    location = record.get("location")
    path = location.get("path") if isinstance(location, Mapping) and record.get("kind") in ("Note", "File") else None
    return safe_relative(path) if isinstance(path, str) else None


#: Why a review of a model with scores that was recorded before 0.9.0 is out of date, though the model's file is the one reviewed
NO_SCORES_RECORDED = "it was recorded before ChartBook 0.9.0, which keeps a model's scores with a review of it, and it has none"


#: And of a model of a dependency, whose pin in ``chartbook.lock`` had none before 0.9.2 where it is of a commit: the scores there are now were seen by nobody
NO_SCORES_IN_THE_PIN = "its pin had no scores when it was reviewed"


def judged(
    review: Mapping[str, Any], target: Optional[Mapping[str, Any]], definition: Optional[Mapping[str, Any]] = None, code: Optional[Mapping[str, str]] = None,
) -> dict[str, Any]:
    """Whether *review*, a record of one, still holds for *target*, the record of what it is of: ``current``, ``status`` and ``why``.

    Of one that is out of date, ``why`` says what changed since, by
    :func:`chartbook.reviewed.what_changed`, and ``named`` whether it names
    what was what, or only that something is another.

    It holds as its :class:`Scope` says. A review of a text holds, besides,
    while each number typed in it is the stored one
    (:data:`chartbook.reviewed.NOT_AS_STORED`): a sentence whose number is
    wrong by now is nobody's to call reviewed. A review of a model from before
    0.9.2 that says ``value`` holds, besides, while the model's scores are
    the ones it was given for (``scores_hash``), and ``why`` says which
    changed. One with no record of them, of a model that has scores, is
    from before 0.9.0: it is out of date. So is one of a dependency's model
    whose pin had no scores then: it says nothing of those there are.

    Its ``status`` is ``fresh``, ``stale``, ``unbuilt`` (there is nothing to
    compare with) or ``unmatched`` (there is no such asset).

    :param definition: The definition there is now, as a review of one
        covers it, where who asks has it.
    :param code: The files of code that *target* names now, each with its
        hash, where who asks has them.
    """
    scope, of_hash = review.get("scope") or "value", review.get("target_hash")
    holds = {"value": _value_holds}.get(scope) or next((one.holds for one in SCOPES if one.word == word_of(scope, "")), _value_holds)
    status = "unmatched" if target is None else holds(review, target)
    typed = target.get(reviewed.NOT_AS_STORED) if target is not None and scope not in ("method", "definition") else None
    if status == "fresh" and typed:  # the text is the one that was read, and a number in it is not the stored one now
        return {"current": False, "status": "stale", "why": reviewed.not_as_stored_said(typed), "named": True}
    current = status == "fresh"

    def says(status: str, why: Optional[str] = None) -> dict[str, Any]:
        named = why is not None
        if why is None and status == "stale" and target is not None:
            why, named = reviewed.what_changed(review, target, definition, code)
        return {"current": status == "fresh", "status": status, "why": why, "named": named}

    if scope != "value" or status not in ("fresh", "stale") or target is None or target.get("kind") != "Model":
        return says(status)
    now = target["metrics"] if isinstance(target.get("metrics"), Mapping) else {}
    scored = review.get("scores_hash")
    if not scored:
        return says("stale", NO_SCORES_RECORDED) if current and now else says(status)
    if scored == scores_hash(now):
        return says(status)
    then = review["scores"] if isinstance(review.get("scores"), Mapping) else None
    changed = _scores_changed(then, now) if then is not None and now else []
    few = "; ".join(changed[:3]) + (f"; and {len(changed) - 3} more" if len(changed) > 3 else "")
    if not now:
        why = "its scores are not there now"
    elif scored == scores_hash(None) and _is_of_a_pin(review):
        why = NO_SCORES_IN_THE_PIN if target.get("content_hash") == of_hash else f"the model changed since, and {NO_SCORES_IN_THE_PIN}"
    else:
        why = ("its scores changed since" if target.get("content_hash") == of_hash else "the model changed since, and its scores") + (f": {few}" if few else "")
    return says("stale", why)


def _is_of_a_pin(review: Mapping[str, Any]) -> bool:
    """Whether the pipeline that recorded *review* has its asset from a dependency, by ``chartbook.lock``."""
    asset, by = review.get("asset"), review.get("pipeline")
    return isinstance(asset, str) and isinstance(by, str) and bool(by) and not asset.startswith(f"{by}:")


def reviewer_of(fields: Any) -> Optional[tuple[str, bool]]:
    """Who gave a review, of its *fields*: the name, whatever its capitals and blanks, and whether a person's; None where it names nobody.

    The one rule of who is the same reviewer. A person and a program are two
    even with one name: what an agent records in a person's name takes the
    place of nothing that the person said. A review with no
    ``reviewer_type``, written by hand or by an older ChartBook, is a
    person's.
    """
    fields = fields if isinstance(fields, Mapping) else {}
    name = fields.get("reviewer")
    return (" ".join(name.split()).casefold(), is_a_persons(fields)) if isinstance(name, str) and name.strip() else None


def is_a_persons(fields: Mapping[str, Any]) -> bool:
    return type_shown(fields) is None


def type_shown(fields: Mapping[str, Any]) -> Optional[str]:
    """What is said beside a reviewer's name, so that no other word reads as a person's: the ``reviewer_type``, unless it is ``human`` or none is given."""
    said = " ".join(str(fields.get("reviewer_type") if fields.get("reviewer_type") is not None else "").split())
    return said if said and said.casefold() != "human" else None


def named(fields: Any) -> str:
    """A reviewer as a sentence names them: ``Ada``, or ``Ada (ai)`` of one that is no person."""
    fields = fields if isinstance(fields, Mapping) else {}
    name, other = fields.get("reviewer"), type_shown(fields)
    return (name if isinstance(name, str) and name.strip() else "someone unnamed") + (f" ({other})" if other else "")


def reason_of(fields: Mapping[str, Any]) -> str:
    """Why a reviewer found what they found, in their words; empty where the review does not say."""
    return next((fields[key] for key in ("notes", "note", "reason", "comment") if isinstance(fields.get(key), str) and fields[key].strip()), "")


def a_person_reviews_as(project_dir: Union[str, Path], name: str) -> bool:
    """Whether a review in this project's own files is a person's of that *name*; of a file that cannot be read, nothing is known here, and what records the review says so."""
    from chartbook.manifest import load_manifest

    base = Path(project_dir).resolve()
    asked = reviewer_of({"reviewer": name, "reviewer_type": "human"})
    files: Sequence[Path] = ()
    with contextlib.suppress(OSError, ValueError):
        files = discover_review_files(load_manifest(base), base)
    for review_file in files:
        with contextlib.suppress(OSError, ValueError):
            listed = _read_review_file(review_file).get("review")
            for item in listed if isinstance(listed, list) else ():
                if isinstance(item, Mapping) and isinstance(item.get("reviewer_type"), str) and reviewer_of(item) == asked:
                    return True
    return False


def definitions_named(
    reviews: Iterable[Any], records: Mapping[str, Mapping[str, Any]], taken: Any, store: Any, kept: Optional[dict] = None,
) -> dict[str, dict[str, Any]]:
    """The assets that a review names by a hash which their record does not have, each with both hashes of its definition, as *taken* holds it.

    A stored index has the ``spec_hash`` its ChartBook gave: before 0.9.0
    that of the definition as typed, and since then the one that leaves the
    checked numbers out. A review may name the other. Both are worked out
    from the snapshot's own files, for these alone: nothing is read where
    the record has the hash, nor for a review that keeps what it was given
    for, as those since 0.9.0 do, beside an index made since: the two name
    one hash, so another is another definition's.

    :param records: The asset records of the snapshot's index, by ID.
    :param kept: As :func:`chartbook.snapshot.stored_document` takes it.
    """
    from chartbook import snapshot

    asked = {}
    both_since = snapshot.hashes_words_alone(taken)
    for review in reviews:
        if not isinstance(review, Mapping) or review.get("kind") != "Review" or not isinstance(review.get("asset"), str):
            continue
        if both_since and reviewed.read(review):
            continue
        scope = review.get("scope") or "value"
        named = review.get("target_hash") if scope in ("method", "definition") else (review.get("spec_hash") or review.get("definition_hash")) if scope == "value" else None
        record = records.get(review["asset"])
        if named and record is not None and reviewed.names_of_definition(record) and not reviewed.is_of_definition(named, record):
            asked[review["asset"]] = record
    found = snapshot.rehashed_definitions(taken, store, asked, kept) if asked else {}
    return {asset: {**asked[asset], "spec_hash": now, reviewed.OTHER_HASH: typed} for asset, (now, typed) in found.items()}


#: How ChartBook 0.9.1 and earlier ended a ``why``, in an index that a snapshot holds: with a line to type, which is refused now
_ITS_LINE = re.compile(r"(: |, |\. The model's file has not changed; if its scores are the ones reviewed, )(record it again, `|its owner, .+?, records it again \(`).*", re.S)


def why_in_short(review: Mapping[str, Any]) -> Optional[str]:
    """Why a review is out of date, less the line to type that an index made before 0.9.2 has in it."""
    why = review.get("why")
    return _ITS_LINE.sub("", why) if isinstance(why, str) and why.startswith("it was recorded before ChartBook ") else why if isinstance(why, str) else None


def hold_to_the_numbers(
    manifest: Mapping[str, Any], base_dir: Union[str, Path], found: Sequence[ReviewEntry], records_by_id: Mapping[str, dict], *, own: bool = True, of_claims: Optional[list] = None,
) -> list[ReviewEntry]:
    """*found*, judged again where a number typed in the text that was reviewed is not the stored one.

    Nothing is read where no review is of a text, and no rule asks for one.

    :param own: Whether the numbers of this pipeline's own claims and notes
        are checked, and noted on their records: an index asks, once.
    :param of_claims: What :func:`chartbook.check.check_claims` has just found, where the caller has it.
    """
    from chartbook import check

    root = str((manifest.get("project") or {}).get("id") or "")
    of_texts = {one.asset for one in found if kind_in(one.asset) in ("claim", "note") and one.scope not in ("method", "definition", PIPELINE_SCOPE)}
    asked = any(word_of(rule.get("scope"), "claim") == "text" for rule in (manifest.get("policy") or {}).get("reviews") or () if isinstance(rule, Mapping))
    wrong: dict[str, list] = {}
    if own and (asked or any(asset.startswith(f"{root}:") for asset in of_texts)):
        wrong = check.typed_otherwise(manifest, base_dir, of_claims)
        for asset, numbers in wrong.items():
            if asset in records_by_id:
                records_by_id[asset][reviewed.NOT_AS_STORED] = numbers
    for asset in {one.asset for one in found if one.current and one.asset in of_texts and not one.asset.startswith(f"{root}:")}:
        wrong[asset] = check.typed_otherwise_where_pinned(base_dir, asset)
    return [_with_its_numbers(one, records_by_id.get(one.asset), wrong.get(one.asset)) for one in found]


def _with_its_numbers(entry: ReviewEntry, record: Optional[Mapping[str, Any]], numbers: Optional[list]) -> ReviewEntry:
    if not numbers or record is None or not entry.current:
        return entry
    now = judged(entry.to_record(), {**record, reviewed.NOT_AS_STORED: numbers})
    return dataclasses.replace(entry, current=now["current"], status=now["status"], why=now["why"])


def judged_again(review: Mapping[str, Any], target: Mapping[str, Any]) -> dict[str, Any]:
    """:func:`judged`, for the record of a review in an index: with the ``why`` it is to have now.

    Who read the review's file may have said more than its record alone
    can: which words of a definition changed. That is kept, unless what is
    read here names what changed.
    """
    now = judged(review, target)
    said = why_in_short(review)
    if now["status"] == "stale" and said and review.get("status") == "stale" and not now["named"]:
        now = {**now, "why": said}
    return now


def canonical_dependency_id(name: str, dependencies: Optional[Mapping[str, Any]]) -> Optional[str]:
    """The ID of the dependency *name* names, by its key or its ID (or its ID without the scope, where one matches); None if none."""
    deps = dependencies or {}
    if not isinstance(name, str) or not name.strip():
        return None
    name = name.strip()

    def id_of(key: str, entry: Any) -> str:
        if isinstance(entry, Mapping):
            return str(entry.get("id") or key)
        return key

    if name in deps:
        return id_of(name, deps[name])
    ids = [id_of(key, entry) for key, entry in deps.items()]
    if name in ids:
        return name
    unscoped = [i for i in ids if i.rpartition("/")[2] == name]
    return unscoped[0] if len(unscoped) == 1 else None


def with_pinned_ids(dependencies: Optional[Mapping[str, Any]], base_dir: Union[str, Path]) -> dict[str, Any]:
    """*dependencies* with each one's pipeline ID filled in where ``[dependencies]`` does not say it.

    A ``{ id = "acme/rates" }`` dependency says its ID; a ``{ path = "../rates" }``
    or a ``git`` one does not, and is named by it all the same
    (``acme/rates:claim/peak``, ``chartbook review add acme/rates``). The
    ID is the one ``chartbook.lock`` records it was pinned from, else the
    one its folder's ``chartbook.toml`` declares. The copy is for naming
    alone: nothing is resolved by it.
    """
    from chartbook import lock

    found: dict[str, Any] = {key: (dict(entry) if isinstance(entry, Mapping) else entry) for key, entry in (dependencies or {}).items()}
    lacking = [key for key, entry in found.items() if isinstance(entry, dict) and not entry.get("id")]
    if not lacking:
        return found
    pinned: dict[str, str] = {}
    try:
        locked = lock.read_lock(Path(base_dir))
    except (lock.LockError, OSError, ValueError):
        locked = None
    for entry in (locked.dependencies if locked is not None else ()):
        if isinstance(entry, Mapping) and isinstance(entry.get("id"), str) and isinstance(entry.get("pinned_from"), str):
            pinned[entry["id"]] = entry["pinned_from"]
    for key in lacking:
        entry = found[key]
        dep_id = pinned.get(key)
        if not dep_id and entry.get("_resolved_path"):
            try:
                project = tomlfile.read(Path(entry["_resolved_path"]) / "chartbook.toml").get("project")
                dep_id = project.get("id") if isinstance(project, Mapping) and isinstance(project.get("id"), str) else None
            except (OSError, ValueError):
                dep_id = None
        if dep_id and dep_id != key:
            entry["id"] = dep_id
    return found


def ids_of_a_dependency(entry: Any) -> list[str]:
    """The names a dependency goes by besides its key, as its entry says them: its pipeline ID first.

    *entry* is one of ``[dependencies]`` (:func:`with_pinned_ids` fills in
    the ID a ``path`` or ``git`` one does not say), or a dependency of an
    index record, which has the pipeline ID in ``pinned_from`` or in its
    location, and in ``key`` the key where its ``id`` is another.
    """
    if not isinstance(entry, Mapping):
        return []
    location = entry.get("location")
    named = (entry.get("id"), entry.get("pinned_from"), location.get("pipeline") if isinstance(location, Mapping) else None, entry.get("key"))
    return list(dict.fromkeys(name for name in named if isinstance(name, str) and name))


def as_the_lock_names_it(asset_id: str, dependencies: Optional[Mapping[str, Any]]) -> str:
    """*asset_id* with a dependency's pipeline ID put back as the name ``[dependencies]`` gives it.

    ``chartbook.lock`` and the index name a dependency's asset by its key in
    ``[dependencies]`` (``fred:claim/yields``); a review of the whole
    dependency, or one an index recorded, may name it by the dependency's
    pipeline ID (``finm/fred_public:claim/yields``). The two are the same.

    :param dependencies: Each dependency by its key (:func:`ids_of_a_dependency` reads its entry).
    """
    for key, entry in (dependencies or {}).items():
        for dep_id in ids_of_a_dependency(entry):
            if dep_id != key and (asset_id == dep_id or asset_id.startswith(f"{dep_id}:")):
                return key + asset_id[len(dep_id):]
    return asset_id


def pinned_commits(base_dir: Union[str, Path]) -> dict[str, str]:
    """The commit ``chartbook.lock`` pins each dependency at; empty with no lockfile.

    Each is found under every name it goes by: the name ``[dependencies]``
    gives it (the lock's ``id``), and the pipeline ID it was pinned from.
    """
    from chartbook import lock

    try:
        locked = lock.read_lock(Path(base_dir))
    except lock.LockError:
        return {}
    if locked is None:
        return {}
    found: dict[str, str] = {}
    for entry in locked.dependencies:
        commit = (entry.get("location") or {}).get("commit") if isinstance(entry, Mapping) else None
        if not (isinstance(commit, str) and commit):
            continue
        for name in (entry.get("id"), entry.get("pinned_from"), (entry.get("location") or {}).get("pipeline")):
            if isinstance(name, str) and name:
                found.setdefault(name, commit)
    return found


def pinned_snapshots(base_dir: Union[str, Path]) -> dict[str, str]:
    """The snapshot ``chartbook.lock`` pins each dependency at, where it is pinned from one, under every name it goes by."""
    from chartbook import lock

    try:
        locked = lock.read_lock(Path(base_dir))
    except lock.LockError:
        return {}
    if locked is None:
        return {}
    found: dict[str, str] = {}
    for entry in locked.dependencies:
        taken = entry.get("snapshot") if isinstance(entry, Mapping) else None
        if not (isinstance(taken, str) and taken):
            continue
        for name in (entry.get("id"), entry.get("pinned_from"), (entry.get("location") or {}).get("pipeline")):
            if isinstance(name, str) and name:
                found.setdefault(name, taken)
    return found


class _ReviewReader:
    """Turns the ``[[review]]`` tables of one pipeline's files into :class:`ReviewEntry` values."""

    def __init__(
        self,
        pipeline_id: str,
        dependencies: Mapping[str, Any],
        records_by_id: Optional[Mapping[str, Mapping[str, Any]]],
        commits: Optional[Mapping[str, str]] = None,
        commits_from: Optional[Path] = None,
        adopted: bool = False,
        definition_of: Optional[Callable[[str], Optional[dict]]] = None,
        code_of: Optional[Mapping[str, Mapping[str, str]]] = None,
    ) -> None:
        self.pipeline_id = pipeline_id
        self.dependencies = dependencies
        self.records_by_id = records_by_id
        #: The definition an asset of this pipeline has now, as a review of one covers it
        self._definition_of = definition_of
        #: And the files of code that one names, by its ID
        self._code_of = code_of or {}
        self._commits = commits
        self._commits_from = commits_from
        self._snapshots: Optional[Mapping[str, str]] = None
        self._asked = False  # whether the snapshots pinned were asked for what the lockfile does not say
        self.adopted = adopted

    @property
    def commits(self) -> Mapping[str, str]:
        if self._commits is None:
            self._commits = pinned_commits(self._commits_from) if self._commits_from is not None else {}
        return self._commits

    @property
    def snapshots(self) -> Mapping[str, str]:
        if self._snapshots is None:
            self._snapshots = pinned_snapshots(self._commits_from) if self._commits_from is not None else {}
        return self._snapshots

    def _record_of(self, asset_id: str, scope: str, target_hash: str) -> Optional[Mapping[str, Any]]:
        """What a review is of. A pin from before 0.9.2 does not say what a review of a method or a text names: its snapshot is asked, once for all."""
        records = self.records_by_id
        record = records.get(asset_id) if records is not None else None
        if record is None or scope not in WORDS or asset_id.startswith(f"{self.pipeline_id}:") or self._commits_from is None or self._asked or not isinstance(records, dict):
            return record
        if target_hash not in (reviewed.names_of_definition(record) if scope == "method" else (text_hash_of(record),)):
            from chartbook import lock

            self._asked = True
            records.update(lock.with_hashes_to_review(self._commits_from, records, list(records)))
        return records.get(asset_id)

    def entries(self, parsed: Mapping[str, Any], shown: str, rel_posix: str, source_path: str) -> list[ReviewEntry]:
        bad_top = sorted(k for k in parsed if k != "review")
        if bad_top:
            hint = " Use [[review]], not [[reviews]]." if "reviews" in bad_top else ""
            raise ValueError(
                f"{shown}: review files may only declare [[review]] entries; "
                f"found unexpected top-level {'key' if len(bad_top) == 1 else 'keys'}: {', '.join(bad_top)}.{hint}"
            )
        raw_list = parsed.get("review")
        if raw_list is None:
            return []
        if not isinstance(raw_list, list):
            raise ValueError(
                f"{shown}: 'review' must be an array of tables ([[review]]), "
                f"got {type(raw_list).__name__}."
            )
        from chartbook.config import stored_version_build

        found: list[ReviewEntry] = []
        seen_fingerprints: dict[str, int] = {}
        for idx, item in enumerate(raw_list):
            where = f"{shown}: review[{idx}]"
            if not isinstance(item, Mapping):
                raise ValueError(f"{where} must be a table.")
            if "pipeline" in item or "commit" in item:
                asset_id, raw_asset, target_hash, scope = self._of_a_pipeline(item, where)
            else:
                asset_id, raw_asset, target_hash, scope = self._of_an_asset(item, where)
            # The definition a value review saw: `spec_hash`, which 0.6 wrote as `definition_hash`
            seen_key = "spec_hash" if "spec_hash" in item else "definition_hash"
            definition_hash = item.get(seen_key)
            if definition_hash is not None:
                if scope != "value" or not isinstance(definition_hash, str) or not _HASH_RE.match(definition_hash.strip()):
                    raise ValueError(
                        f"{where}: '{seen_key}' goes on a value review only, as an algorithm-prefixed hash; got {definition_hash!r}."
                    )
                definition_hash = definition_hash.strip()
            # Its owner mends it; who reads a dependency's reviews, or builds a site of a snapshot, can change nothing
            undated = None if self.adopted or stored_version_build() else no_date_said(item.get("reviewed_at"))
            if undated:
                raise ValueError(f"{where}: {undated}")
            scored = item.get("scores_hash")
            if scored is not None and (scope != "value" or not isinstance(scored, str) or not _HASH_RE.match(scored.strip())):
                raise ValueError(f"{where}: 'scores_hash' goes on a value review of a model, as an algorithm-prefixed hash; got {scored!r}.")
            scored = scored.strip() if scored else None
            # Beside its hash, `scores` are the ones reviewed; with none, it is a field of the reviewer's own
            scores = item.get("scores") if scored and isinstance(item.get("scores"), Mapping) else None
            fields = normalize_review_fields({k: v for k, v in item.items() if k != "scores" or not scored}, where=where)
            kept = {key: normalize_review_value(held, where=f"{where}.{key}") for key, held in reviewed.read(item).items()}

            # Duplicate-within-file disambiguation (seq = 0, 1, ...) so identical entries never collide
            fp_key = json.dumps(
                {"source_path": rel_posix, "asset": asset_id, "target_hash": target_hash, "scope": scope, "fields": fields},
                sort_keys=True,
                ensure_ascii=False,
                separators=(",", ":"),
                allow_nan=True,
            )
            seq = seen_fingerprints.get(fp_key, 0)
            seen_fingerprints[fp_key] = seq + 1
            review_id = deterministic_review_id(
                pipeline_id=self.pipeline_id,
                source_path=rel_posix,
                asset_id=asset_id,
                target_hash=target_hash,
                scope=scope,
                fields=fields,
                seq=seq,
            )
            why = None
            if scope == PIPELINE_SCOPE:
                current, status, why = self._whole_dependency_state(asset_id, raw_asset, target_hash)
            else:
                target_record = self._record_of(asset_id, scope, target_hash)
                if target_record is not None and not self.adopted:
                    note_the_same_text(target_record, target_hash, lambda record=target_record: _as_text_here(record))
                found_now = judged(
                    {"asset": asset_id, "pipeline": self.pipeline_id, "scope": scope, "target_hash": target_hash, "spec_hash": definition_hash, "scores_hash": scored, "scores": scores, **kept},
                    target_record,
                    self._definition_of(asset_id) if self._definition_of is not None and reviewed.DEFINITION in kept else None,
                    self._code_of.get(asset_id),
                )
                current, status = found_now["current"], found_now["status"]
                if not current and status != "unbuilt" and "definition_hash" in item and "spec_hash" not in item:
                    # It says definition_hash: written before 0.7.0, which hashes claims and tables anew
                    why = "it was recorded before ChartBook 0.7.0, which hashes claims and tables anew, so no review from before it matches"
                elif status == "stale":
                    why = found_now["why"]
            found.append(
                ReviewEntry(
                    id=review_id,
                    pipeline=self.pipeline_id,
                    asset=asset_id,
                    raw_asset=raw_asset,
                    target_hash=target_hash,
                    scope=scope,
                    source_path=source_path,
                    fields=fields,
                    current=current,
                    status=status,
                    adopted=self.adopted,
                    spec_hash=definition_hash,
                    scores_hash=scored,
                    scores=None if scores is None else dict(scores),
                    kept=kept,
                    why=why,
                )
            )
        return found

    def _whole_dependency_state(self, asset_id: str, raw_asset: str, target_hash: str) -> tuple[bool, str, Optional[str]]:
        """Whether a review of a whole dependency is current, its status, and why it is not.

        Of a commit, and of the snapshot taken of it where the pin is one: a
        new snapshot of the same commit (data built again) is another version,
        so a review that names no snapshot vouches for none of a pin that is one.
        """
        from chartbook.missing import _quoted

        pinned = self.commits.get(asset_id)
        commit, _, taken = target_hash.partition(":")[2].partition("@")
        pinned_snapshot = self.snapshots.get(asset_id)
        if pinned is None:
            return False, "unmatched", "chartbook.lock pins no commit of this dependency."
        if pinned != commit:
            return False, "stale", f"the pin moved to commit {pinned[:12]} since the review (of {commit[:12]})."
        if pinned_snapshot and not taken:
            return False, "stale", (
                f"the review names no snapshot, and chartbook.lock pins snapshot {pinned_snapshot} of that commit; "
                f"a snapshot of the same commit is data built again. Record the review again with "
                f"`chartbook review add {_quoted(raw_asset)}`, which writes the snapshot."
            )
        if taken and pinned_snapshot != taken:
            return False, "stale", (
                "refreshed since review: chartbook.lock pins "
                + (f"snapshot {pinned_snapshot}" if pinned_snapshot else "no snapshot")
                + f" of the commit, the review is of snapshot {taken}."
            )
        return True, "fresh", None

    def _of_an_asset(self, item: Mapping[str, Any], where: str) -> tuple[str, str, str, str]:
        from chartbook.config import stored_version_build

        raw_asset = item.get("asset")
        require_kind = not (self.adopted or stored_version_build())
        asset_id = canonical_asset_id(
            raw_asset,
            self.pipeline_id,
            self.dependencies,
            where=where,
            require_kind=require_kind,
        )
        target_hash = item.get("target_hash")
        if not isinstance(target_hash, str) or not _HASH_RE.match(target_hash.strip()):
            raise ValueError(
                f"{where}: 'target_hash' must be an algorithm-prefixed hash "
                f'(e.g. "sha256:<hex>"), got {target_hash!r}.'
            )
        scope = item.get("scope", "value")
        if not isinstance(scope, str) or scope not in REVIEW_SCOPES:
            raise ValueError(f"{where}: 'scope' must be 'method' or 'text', got {scope!r}.")
        if scope in WORDS and scope not in scopes_of(kind_in(asset_id)) and require_kind:
            raise ValueError(f"{where}: {_takes_another(scope, raw_asset.strip(), kind_in(asset_id))}")
        return asset_id, raw_asset.strip(), target_hash.strip(), scope

    def _of_a_pipeline(self, item: Mapping[str, Any], where: str) -> tuple[str, str, str, str]:
        """A review of a whole dependency at one commit: ``pipeline`` and ``commit``, no ``asset``."""
        if "asset" in item or "target_hash" in item or "scope" in item:
            raise ValueError(
                f"{where}: a review of a whole dependency has `pipeline` and `commit`, and no "
                f"`asset`, `target_hash` or `scope`."
            )
        name = item.get("pipeline")
        dep_id = canonical_dependency_id(name, self.dependencies) if isinstance(name, str) else None
        if dep_id is None:
            raise ValueError(
                f"{where}: pipeline {name!r} is not one of this pipeline's [dependencies]; a review of a whole "
                f"pipeline is of a dependency, at the commit chartbook.lock pins."
            )
        commit = item.get("commit")
        if not isinstance(commit, str) or not _FULL_COMMIT_RE.match(commit.strip()):
            raise ValueError(f"{where}: 'commit' must be a full 40-character commit hash, got {commit!r}.")
        taken = item.get("snapshot")
        if taken is not None and not (isinstance(taken, str) and taken.strip() and "@" not in taken):
            raise ValueError(f"{where}: 'snapshot' must be the time of the pinned snapshot, as chartbook.lock writes it; got {taken!r}.")
        target = f"commit:{commit.strip()}" + (f"@{taken.strip()}" if taken else "")
        return as_the_lock_names_it(dep_id, self.dependencies), name.strip(), target, PIPELINE_SCOPE


#: The names of what a review says, ChartBook's own and those that its sites, its audit and its guides know
_KNOWN_KEYS = (*sorted(RESERVED_REVIEW_KEYS), "reviewer", "reviewer_type", "role", "verdict", "reviewed_at", "notes")
#: Fields of a reviewer's own that are near one of those
_OWN_KEYS = frozenset({"note", "scores", "score", "roles", "scoped", "commits", "assets", "pipelines"})
#: What a verdict is written under by someone who has not read that it is `verdict`
_FOR_A_VERDICT = ("status", "decision", "outcome", "result", "conclusion", "judgment", "judgement", "approval", "approved", "state")


def misspelled(fields: Mapping[str, Any]) -> list[str]:
    """What a review says under a name that nothing reads, and nearly has: one line for each, to go behind where the review is.

    Every other name is the reviewer's own to choose, and is shown as it is.
    """
    from chartbook.manifest import _nearly

    said = []
    for key in fields:
        meant = _nearly(key, _KNOWN_KEYS, fields) if key not in _OWN_KEYS else None
        if meant:
            said.append(f"{key!r} is not read by ChartBook. Did you mean {meant!r}?")
    if "verdict" not in fields and not any("'verdict'" in one for one in said):
        for key in _FOR_A_VERDICT:
            value = fields.get(key)
            if value is True or approves(value) or objects(value):
                shown = "true" if value is True else jsonfile.dumps(value, ensure_ascii=False)
                said.append(f"{key} = {shown} is not read as a verdict, and the review has none. Did you mean 'verdict'?")
                break
    return said


def load_reviews(
    manifest: Mapping[str, Any],
    base_dir: Union[str, Path],
    *,
    records_by_id: Optional[Mapping[str, Mapping[str, Any]]] = None,
    commits: Optional[Mapping[str, str]] = None,
    code_files: Optional[Mapping[str, str]] = None,
) -> list[ReviewEntry]:
    """Discover, validate, and evaluate all ``[[review]]`` entries for a pipeline.

    :param manifest: Loaded or raw pipeline manifest dict.
    :param base_dir: Pipeline root directory.
    :param records_by_id: Optional index record map (ID -> record) to compute
        ``current`` and ``status``.
    :param commits: The commit each dependency is pinned at, by ID, for the
        reviews of a whole dependency; read from ``chartbook.lock`` when not given.
    :param code_files: The files of code that its assets name, each with its hash (:mod:`chartbook.code`).
    :raises ValueError: On malformed TOML, disallowed top-level tables, or
        invalid Core fields (``asset``, ``target_hash``, ``scope``, or a whole
        dependency's ``pipeline`` and ``commit``).
    """
    from chartbook.config import stored_version_build

    base = Path(base_dir).resolve()
    project = manifest.get("project") if isinstance(manifest.get("project"), Mapping) else {}
    pipeline_id = str(project.get("id") or "")
    if not pipeline_id:
        from chartbook.identity import derive_pipeline_id

        pipeline_id = derive_pipeline_id(dict(project), base)
    dependencies = manifest.get("dependencies") if isinstance(manifest.get("dependencies"), Mapping) else {}
    dependencies = with_pinned_ids(dependencies, base)

    reader = _ReviewReader(
        pipeline_id, dependencies, records_by_id, commits=commits, commits_from=base,
        definition_of=lambda asset_id: _definition_now(manifest, pipeline_id, asset_id, base),
        code_of=_code_by_id(manifest, pipeline_id, code_files),
    )

    entries: list[ReviewEntry] = []
    for review_file in discover_review_files(manifest, base, source=str(base / "chartbook.toml")):
        rel_posix = review_file.relative_to(base).as_posix()
        parsed = _read_review_file(review_file)
        entries.extend(reader.entries(parsed, str(review_file), rel_posix, f"./{rel_posix}"))
        if not stored_version_build():  # its owner was told; who builds a site of the snapshot can change nothing
            for idx, item in enumerate(parsed.get("review") or ()):
                for said in misspelled(item):
                    warnings.warn(f"{rel_posix}: review[{idx}]: {said}", UserWarning, stacklevel=2)
    return entries


def _read_review_file(review_file: Path) -> dict[str, Any]:
    try:
        return tomlfile.read(review_file)
    except Exception as err:  # noqa: BLE001
        raise ValueError(f"{review_file}: could not parse review TOML: {err}") from err


def _code_by_id(manifest: Mapping[str, Any], pipeline_id: str, files: Optional[Mapping[str, str]]) -> dict[str, dict[str, str]]:
    """The files of code that each asset names, by its ID, of *files* that hold those of all (:func:`chartbook.code.of_each`)."""
    from chartbook import code

    return {str(parse_asset_ref(local).in_pipeline(pipeline_id)): those for local, those in code.of_each(manifest, files).items()} if files is not None else {}


def _declared(manifest: Mapping[str, Any], pipeline_id: str, asset_id: str) -> Optional[tuple[str, dict]]:
    """The kind and the ``chartbook.toml`` entry of an asset this pipeline declares; None of any other."""
    try:
        ref = parse_asset_ref(asset_id)  # a dataframe's ID names no kind
    except ValueError:
        return None
    section = manifest.get(KIND_TABLES[ref.kind])
    entry = section.get(ref.name) if ref.pipeline_id == pipeline_id and isinstance(section, Mapping) else None
    return (ref.kind, dict(entry)) if isinstance(entry, Mapping) else None


def _definition_now(manifest: Mapping[str, Any], pipeline_id: str, asset_id: str, base: Path) -> Optional[dict]:
    """The definition of an asset this pipeline declares, as a review of one covers it; None where it cannot be read."""
    from chartbook import hashing

    declared = _declared(manifest, pipeline_id, asset_id)
    if declared is None:
        return None
    return hashing.definition_now(declared[0], declared[1], base, name=parse_asset_ref(asset_id).name, manifest=manifest)


class NotRead(str):
    """What to say of a dependency whose own reviews could not be read, as :func:`adopted_reviews` lists it."""

    #: The dependency, by its name here, where what holds its reviews is only not on this computer; else empty
    not_here: str = ""


class _NotHereError(LookupError):
    """What holds the reviews of a dependency is not on this computer: with what gets it."""


def adopted_reviews(
    base_dir: Union[str, Path],
    records_by_id: Mapping[str, Mapping[str, Any]],
    *,
    git_cache=None,
    store=None,
) -> tuple[list[ReviewEntry], list[NotRead]]:
    """The reviews each dependency commits of its own assets, read at the commit ``chartbook.lock`` pins.

    For ``[policy.dependencies] reviews = "adopt"``. A dependency in a
    repository (``git``) or a folder (``path``) is read from git at the pinned
    commit, from its own ``[project] reviews`` files (or ``reviews/*.toml``);
    one pinned from the store, from the reviews its pinned snapshot recorded.
    Each review is judged against the pinned record in *records_by_id*, so a
    review of another version than the one pinned is not current. Reviews of
    another pipeline's assets are left out: a dependency vouches for its own.
    What is on this computer is read, and only what builds fetches the rest: a
    list of reviews asks no network.

    :returns: The reviews, and a line for each dependency whose reviews could not be read (:class:`NotRead`).
    """
    from chartbook import lock

    base = Path(base_dir).resolve()
    try:
        locked = lock.read_lock(base)
    except lock.LockError as error:
        return [], [NotRead(error)]
    if locked is None:
        return [], []
    if isinstance(records_by_id, dict):  # of a lockfile from before 0.9.2
        records_by_id.update(lock.with_hashes_to_review(base, records_by_id, list(locked.assets), store))
    found: list[ReviewEntry] = []
    unread: list[NotRead] = []
    for entry in locked.dependencies:
        dep_id = entry.get("id") if isinstance(entry, Mapping) else None
        location = entry.get("location") if isinstance(entry, Mapping) else None
        if not isinstance(dep_id, str) or not isinstance(location, Mapping):
            continue
        try:
            reviews = _reviews_of_a_dependency(base, dep_id, entry, location, records_by_id, git_cache, store)
        except Exception as error:  # noqa: BLE001 - another repository's files: said, never fatal
            said = NotRead(f"{dep_id}: its reviews could not be read: {error}")
            said.not_here = dep_id if isinstance(error, _NotHereError) else ""
            unread.append(said)
            continue
        found.extend(r for r in reviews if r.asset.startswith(f"{dep_id}:"))
    return found, unread


def _reviews_of_a_dependency(base, dep_id, entry, location, records_by_id, git_cache, store) -> list[ReviewEntry]:
    commit = location.get("commit")
    kind = location.get("kind")
    shown = f"{dep_id}@{commit[:7]}" if isinstance(commit, str) and commit else dep_id
    if kind in ("git", "path") and isinstance(commit, str) and _FULL_COMMIT_RE.match(commit):
        tree = _tree_reader(base, location, commit, git_cache)
        if tree is not None:
            entries, read = tree
            if "chartbook.toml" not in entries:
                return []
            raw = tomlfile.loads(tomlfile.text_of(read(["chartbook.toml"])["chartbook.toml"], "chartbook.toml"))
            from chartbook import textcharts
            from chartbook.config import reading_a_stored_version

            with reading_a_stored_version():
                textcharts.expand(raw)
            project = raw.get("project") if isinstance(raw.get("project"), Mapping) else {}
            patterns = project.get("reviews")
            said_where = isinstance(patterns, list)
            if not said_where:
                patterns = [f"{DEFAULT_REVIEWS_DIR}/*.toml"]
            from chartbook.lock import _posix_glob_match

            def matching(globs: list) -> list:
                return sorted(
                    path for path, (mode, _oid) in entries.items()
                    if mode.startswith("100") and any(g and _posix_glob_match(path, g) for g in globs)
                )

            paths = matching([safe_relative(p) for p in patterns if isinstance(p, str)])
            if not paths and not said_where:
                # A commit from before 0.7.0 kept its reviews in claims/reviews/: read there, as its owner left them
                paths = matching([OLD_REVIEWS_GLOB])
            dependencies = raw.get("dependencies") if isinstance(raw.get("dependencies"), Mapping) else {}
            from chartbook import code

            code_of = _code_by_id(raw, dep_id, code.in_tree(raw, entries, read))
            reader = _ReviewReader(dep_id, dependencies, records_by_id, commits={}, adopted=True, code_of=code_of)
            found: list[ReviewEntry] = []
            for path, blob in sorted(read(paths).items()) if paths else []:
                parsed = tomlfile.loads(tomlfile.text_of(blob, path))
                found.extend(reader.entries(parsed, f"{shown}:{path}", path, f"{shown}:{path}"))
            own_id = project.get("id")
            for i, review in enumerate(found):
                # A review that names the asset by the dependency's own ID is of the same asset
                same = isinstance(own_id, str) and own_id and own_id != dep_id and review.asset.startswith(f"{own_id}:")
                asset = dep_id + review.asset[len(own_id):] if same else review.asset
                target = _as_its_commit_has_it(raw, asset, review, records_by_id.get(asset), entries, read)
                if same or target is not records_by_id.get(asset):
                    now = judged(review.to_record(), target, code=code_of.get(asset))
                    found[i] = dataclasses.replace(review, asset=asset, current=now["current"], status=now["status"], why=now["why"])
            return found
    if kind in ("store", "path"):
        return _reviews_in_the_pinned_snapshot(base, dep_id, entry, records_by_id, store)
    return []


def _as_its_commit_has_it(raw: Mapping[str, Any], asset: str, review: ReviewEntry, target, entries: Mapping[str, Any], read):
    """*target*, a pin's record, with what *review* may name of it and ``chartbook.lock`` has not, worked out of the commit's own files.

    Of a note or a file the hash of its text with its lines ended otherwise
    (:func:`note_the_same_text`). Of an asset whose pin has the hash of its
    method alone, those of its whole definition, which a review from before
    0.9.2 names: taken where the pin is of the same method.
    """
    from chartbook import hashing

    if target is None:
        return None
    ref = parse_asset_ref(asset)
    section = raw.get(KIND_TABLES[ref.kind])
    entry = section.get(ref.name) if isinstance(section, Mapping) else None
    if not isinstance(entry, Mapping):
        return target
    if ref.kind in ("note", "file"):
        found = dict(target)
        note_the_same_text(found, review.target_hash, lambda: _as_text_in_a_commit(entry.get("path"), target["content_hash"], entries, read))
        return found if reviewed.SAME_TEXT in found else target
    named = review.target_hash if review.scope == "definition" else review.spec_hash
    if not named or not target.get("method_hash") or target.get("spec_hash"):
        return target
    from chartbook.config import reading_a_stored_version

    write_up = safe_relative(hashing.write_up_file(ref.kind, dict(entry)) or "")
    docs = tomlfile.text_of(read([write_up])[write_up], write_up) if write_up in entries else None
    with reading_a_stored_version():
        try:
            if hashing.method_hash(ref.kind, dict(entry), docs_text=docs, name=ref.name, manifest=raw) != target["method_hash"]:
                return target
            now, typed = hashing.definition_hashes(ref.kind, dict(entry), docs_text=docs, name=ref.name, manifest=raw)
        except OSError:
            return target  # a chart written as text, drawn from a third pipeline's data: no review from before 0.9.2 is of one
    return {**target, "spec_hash": now, reviewed.OTHER_HASH: typed}


def _as_text_in_a_commit(path: Any, content_hash: str, entries: Mapping[str, Any], read) -> tuple[str, ...]:
    """The hashes as a text of what *path* names in a commit; empty where those are not the files that are pinned."""
    from chartbook import hashing
    from chartbook.code import matching

    plain = safe_relative(path) if isinstance(path, str) else None
    names = [name for name in matching([plain], entries) if str(entries[name][0]).startswith("100") and not hashing.is_ignored(name)] if plain else []
    if not names:
        return ()
    blobs = read(names)
    if names == [plain]:
        forms = hashing.as_text([blobs[plain]]) or ()
        whole = hashing.format_hash(hashlib.sha256(blobs[plain]).hexdigest())
    else:
        root = plain if all(name.startswith(f"{plain}/") for name in names) else hashing.glob_root(plain).as_posix()
        under = {name if root == "." else name[len(root) + 1:]: blobs[name] for name in names}
        forms = hashing.listing_as_text({name: (lambda blob=blob: [blob]) for name, blob in under.items()})
        whole = hashing.hash_listing(hashing.FileEntry(name, len(blob), hashing.format_hash(hashlib.sha256(blob).hexdigest())) for name, blob in under.items()).content_hash
    return (whole, *forms) if content_hash in (whole, *forms) else ()


def _tree_reader(base: Path, location: Mapping[str, Any], commit: str, git_cache):
    """The files at *commit* of a dependency's repository, and a reader of their bytes; None where its folder is not here. Only what builds fetches it (:func:`chartbook.looking.fetches`).

    :raises _NotHereError: Where the repository was not fetched to this computer, or not since that commit was made.
    """
    from chartbook.gitcache import GitError, read_blobs_in_repo, tree_entries_in_repo
    from chartbook.run import in_its_folder

    if location.get("kind") == "git" and isinstance(location.get("url"), str):
        from chartbook.gitcache import default_git_cache, local_url

        cache = git_cache if git_cache is not None else default_git_cache()
        url = local_url(location["url"], base)
        try:
            try:
                entries = cache.tree_entries(url, commit)
            except GitError:
                if not looking.may_fetch():
                    raise
                cache.fetch_commit(url, commit)
                entries = cache.tree_entries(url, commit)
        except GitError:
            raise _NotHereError(f"its repository is not on this computer at the commit that is pinned, {commit[:7]}.\nTo fetch it:\n  chartbook lock inputs{in_its_folder(base)}") from None
        return entries, lambda paths: cache.read_blobs(url, commit, paths, entries=entries)
    if location.get("kind") == "path" and isinstance(location.get("path"), str):
        from chartbook import snapshot

        folder = (base / location["path"]).resolve()
        if not folder.is_dir():
            return None
        code = snapshot.code_of(folder)
        entries = tree_entries_in_repo(code.top, commit, code.subdirectory)
        return entries, lambda paths: read_blobs_in_repo(code.top, commit, paths, subdirectory=code.subdirectory, entries=entries)
    return None


def _reviews_in_the_pinned_snapshot(base, dep_id, entry, records_by_id, store) -> list[ReviewEntry]:
    """The reviews a dependency's pinned snapshot recorded in its index, judged against the pins here. :raises _NotHereError: Where the store here does not have it."""
    from chartbook import lock, snapshot
    from chartbook.run import in_its_folder
    from chartbook.store import default_store

    store = store if store is not None else default_store()
    snapshots, _unreadable = snapshot.readable_snapshots(store)
    taken = next(iter(lock.read_from(entry, snapshots)), None)
    if taken is None:
        if not lock.names_a_snapshot(entry):
            return []
        raise _NotHereError(f"the snapshot that is pinned is not in the store here.\nTo see what to do:\n  chartbook lock inputs --check{in_its_folder(base)}")
    # The snapshot names its assets by its own pipeline ID; here they go by the dependency's name
    upstream = taken.pipeline or dep_id
    found: list[ReviewEntry] = []
    recorded = snapshot.stored_index(taken, store)[0]
    described = {one["id"]: one for one in recorded if isinstance(one, Mapping) and isinstance(one.get("id"), str) and one.get("kind") != "Review"}
    described.update(definitions_named(recorded, described, taken, store))
    whole = described.get(upstream, {})
    for record in recorded:
        if not isinstance(record, Mapping) or record.get("kind") != "Review" or record.get("scope") not in REVIEW_SCOPES:
            continue
        asset, target_hash, scope = record.get("asset"), record.get("target_hash"), record.get("scope")
        if not (isinstance(asset, str) and isinstance(target_hash, str) and isinstance(record.get("id"), str)):
            continue
        own = described.get(asset, {})
        if upstream != dep_id and asset.startswith(f"{upstream}:"):
            asset = dep_id + asset[len(upstream):]
        target = records_by_id.get(asset)
        if target is not None and own.get(reviewed.NOT_AS_STORED):
            target = {**target, reviewed.NOT_AS_STORED: own[reviewed.NOT_AS_STORED]}
        if target is not None and own.get(reviewed.SAME_TEXT) and own.get("content_hash") == target.get("content_hash"):
            target = {**target, reviewed.SAME_TEXT: own[reviewed.SAME_TEXT]}
        if target is not None and not (target.get("spec_hash") or target.get("definition_hash")):
            # chartbook.lock has both names of a definition of claims and tables alone: of others the one a review of today gives
            target = {**target, **{key: own[key] for key in ("spec_hash", "definition_hash", reviewed.OTHER_HASH) if key in own}}
        seen = next((record[k] for k in ("spec_hash", "definition_hash") if isinstance(record.get(k), str)), None)  # 0.6 said definition_hash
        scored = record.get("scores_hash") if scope == "value" and isinstance(record.get("scores_hash"), str) else None
        scores = record.get("scores") if scored and isinstance(record.get("scores"), Mapping) else None
        kept = reviewed.read(record)
        now = judged(
            {"scope": scope, "target_hash": target_hash, "spec_hash": seen, "scores_hash": scored, "scores": scores, **kept}, target,
            code=_code_in_an_index(own, whole),
        )
        fields = record.get("fields") if isinstance(record.get("fields"), Mapping) else {}
        found.append(
            ReviewEntry(
                id=record["id"],
                pipeline=dep_id,
                asset=asset,
                raw_asset=asset,
                target_hash=target_hash,
                scope=scope,
                source_path=f"{dep_id}@{taken.commit[:7]}:{record.get('source_path', '')}",
                fields=dict(fields),
                current=now["current"],
                status=now["status"],
                adopted=True,
                spec_hash=seen if scope == "value" else None,
                scores_hash=scored,
                scores=None if scores is None else dict(scores),
                kept=kept,
                why=now["why"],
            )
        )
    return found


def _code_in_an_index(record: Mapping[str, Any], whole: Mapping[str, Any]) -> Optional[dict[str, str]]:
    """The files of code that an asset names, as an index has them: its *record*, and the ``code_files`` of its pipeline's, *whole*; None where it says none."""
    from chartbook import code

    files = whole.get("code_files")
    if not isinstance(files, Mapping) or not record.get(reviewed.CODE_HASH):
        return None
    # What [project] names for all is in no asset's record: a file that no `code` of an asset's own names is of that
    own = [one for table in (whole.get("code"), record.get("code")) for one in ([table] if isinstance(table, str) else table if isinstance(table, list) else [])]
    found = {name: files[name] for name in code.matching([one for one in own if isinstance(one, str)], [str(name) for name in files]) if name in files}
    return found if code.hash_of(found) == record[reviewed.CODE_HASH] else None


def _resolve_target_hashes(
    project_dir: Path,
    asset_ref: str,
) -> tuple[str, str, Optional[str], Mapping, Optional[dict], dict[str, str], list[str]]:
    """Resolve *asset_ref* in *project_dir* and return ``(pipeline_id, canonical_id, spec_hash, record, definition, files of code, how they are named)``."""
    from chartbook import code, index, lock
    from chartbook.manifest import load_manifest

    manifest = load_manifest(project_dir)
    pipeline_id = manifest["project"]["id"]
    # A dependency is named by its key or by its pipeline ID, a path dependency's too
    dependencies = with_pinned_ids(manifest.get("dependencies") or {}, project_dir)
    canon_id = canonical_asset_id(asset_ref, pipeline_id, dependencies, where="review add")

    built = index.build_index(manifest)
    by_id = {r["id"]: r for r in built.get("records", []) if isinstance(r, dict) and isinstance(r.get("id"), str)}
    rec = by_id.get(canon_id)
    if rec is not None:
        spec_h = rec.get("spec_hash") or rec.get("definition_hash")
        code_files = _code_by_id(manifest, pipeline_id, by_id.get(pipeline_id, {}).get("code_files")).get(canon_id, {})
        declared = _declared(manifest, pipeline_id, canon_id)
        named = code.named(manifest, declared[1]) if declared is not None else []
        return pipeline_id, canon_id, spec_h, rec, _definition_now(manifest, pipeline_id, canon_id, project_dir), code_files, named

    # Cross-pipeline asset: inspect chartbook.lock
    locked = lock.read_lock(project_dir)
    if locked is not None and canon_id in locked.assets:
        lrec = lock.with_hashes_to_review(project_dir, locked.assets, [canon_id]).get(canon_id, locked.assets[canon_id])
        spec_h = lrec.get("spec_hash") or lrec.get("definition_hash")
        return pipeline_id, canon_id, spec_h, lrec, None, {}, []

    from chartbook.run import in_its_folder

    of, _, local = canon_id.rpartition(":")
    kind = local.partition("/")[0]
    from_git = {one.get("id") for one in locked.dependencies if (one.get("location") or {}).get("kind") == "git"} if locked is not None else set()
    if locked is not None and kind in ("chart", "notebook") and of in {one.get("id") for one in locked.dependencies} - from_git:
        raise ValueError(
            f"{canon_id} is reviewed in its own project: chartbook.lock has no {kind} of a dependency that is read from a folder or a store.\n"
            f"Its reviews there count here with this in chartbook.toml:\n  [policy.dependencies]\n  reviews = \"adopt\""
        )
    raise ValueError(
        f"{canon_id!r} is no asset of this project, nor of its chartbook.lock.\n"
        f"If it is another pipeline's, pin it first:\n  chartbook lock inputs{in_its_folder(project_dir)}"
    )


def what_is_reviewed(base: Path, asset_ref: str, scope: Optional[str]) -> tuple[list, str, tuple]:
    """What a review of *asset_ref* is of, as its file says it first (asset or pipeline, hash, scope), and the name its file takes.

    Last, what a reviewer of an asset reads: its record, its definition and
    its files of code, each with its hash.

    :raises ValueError: *asset_ref* names no asset and no dependency, or one that has no hash for *scope*.
    """

    dependency = _a_dependency_named(base, asset_ref)
    if dependency is not None:
        if scope is not None:
            raise ValueError(
                f"{asset_ref!r} is a dependency: a review of a whole dependency is of all of it at the pinned commit, "
                f"methods and texts, so it takes no --scope."
            )
        dep_id, commit = dependency
        head = [("pipeline", asset_ref.strip()), ("commit", commit)]
        taken = pinned_snapshots(base).get(dep_id) or pinned_snapshots(base).get(asset_ref.strip())
        if taken:
            head.append(("snapshot", taken))
        default_name = dep_id.rpartition("/")[2]
    else:
        # Enforce explicit kind/name on user-authored review targets
        from chartbook.refs import declared_in

        with declared_in(base):  # a name with no kind is said with the kinds it is declared as
            parsed_input = parse_asset_ref(asset_ref.strip(), require_kind=True)
        # Its name first: the lines that ask which kind of review name it again
        pipeline_id, canon_id, spec_h, record, definition, code_files, named = _resolve_target_hashes(base, parsed_input.explicit_str())
        scope = scope_typed(parsed_input.explicit_str(), parsed_input.kind, scope)
        if scope == "method":
            target_hash = record.get("method_hash") or spec_h
            if not target_hash:
                raise ValueError(_pinned_before(base, record, "the method", canon_id))
            if canon_id.startswith(f"{pipeline_id}:"):
                _refuse_code_that_is_not_there(base, parsed_input.explicit_local_name)
        else:
            as_text = _as_text_here(record)
            target_hash = as_text[0] if as_text and record.get("content_hash") else text_hash_of(record)
            if not target_hash and record.get("kind") == "Claim" and "body" not in record:
                raise ValueError(_pinned_before(base, record, "the text", canon_id))
            if not target_hash:
                raise ValueError(
                    f"{canon_id} has no text to review yet: it is not built, or its file cannot be read. Build the pipeline first."
                )
        # Write explicit kind/name (local form `dataframe/x` or cross-pipeline `dep:dataframe/x`)
        canon_ref = parse_asset_ref(canon_id, require_kind=False)
        if canon_ref.pipeline_id == pipeline_id:
            stored_asset = canon_ref.explicit_local_name
        else:
            stored_asset = canon_ref.explicit_str()
        head = [("asset", stored_asset), ("target_hash", target_hash), ("scope", scope)]
        # What the reviewer had before them, so that a later reader is told what is another, and not only that something is
        from chartbook import code

        its_files = code_files if scope == "method" else [path] if canon_ref.pipeline_id == pipeline_id and (path := _file_of(record)) else ()
        commit = code.committed_at(base, its_files) if its_files else None
        head += reviewed.to_keep(record, scope, definition, code_files, commit, named)
        return head, parsed_input.name, (record, definition, code_files)
    return head, default_name, ()


def _pinned_before(base: Path, record: Mapping[str, Any], what: str, asset: str) -> str:
    """That ``chartbook.lock`` has not *what* a review of a dependency's asset is of, and what to type: its owner first, where a snapshot is pinned."""
    from chartbook import lock
    from chartbook.run import in_its_folder

    locked = lock.read_lock(base)
    of = asset.partition(":")[0]
    entry = next((one for one in locked.dependencies if one.get("id") == of), {}) if locked is not None else {}
    again = f"  chartbook lock inputs --update{in_its_folder(base)}"
    by_an_earlier = f"chartbook.lock does not say {what} of {asset}: a ChartBook from before {SINCE} pinned it"
    if (entry.get("location") or {}).get("kind") == "git":
        return f"{by_an_earlier}. Pin it again:\n{again}"
    if not lock.snapshot_at_hand(base, entry):
        return f"{by_an_earlier}, and the snapshot pinned is in no store that can be read here. Pin the newest there is:\n{again}"
    return (
        f"{by_an_earlier}, and its snapshot does not hold what it is made from.\n"
        f"Once {of} has a new one (`chartbook snapshot` there, by ChartBook {SINCE} or later), pin that:\n{again}"
    )


def _refuse_a_wrong_number(base: Path, asset: str) -> None:
    """Refuse to record that a text was approved while a number typed in it is not the stored one: the approval would hold for nothing."""
    from chartbook import check
    from chartbook.manifest import load_manifest
    from chartbook.run import in_its_folder

    if kind_in(asset) not in ("claim", "note"):
        return
    if ":" in asset:
        found, whose = check.typed_otherwise_where_pinned(base, asset), f"{asset.partition(':')[0]} types it again, and then it can be approved."
    else:
        manifest = load_manifest(base)
        gone: list = []
        wrong = check.wrong_numbers(manifest, base, uncompared=gone)
        found = check.typed_otherwise(manifest, base, [*wrong, *gone]).get(f"{manifest['project']['id']}:{asset}")
        # Of a value that is gone, why: its file may be damaged, and then the text is right
        table = asset.replace("/", "s.", 1)
        why = next((one.message for one in gone if isinstance(one, check.GoneNumber) and one.table == table), None)
        whose = "Type it again, and then it can be approved." if why is None else f"{why.rstrip('.')}.\nCorrect that, and then it can be approved."
        whose += f" To see where it is:\n  chartbook run --check{in_its_folder(base)}"
    if found:
        raise NotAsStored(asset, found, whose)


def _refuse_code_that_is_not_there(base: Path, local: str) -> None:
    """Refuse a review of the method of an asset one of whose ``code`` names no file: a change of that file would never end it."""
    from chartbook import code
    from chartbook.manifest import load_manifest

    for table, said in code.naming_nothing(load_manifest(base), base, local):
        raise ValueError(f"chartbook.toml: [{table}] code: {said}")


def check_target(project_dir: Union[str, Path], asset_ref: str, scope: Optional[str] = None, reviewed_at: Any = None) -> None:
    """Refuse *asset_ref* where :func:`add_review` would, for its name, its scope or its date: said before anything else is asked of a review.

    A line that says how to give a verdict names the asset again, and one
    that is misspelled would be typed twice.
    """
    what_is_reviewed(Path(project_dir).resolve(), asset_ref, scope)
    _refuse_no_date(reviewed_at)


def _takes_another(scope: str, asset: str, kind: str) -> str:
    """Why an asset of *kind* takes no review of *scope*, and which it takes."""
    if kind == "note":
        return f"{asset} is a text: `--scope text`."
    if kind == "file":
        return f"{asset} is a file as it stands: `--scope text`."
    return f"{asset} has no text of its own: `--scope method`." if scope == "text" else f"The numbers of {asset} are made by its method: `--scope method`."


class WhichScope(ValueError):
    """An asset that takes more than one kind of review, and none was named: ``words`` are those it takes."""

    def __init__(self, asset: str, words: Sequence[str]) -> None:
        self.words = list(words)
        from chartbook.missing import _quoted

        lines = "\n".join(f"  chartbook review add {_quoted(asset)} --scope {_quoted(word)} --verdict approved" for word in words)
        super().__init__(f"{which_scope(asset)}\n{lines}")


class ChangedSince(ValueError):
    """What a reviewer was shown is another by the time of their verdict."""


class NotAsStored(ValueError):
    """A text to approve has a typed number that is not the stored one: ``short`` says it with no line to type."""

    def __init__(self, asset: str, numbers: Sequence[Mapping[str, str]], what_to_do: str) -> None:
        self.short = f"{asset} is not as the data is: {reviewed.not_as_stored_said(numbers)}."
        super().__init__(f"{self.short} {what_to_do}")


def which_scope(asset: str) -> str:
    return f"Is this review of the method of {asset}, how its numbers are made, or of its text, what is written? Type one:"


def scope_typed(asset: str, kind: str, typed: Optional[str]) -> str:
    """The kind of review that *typed*, what ``--scope`` was given, is of an asset of *kind*.

    :raises WhichScope: None was named, and the asset takes more than one.
    :raises ValueError: It is no kind of review, or not one of such an asset.
    """
    takes = scopes_of(kind)
    if typed is None:
        if len(takes) > 1:
            raise WhichScope(asset, takes)
        return takes[0]
    if typed not in (*REVIEW_SCOPES, "numbers"):
        raise ValueError(f"--scope is `method` or `text`, not {typed!r}.")
    word = typed if typed in WORDS else word_of(typed, kind)
    if word not in takes:
        raise ValueError(_takes_another(word, asset, kind))
    return word


def _refuse_no_date(reviewed_at: Any) -> None:
    undated = no_date_said(reviewed_at)
    if undated:
        raise ValueError(f"{undated} Left out, it is the time now.")


def add_review(
    project_dir: Union[str, Path],
    asset_ref: str,
    *,
    scope: Optional[str] = None,
    file_path: Optional[Union[str, Path]] = None,
    extra_fields: Optional[Mapping[str, Any]] = None,
    seen: Optional[list] = None,
) -> ReviewEntry:
    """Append one hash-bound ``[[review]]`` table using ``tomlkit`` without reformatting existing content.

    Works out the hash of what *scope* is of, fills ``reviewed_at`` as UTC
    RFC 3339 ``Z`` unless already provided, and writes atomically. With no
    *scope* it is the one that the asset takes; of a claim, which takes two,
    it is asked for (:class:`WhichScope`).

    When *asset_ref* names one of the pipeline's dependencies rather than an
    asset, the review is of that whole dependency at the commit
    ``chartbook.lock`` pins (``pipeline`` and ``commit`` in the file), and
    vouches for every asset of it; it takes no *scope*.

    :param seen: What the reviewer was shown, as :func:`what_is_reviewed`
        gave it first.
    :raises ChangedSince: It is another by now, and nothing is written.
    """
    base = Path(project_dir).resolve()
    fields_in = dict(extra_fields or {})
    bad_reserved = sorted(set(fields_in) & RESERVED_REVIEW_KEYS)
    if bad_reserved:
        raise ValueError(
            f"Reserved review {'key' if len(bad_reserved) == 1 else 'keys'} {', '.join(bad_reserved)} cannot be passed in extra fields; "
            f"they are computed automatically from the target asset and --scope."
        )

    head, default_name, _ = what_is_reviewed(base, asset_ref, scope)
    if seen is not None and head != seen:
        raise ChangedSince(f"{asset_ref} changed while it was shown.")

    head_said = dict(head)
    if head_said.get("scope") == "text" and approves(fields_in.get("verdict")):
        _refuse_a_wrong_number(base, str(head_said["asset"]))
    _refuse_no_date(fields_in.get("reviewed_at"))
    if "reviewed_at" not in fields_in:
        fields_in["reviewed_at"] = utc_now_iso()
    normalized_fields = normalize_review_fields(fields_in, where="review add")

    if file_path is not None:
        fp = Path(file_path)
        target_file = fp.resolve() if fp.is_absolute() else (base / fp).resolve()
    else:
        safe_name = re.sub(r"[^A-Za-z0-9._-]+", "_", default_name).strip("_") or "reviews"
        target_file = _default_review_file(base, f"{safe_name}.toml")
    # Windows resolves a file another writer is replacing that moment to its \\?\ form (Python 3.13)
    from chartbook.store import _plain_path

    target_file = _plain_path(target_file)

    if escapes(target_file, base) is not None:
        raise ValueError(f"Review file {target_file} escapes the pipeline directory {base}.")
    rel_posix = target_file.relative_to(base).as_posix()
    if safe_relative(rel_posix) is None:
        raise ValueError(f"Review file path {rel_posix!r} is not a safe relative path.")
    if not _reviews_are_read_from(base, rel_posix):
        raise ValueError(
            f"{rel_posix} is not a file this pipeline's reviews are read from (`[project] reviews`, or "
            f"{DEFAULT_REVIEWS_DIR}/*.toml when it is not set), so a review written there would count for nothing."
        )

    target_file.parent.mkdir(parents=True, exist_ok=True)
    from chartbook import lock
    from chartbook.lock import _one_at_a_time
    from chartbook.manifest import load_manifest

    manifest = load_manifest(base)
    reader = _ReviewReader(manifest["project"]["id"], with_pinned_ids(manifest.get("dependencies") or {}, base), None, commits_from=base)
    # Two `review add`s at once, of one file, each read it and write it back with their own entry:
    # one at a time, so neither loses the other's (the lock a pin of chartbook.lock takes, by the file)
    with _one_at_a_time(target_file):
        # The same review again (all but its time), where it is its reviewer's newest of this asset: not written
        # twice, which would count one person's word twice
        if target_file.is_file():
            entries = reader.entries(raw := _read_review_file(target_file), str(target_file), rel_posix, f"./{rel_posix}")
            if _already_recorded(raw, entries, head_said, normalized_fields):
                found = _entry_written(entries, head_said, normalized_fields, ignore_time=True)
                if found is not None:
                    return dataclasses.replace(found, current=True, status="fresh", why=None, already=True)
        doc = tomlfile.parse_for_edit(target_file) if target_file.is_file() else tomlkit.document()

        tbl = tomlkit.table()
        for k, v in [*head, *normalized_fields.items()]:
            tbl.add(k, _inline(v) if (k, v) in head and isinstance(v, Mapping) else v)
        if "review" in doc:
            aot = doc["review"]
            if not isinstance(aot, tomlkit.items.AoT):
                raise ValueError(f"{target_file}: existing 'review' key is not an array of tables ([[review]]).")
            aot.append(tbl)
        else:
            aot = tomlkit.aot()
            aot.append(tbl)
            doc.add("review", aot)

        rendered = tomlkit.dumps(doc)
        if not rendered.endswith("\n"):
            rendered += "\n"
        tmp = target_file.with_name(f"{target_file.name}.{uuid.uuid4().hex}.tmp")
        try:
            with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(rendered)
            rewrite_when_let(tmp, target_file)
        except BaseException:
            try:
                tmp.unlink()
            except OSError:
                pass
            raise

        # Read the file back as an index build reads it, so the returned entry (its ID, its seq) is the one
        # index.json holds: the last one with what this call wrote, which no other `review add` follows yet
        entries = reader.entries(tomlfile.read(target_file), str(target_file), rel_posix, f"./{rel_posix}")
    written = _entry_written(entries, head_said, normalized_fields) or entries[-1]
    raised = lock.raise_the_floor_to(base, _reads_this(manifest)) if written.scope in WORDS else None
    return dataclasses.replace(written, current=True, status="fresh", why=None, raised=raised)


def _reads_this(manifest: Optional[Mapping[str, Any]] = None) -> str:
    """The first ChartBook that reads ``method`` and ``text``, and the charts of a project of this (loaded) *manifest*: :data:`SINCE`, or :data:`SINCE_TEXT_CHARTS`; or the one that runs, a development version of it."""
    from packaging.version import Version

    from chartbook.__about__ import __version__

    since = SINCE
    if _has_text_charts(manifest):
        since = SINCE_TEXT_CHARTS  # an earlier one reads another definition of them, and would say that the review is out of date
    return __version__ if Version(__version__) < Version(since) else since


def admits_one_that_cannot_read(project_dir: Union[str, Path], manifest: Mapping[str, Any]) -> Optional[str]:
    """What to say of a manifest with text charts, or claims that show one, that says nothing of an older ChartBook or admits it; None of any other.

    That one says that all is well, draws none of them, and calls the links to their points broken.
    """
    from chartbook import lock

    if not _has_text_charts(manifest):
        return None
    since, file = _reads_this(manifest), Path(project_dir) / lock.MANIFEST_NAME
    found = lock.floor_of(file, since) or lock.with_no_floor(file, since)
    if found is None:
        return None
    _, was, now = found
    return f'a ChartBook from before {SINCE_TEXT_CHARTS} draws none of its charts written as text, and says nothing of it. Write requires_chartbook = "{now}" under [project]' + (f', in place of "{was}".' if was else ".")


def _has_text_charts(manifest: Optional[Mapping[str, Any]]) -> bool:
    from chartbook import textcharts

    claims = ((manifest or {}).get("claims") or {}).values()
    return bool(textcharts.names_in(manifest or {})) or any(isinstance(one, Mapping) and "shown_by" in one for one in claims)


def raised_said(raised: Any, shown: str) -> str:
    """What to say of a manifest whose ``requires_chartbook`` a review asks more of (:func:`chartbook.lock.raise_the_floor_to`)."""
    since = SINCE_TEXT_CHARTS if raised.now.startswith(f">={SINCE_TEXT_CHARTS}") else SINCE
    why = (
        f"since a ChartBook from before {SINCE_TEXT_CHARTS} does not read charts written as text or claims that show them"
        if since == SINCE_TEXT_CHARTS
        else f"since a ChartBook from before {since} cannot read this review"
    )
    if raised.written:
        was = f' (it was "{raised.was}")' if raised.was else ""
        return f'{shown} now has requires_chartbook = "{raised.now}"{was}, {why}. Commit it with the review.'
    was = f', in place of "{raised.was}"' if raised.was else ""
    return f'{shown}: write requires_chartbook = "{raised.now}" under [project]{was}, {why}. It was not written for you: {raised.why_not}.'


def _without_time(fields: Mapping[str, Any]) -> dict:
    return {k: v for k, v in fields.items() if k != "reviewed_at"}


def _entry_written(entries: list, head_said: dict, fields: Mapping[str, Any], ignore_time: bool = False):
    """The newest of *entries* that is the review *head_said* and *fields* describe (but for its time, with *ignore_time*); None if none is."""
    wanted = _without_time(fields) if ignore_time else dict(fields)
    return next(
        (
            e for e in reversed(entries)
            if (_without_time(e.fields) if ignore_time else e.fields) == wanted
            and (e.raw_asset == head_said.get("asset", head_said.get("pipeline")))
            and (head_said.get("target_hash") is None or e.target_hash == head_said["target_hash"])
            and e.scores_hash == head_said.get("scores_hash")
        ),
        None,
    )


def _already_recorded(raw: Mapping[str, Any], entries: list, head_said: dict, fields: Mapping[str, Any]) -> bool:
    """Whether a review file, *raw* and read as *entries*, holds this review, all but its ``reviewed_at``, as its reviewer's newest of the asset and scope."""
    # In the order they were said: a merge of two branches may leave the older of two below the newer
    items = [(raw["review"][i], is_of(entries[i].to_record())) for i in _in_order([e.to_record() for e in entries])]
    new = {**head_said, **_without_time(fields)}
    who = reviewer_of(fields)
    asset = head_said.get("asset", head_said.get("pipeline"))
    newest = None
    for item, word in items:
        if item.get("asset", item.get("pipeline")) != asset or word != head_said.get("scope", word):
            continue
        if reviewer_of(item) != who:
            continue
        newest = item
    return newest is not None and _without_time(dict(newest)) == new


def _reviews_are_read_from(base: Path, rel_posix: str) -> bool:
    """Whether a review file at *rel_posix* is one :func:`discover_review_files` reads."""
    from chartbook.lock import _posix_glob_match
    from chartbook.manifest import _read_manifest_file

    project = _read_manifest_file(base).get("project") or {}
    patterns = project.get("reviews") if isinstance(project, Mapping) else None
    if not isinstance(patterns, list):
        patterns = [f"{DEFAULT_REVIEWS_DIR}/*.toml"]
    return any(
        _posix_glob_match(rel_posix, relative)
        for relative in (safe_relative(p) if isinstance(p, str) else None for p in patterns)
        if relative
    )


def _default_review_file(base: Path, file_name: str) -> Path:
    """Where ``chartbook review add`` writes with no ``--file``: a file the pipeline's reviews are read from.

    ``./reviews/<asset>.toml`` by default. With ``[project] reviews``,
    the first pattern that a file of that name matches (``./reviews/*.toml``
    gives ``./reviews/<asset>.toml``), or a pattern that names one file.

    :raises ValueError: If no pattern names a file that could be written, so
        that a review is never written where it would not be read.
    """
    from chartbook.lock import _posix_glob_match
    from chartbook.manifest import _read_manifest_file

    project = _read_manifest_file(base).get("project") or {}
    patterns = project.get("reviews") if isinstance(project, Mapping) else None
    if not isinstance(patterns, list):
        return (base / DEFAULT_REVIEWS_DIR / file_name).resolve()
    for pattern in patterns:
        relative = safe_relative(pattern) if isinstance(pattern, str) else None
        if not relative:
            continue
        if not any(ch in relative for ch in "*?["):
            return (base / relative).resolve()  # one file, named: every review goes there
        folder, _, last = relative.rpartition("/")
        if any(ch in folder for ch in "*?["):
            # `reviews/**/*.toml`: the folder before the first part with a glob, where it matches
            plain = []
            for part in folder.split("/"):
                if any(ch in part for ch in "*?["):
                    break
                plain.append(part)
            folder = "/".join(plain)
        candidate = f"{folder}/{file_name}" if folder else file_name
        if _posix_glob_match(candidate, relative):
            return (base / candidate).resolve()
    raise ValueError(
        f"[project] reviews = {patterns!r} names no file `chartbook review add` can write a review to so that it "
        f"is read. Pass --file with a path one of the patterns matches."
    )


def _a_dependency_named(base: Path, asset_ref: str) -> Optional[tuple[str, str]]:
    """The ID and pinned commit of the dependency *asset_ref* names; None when it names an asset.

    :raises ValueError: If it names both a dependency and an asset of this
        pipeline, or a dependency ``chartbook.lock`` does not pin.
    """
    from chartbook.manifest import load_manifest
    from chartbook.resolve import declared_assets

    if not isinstance(asset_ref, str) or ":" in asset_ref or "#" in asset_ref:
        return None
    manifest = load_manifest(base)
    dep_id = canonical_dependency_id(asset_ref, with_pinned_ids(manifest.get("dependencies") or {}, base))
    if dep_id is None:
        return None
    try:
        ref = parse_asset_ref(asset_ref.strip())
        local = ref.name in (declared_assets(base).get(KIND_TABLES.get(ref.kind, ""), []))
    except ValueError:
        local = False
    if local:
        raise ValueError(
            f"{asset_ref!r} names both a dependency and an asset of this pipeline. Write the asset with its kind "
            f"(e.g. dataframe/{asset_ref}), or the dependency by its full ID."
        )
    commit = pinned_commits(base).get(dep_id)
    if not commit:
        raise ValueError(
            f"{dep_id} is not pinned at a commit in chartbook.lock, and a review of a whole dependency is of the "
            f"commit it is pinned at. Run `chartbook lock inputs` first."
        )
    return dep_id, commit


def of_no_asset(
    revs: Iterable[Mapping[str, Any]], pipeline_id: str, declared: Collection[Any], dependencies: Mapping[str, Any], base_dir: Union[str, Path],
) -> list[tuple[str, str]]:
    """Each asset that there is not and that some of *revs*, ``Review`` records, are of: the file they are in, and what to say, with what to do.

    An asset of this pipeline that it does not declare, by a typo or since
    it was renamed or removed; one of a dependency that ``chartbook.lock``
    does not pin, where it pins the dependency; and one of a pipeline that
    is no dependency. Of a dependency nothing pins yet, nothing is known,
    and nothing is said.

    :param revs: Every review the pipeline records, so that it is known whether a file has those of another asset too.
    :param declared: The IDs of the assets the pipeline declares.
    :param dependencies: Its ``[dependencies]``.
    """
    from chartbook import lock

    def file_of(review: Mapping[str, Any]) -> str:
        return str(review.get("source_path") or "").removeprefix("./")

    revs = list(revs)
    pinned: Optional[tuple[set, Collection[str]]] = None  # the dependencies pinned, and their assets: read once, where one is asked for
    found: dict[str, tuple[str, list]] = {}
    for review in revs:
        asset_id = str(review.get("asset") or "")
        if not pipeline_id or review.get("scope") == PIPELINE_SCOPE or asset_id in declared:
            continue
        if asset_id in found:
            found[asset_id][1].append(review)
            continue
        owner = asset_id.rpartition(":")[0]
        if owner == pipeline_id:
            said = f"asset {asset_id.removeprefix(f'{pipeline_id}:')!r} is not an asset {pipeline_id} declares"
        elif owner not in dependencies:
            said = f"asset {asset_id!r} is of {owner}, which is no dependency of {pipeline_id}"
        else:
            if pinned is None:
                try:
                    locked = lock.read_lock(Path(base_dir))
                except lock.LockError:  # said by the check of the pins
                    locked = None
                pinned = ({entry.get("id") for entry in locked.dependencies}, locked.assets) if locked is not None else (set(), ())
            if owner not in pinned[0] or asset_id in pinned[1]:
                continue
            said = f"asset {asset_id!r} is not an asset chartbook.lock pins from {owner}"
        found[asset_id] = said, [review]
    lines = []
    for said, those in found.values():
        files = list(dict.fromkeys(map(file_of, those)))
        alone = all(one in those for one in revs if file_of(one) in files)
        one, here = len(those) == 1, len(files) == 1
        count = "this review counts" if one else f"its {len(those):,} reviews{'' if here else f' (in {_listed(files)})'} count"
        what = f"delete the file{'' if here else 's'}" if alone else f"delete {'its `[[review]]` entry' if one else 'their `[[review]]` entries'}"
        lines.append((files[0], f"{said}, so {count} for nothing. If it was renamed, correct the `asset` line{'' if one else 's'}. If it is gone, {what}."))
    return lines


def _listed(names: Sequence[str]) -> str:
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


def match_review_rule(review: Mapping[str, Any], rule: Mapping[str, Any]) -> bool:
    """Whether one *review* record satisfies a ``[[policy.reviews]]`` rule's scope & free-form match filters."""
    if not review.get("current"):
        return False
    # A review of a whole dependency at the pinned commit is of all of it, methods and texts
    if is_of(review) not in (rule["scope"], PIPELINE_SCOPE):
        return False
    match_spec = rule.get("match") or {}
    fields = review.get("fields") or {}
    # A rule that asks for a review asks for an approval: a rejection, or a review with no verdict, vouches for
    # nothing. A rule that names the verdicts it counts (`match = { verdict = ... }`) is taken at its word
    if "verdict" not in match_spec and not approves(fields.get("verdict")):
        return False
    for key, expected in match_spec.items():
        if key not in fields:
            return False
        actual = fields[key]
        # A rule's TOML date or time is compared as a review holds it (ISO text, UTC `Z`)
        expected = normalize_review_value(expected, where=f"policy.reviews match.{key}")
        if isinstance(expected, list):
            if not any(_same_value(actual, option) for option in expected):
                return False
        elif not _same_value(actual, expected):
            return False
    return True


def _same_value(actual: Any, expected: Any) -> bool:
    """Equal, and of one kind where a bool is one: ``true`` is never ``1`` (Python says they are equal)."""
    if isinstance(actual, bool) or isinstance(expected, bool):
        return isinstance(actual, bool) and isinstance(expected, bool) and actual == expected
    if isinstance(actual, list) and isinstance(expected, list):
        return len(actual) == len(expected) and all(_same_value(a, e) for a, e in zip(actual, expected))
    if isinstance(actual, Mapping) and isinstance(expected, Mapping):
        return actual.keys() == expected.keys() and all(_same_value(actual[k], expected[k]) for k in actual)
    return actual == expected
