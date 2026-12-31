"""Append-only, hash-bound, free-form ``[[review]]`` logs across all ChartBook assets.

Implements Sections 2 and 6 of ``docs_src/design/reviews-and-audit.md``:

- Reviews live in separate git-committed TOML files outside any asset's hashed
  bytes (default ``./reviews/*.toml``, customizable via ``[project] reviews``).
- ChartBook Core validates only three fields: ``asset``, ``target_hash``, and
  optional ``scope`` (``"value"`` default or ``"definition"``). Every other key
  is 100% free-form TOML, preserved verbatim in ``index.json`` and sanitized
  before rendering.
- ``scope = "value"`` matches ``asset.content_hash``; ``scope = "definition"``
  matches ``asset.spec_hash`` (falling back to legacy ``definition_hash`` on
  0.6 table/query Dataframes).
- Every review gets a deterministic, single-colon ID:
  ``<pipeline_id>:review/<16-hex>``.
"""

from __future__ import annotations

import dataclasses
import datetime as _dt
import hashlib
import json
import math
import re
import time
import uuid
import warnings
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import Any, Callable, Collection, Iterable, Mapping, Optional, Sequence, Union

import tomlkit

from chartbook import jsonfile, reviewed, shown as pages, tomlfile
from chartbook.hashing import escapes
from chartbook.refs import KIND_TABLES, AssetRef, parse_asset_ref
from chartbook.replacing import rewrite_when_let
from chartbook.snapshot import safe_relative

#: Default directory scanned for ``*.toml`` review files when ``[project] reviews`` is omitted.
DEFAULT_REVIEWS_DIR = "reviews"

#: Valid review scope values.
REVIEW_SCOPES = ("value", "definition")

#: The scope of a review of a whole dependency at one commit (``pipeline`` and ``commit`` in the file).
PIPELINE_SCOPE = "pipeline"

#: Fields validated by ChartBook Core (cannot be overridden via ``--set`` in ``review add``).
RESERVED_REVIEW_KEYS = frozenset({"asset", "target_hash", "scope", "pipeline", "commit", "snapshot", "spec_hash", "definition_hash", "scores_hash", *reviewed.KEPT_KEYS})

#: The most scores a review of a model lists, and the longest list of them: of more it keeps the hash alone
MOST_SCORES, LONGEST_SCORES = 50, 2000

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
    #: What it was given for, as its file keeps it (:mod:`chartbook.reviewed`): the numbers, the rows, the definition, what else its page showed
    kept: dict[str, dict] = field(default_factory=dict)
    #: Why a review that is not current is not: what was what when it was given, where that is known
    why: Optional[str] = None
    #: The version (:data:`BEFORE_0_9`, :data:`BEFORE_0_9_2`) before which it was recorded, where it is out of date only
    #: since it has no record of what that version keeps with a review: *why* then says what to type
    hashed_before: Optional[str] = None
    #: Set by :func:`add_review` where the file held this review already, as its reviewer's newest: nothing was written
    already: bool = False
    #: Set by :func:`add_review`: what a page shows of another project's asset that the version pinned has no copy of, so that nobody saw it
    not_covered: tuple[str, ...] = ()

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
        if self.hashed_before:
            record["hashed_before"] = self.hashed_before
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


def _scores_to_keep(metrics: Mapping[str, Any]) -> Optional[dict]:
    """*metrics* as a review lists them, so that it can say later what changed; None where they are too many, or no TOML can have them."""
    kept = {str(name): jsonfile.in_words(value) for name, value in metrics.items()}
    if len(kept) > MOST_SCORES or sum(len(name) + len(_score_said(value)) for name, value in kept.items()) > LONGEST_SCORES:
        return None
    try:
        text = tomlkit.dumps({"scores": _inline(kept)})
        text.encode("utf-8")
        return kept if scores_hash(tomlfile.loads(text)["scores"]) == scores_hash(kept) else None
    except (TypeError, ValueError):  # half of a character, which no file takes
        return None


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


def evaluate_review_freshness(
    scope: str,
    target_hash: str,
    target_record: Optional[Mapping[str, Any]],
    definition_hash: Optional[str] = None,
) -> tuple[bool, str]:
    """Compare a review's ``target_hash`` against *target_record* for *scope*.

    A value review vouches for these numbers as defined: with a
    *definition_hash*, it is stale when the definition has changed too, even
    on the same data (a dataframe's content hash covers its bytes only).
    Which definition it names, :func:`chartbook.reviewed.is_of_definition` says.
    A model's scores are judged after this, by :func:`judged`.

    Returns ``(current, status)`` where ``status`` is one of:
    - ``"fresh"``: ``target_hash`` matches the current hash.
    - ``"stale"``: target asset exists and has a different current hash.
    - ``"unbuilt"``: target asset exists but has no current hash for *scope*.
    - ``"unmatched"``: target asset is not present in the index.
    """
    if target_record is None:
        return False, "unmatched"
    if scope == "value":
        actual = target_record.get("content_hash")
        if not isinstance(actual, str) or not actual:
            return False, "unbuilt"
        if actual != target_hash:
            return False, "stale"
        if target_record.get(reviewed.UNKNOWN_DEFINITION) and (definition_hash or target_record.get("kind") == "Dataframe"):
            return False, "unbuilt"
        if definition_hash and reviewed.names_of_definition(target_record) and not reviewed.is_of_definition(definition_hash, target_record):
            return False, "stale"
        return True, "fresh"
    if scope == "definition":
        if not reviewed.names_of_definition(target_record):
            return False, "unbuilt"
        return (True, "fresh") if reviewed.is_of_definition(target_hash, target_record) else (False, "stale")
    return False, "unmatched"


#: Why a review of a model with scores that was recorded before 0.9.0 is out of date, though the model's file is the one reviewed
NO_SCORES_RECORDED = "it was recorded before ChartBook 0.9.0, which keeps a model's scores with a review of it, and it has none"
#: Why a review of an asset's numbers that was recorded before 0.9.2 is out of date, where its page shows more than any hash of it is of
NO_SHOWN_RECORDED = (
    "it was recorded before ChartBook 0.9.2, which keeps with a review what a page shows beside an asset's own numbers "
    "(a printed table, a preview, a chart in its text), and it has none of that"
)
#: Why one of another project's data that was recorded before 0.9.2 is: nothing says which units its reviewer saw
NO_DEFINITION_RECORDED = "it was recorded before ChartBook 0.9.2, which keeps the definition of another project's data, its units too, with a review of it, and it has none"
#: What each of them says is as it was, before the line that records the review again
_AS_IT_WAS = {
    NO_SCORES_RECORDED: "The model's file has not changed; if its scores are the ones reviewed, ",
    NO_SHOWN_RECORDED: "Its own file has not changed; if all that its page shows is what was reviewed, ",
    NO_DEFINITION_RECORDED: "The data has not changed; if its units are the ones reviewed, ",
}


def judged(review: Mapping[str, Any], target: Optional[Mapping[str, Any]], definition: Optional[Mapping[str, Any]] = None) -> dict[str, Any]:
    """Whether *review*, a record of one, still holds for *target*, the record of what it is of: ``current``, ``status``, ``why`` and ``hashed_before``.

    Of one that is out of date, ``why`` says what changed since, by
    :func:`chartbook.reviewed.what_changed`, and ``named`` whether it names
    what was what, or only that something is another.

    It holds as :func:`evaluate_review_freshness` says, and a value review
    of a model, besides, while the model's scores are the ones it was given
    for (``scores_hash``): a model scored again has numbers nobody approved,
    though its file is the same, and ``why`` says which changed. One with
    no record of the scores, of a model that has scores, was recorded
    before 0.9.0 and says nothing of them: it is out of date, and
    ``hashed_before`` says so (:data:`BEFORE_0_9`). Who reads a review file
    gives that one the line that records it again (:func:`not_recorded`).

    Any value review holds, too, only while all that a page shows beside
    is what it was given for (:func:`chartbook.reviewed.shown_since`).

    :param definition: The definition there is now, as a review of one
        covers it, where who asks has it.
    """
    scope, of_hash = review.get("scope") or "value", review.get("target_hash")
    if scope == "value" and target is not None and target.get("content_hash") != of_hash and reviewed.as_printed(review, target):
        target = {**target, "content_hash": of_hash}  # the same printed table, with the line ends of another system
    current, status = evaluate_review_freshness(scope, of_hash, target, review.get("spec_hash") or review.get("definition_hash"))

    def says(status: str, why: Optional[str] = None, before: Optional[str] = None) -> dict[str, Any]:
        named = why is not None
        if why is None and status == "stale" and target is not None:
            why, named = reviewed.what_changed(review, target, definition)
        if why is None and status == "unbuilt" and target is not None and target.get(reviewed.UNKNOWN_DEFINITION) and (scope == "definition" or target.get("content_hash")):
            units = " and units" if target.get("kind") == "Dataframe" else ""
            why = f"{reviewed.CANNOT}: its definition{units} in {AT_THE_PIN} {'are' if units else 'is'} not on this computer{reviewed.BRING_IT}"
        return {"current": status == "fresh", "status": status, "why": why, "hashed_before": before, "named": named}

    if current and scope == "value" and target is not None and target.get("kind") == "Dataframe" and target.get(_PINNED) and not (review.get("spec_hash") or review.get("definition_hash")):
        return says("stale", NO_DEFINITION_RECORDED, BEFORE_0_9_2)
    if scope == "value" and status in ("fresh", "stale") and target is not None and target.get("kind") == "Model":
        now = target["metrics"] if isinstance(target.get("metrics"), Mapping) else {}
        scored = review.get("scores_hash")
        if not scored and current and now:
            return says("stale", NO_SCORES_RECORDED, BEFORE_0_9)
        if scored and scored != scores_hash(now):
            if target.get(reviewed.UNKNOWN_SCORES):
                return says("unbuilt", f"{reviewed.CANNOT}: its scores in {AT_THE_PIN} are not on this computer{reviewed.BRING_IT}") if current else says(status)
            then = review["scores"] if isinstance(review.get("scores"), Mapping) else None
            changed = _scores_changed(then, now) if then is not None and now else []
            few = "; ".join(changed[:3]) + (f"; and {len(changed) - 3} more" if len(changed) > 3 else "")
            if not now:
                return says("stale", "its scores are not there now")
            return says("stale", ("its scores changed since" if target.get("content_hash") == of_hash else "the model changed since, and its scores") + (f": {few}" if few else ""))
    if not current or target is None:
        return says(status)
    retitled = reviewed.title_changed(review, target)
    status, why = reviewed.shown_since(review, target, pinned=bool(target.get(_PINNED))) if scope == "value" else ("fresh", None)
    if status == "before":
        return says("stale", NO_SHOWN_RECORDED, BEFORE_0_9_2)
    return says("stale", retitled.why) if retitled is not None and status != "stale" else says(status, why)


def _judged_and_said(review: Mapping[str, Any], target: Optional[Mapping[str, Any]], definition: Callable[[], Optional[Mapping[str, Any]]]) -> dict[str, Any]:
    """:func:`judged`, with the definition there is now read only where a review is out of date and has its own to compare: to say what of it is another."""
    now = judged(review, target)
    return judged(review, target, definition()) if now["status"] == "stale" and reviewed.DEFINITION in review else now


#: Which version a pin is, in the words of a review that cannot be held to it
AT_THE_PIN = "the version that chartbook.lock pins"
#: In the record of a dependency's asset, that it is judged as one: a review of it says which definition it is of, or is of none anybody can name
_PINNED = "_pinned_asset"
#: What ``hashed_before`` says of a review recorded before 0.9.0 kept a model's scores with a review of it
BEFORE_0_9 = "0.9.0"
#: And of one recorded before 0.9.2 kept the printed file of a table, and the definition of another project's data
BEFORE_0_9_2 = "0.9.2"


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
    one hash, so another is another definition's. Of an index from before
    0.9.0, the assets whose review names the hash there are given too, with
    that hash as the one as typed.

    :param records: The asset records of the snapshot's index, by ID.
    :param kept: As :func:`chartbook.snapshot.stored_document` takes it.
    """
    from chartbook import snapshot

    asked, as_typed = {}, {}
    both_since = snapshot.hashes_words_alone(taken)
    for review in reviews:
        if not isinstance(review, Mapping) or review.get("kind") != "Review" or not isinstance(review.get("asset"), str):
            continue
        if both_since and reviewed.keeps_its_numbers(review):
            continue
        scope = review.get("scope") or "value"
        named = review.get("target_hash") if scope == "definition" else (review.get("spec_hash") or review.get("definition_hash")) if scope == "value" else None
        record = records.get(review["asset"])
        if named and record is not None and reviewed.names_of_definition(record) and not reviewed.is_of_definition(named, record):
            asked[review["asset"]] = record
        elif named and record is not None and not both_since:  # the one hash that its record has is the one as typed
            as_typed[review["asset"]] = {**record, reviewed.OTHER_HASH: record.get("spec_hash") or record.get("definition_hash")}
    found = snapshot.rehashed_definitions(taken, store, asked, kept) if asked else {}
    return {**as_typed, **{asset: {**asked[asset], "spec_hash": now, reviewed.OTHER_HASH: typed} for asset, (now, typed) in found.items()}}


def not_recorded(why: str, raw_asset: str, owner: str, adopted: bool = False, fields: Optional[Mapping[str, Any]] = None) -> str:
    """Why a review with no record of a model's scores, of what its page showed or of a pinned definition is out of date, with the line that records it again (:func:`judged`)."""
    return (
        f"{why}. {_AS_IT_WAS[why]}"
        # A `scores` of the reviewer's own is not said again: since 0.9.0 the name is for the model's scores
        f"{_record_again('value', raw_asset, owner, adopted, {k: v for k, v in (fields or {}).items() if k != 'scores'})}"
    )


def why_in_short(review: Mapping[str, Any]) -> Optional[str]:
    """Why a review does not hold, without the line that records it again or brings what it is of: what a page says to a reader, who types nothing."""
    why = review.get("why")
    if not isinstance(why, str):
        return None
    return next((said for said in _AS_IT_WAS if review.get("hashed_before") and why.startswith(said)), why).removesuffix(reviewed.BRING_IT)


def why_out_of_date(
    now: Mapping[str, Any], raw_asset: str, owner: str, adopted: bool = False, fields: Optional[Mapping[str, Any]] = None,
) -> tuple[Optional[str], Optional[str]]:
    """Why a review that :func:`judged` found out of date is, and the version it was recorded before where that alone is why: ``(why, hashed_before)``.

    :param fields: What the review says (its reviewer, its verdict), which
        the line that records it again says too.
    """
    if now["status"] == "stale" and now["hashed_before"]:
        return not_recorded(now["why"], raw_asset, owner, adopted, fields), now["hashed_before"]
    return now["why"], None


def judged_again(review: Mapping[str, Any], target: Mapping[str, Any]) -> dict[str, Any]:
    """:func:`judged`, for the record of a review in an index: with the ``why`` and ``hashed_before`` it is to have now.

    Who read the review's file may have said more than its record alone
    can: which words of a definition changed, or what to type. That is
    kept, unless what is read here names what changed.
    """
    if review.get("pipeline") and target.get("pipeline") and review["pipeline"] != target["pipeline"]:
        target = {**target, _PINNED: True}
    now = _judged_and_said(review, target, target.get(reviewed.DEFINITION_HERE) or (lambda: None))
    said = review.get("why")
    kept = isinstance(said, str) and said and review.get("status") == "stale"
    if now["status"] == "stale" and kept and (review.get("hashed_before") or not now["named"]):
        now = {**now, "why": said, "hashed_before": review.get("hashed_before")}
    return now


def outdone(revs: Sequence[Mapping[str, Any]], target_of: Callable[[str], Optional[Mapping[str, Any]]]) -> dict[int, dict[str, Any]]:
    """The reviews that say less than a later one by the same reviewer of the same thing, by their place in *revs*, each with what it is to have now: the later one's ``status`` and ``why``.

    A review recorded before 0.9.2 says nothing of a title, and goes on
    counting whatever that is now. Its reviewer records it again, the title
    changes, and the later review is out of date: the earlier one must not
    count in its place. Nor is its reviewer to be asked to record the
    earlier one again where the later says what changed.

    :param revs: Review records, each judged (:func:`judged`).
    :param target_of: Gives the record of an asset that they were judged against.
    """
    said_by: dict[tuple, list[int]] = {}
    for i, review in enumerate(revs):
        fields = review.get("fields") if isinstance(review.get("fields"), Mapping) else {}
        who = fields.get("reviewer")
        if isinstance(who, str) and who.strip() and review.get("scope") != PIPELINE_SCOPE:
            own = (review.get("pipeline"), bool(review.get("adopted")), str(fields.get("role") or "").strip().casefold())
            said_by.setdefault((review.get("asset"), review.get("scope") or "value", who.strip().casefold(), *own), []).append(i)
    found: dict[int, dict[str, Any]] = {}
    for (asset, scope, *_), places in said_by.items():
        less = [i for i in places if _says_less(revs[i])]
        more = [i for i in places if i not in less and not revs[i].get("current") and revs[i].get("status") in ("stale", "unbuilt")]
        target = target_of(asset) if less and more else None
        if target is None:
            continue
        said = dict(zip(places, when_said([revs[i] for i in places])))
        last = max(more, key=lambda i: (said[i], i))
        review = revs[last]
        of_what_is_there = evaluate_review_freshness(scope, review.get("target_hash"), target, review.get("spec_hash"))[0]
        for i in less:
            if (said[last], last) > (said[i], i) and (of_what_is_there or review.get("target_hash") == revs[i].get("target_hash")):
                found[i] = {"current": False, "status": review["status"], "why": review.get("why"), "hashed_before": None}
    return found


def _says_less(review: Mapping[str, Any]) -> bool:
    """Whether a review has no record of what one of its kind keeps now: it is out of date for that, or it counts and does not say it."""
    if review.get("hashed_before"):
        return True
    ref = str(review.get("asset") or "").rpartition(":")[2]
    kept = reviewed.TITLE if ref.startswith(("claim/", "table/")) else reviewed.SHOWN if ref.startswith("chart/") and review.get("scope") != "definition" else None
    return bool(review.get("current")) and kept is not None and not isinstance(review.get(kept), Mapping)


def _without_the_outdone(entries: list[ReviewEntry], target_of: Callable[[str], Optional[Mapping[str, Any]]]) -> list[ReviewEntry]:
    """*entries*, each that :func:`outdone` names with what it is to have."""
    now = outdone([entry.to_record() for entry in entries], target_of)
    return [dataclasses.replace(entry, **now[i]) if i in now else entry for i, entry in enumerate(entries)]


def _record_again(scope: str, raw_asset: str, owner: str, adopted: bool, fields: Optional[Mapping[str, Any]]) -> str:
    """``record it again, `chartbook review add ...`.``: the line that says a review again, with every field its reviewer gave.

    Its verdict goes with ``--verdict``, which ``chartbook review add`` asks
    for. Where it gave none, the line has none and this says that it needs
    one: what was found is its reviewer's to say.
    """
    from chartbook.missing import NOT_TEXT, _quoted

    typed_again = f"chartbook review add {_quoted(raw_asset)}" + (" --scope definition" if scope == "definition" else "")
    by_hand = []
    verdict = (fields or {}).get("verdict")
    verdict = verdict if isinstance(verdict, str) and verdict.strip() else None
    if verdict is not None:
        word = _quoted(verdict)
        if word == NOT_TEXT:
            by_hand.append("verdict")
        else:
            typed_again += f" --verdict {word}"
    for key, value in (fields or {}).items():
        if key in ("reviewed_at", "verdict") or key in RESERVED_REVIEW_KEYS or value is None:
            continue  # the time it is recorded again; its verdict is said above; and what ChartBook writes itself, nobody types
        word = _quoted(f"{key}={value}" if isinstance(value, str) else f"{key}={_toml_literal(value)}")
        if word == NOT_TEXT:
            by_hand.append(str(key))  # a quote or a sign that no one spelling makes text in every shell of Windows
        else:
            typed_again += f" {'--set' if isinstance(value, str) else '--set-toml'} {word}"
    again = f"its owner, {owner}, records it again (`{typed_again}{_THERE}" if adopted else f"record it again, `{typed_again}`."
    needs = "" if verdict is not None else _NEEDS_A_VERDICT
    more = f" Its {' and '.join(by_hand)}{_BY_HAND}" if by_hand else ""
    return f"{again}{needs}{more}"


#: What follows the line that records a review again, in the sentence that has it (:func:`_record_again`, read back by :func:`recorded_before`)
_THERE = "` there): a review of a dependency is adopted from its own files."
_NEEDS_A_VERDICT = (
    " It gave no verdict, and a review now says what was found: add `--verdict` and the word for it "
    "(approved, rejected, or a word of the reviewer's own)."
)
_BY_HAND = " cannot be typed in every shell: copy from the review above it in the file."


@dataclass(frozen=True)
class RecordedBefore:
    """What a review that is out of date only for the version that recorded it says to do, taken from its ``why``.

    A report of many such reviews says the cause once and lists these
    lines, one under the other, in place of the sentence under each.
    """

    #: The version before which it was recorded: ``0.9.0``, ``0.7.0``
    version: str
    #: The line that records it again, as its ``why`` has it
    typed: str
    #: The pipeline whose owner types it, where the review is adopted from a dependency's own files; else None
    owner: Optional[str] = None
    #: What else is said of this one review: that it gave no verdict, that a field cannot be typed in every shell
    more: str = ""


_RECORDED_BEFORE = re.compile(r"it was recorded before ChartBook (\d+\.\d+\.\d+)\b")
_BY_ITS_OWNER = re.compile(r"[:,] its owner, (?P<owner>.+?), records it again \(`")


def recorded_before(review: Mapping[str, Any]) -> Optional[RecordedBefore]:
    """The parts of a ``why`` that ends in :func:`_record_again` (and the one of a review from before 0.7.0); None of any other review.

    The line holds what the reviewer wrote (a note, a verdict of their
    own), which may be any text: a backtick, a full stop, a sentence of
    this module. So it is found from both ends of the sentence, by what
    this module wrote before it and after it, and never by what is in it.
    """
    why = review.get("why")
    began = _RECORDED_BEFORE.match(why) if isinstance(why, str) else None
    if began is None:
        return None
    rest, more = why, ""
    if rest.endswith(_BY_HAND):
        # ` Its tags and notes cannot be typed ...`, after the end of the line or of the sentence that asks for a verdict
        at = rest.rfind(" Its ")
        while at >= 0 and not rest[:at].endswith(("`.", _THERE, _NEEDS_A_VERDICT)):
            at = rest.rfind(" Its ", 0, at)
        if at < 0:
            return None
        rest, more = rest[:at], rest[at:].strip()
    if rest.endswith(_NEEDS_A_VERDICT):
        rest, more = rest[: -len(_NEEDS_A_VERDICT)], f"{_NEEDS_A_VERDICT.strip()} {more}".strip()
    if rest.endswith(_THERE):
        theirs = _BY_ITS_OWNER.search(rest)
        if theirs is None:
            return None
        return RecordedBefore(began[1], rest[theirs.end(): -len(_THERE)], theirs["owner"], more)
    said, lead, typed = rest.partition(" record it again, `")
    if not lead or not typed.endswith("`."):
        return None
    return RecordedBefore(began[1], typed[:-2], None, more)


def _toml_literal(value: Any) -> str:
    """A review's field as ``--set-toml KEY=...`` takes it, on one line: ``95``, ``true``, ``["a", "b"]``, ``{ k = 1 }``."""
    if isinstance(value, (list, tuple)):
        return "[" + ", ".join(_toml_literal(item) for item in value if item is not None) + "]"
    if isinstance(value, Mapping):
        pairs = (f"{tomlkit.key(str(k)).as_string()} = {_toml_literal(v)}" for k, v in value.items() if v is not None)
        return "{ " + ", ".join(pairs) + " }"
    return tomlkit.item(value).as_string()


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
        at_the_pins: Optional["_AtThePins"] = None,
    ) -> None:
        self.pipeline_id = pipeline_id
        self.dependencies = dependencies
        self.records_by_id = records_by_id
        #: The definition an asset of this pipeline has now, as a review of one covers it
        self._definition_of = definition_of
        #: What the pins say of the assets of dependencies
        self._at_the_pins = at_the_pins
        self._commits = commits
        self._commits_from = commits_from
        self._snapshots: Optional[Mapping[str, str]] = None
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
            kept = {key: normalize_review_value(table, where=f"{where}.{key}") for key, table in reviewed.read(item).items()}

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
            why = before = None
            if scope == PIPELINE_SCOPE:
                current, status, why = self._whole_dependency_state(asset_id, raw_asset, target_hash)
            else:
                target_record = self._target(asset_id)
                as_given = {"scope": scope, "target_hash": target_hash, "spec_hash": definition_hash, "scores_hash": scored, "scores": scores, **kept}
                found_now = _judged_and_said(as_given, target_record, partial(self._definition, asset_id))
                current, status = found_now["current"], found_now["status"]
                if not current and status != "unbuilt" and "definition_hash" in item and "spec_hash" not in item:
                    # It says definition_hash: written before 0.7.0, which hashes claims and tables anew. The line
                    # has the verdict and the fields its reviewer gave, as `chartbook review add` asks for a verdict
                    given = {key: value for key, value in (fields or {}).items() if key != "definition_hash"}
                    why = (
                        "it was recorded before ChartBook 0.7.0 (it says definition_hash), and 0.7.0 hashes claims "
                        f"and tables anew, so no review recorded before it matches: "
                        f"{_record_again(scope, raw_asset, self.pipeline_id, self.adopted, given)}"
                    )
                elif status in ("stale", "unbuilt"):
                    why, before = why_out_of_date(found_now, raw_asset, self.pipeline_id, self.adopted, fields)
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
                    hashed_before=before,
                )
            )
        return found

    def _definition(self, asset_id: str) -> Optional[dict]:
        """The definition *asset_id* has now, as a review of one covers it: this pipeline's own, or as the pin of a dependency has it."""
        own = self._definition_of(asset_id) if self._definition_of is not None else None
        return own if own is not None or self._at_the_pins is None else self._at_the_pins.definition(asset_id)

    def _target(self, asset_id: str) -> Optional[Mapping[str, Any]]:
        """The record a review of *asset_id* is judged against: of a dependency's asset, with what its pin says of its definition (:class:`_AtThePins`)."""
        record = self.records_by_id.get(asset_id) if self.records_by_id is not None else None
        if record is None or self._at_the_pins is None or (not self.adopted and asset_id.rpartition(":")[0] == self.pipeline_id):
            return record
        found = self._at_the_pins.described(asset_id, record)
        return found if self.adopted else {**found, _PINNED: True}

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
            raise ValueError(f"{where}: 'scope' must be 'value' or 'definition', got {scope!r}.")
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


def _adopts(manifest: Mapping[str, Any]) -> bool:
    """Whether the project adopts the reviews of what it depends on, for which the repositories its lockfile pins are fetched.

    Its own reviews of theirs are then judged after the same fetch: else a
    first audit on a fresh machine would say of them what a second does not.
    """
    policy = manifest.get("policy") if isinstance(manifest.get("policy"), Mapping) else {}
    dependencies = policy.get("dependencies") if isinstance(policy.get("dependencies"), Mapping) else {}
    return dependencies.get("reviews") == "adopt"


def load_reviews(
    manifest: Mapping[str, Any],
    base_dir: Union[str, Path],
    *,
    records_by_id: Optional[Mapping[str, Mapping[str, Any]]] = None,
    commits: Optional[Mapping[str, str]] = None,
) -> list[ReviewEntry]:
    """Discover, validate, and evaluate all ``[[review]]`` entries for a pipeline.

    :param manifest: Loaded or raw pipeline manifest dict.
    :param base_dir: Pipeline root directory.
    :param records_by_id: Optional index record map (ID -> record) to compute
        ``current`` and ``status``.
    :param commits: The commit each dependency is pinned at, by ID, for the
        reviews of a whole dependency; read from ``chartbook.lock`` when not given.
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
        at_the_pins=_AtThePins(base, fetch=_adopts(manifest), look=not stored_version_build()),
    )

    entries: list[ReviewEntry] = []
    for review_file in discover_review_files(manifest, base, source=str(base / "chartbook.toml")):
        rel_posix = review_file.relative_to(base).as_posix()
        try:
            parsed = tomlfile.read(review_file)
        except Exception as err:  # noqa: BLE001
            raise ValueError(f"{review_file}: could not parse review TOML: {err}") from err
        entries.extend(reader.entries(parsed, str(review_file), rel_posix, f"./{rel_posix}"))
        if not stored_version_build():  # its owner was told; who builds a site of the snapshot can change nothing
            for idx, item in enumerate(parsed.get("review") or ()):
                for said in misspelled(item):
                    warnings.warn(f"{rel_posix}: review[{idx}]: {said}", UserWarning, stacklevel=2)
    if stored_version_build():
        entries = _as_the_snapshot_says(entries, base, pipeline_id)
    return _without_the_outdone(entries, reader._target)


def _as_the_snapshot_says(entries: list[ReviewEntry], base: Path, pipeline_id: str) -> list[ReviewEntry]:
    """The reviews of a version laid out from the store, each of a dependency's asset that its files alone cannot settle as its snapshot recorded it.

    The snapshot was made where the pinned versions were to be read, and
    what a review was then found to be of has not changed since: the same
    lockfile pins the same versions. So a page of it says what its audit
    said. An index made before 0.9.2 did not look at all that shows a table,
    nor for the units of a dependency's data: it is not asked.
    """
    waiting = {entry.id for entry in entries if entry.status == "unbuilt" and entry.asset.rpartition(":")[0] != pipeline_id}
    if not waiting:
        return entries
    from chartbook import __version__, index

    made_by = index.stored_index_made_by(base)
    numbers = re.match(r"(\d+)\.(\d+)\.(\d+)", made_by)
    if made_by != __version__ and (numbers is None or ".dev" in made_by or tuple(map(int, numbers.groups())) < (0, 9, 2)):
        return entries
    recorded = index.stored_index_records(base)

    def as_recorded(entry: ReviewEntry) -> ReviewEntry:
        was = recorded.get(entry.id)
        if was is None or was.get("kind") != "Review" or was.get("target_hash") != entry.target_hash or was.get("status") not in ("fresh", "stale", "unbuilt"):
            return entry
        why, before = (was.get(key) if isinstance(was.get(key), str) else None for key in ("why", "hashed_before"))
        return dataclasses.replace(entry, current=was["status"] == "fresh", status=was["status"], why=why, hashed_before=before)

    return [as_recorded(entry) if entry.id in waiting else entry for entry in entries]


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
    return hashing.definition_now(declared[0], declared[1], base) if declared is not None else None


def adopted_reviews(
    base_dir: Union[str, Path],
    records_by_id: Mapping[str, Mapping[str, Any]],
    *,
    git_cache=None,
    store=None,
) -> tuple[list[ReviewEntry], list[str]]:
    """The reviews each dependency commits of its own assets, read at the commit ``chartbook.lock`` pins.

    For ``[policy.dependencies] reviews = "adopt"``. A dependency in a
    repository (``git``) or a folder (``path``) is read from git at the pinned
    commit, from its own ``[project] reviews`` files (or ``reviews/*.toml``);
    one pinned from the store, from the reviews its pinned snapshot recorded.
    Each review is judged against the pinned record in *records_by_id*, so a
    review of another version than the one pinned is not current. Reviews of
    another pipeline's assets are left out: a dependency vouches for its own.

    :returns: The reviews, and a line for each dependency whose reviews could not be read.
    """
    from chartbook import lock

    base = Path(base_dir).resolve()
    try:
        locked = lock.read_lock(base)
    except lock.LockError as error:
        return [], [str(error)]
    if locked is None:
        return [], []
    found: list[ReviewEntry] = []
    unread: list[str] = []
    pins = _AtThePins(base, store=store, git_cache=git_cache, fetch=True)
    for entry in locked.dependencies:
        dep_id = entry.get("id") if isinstance(entry, Mapping) else None
        location = entry.get("location") if isinstance(entry, Mapping) else None
        if not isinstance(dep_id, str) or not isinstance(location, Mapping):
            continue
        try:
            reviews = _reviews_of_a_dependency(base, dep_id, entry, location, records_by_id, git_cache, store, pins)
        except Exception as error:  # noqa: BLE001 - another repository's files: said, never fatal
            unread.append(f"{dep_id}: its reviews could not be read: {error}")
            continue
        found.extend(r for r in reviews if r.asset.startswith(f"{dep_id}:"))

    def pinned(asset_id: str) -> Optional[Mapping[str, Any]]:
        record = records_by_id.get(asset_id)
        return None if record is None else pins.described(asset_id, record)

    return _without_the_outdone(found, pinned), unread


def _reviews_of_a_dependency(base, dep_id, entry, location, records_by_id, git_cache, store, pins) -> list[ReviewEntry]:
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
            reader = _ReviewReader(dep_id, dependencies, records_by_id, commits={}, adopted=True, at_the_pins=pins)
            found: list[ReviewEntry] = []
            for path, blob in sorted(read(paths).items()) if paths else []:
                parsed = tomlfile.loads(tomlfile.text_of(blob, path))
                found.extend(reader.entries(parsed, f"{shown}:{path}", path, f"{shown}:{path}"))
            # A review that names the asset by the dependency's own ID is of the same asset
            own_id = project.get("id")
            if isinstance(own_id, str) and own_id and own_id != dep_id:
                for i, review in enumerate(found):
                    if review.asset.startswith(f"{own_id}:"):
                        asset = dep_id + review.asset[len(own_id):]
                        target = records_by_id.get(asset)
                        now = _judged_and_said(review.to_record(), None if target is None else pins.described(asset, target), partial(pins.definition, asset))
                        why, before = why_out_of_date(now, review.raw_asset, dep_id, True, review.fields)
                        found[i] = dataclasses.replace(review, asset=asset, current=now["current"], status=now["status"], why=why, hashed_before=before)
            return found
    if kind in ("store", "path"):
        return _reviews_in_the_pinned_snapshot(dep_id, entry, records_by_id, store, pins)
    return []


def _with_what_its_owner_says(target: Mapping[str, Any], own: Mapping[str, Any]) -> dict[str, Any]:
    """``chartbook.lock``'s record of an asset, with what its owner's index says of its definition and its title.

    The lockfile has the hash of the definition of claims and tables alone:
    a dataframe pinned with the same data in another unit has the same
    record. What the lockfile does say stands.
    """
    said = {key: own[key] for key in ("name", "description", "body", "tier") if key in own and key not in target}
    if not reviewed.names_of_definition(target):
        said.update({key: own[key] for key in ("spec_hash", "definition_hash", reviewed.OTHER_HASH) if key in own})
        if not reviewed.names_of_definition(said):
            said[reviewed.UNKNOWN_DEFINITION] = True
    return {**target, **said}


def _is_sure(value: Optional[str]) -> bool:
    return value is not None and not isinstance(value, pages.Unsure)


class _AtThePins:
    """What the pinned version of each dependency says of its assets that ``chartbook.lock`` does not: the definition of a dataframe, the title of a claim, the scores of a model, what a page shows (:mod:`chartbook.shown`).

    From the snapshot the pin came from, by its own index or its own files,
    and from the pinned commit in the dependency's repository. Nothing is
    read before a review asks, and then a dependency's manifest once, for
    all that is pinned of it.

    :param fetch: Whether a repository that is not here may be fetched, as every command that adopts its reviews does.
    :param look: Whether to look at all; else what the lockfile does not say is not known.
    """

    def __init__(self, base: Path, store=None, git_cache=None, fetch: bool = False, look: bool = True) -> None:
        self._base, self._store, self._git_cache, self._fetch, self._look = base, store, git_cache, fetch, look
        self._entries: Optional[dict[str, Mapping[str, Any]]] = None
        self._pinned: dict[str, list[str]] = {}
        self._snapshots: dict[str, Any] = {}
        self._trees: dict[str, Any] = {}
        self._found: dict[tuple[str, bool], dict[str, dict[str, Any]]] = {}
        #: What a snapshot or a commit declares of each asset, by ``(dependency, which of the two, whole)``
        self._told_there: dict[tuple[str, str, bool], dict[str, dict[str, Any]]] = {}
        self._shown: dict[str, reviewed.Once] = {}
        self._blobs: dict[tuple[str, str], bytes] = {}

    def described(self, asset_id: str, record: Mapping[str, Any]) -> Mapping[str, Any]:
        """*record*, the lockfile's of *asset_id*, with what its pinned version says of its definition, its title, its scores and what a page shows of it."""
        found = self._told(asset_id, record)
        if asset_id not in self._shown:
            self._shown[asset_id] = reviewed.Once(partial(self._shows, asset_id, dict(record)), AT_THE_PIN)
        if record.get("kind") == "Model" and not isinstance(record.get("metrics"), Mapping):
            found = {**found, **self._scores(asset_id)}
        return {**found, reviewed.SHOWN_HERE: self._shown[asset_id]}

    def definition(self, asset_id: str) -> Optional[dict]:
        """The definition *asset_id* has at its pin, as a review of one covers it; None where it cannot be looked up."""
        from chartbook import snapshot

        return self._own(asset_id, whole=True).get(snapshot.WHOLE_DEFINITION) if self._look else None

    def _told(self, asset_id: str, record: Mapping[str, Any]) -> Mapping[str, Any]:
        if record.get(reviewed.UNKNOWN_TITLE):
            record = {key: value for key, value in record.items() if key not in ("name", reviewed.UNKNOWN_TITLE)}
        titled = "name" in record or record.get("kind") not in ("Claim", "Table")
        if titled and reviewed.names_of_definition(record):
            return record
        if not self._look:
            found = _with_what_its_owner_says(record, {})
            return found if titled else {**found, reviewed.UNKNOWN_TITLE: True}
        own = self._own(asset_id)
        found = _with_what_its_owner_says(record, own)
        if titled or "name" in found:
            return found
        # One with no title goes by its own name; and what could not be looked up says nothing of its title
        return {**found, "name": asset_id.rpartition("/")[2]} if own else {**found, reviewed.UNKNOWN_TITLE: True}

    def _entry(self, dep_id: str) -> Optional[Mapping[str, Any]]:
        from chartbook import lock

        if self._entries is None:
            try:
                locked = lock.read_lock(self._base)
            except lock.LockError:
                locked = None
            self._entries = {e["id"]: e for e in (locked.dependencies if locked is not None else ()) if isinstance(e, Mapping) and isinstance(e.get("id"), str)}
            for asset_id in locked.assets if locked is not None else ():
                owner, _, local = asset_id.rpartition(":")
                self._pinned.setdefault(owner, []).append(local)
        return self._entries.get(dep_id)

    def _in_turn(self, entry: Mapping[str, Any]) -> list[bool]:
        """Whether to look in the snapshot (True) or at the commit (False), the one the pin came from first."""
        from chartbook import lock

        first = lock.from_a_snapshot(dict(entry))
        return [first, not first]

    def _own(self, asset_id: str, whole: bool = False) -> dict[str, Any]:
        """What the version pinned says of *asset_id*; empty where neither its snapshot nor its commit is here, or has it.

        :param whole: Whether with the definition itself.
        """
        dep_id, _, local = asset_id.rpartition(":")
        entry = self._entry(dep_id)
        if entry is None:
            return {}
        if (dep_id, whole) not in self._found:
            found: dict[str, dict[str, Any]] = {}
            for in_its_snapshot in self._in_turn(entry):
                wanted = [one for one in dict.fromkeys([*self._pinned.get(dep_id, ()), local]) if one not in found]
                if not wanted:
                    break
                try:
                    told = self._told_by(entry, dep_id, wanted, in_its_snapshot, whole)
                except Exception:  # noqa: BLE001 - another project's files, wherever they are
                    continue  # not here: the other may have it, and where neither has, nobody can say
                found.update({one: said for one, said in told.items() if reviewed.names_of_definition(said)})
            self._found[dep_id, whole] = found
        return self._found[dep_id, whole].get(local, {})

    def _told_by(self, entry: Mapping[str, Any], dep_id: str, wanted: list[str], in_its_snapshot: bool, whole: bool) -> dict[str, dict[str, Any]]:
        """What the snapshot, or the commit, says of each of *wanted*: its manifest is laid out once for all of them."""
        told = self._told_there.setdefault((dep_id, "snapshot" if in_its_snapshot else "commit", whole), {})
        if rest := [one for one in wanted if one not in told]:
            found = (self._in_its_snapshot if in_its_snapshot else self._at_its_commit)(entry, dep_id, rest, whole)
            told.update({one: found.get(one, {}) for one in rest})
        return {one: told[one] for one in wanted if told[one]}

    def _declared(self, entry: Mapping[str, Any], dep_id: str, local: str, in_its_snapshot: bool) -> Optional[pages.Declared]:
        """The asset as the manifest of the snapshot, or of the commit, declares it; None where that is not here, or declares none."""
        from chartbook import snapshot

        wanted = list(dict.fromkeys([*self._pinned.get(dep_id, ()), local]))
        if not in_its_snapshot:
            return self._told_by(entry, dep_id, wanted, False, False).get(local, {}).get(snapshot.DECLARED)
        taken, _held, store = self._its_snapshot(entry, dep_id)
        told = self._told_there.setdefault((dep_id, "its files", False), {})  # its index says the rest, and not this
        if taken is not None and local not in told:
            found = snapshot.definitions_in_its_files(taken, store, [f"{taken.pipeline}:{one}" for one in wanted], False)
            told.update({one: found.get(f"{taken.pipeline}:{one}", {}) for one in wanted})
        return told.get(local, {}).get(snapshot.DECLARED)

    def _shows(self, asset_id: str, record: Mapping[str, Any]) -> Optional[dict[str, Optional[str]]]:
        """What a page shows of a pinned asset beside its hashes (:func:`chartbook.shown.of_asset`); None where neither its snapshot nor its commit is here to say.

        A file that one of them has decides. One that neither has a copy of
        is None; and of one that cannot be read here, the hash the lockfile
        gives of its bytes is all there is.
        """
        dep_id, _, local = asset_id.rpartition(":")
        entry = self._entry(dep_id) if self._look else None
        found: dict[str, Optional[str]] = {}
        said = False
        for in_its_snapshot in self._in_turn(entry) if entry is not None else ():
            try:
                here = (self._shown_in_its_snapshot if in_its_snapshot else self._shown_at_its_commit)(entry, dep_id, local, record)
            except Exception:  # noqa: BLE001 - as of a definition
                continue
            if here is None:
                there = self._its_snapshot(entry, dep_id)[0] if in_its_snapshot else self._its_tree(entry, dep_id)
                self._shown[asset_id].unreadable |= there is not None
                continue
            said = True
            for name, value in here.items():
                if name not in found or (_is_sure(value) and not _is_sure(found[name])):
                    found[name] = value
            if all(_is_sure(value) for value in found.values()):
                break
        for name, (_, part) in reviewed.CALLED.items():
            if isinstance(found.get(name), pages.Unsure) and (named := pages.pinned_bytes(record, part)):
                found[name] = pages.Unsure(named)
        return found if said else None

    def _shown_in_its_snapshot(self, entry: Mapping[str, Any], dep_id: str, local: str, record: Mapping[str, Any]) -> Optional[dict[str, Optional[str]]]:
        from chartbook import snapshot

        taken, held, store = self._its_snapshot(entry, dep_id)
        if taken is None:
            return None
        own = pages.well_formed((held.get(f"{taken.pipeline}:{local}") or {}).get("shown"))
        if own is not None:
            return own  # its index says it, since 0.9.2
        declared = self._declared(entry, dep_id, local, True)
        return None if declared is None else pages.of_asset(declared, snapshot.reader_of(taken, store))

    def _shown_at_its_commit(self, entry: Mapping[str, Any], dep_id: str, local: str, record: Mapping[str, Any]) -> Optional[dict[str, Optional[str]]]:
        from chartbook import hashing, lock

        declared = self._declared(entry, dep_id, local, False)
        if declared is None:
            return None
        entries, blobs_of = self._its_tree(entry, dep_id)
        # A pin that came from a snapshot is of files that a run built, and a commit may have others: the pin says the bytes of two
        built = lock.from_a_snapshot(dict(entry))
        named = [pages.pinned_bytes(record, part) for _, part in reviewed.CALLED.values()]

        def read(path: str) -> Optional[bytes]:
            is_a_text = path.lower().endswith((".md", ".ipynb"))
            if path not in entries or not entries[path][0].startswith("100"):
                if built and not is_a_text:
                    raise FileNotFoundError(path)
                return None
            if (dep_id, path) not in self._blobs:  # a chart that many texts draw is read from git once
                self._blobs[dep_id, path] = blobs_of([path])[path]
            blob = self._blobs[dep_id, path]
            if blob.startswith(hashing.LFS_POINTER):
                raise FileNotFoundError(path)  # git has what stands for it
            if built and not is_a_text and hashing.format_hash(hashlib.sha256(blob).hexdigest()) not in named:
                raise FileNotFoundError(path)
            return blob

        return pages.of_asset(declared, read)

    def _scores(self, asset_id: str) -> dict[str, Any]:
        """The scores of a model that its record in the lockfile does not have, as of one pinned at a commit; that nobody can say them, where they are not here."""
        dep_id, _, local = asset_id.rpartition(":")
        entry = self._entry(dep_id) if self._look else None
        for in_its_snapshot in self._in_turn(entry) if entry is not None else ():
            try:
                found = (self._scores_in_its_snapshot if in_its_snapshot else self._scores_at_its_commit)(entry, dep_id, local)
            except Exception:  # noqa: BLE001 - as of a definition
                continue
            if found is not None:
                return {"metrics": found}
        return {reviewed.UNKNOWN_SCORES: True}

    def _scores_in_its_snapshot(self, entry: Mapping[str, Any], dep_id: str, local: str) -> Optional[dict]:
        taken, held, _store = self._its_snapshot(entry, dep_id)
        own = held.get(f"{taken.pipeline}:{local}") if taken is not None else None
        return None if own is None else own["metrics"] if isinstance(own.get("metrics"), dict) else {}

    def _scores_at_its_commit(self, entry: Mapping[str, Any], dep_id: str, local: str) -> Optional[dict]:
        declared = self._declared(entry, dep_id, local, False)
        if declared is None:
            return None
        path = declared.entry.get("metrics_path")
        if not path:
            return {}
        path = safe_relative(path)
        scores = jsonfile.loads(self._its_tree(entry, dep_id)[1]([path])[path])  # one that the commit has not raises: nobody can say
        return jsonfile.in_words(scores) if isinstance(scores, dict) else None

    def _its_snapshot(self, entry: Mapping[str, Any], dep_id: str) -> tuple:
        """The snapshot the pin came from, the records of its index by ID, and the store; None and none where it is not here."""
        from chartbook import lock, snapshot
        from chartbook.store import default_store

        if dep_id not in self._snapshots:
            self._snapshots[dep_id] = None, {}, None  # and so it stays where looking fails: it is looked for once
            store = self._store if self._store is not None else default_store()
            taken = next(iter(lock.read_from(dict(entry), snapshot.readable_snapshots(store)[0])), None)
            held = {} if taken is None else {
                one["id"]: one for one in snapshot.stored_index(taken, store)[0]
                if isinstance(one, Mapping) and isinstance(one.get("id"), str) and one.get("kind") != "Review"
            }
            self._snapshots[dep_id] = taken, held, store
        return self._snapshots[dep_id]

    def _in_its_snapshot(self, entry: Mapping[str, Any], dep_id: str, wanted: list[str], whole: bool) -> dict[str, dict[str, Any]]:
        from chartbook import snapshot

        taken, held, store = self._its_snapshot(entry, dep_id)
        if taken is None:
            return {}
        own_ids = {f"{taken.pipeline}:{local}": local for local in wanted}
        own = {} if whole else {own_id: held[own_id] for own_id in own_ids if own_id in held}
        found = {own_id: dict(record) for own_id, record in own.items()}
        for own_id, (now, typed) in (snapshot.rehashed_definitions(taken, store, own) if own else {}).items():
            found[own_id].update({"spec_hash": now, reviewed.OTHER_HASH: typed})
        rest = [own_id for own_id in own_ids if own_id not in own]
        found.update(snapshot.definitions_in_its_files(taken, store, rest, whole) if rest else {})
        return {own_ids[own_id]: said for own_id, said in found.items()}

    def _its_tree(self, entry: Mapping[str, Any], dep_id: str):
        """The files of the pinned commit, and their reader (:func:`_tree_reader`); None where its repository is not here."""
        if dep_id not in self._trees:
            self._trees[dep_id] = None  # the same: no second fetch of a repository that is away
            location = entry.get("location") if isinstance(entry.get("location"), Mapping) else {}
            commit = location.get("commit")
            named = location.get("kind") in ("git", "path") and isinstance(commit, str) and _FULL_COMMIT_RE.match(commit)
            self._trees[dep_id] = _tree_reader(self._base, location, commit, self._git_cache, fetch=self._fetch) if named else None
        return self._trees[dep_id]

    def _at_its_commit(self, entry: Mapping[str, Any], dep_id: str, wanted: list[str], whole: bool) -> dict[str, dict[str, Any]]:
        from chartbook import snapshot

        tree = self._its_tree(entry, dep_id)
        if tree is None:
            return {}
        entries, read = tree
        paths = {path: path for path, (mode, _oid) in entries.items() if mode.startswith("100")}
        blobs: dict[str, bytes] = {}

        def ahead(some: Collection[str]) -> None:
            if some:  # in one run of git, and not one for each
                blobs.update(read(sorted(set(some))))

        def one(path: str) -> bytes:
            return blobs[path] if path in blobs else read([path])[path]

        stamp = {"pipeline": dep_id, "commit": entry["location"]["commit"], "made_at": ""}
        return snapshot.definitions_in_files(wanted, paths, one, stamp, whole, ahead)


#: The repositories that could not be fetched, each with when and why: one command asks a host that is away once
_NOT_FETCHED: dict[tuple[str, str, str], tuple[float, Exception]] = {}
#: How long a process goes by that, in seconds: one that runs for hours (a notebook) asks again
_ASKED_WITHIN = 60.0


def _fetch_once(cache, url: str, commit: str) -> None:
    key = (str(cache.repo_path(url)), url, commit)
    when, error = _NOT_FETCHED.get(key, (None, None))
    if when is not None and time.monotonic() - when < _ASKED_WITHIN:
        raise error
    try:
        cache.fetch_commit(url, commit)
    except Exception as error:
        _NOT_FETCHED[key] = time.monotonic(), error
        raise
    _NOT_FETCHED.pop(key, None)


def _tree_reader(base: Path, location: Mapping[str, Any], commit: str, git_cache, fetch: bool = True):
    """The files at *commit* of a dependency's repository, and a reader of their bytes; None where it is not here."""
    from chartbook.gitcache import read_blobs_in_repo, tree_entries_in_repo

    if location.get("kind") == "git" and isinstance(location.get("url"), str):
        from chartbook.gitcache import default_git_cache, local_url

        cache = git_cache if git_cache is not None else default_git_cache()
        url = local_url(location["url"], base)
        try:
            entries = cache.tree_entries(url, commit)
        except Exception:  # noqa: BLE001 - not fetched, or the commit is not in the clone yet
            if not fetch:
                return None
            _fetch_once(cache, url, commit)
            entries = cache.tree_entries(url, commit)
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


def _reviews_in_the_pinned_snapshot(dep_id, entry, records_by_id, store, pins) -> list[ReviewEntry]:
    """The reviews a dependency's pinned snapshot recorded in its index, judged against the pins here."""
    from chartbook import lock, snapshot
    from chartbook.store import default_store

    store = store if store is not None else default_store()
    snapshots, _unreadable = snapshot.readable_snapshots(store)
    taken = next(iter(lock.read_from(entry, snapshots)), None)
    if taken is None:
        return []
    # The snapshot names its assets by its own pipeline ID; here they go by the dependency's name
    upstream = taken.pipeline or dep_id
    found: list[ReviewEntry] = []
    recorded = snapshot.stored_index(taken, store)[0]
    described = {one["id"]: one for one in recorded if isinstance(one, Mapping) and isinstance(one.get("id"), str) and one.get("kind") != "Review"}
    described.update(definitions_named(recorded, described, taken, store))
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
        if target is not None:
            target = pins.described(asset, _with_what_its_owner_says(target, own))
        seen = next((record[k] for k in ("spec_hash", "definition_hash") if isinstance(record.get(k), str)), None)  # 0.6 said definition_hash
        scored = record.get("scores_hash") if scope == "value" and isinstance(record.get("scores_hash"), str) else None
        scores = record.get("scores") if scored and isinstance(record.get("scores"), Mapping) else None
        kept = reviewed.read(record)
        now = _judged_and_said(
            {"scope": scope, "target_hash": target_hash, "spec_hash": seen, "scores_hash": scored, "scores": scores, **kept}, target,
            partial(pins.definition, asset),
        )
        fields = record.get("fields") if isinstance(record.get("fields"), Mapping) else {}
        why, before = why_out_of_date(now, asset.rpartition(":")[2], dep_id, True, fields)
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
                why=why,
                hashed_before=before,
            )
        )
    return found


def _resolve_target_hashes(
    project_dir: Path,
    asset_ref: str,
) -> tuple[str, str, Optional[str], Optional[str], Mapping, Optional[dict]]:
    """Resolve *asset_ref* in *project_dir* and return ``(pipeline_id, canonical_id, spec_hash, content_hash, record, definition)``."""
    from chartbook import index, lock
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
        content_h = rec.get("content_hash")
        return pipeline_id, canon_id, spec_h, content_h, rec, _definition_now(manifest, pipeline_id, canon_id, project_dir)

    # Cross-pipeline asset: inspect chartbook.lock
    locked = lock.read_lock(project_dir)
    if locked is not None and canon_id in locked.assets:
        pins = _AtThePins(project_dir)
        lrec = {**pins.described(canon_id, locked.assets[canon_id]), _PINNED: True}
        spec_h = lrec.get("spec_hash") or lrec.get("definition_hash")
        content_h = lrec.get("content_hash")
        return pipeline_id, canon_id, spec_h, content_h, lrec, pins.definition(canon_id)

    from chartbook.run import in_its_folder

    if _is_not_pinned_by_id(canon_id, locked):
        kind = parse_asset_ref(canon_id, require_kind=False).kind
        raise ValueError(
            f"{canon_id!r} is not in chartbook.lock. Of a dependency that is read from the store, the lockfile pins its claims, its dataframes, its models "
            f"and its tables with data, and no {'table that is a printed file alone' if kind == 'table' else kind}: there is no version of it here to review.\n"
            f"Review it in its own project, or read the dependency from its repository (`git = ...`), whose pin has all of it."
        )
    raise ValueError(
        f"{canon_id!r} is no asset of this project, nor of its chartbook.lock.\n"
        f"If it is another pipeline's, pin it first:\n  chartbook lock inputs{in_its_folder(project_dir)}"
    )


def _is_not_pinned_by_id(canon_id: str, locked) -> bool:
    """Whether an asset is of a kind that the lockfile does not pin where its dependency is read from the store, by its ID or its folder."""
    from chartbook import lock

    entries = {entry.get("id"): entry for entry in (locked.dependencies if locked is not None else ()) if isinstance(entry, Mapping)}
    ref = parse_asset_ref(canon_id, require_kind=False)
    entry = entries.get(ref.pipeline_id)
    return entry is not None and lock.from_a_snapshot(dict(entry)) and ref.kind in ("chart", "table", "note", "notebook", "file")


def _what_is_reviewed(base: Path, asset_ref: str, scope: Optional[str], scores_given: bool = False) -> tuple[list, str, tuple[str, ...]]:
    """What a review of *asset_ref* is of, as its file says it first (asset or pipeline, hash, scope), the name its file takes, and what of its page the pinned version has no copy of.

    :raises ValueError: *asset_ref* names no asset and no dependency, or one that has no hash for *scope*.
    """
    from chartbook.run import in_its_folder

    not_covered: tuple[str, ...] = ()
    dependency = _a_dependency_named(base, asset_ref)
    if dependency is not None:
        if scope is not None:
            raise ValueError(
                f"{asset_ref!r} is a dependency: a review of a whole dependency vouches for its definitions and "
                f"values at the pinned commit, so it takes no --scope."
            )
        dep_id, commit = dependency
        head = [("pipeline", asset_ref.strip()), ("commit", commit)]
        taken = pinned_snapshots(base).get(dep_id) or pinned_snapshots(base).get(asset_ref.strip())
        if taken:
            head.append(("snapshot", taken))
        default_name = dep_id.rpartition("/")[2]
    else:
        scope = scope or "value"
        if scope not in REVIEW_SCOPES:
            raise ValueError(f"Invalid review scope {scope!r}. Must be 'value' or 'definition'.")
        # Enforce explicit kind/name on user-authored review targets
        from chartbook.refs import declared_in

        with declared_in(base):  # a name with no kind is said with the kinds it is declared as
            parsed_input = parse_asset_ref(asset_ref.strip(), require_kind=True)
        pipeline_id, canon_id, spec_h, content_h, record, definition = _resolve_target_hashes(base, parsed_input.explicit_str())
        if scope == "definition":
            if not spec_h:
                raise ValueError(f"Asset {canon_id!r} has no spec_hash available to pin a definition review.")
            target_hash = spec_h
        else:
            if not content_h:
                raise ValueError(
                    f"Asset {canon_id!r} has no content_hash: it has not been built yet, its file cannot be read, or it is a table or query in a "
                    f"database, which has none. Build the pipeline first, or use --scope definition to review its specification."
                )
            target_hash = content_h
        # Write explicit kind/name (local form `dataframe/x` or cross-pipeline `dep:dataframe/x`)
        canon_ref = parse_asset_ref(canon_id, require_kind=False)
        if canon_ref.pipeline_id == pipeline_id:
            stored_asset = canon_ref.explicit_local_name
        else:
            stored_asset = canon_ref.explicit_str()
        head = [("asset", stored_asset), ("target_hash", target_hash), ("scope", scope)]
        if scope == "value" and record.get(reviewed.UNKNOWN_DEFINITION) and record.get("kind") == "Dataframe":
            raise ValueError(
                f"{canon_id} is another project's, and its units cannot be looked up: the version chartbook.lock pins is in no store here, "
                f"nor in a copy of its repository. A review of its numbers says which units they are in.\n"
                f"To bring that version here:\n  chartbook lock inputs{in_its_folder(base)}"
            )
        if scope == "value" and spec_h:
            head.append(("spec_hash", spec_h))
        if scope == "value":
            _refuse_what_nobody_can_see(canon_id, record, base)
            not_covered = tuple(reviewed.not_there(record))
        if scope == "value" and record.get("kind") == "Model" and not record.get(reviewed.UNKNOWN_SCORES):
            # What it was approved for, and what a page shows of it: the file's hash says nothing of them
            metrics = record["metrics"] if isinstance(record.get("metrics"), Mapping) else {}
            head.append(("scores_hash", scores_hash(metrics)))
            if (scores := _scores_to_keep(metrics)) is not None:
                head.append(("scores", scores))
            if scores_given:
                raise ValueError("Reserved review key scores cannot be passed in extra fields; a review of a model records its scores there.")
        # What the reviewer had before them, so that a later reader is told what is another, and not only that something is
        head += reviewed.to_keep(record, scope, definition)
        default_name = parsed_input.name
    return head, default_name, not_covered


def _refuse_what_nobody_can_see(canon_id: str, record: Mapping[str, Any], base: Path) -> None:
    """Refuse a review of an asset's numbers where its page shows something that is not built, or not on this computer: it would be of that too."""
    from chartbook.run import in_its_folder

    now, pinned = reviewed.shown_of(record), bool(record.get(_PINNED))
    waits = [(name, value) for name, value in (now or {}).items() if isinstance(value, pages.Unsure) or (value is None and not pinned)]
    if not waits and (now is not None or not pinned):
        return
    why = reviewed.cannot_be_checked(waits, record).removeprefix(f"{reviewed.CANNOT}").removeprefix(":").removesuffix(reviewed.BRING_IT).strip()
    of = f"A review of the {reviewed.numbers_or_file(record.get('kind'))} of {canon_id} is of all that its page shows"
    if pinned and getattr(record.get(reviewed.SHOWN_HERE), "unreadable", False):
        raise ValueError(f"{of}, and {why}.\nWhen its owner has mended it, pin the version since:\n  chartbook lock inputs --update{in_its_folder(base)}")
    if pinned:
        raise ValueError(f"{of}, and {why}.\nTo bring that version here:\n  chartbook lock inputs{in_its_folder(base)}")
    raise ValueError(f"{of}: wait {why}. Build the project first, or use --scope definition to review its specification.")


def check_target(project_dir: Union[str, Path], asset_ref: str, scope: Optional[str] = None, reviewed_at: Any = None) -> None:
    """Refuse *asset_ref* where :func:`add_review` would, for its name, its scope or its date: said before anything else is asked of a review.

    A line that says how to give a verdict names the asset again, and one
    that is misspelled would be typed twice.
    """
    _what_is_reviewed(Path(project_dir).resolve(), asset_ref, scope)
    _refuse_no_date(reviewed_at)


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
) -> ReviewEntry:
    """Append one hash-bound ``[[review]]`` table using ``tomlkit`` without reformatting existing content.

    Computes ``spec_hash`` (when ``scope = "definition"``) or ``content_hash``
    (when ``scope = "value"``, the default) automatically, fills ``reviewed_at``
    as UTC RFC 3339 ``Z`` unless already provided, and writes atomically.

    When *asset_ref* names one of the pipeline's dependencies rather than an
    asset, the review is of that whole dependency at the commit
    ``chartbook.lock`` pins (``pipeline`` and ``commit`` in the file), and
    vouches for every asset of it; it takes no *scope*.
    """
    base = Path(project_dir).resolve()
    fields_in = dict(extra_fields or {})
    bad_reserved = sorted(set(fields_in) & RESERVED_REVIEW_KEYS)
    if bad_reserved:
        raise ValueError(
            f"Reserved review {'key' if len(bad_reserved) == 1 else 'keys'} {', '.join(bad_reserved)} cannot be passed in extra fields; "
            f"they are computed automatically from the target asset and --scope."
        )

    head, default_name, not_covered = _what_is_reviewed(base, asset_ref, scope, "scores" in fields_in)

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
    from chartbook.lock import _one_at_a_time
    from chartbook.manifest import load_manifest

    manifest = load_manifest(base)
    reader = _ReviewReader(manifest["project"]["id"], with_pinned_ids(manifest.get("dependencies") or {}, base), None, commits_from=base)
    # Two `review add`s at once, of one file, each read it and write it back with their own entry:
    # one at a time, so neither loses the other's (the lock a pin of chartbook.lock takes, by the file)
    head_said = dict(head)
    with _one_at_a_time(target_file):
        # The same review again (all but its time), where it is its reviewer's newest of this asset: not written
        # twice, which would count one person's word twice
        if target_file.is_file():
            entries = reader.entries(raw := tomlfile.read(target_file), str(target_file), rel_posix, f"./{rel_posix}")
            if _already_recorded(raw, entries, head_said, normalized_fields):
                found = _entry_written(entries, head_said, normalized_fields, ignore_time=True)
                if found is not None:
                    return dataclasses.replace(found, current=True, status="fresh", why=None, already=True, not_covered=not_covered)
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
    return dataclasses.replace(written, current=True, status="fresh", why=None, not_covered=not_covered)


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
            and e.kept.get(reviewed.SHOWN, {}) == head_said.get(reviewed.SHOWN, {})
        ),
        None,
    )


def _already_recorded(raw: Mapping[str, Any], entries: list, head_said: dict, fields: Mapping[str, Any]) -> bool:
    """Whether a review file, *raw* and read as *entries*, holds this review, all but its ``reviewed_at``, as its reviewer's newest of the asset and scope."""
    # In the order they were said: a merge of two branches may leave the older of two below the newer
    items = [raw["review"][i] for i in _in_order([e.to_record() for e in entries])]
    new = {**head_said, **_without_time(fields)}
    who = fields.get("reviewer")
    asset = head_said.get("asset", head_said.get("pipeline"))
    newest = None
    for item in items:
        if item.get("asset", item.get("pipeline")) != asset or item.get("scope", "value") != head_said.get("scope", item.get("scope", "value")):
            continue
        if item.get("reviewer") != who:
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
) -> list[tuple[Mapping[str, Any], str]]:
    """Those of *revs*, ``Review`` records, that are of an asset that there is not, each with what to say: it counts for nothing.

    An asset of this pipeline that it does not declare, by a typo or since
    it was renamed or removed; one of a dependency that ``chartbook.lock``
    does not pin, where it pins the dependency; and one of a pipeline that
    is no dependency. Of a dependency nothing pins yet, nothing is known,
    and nothing is said.

    :param declared: The IDs of the assets the pipeline declares.
    :param dependencies: Its ``[dependencies]``.
    """
    from chartbook import lock

    pinned: Optional[tuple[set, Collection[str]]] = None  # the dependencies pinned, and their assets: read once, where one is asked for
    found = []
    for review in revs:
        asset_id = str(review.get("asset") or "")
        if not pipeline_id or review.get("scope") == PIPELINE_SCOPE or asset_id in declared:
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
        found.append((review, f"{said}, so this review counts for nothing."))
    return found


def match_review_rule(review: Mapping[str, Any], rule: Mapping[str, Any]) -> bool:
    """Whether one *review* record satisfies a ``[[policy.reviews]]`` rule's scope & free-form match filters."""
    if not review.get("current"):
        return False
    # A review of a whole dependency at the pinned commit vouches for all of it, definition and values
    if review.get("scope", "value") not in (rule.get("scope", "value"), PIPELINE_SCOPE):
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
