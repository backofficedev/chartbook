"""Layer 1 deterministic pedigree auditing, trust-gated verifiers, and the ``chartbook.auditors`` seam.

Implements Sections 3, 4, 5, and 7 of ``docs_src/design/reviews-and-audit.md``:

- **Zero subjective probabilities or heuristic weights** in Layer 1 — strictly
  objective, verifiable facts over the asset & claim graph:
  1. Inline ``[val](#key)`` / ``[val](cb:claim/x#key)`` & LaTeX ``\\cbcheck`` integrity.
  2. Upstream hash & lockfile integrity (including ``provenance_path`` stamps).
  3. Append-only review coverage, stale value reviews, and open holes.
  4. Shared-source provenance detection (minimal LCA shared ancestors in DAGs)
     and ``unprovenanced`` flags on ``mode = "results"`` dependencies without stamps.
  5. Downstream blast-radius impact (``--impact``) with cycle-safe ``visited``
     set and ``DEEPEST = 64`` traversal cap.
  6. Automated verifier execution (``verified_by``) strictly gated behind
     ``trust_of(project_dir) == "run"`` and ``not untrusted_source()``, plus
     expired license detection across local manifests, stored indexes, and
     provenance stamps.
- **Opt-in ``chartbook.auditors`` plugin seam** following ``chartbook.stores``
  and ``chartbook.backends`` (``@functools.lru_cache``, entry-point discovery,
  zero-arg instantiation, read-only deep-copied index).
"""

from __future__ import annotations

import contextlib
import copy
import datetime as _dt
import functools
import importlib.metadata
import os
import re
import subprocess
import tempfile
import warnings
from collections import deque
from dataclasses import dataclass, field, replace
from pathlib import Path
from types import MappingProxyType
from typing import Any, Callable, Collection, Iterable, Literal, Mapping, Optional, Protocol, Sequence, Union, runtime_checkable

from chartbook import _say, _surroundings
from chartbook import check as check_mod
from chartbook import claims as claims_mod
from chartbook import config, index, lock, reviews as reviews_mod
from chartbook import older as older_mod
from chartbook import reviewed
from chartbook import to_review as to_review_mod
from chartbook.hashing import escapes
from chartbook.manifest import load_manifest
from chartbook.refs import KIND_TABLES, AssetRef, parse_asset_ref
from chartbook.run import in_its_folder
from chartbook.snapshot import safe_relative

#: Entry-point group for optional third-party or experimental claim auditors.
AUDITOR_ENTRY_POINT_GROUP = "chartbook.auditors"

#: Maximum reverse/forward graph traversal depth (matches lineage.DEEPEST).
DEEPEST = 64

#: Default per-verifier timeout in seconds.
DEFAULT_VERIFIER_TIMEOUT = 120.0

#: Strict Lean theorem identifier regex (prevents code injection in ``--stdin`` check).
_LEAN_THEOREM_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_'.]*\Z")


class TargetNotFoundError(ValueError):
    """Raised when what is to be audited is declared nowhere that is known."""


class VerifierTrustError(PermissionError):
    """Raised when ``--run-verifiers`` is invoked on an untrusted folder or store snapshot."""


# ---------------------------------------------------------------------------
# Extension seam: chartbook.auditors
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class AuditorFinding:
    """One diagnostic emitted by a :class:`ClaimAuditor` plugin."""

    code: str
    severity: Literal["error", "warning", "info"]
    asset: Optional[str]
    message: str
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "severity": self.severity,
            "asset": self.asset,
            "message": self.message,
            "details": copy.deepcopy(self.details),
        }


@dataclass(frozen=True)
class AuditorResult:
    """Structured output returned by a :class:`ClaimAuditor` plugin."""

    auditor: str
    ok: bool
    summary: str
    findings: list[AuditorFinding] = field(default_factory=list)
    data: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "auditor": self.auditor,
            "ok": self.ok,
            "summary": self.summary,
            "findings": [f.to_dict() for f in self.findings],
            "data": copy.deepcopy(self.data),
        }


@runtime_checkable
class ClaimAuditor(Protocol):
    """Read-only plugin interface for opt-in ``chartbook.auditors`` packages."""

    name: str
    description: str

    def audit(
        self,
        index: dict,
        project_root: Path,
        *,
        target: Optional[str] = None,
        options: dict[str, str] | None = None,
        trusted: bool = False,
    ) -> AuditorResult: ...


@functools.lru_cache(maxsize=None)
def _discovered_auditors() -> dict[str, importlib.metadata.EntryPoint]:
    eps = importlib.metadata.entry_points(group=AUDITOR_ENTRY_POINT_GROUP)
    return {ep.name: ep for ep in sorted(eps, key=lambda e: e.name)}


def clear_auditor_cache() -> None:
    """Clear the cached ``chartbook.auditors`` entry-point discovery table."""
    _discovered_auditors.cache_clear()


def list_auditors() -> list[str]:
    """Return sorted names of installed ``chartbook.auditors`` entry points."""
    return sorted(_discovered_auditors())


def load_auditor(name: str) -> ClaimAuditor:
    """Instantiate a registered ``chartbook.auditors`` plugin by *name*.

    :raises ValueError: If *name* is not installed, listing installed auditors.
    """
    available = _discovered_auditors()
    if name not in available:
        installed = ", ".join(sorted(available)) or "(none)"
        from chartbook._installs import is_a_tool

        # In the tool's environment, and not the project's: what is installed there is not seen from here
        beside = " It has to be installed beside the tool, in one line with what else you have there: `uv tool install --with PACKAGE chartbook-cli`." if is_a_tool() else ""
        raise ValueError(
            f"Unknown claim auditor {name!r}. Installed chartbook.auditors plugins: {installed}.{beside}"
        )
    factory = available[name].load()
    instance = factory()
    if not isinstance(instance, ClaimAuditor) and not callable(getattr(instance, "audit", None)):
        raise TypeError(
            f"Auditor plugin {name!r} ({factory!r}) does not implement an audit(...) method."
        )
    return instance


# ---------------------------------------------------------------------------
# Verifiers (static check + trust-gated execution)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class VerifierRun:
    """Result of statically checking or executing one ``verified_by`` entry."""

    tool: str
    target: str
    status: Literal["passed", "failed", "skipped", "static_ok", "static_error"]
    message: str = ""
    exit_code: Optional[int] = None
    stdout: str = ""
    stderr: str = ""
    note: str = ""

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "tool": self.tool,
            "target": self.target,
            "status": self.status,
        }
        if self.message:
            out["message"] = self.message
        if self.exit_code is not None:
            out["exit_code"] = self.exit_code
        if self.stdout:
            out["stdout"] = self.stdout
        if self.stderr:
            out["stderr"] = self.stderr
        if self.note:
            out["note"] = self.note
        return out


def verifier_label(spec: Mapping[str, Any]) -> tuple[str, str]:
    """Return ``(tool, display_target)`` for a ``verified_by`` dict."""
    tool = str(spec.get("tool") or "").strip()
    if tool == "lean":
        return tool, f"{spec.get('file', '')}::{spec.get('theorem', '')}"
    if tool == "command":
        return tool, str(spec.get("run") or "")
    return tool, str(spec.get("target") or "")


def check_verifier_static(spec: Mapping[str, Any], project_dir: Union[str, Path]) -> Optional[str]:
    """Validate referenced files of one ``verified_by`` entry without executing anything.

    Returns an error string if invalid, or ``None`` if valid.
    """
    base = Path(project_dir).resolve()
    tool = str(spec.get("tool") or "").strip()
    if tool == "pytest":
        target = str(spec.get("target") or "").strip()
        if not target:
            return "pytest verifier has an empty 'target'."
        file_part = target.split("::", 1)[0]
        plain = safe_relative(file_part)
        if plain is None:
            return f"pytest verifier path {file_part!r} is not a safe relative path inside {base}."
        resolved = base / plain
        if escapes(resolved, base) is not None:
            return f"pytest verifier path {file_part!r} escapes the pipeline directory {base}."
        if not resolved.exists():
            return f"pytest verifier file {file_part!r} does not exist."
        return None

    if tool == "lean":
        file_part = str(spec.get("file") or "").strip()
        theorem = str(spec.get("theorem") or "").strip()
        if not _LEAN_THEOREM_RE.match(theorem):
            return f"lean verifier theorem {theorem!r} is not a valid Lean identifier."
        plain = safe_relative(file_part)
        if plain is None:
            return f"lean verifier file {file_part!r} is not a safe relative path inside {base}."
        resolved = base / plain
        if escapes(resolved, base) is not None:
            return f"lean verifier file {file_part!r} escapes the pipeline directory {base}."
        if not resolved.is_file():
            return f"lean verifier file {file_part!r} does not exist."
        return None

    if tool == "command":
        cmd = str(spec.get("run") or "").strip()
        if not cmd:
            return "command verifier has an empty 'run' command."
        return None

    return None


def _lean_module_name(rel_file: str) -> str:
    no_ext = rel_file[:-5] if rel_file.endswith(".lean") else rel_file
    return ".".join(p for p in no_ext.strip("/").split("/") if p)


def _why_pytest_failed(proc: subprocess.CompletedProcess, python: str, base: Path) -> str:
    """What to say of a pytest that did not pass: that the Python it was asked of has none, where that is all that is wrong."""
    if re.search(r"^.*: No module named '?pytest'?\s*$", proc.stderr or "", re.MULTILINE):
        said = f"pytest is not installed in {python}, the Python this project's tests were run in. "
        if (base / "uv.lock").is_file() and not (base / ".venv").is_dir():
            return said + "The project has no .venv yet: run `uv sync`."
        untrusted = _surroundings.passed_over(base) if _surroundings.is_apart(base) else None
        if untrusted is not None:
            return said + (
                f"The environment in {untrusted} was not used, since that folder is not trusted to run. "
                f"If you trust it, run `chartbook trust` there."
            )
        return said + "Add pytest to the project's requirements and install them, or activate the project's environment."
    return f"pytest exited with code {proc.returncode}"


def run_verifier(spec: Mapping[str, Any], project_dir: Union[str, Path]) -> VerifierRun:
    """Execute one ``verified_by`` entry behind ChartBook's strict ``trust == 'run'`` gate.

    :raises VerifierTrustError: If ``untrusted_source()`` is True or
        ``trust_of(project_dir) != "run"``.
    """
    base = Path(project_dir).resolve()
    tool, label = verifier_label(spec)
    note = str(spec.get("note") or "")

    if config.untrusted_source():
        raise VerifierTrustError(
            "Refusing to run verifiers in untrusted-source mode (store snapshot or sandboxed render)."
        )
    level = config.trust_of(base)
    if level != "run":
        raise VerifierTrustError(
            f"Refusing to run verifiers in {base}: trust level is {level!r}, not 'run'. "
            f"Run `chartbook trust` in this folder to authorize code execution."
        )

    static_err = check_verifier_static(spec, base)
    if static_err is not None:
        return VerifierRun(tool=tool, target=label, status="failed", message=static_err, note=note)

    timeout = float(spec.get("timeout") or DEFAULT_VERIFIER_TIMEOUT)
    environment = _surroundings.for_a_script(os.environ, base)

    if tool == "pytest":
        target = str(spec["target"]).strip()
        # Where ChartBook is installed by itself, its own Python has nothing that the test imports
        python = _surroundings.project_python(base, "pytest")
        try:
            # A bytecode cache of its own, empty: Python takes a cached file for current by its size and whole
            # second, so a test (or what it imports) edited to the same length within a second of an earlier
            # run, this command's or one by hand, was passed on what it said before
            with tempfile.TemporaryDirectory(prefix="chartbook-verify-", ignore_cleanup_errors=True) as cache:
                proc = subprocess.run(
                    [python, "-m", "pytest", "-q", target],
                    env={**environment, "PYTHONPYCACHEPREFIX": cache},
                    cwd=base,
                    capture_output=True,
                    text=True,
                    timeout=timeout,
                    encoding="utf-8",
                    errors="replace",
                )
        except subprocess.TimeoutExpired:
            return VerifierRun(
                tool=tool, target=label, status="failed",
                message=f"pytest timed out after {timeout:g}s", note=note,
            )
        except OSError as err:
            return VerifierRun(tool=tool, target=label, status="failed", message=str(err), note=note)
        ok = proc.returncode == 0
        return VerifierRun(
            tool=tool,
            target=label,
            status="passed" if ok else "failed",
            message="" if ok else _why_pytest_failed(proc, python, base),
            exit_code=proc.returncode,
            stdout=proc.stdout,
            stderr=proc.stderr,
            note=note,
        )

    if tool == "lean":
        rel_file = safe_relative(str(spec["file"]).strip()) or ""
        theorem = str(spec["theorem"]).strip()
        try:
            compile_proc = subprocess.run(
                ["lake", "env", "lean", rel_file],
                cwd=base,
                env=environment,
                capture_output=True,
                text=True,
                timeout=timeout,
                encoding="utf-8",
                errors="replace",
            )
        except subprocess.TimeoutExpired:
            return VerifierRun(
                tool=tool, target=label, status="failed",
                message=f"lean compile timed out after {timeout:g}s", note=note,
            )
        except FileNotFoundError:
            return VerifierRun(
                tool=tool, target=label, status="failed",
                message="`lake` is not installed or not on PATH.", note=note,
            )
        if compile_proc.returncode != 0:
            return VerifierRun(
                tool=tool,
                target=label,
                status="failed",
                message=f"lean compile failed with exit code {compile_proc.returncode}",
                exit_code=compile_proc.returncode,
                stdout=compile_proc.stdout,
                stderr=compile_proc.stderr,
                note=note,
            )
        # Check axioms via --stdin without ever mutating the source .lean file
        mod_name = _lean_module_name(rel_file)
        stdin_src = f"import {mod_name}\n#print axioms {theorem}\n"
        try:
            ax_proc = subprocess.run(
                ["lake", "env", "lean", "--stdin"],
                input=stdin_src,
                cwd=base,
                env=environment,
                capture_output=True,
                text=True,
                timeout=timeout,
                encoding="utf-8",
                errors="replace",
            )
        except subprocess.TimeoutExpired:
            return VerifierRun(
                tool=tool, target=label, status="failed",
                message=f"lean axiom check timed out after {timeout:g}s", note=note,
            )
        combined = f"{ax_proc.stdout}\n{ax_proc.stderr}"
        if ax_proc.returncode != 0:
            return VerifierRun(
                tool=tool,
                target=label,
                status="failed",
                message=f"theorem {theorem!r} failed #print axioms check (exit {ax_proc.returncode})",
                exit_code=ax_proc.returncode,
                stdout=ax_proc.stdout,
                stderr=ax_proc.stderr,
                note=note,
            )
        if "sorryAx" in combined:
            return VerifierRun(
                tool=tool,
                target=label,
                status="failed",
                message=f"theorem {theorem!r} depends on sorryAx (incomplete proof).",
                exit_code=1,
                stdout=ax_proc.stdout,
                stderr=ax_proc.stderr,
                note=note,
            )
        return VerifierRun(
            tool=tool,
            target=label,
            status="passed",
            exit_code=0,
            stdout=ax_proc.stdout,
            stderr=ax_proc.stderr,
            note=note,
        )

    if tool == "command":
        run_cmd = str(spec["run"]).strip()
        try:
            proc = subprocess.run(
                run_cmd,
                shell=True,
                cwd=base,
                env=environment,
                capture_output=True,
                text=True,
                timeout=timeout,
                encoding="utf-8",
                errors="replace",
            )
        except subprocess.TimeoutExpired:
            return VerifierRun(
                tool=tool, target=label, status="failed",
                message=f"command timed out after {timeout:g}s", note=note,
            )
        except OSError as err:
            return VerifierRun(tool=tool, target=label, status="failed", message=str(err), note=note)
        ok = proc.returncode == 0
        return VerifierRun(
            tool=tool,
            target=label,
            status="passed" if ok else "failed",
            message="" if ok else f"command exited with code {proc.returncode}",
            exit_code=proc.returncode,
            stdout=proc.stdout,
            stderr=proc.stderr,
            note=note,
        )

    return VerifierRun(
        tool=tool,
        target=label,
        status="skipped",
        message=f"unsupported verifier tool {tool!r}",
        note=note,
    )


# ---------------------------------------------------------------------------
# Layer 1 Audit & Impact Data Structures
# ---------------------------------------------------------------------------


@dataclass
class AssetReviewSummary:
    """Review coverage summary for one asset in a claim's upstream cone."""

    asset_id: str
    kind: str
    spec_hash: Optional[str] = None
    content_hash: Optional[str] = None
    #: The reviews that hold and those that are out of date, by what they are of (:data:`chartbook.reviews.WORDS`)
    current: dict[str, list[dict[str, Any]]] = field(default_factory=lambda: {word: [] for word in reviews_mod.WORDS})
    stale: dict[str, list[dict[str, Any]]] = field(default_factory=lambda: {word: [] for word in reviews_mod.WORDS})
    #: Of what is not there to compare with: not built, or of a dependency that nothing pins (:attr:`not_here`). Of a
    #: method, also where ``chartbook.lock`` pins the asset and has no hash of its definition, as of a dataframe
    unbuilt: list[dict[str, Any]] = field(default_factory=list)
    #: Reviews of the whole dependency that are not current, each with why (``why``)
    stale_pipeline: list[dict[str, Any]] = field(default_factory=list)
    open_hole: bool = False
    unprovenanced: bool = False
    #: Of another pipeline, whose own reviews of it are not read here (``[policy.dependencies] reviews``): with none
    #: recorded here, it may well be reviewed there
    theirs: bool = False
    #: Where the walk ends: the pipeline that reads it, of an asset that this project does not name and nothing here describes (:func:`is_for_this_project`)
    read_by: Optional[str] = None
    #: The ``git diff`` that shows what became of the code a review read, where the audit is of this one asset
    see_the_change: Optional[str] = None
    #: The numbers typed in its text that are not the stored ones (:data:`chartbook.reviewed.NOT_AS_STORED`)
    not_as_stored: list[dict[str, str]] = field(default_factory=list)

    @property
    def holds(self) -> bool:
        """Whether a review of any kind holds."""
        return any(self.current.values())

    @property
    def lapsed(self) -> list[str]:
        """The kinds of review that are out of date with none current in their place; one of the numbers, from before 0.9.2, is replaced by one of the method, which makes them."""
        return [word for word, revs in self.stale.items() if revs and not self.current[word] and not (word == "numbers" and self.current["method"])]

    @property
    def not_approved(self) -> list[str]:
        """The kinds of review that hold where a reviewer's last word is no approval: a rejection, a word of their own, or no verdict."""
        return [
            word for word, revs in self.current.items()
            if any(not reviews_mod.approves((r.get("fields") or {}).get("verdict")) for r in _by_reviewer(revs))
        ]

    @property
    def not_here(self) -> bool:
        """Whether it has reviews, and no build to hold them to, nor a pin that says what they are of: one from before 0.9.2 does not say a method."""
        return bool(self.unbuilt) and (not self.content_hash or not (self.holds or any(self.stale.values())))

    def to_dict(self) -> dict[str, Any]:
        return {
            "asset_id": self.asset_id,
            "kind": self.kind,
            "spec_hash": self.spec_hash,
            "content_hash": self.content_hash,
            **{f"current_{word}": list(revs) for word, revs in self.current.items()},
            **{f"stale_{word}": list(revs) for word, revs in self.stale.items()},
            "unbuilt": list(self.unbuilt),
            "stale_pipeline": list(self.stale_pipeline),
            "open_hole": self.open_hole,
            "unprovenanced": self.unprovenanced,
            "theirs": self.theirs,
            "read_by": self.read_by,
        }


@dataclass
class SharedSource:
    """A minimal shared ancestor (LCA) shared by two or more sibling claims in a cone."""

    source_id: str
    shared_by: list[str]

    def to_dict(self) -> dict[str, Any]:
        return {"source_id": self.source_id, "shared_by": list(self.shared_by)}


@dataclass
class LicenseIssue:
    """An expired or expiring upstream license found in the claim's cone."""

    asset_id: str
    expiration: str
    expired: bool
    message: str
    #: Whether the asset lies behind what this project names and pins: said, and no failure here (:func:`is_for_this_project`)
    behind: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "asset_id": self.asset_id,
            "expiration": self.expiration,
            "expired": self.expired,
            "message": self.message,
        }


@dataclass
class ClaimAuditReport:
    """Layer 1 objective pedigree audit for a single claim."""

    claim_id: str
    name: str
    spec_hash: Optional[str]
    content_hash: Optional[str]
    inline_ok: bool
    inline_errors: list[str] = field(default_factory=list)
    tex_checks_total: int = 0
    tex_errors: list[str] = field(default_factory=list)
    lock_errors: list[str] = field(default_factory=list)
    #: Whether its numbers were written before the pins moved (:func:`made_before_the_pins`)
    made_before_pins: bool = False
    #: The outputs that are older than their data (:mod:`chartbook.older`): it is one, or rests on one
    older: list[str] = field(default_factory=list)
    #: Whether it has a number at all: a claim may be words alone
    has_numbers: bool = True
    own_reviews: Optional[AssetReviewSummary] = None
    cone_assets: list[AssetReviewSummary] = field(default_factory=list)
    open_holes: list[str] = field(default_factory=list)
    shared_sources: list[SharedSource] = field(default_factory=list)
    unprovenanced_upstream: list[str] = field(default_factory=list)
    verifiers: list[VerifierRun] = field(default_factory=list)
    license_issues: list[LicenseIssue] = field(default_factory=list)
    #: Upstream assets a ``depends_on`` names that nothing describes: not declared, or not readable
    unresolved_upstream: list[str] = field(default_factory=list)
    #: Where one asset was asked for: what it and each asset upstream is made from directly, to draw the chain
    rests_on: dict[str, list[str]] = field(default_factory=dict)
    #: And the commit each asset of another pipeline is pinned at
    pinned_at: dict[str, str] = field(default_factory=dict)
    #: Whether a policy finds something wrong with it: said under it, and listed with the findings
    fails_policy: bool = False
    #: The assets ``unresolved_upstream`` is about, one for each of its sentences: what the text groups them by
    unresolved_ids: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return (
            self.inline_ok
            and not self.unresolved_upstream
            and not self.tex_errors
            and not self.lock_errors
            and not self.made_before_pins
            and not self.older
            and not any(v.status in ("failed", "static_error") for v in self.verifiers)
            and not any(li.expired and not li.behind for li in self.license_issues)
        )

    def to_dict(self) -> dict[str, Any]:
        # An asset's ID names its kind, but a dataframe's: `acme/rates:treasury`
        pipeline, _, local = self.claim_id.rpartition(":")
        kind = local.split("/", 1)[0] if "/" in local else "dataframe" if pipeline else "claim"
        return {
            "asset": self.claim_id,
            "kind": kind,
            "name": self.name,
            "spec_hash": self.spec_hash,
            "content_hash": self.content_hash,
            "ok": self.ok,
            "inline_ok": self.inline_ok,
            "inline_errors": list(self.inline_errors),
            "tex_checks_total": self.tex_checks_total,
            "tex_errors": list(self.tex_errors),
            "lock_errors": [*self.lock_errors, *(["its numbers were made before the pins moved, and it was not built since"] if self.made_before_pins else [])],
            "older": list(self.older),
            "own_reviews": self.own_reviews.to_dict() if self.own_reviews else None,
            "cone_assets": [{**c.to_dict(), "commit": self.pinned_at.get(c.asset_id)} for c in self.cone_assets],
            "open_holes": list(self.open_holes),
            "shared_sources": [s.to_dict() for s in self.shared_sources],
            "unprovenanced_upstream": list(self.unprovenanced_upstream),
            "verifiers": [v.to_dict() for v in self.verifiers],
            "license_issues": [li.to_dict() for li in self.license_issues],
            "unresolved_upstream": list(self.unresolved_upstream),
        }


@dataclass
class PolicyViolation:
    """One ``[[policy.reviews]]``, ``[policy.units]``, or ``[policy.required]`` violation."""

    rule: str
    asset: str
    severity: Literal["error", "warning"]
    message: str
    #: The ``[[policy.reviews]]`` rule that asks for the review, for a list of what is left to review
    review_rule: Optional[Mapping[str, Any]] = None
    #: The reviewers' own words for a verdict that the rule would count, were they an approval or a word it names
    own_words: Sequence[str] = ()
    #: The reviews of the asset that the rule looked at, those a dependency adopts among them
    reviews: Sequence[Mapping[str, Any]] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "rule": self.rule,
            "asset": self.asset,
            "severity": self.severity,
            "message": self.message,
        }


@dataclass
class AuditReport:
    """Aggregate Layer 1 audit report (plus any opt-in plugin auditor outputs)."""

    root: str
    claims: list[ClaimAuditReport] = field(default_factory=list)
    policy_violations: list[PolicyViolation] = field(default_factory=list)
    plugin_results: list[AuditorResult] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    #: Failures of the pipeline no audited asset owns: a \cbcheck citing no declared claim or table,
    #: one that cannot be read, a ``tex_files`` pattern refused
    problems: list[str] = field(default_factory=list)
    #: Pipeline-level (and target-cone) output lock verification from ``chartbook.lock``
    output_locks: Optional[dict[str, Any]] = None
    #: How many of the paper's citations are of a pinned dependency's claims and tables, which no entry of ``claims`` counts
    tex_checks_of_dependencies: int = 0
    #: Each number cited in the text or the paper that is not the stored one (:class:`chartbook.check.Problem`, its ``fault`` set)
    numbers: list = field(default_factory=list)
    #: Assets no audited claim or table rests on (a chart, a model, a note) that have a review out of date and none current
    reviews_out_of_date: list[AssetReviewSummary] = field(default_factory=list)
    #: Each pipeline that a claim or a table above is made from at two versions (:class:`chartbook.lineage.Apart`), with
    #: the IDs of those claims and tables (:func:`versions_apart`). It fails nothing
    versions_apart: list = field(default_factory=list)
    #: Every reviewed asset of the project that no audited claim or table rests on, those above among them
    reviewed_besides: list[AssetReviewSummary] = field(default_factory=list)
    # For what a person reads; ``--json`` has none of these:
    #: Those of ``problems`` that are a value written in the text that is not the stored one, in the order they are listed
    not_as_stored: list[str] = field(default_factory=list)
    #: How many numbers of the text (a note, a page, a notebook) are linked to a stored value and were compared with it
    linked_in_text: int = 0
    #: How many more, in the paper too, cite a dependency that is not pinned, or not fetched here, and were compared with nothing (each is in ``warnings``)
    not_compared: int = 0
    #: Whether there is no chartbook.lock while the manifest declares dependencies, and how many it declares
    no_lockfile: int = 0
    #: Which numbers were written before the pins moved (:func:`made_before_said`); each such claim is marked
    made_before_pins: str = ""
    #: The outputs that no build has written since their data changed (:mod:`chartbook.older`); asked of one asset, those it is or rests on
    older: list = field(default_factory=list)
    #: Where git ignores the lockfile that is not there, why nobody is told to commit it (:func:`chartbook.lock.kept_here_only`)
    pins_kept_here_only: str = ""
    #: The dependencies that nothing pins yet, by their ID: what is said of their assets follows from that
    not_pinned: frozenset = frozenset()
    #: Why no review was counted, where a review file cannot be read; it is among ``problems`` too
    reviews_not_read: str = ""
    #: How many assets that are not there have reviews, each a line of ``problems``
    reviewed_and_gone: int = 0
    #: ``warnings`` with the files a paper reads in that are not written yet said once (:func:`chartbook.claims.notes_said`);
    #: None where it is ``warnings`` as they are
    warnings_said: Optional[list] = None

    @property
    def tex_checks(self) -> int:
        """How many citations of the paper were checked, of this pipeline's claims and tables and of its dependencies'."""
        return sum(c.tex_checks_total for c in self.claims) + self.tex_checks_of_dependencies

    @property
    def ok(self) -> bool:
        claims_ok = all(c.ok for c in self.claims)
        policy_ok = not any(v.severity == "error" for v in self.policy_violations)
        plugins_ok = all(r.ok for r in self.plugin_results)
        outputs_ok = True if self.output_locks is None else bool(self.output_locks.get("ok", True))
        return claims_ok and policy_ok and plugins_ok and outputs_ok and not self.problems and not self.older

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "root": self.root,
            "ok": self.ok,
            # Every claim and table audited, each by its "asset" ID and its "kind"
            "assets": [c.to_dict() for c in self.claims],
            "policy_violations": [v.to_dict() for v in self.policy_violations],
            "plugin_results": [r.to_dict() for r in self.plugin_results],
            "warnings": list(self.warnings),
            "problems": list(self.problems),
            "numbers": list(self.numbers),
            "older": [one.to_dict() for one in self.older],
            "tex_checks": self.tex_checks,
            "reviews_out_of_date": [one.to_dict() for one in self.reviews_out_of_date],
            "verdicts_not_counted": verdicts_not_counted([*_every_summary(self), *self.reviewed_besides]),
            "versions_apart": list(self.versions_apart),
        }
        if self.output_locks is not None:
            out["output_locks"] = self.output_locks
        return out


@dataclass
class ImpactReport:
    """Reverse blast-radius report for ``chartbook claims audit --impact <asset-ref>``."""

    source: str
    impacted_assets: list[dict[str, Any]] = field(default_factory=list)
    impacted_claims: list[str] = field(default_factory=list)
    impacted_tex: list[dict[str, Any]] = field(default_factory=list)
    depth_capped: bool = False
    #: The catalog whose other pipelines were looked at, by their newest snapshots; None where none was read
    catalog: Optional[str] = None
    #: Why no catalog was read, in words that end a sentence
    catalog_not_read: str = ""
    #: How many other pipelines of the catalog were looked at
    pipelines_read: int = 0
    #: The pipelines of the catalog that could not be looked at, a sentence each that says why
    not_looked_at: list[str] = field(default_factory=list)
    #: The pipeline of the project that was looked at, whose own assets the text names without it; empty where none was
    pipeline: str = ""
    #: Why no project was looked at, in words that end a sentence: the answer is then the catalog's alone
    no_project: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "pipeline": self.pipeline,
            "no_project": self.no_project,
            "impacted_assets": list(self.impacted_assets),
            "impacted_claims": list(self.impacted_claims),
            "impacted_tex": list(self.impacted_tex),
            "depth_capped": self.depth_capped,
            "catalog": self.catalog,
            "catalog_not_read": self.catalog_not_read,
            "pipelines_read": self.pipelines_read,
            "not_looked_at": list(self.not_looked_at),
        }


@dataclass(frozen=True)
class Elsewhere:
    """Another pipeline as a catalog knows it: the records of the index its newest snapshot holds."""

    pipeline: str
    commit: str
    made_at: str
    store: Optional[str]
    records: Sequence[Any]
    #: Why its index was not read, in words that end a sentence: its records are then none, and the answer names it
    not_read: str = ""
    #: Where it was made: the first commit of its repository and its folder there; empty where its snapshot does not say
    made_in: tuple = ()
    #: When its earliest snapshot was made: a pipeline with the same ``made_in`` that stopped before that is likely it, by an earlier ID
    since: str = ""


def _by_another_id(root_id: Optional[str], made_in: Callable[[], tuple], elsewhere: Iterable[Elsewhere]) -> dict[str, set[str]]:
    """The other IDs that each pipeline has had: those of the same repository and folder whose last snapshot is from before its first.

    A pipeline's ID follows its repository's name, so one renamed on its
    host goes on under another ID, while what read it names the old one.
    (A fork of a project that has stopped looks the same: what is found
    by such an ID is said to be.)

    :param made_in: Says where the project's own pipeline was made: asked, of git, only of one with no snapshot under its ID yet.
    """
    known = [(one.pipeline, one.made_in, one.since or one.made_at, one.made_at) for one in elsewhere if one.made_in]
    if known and root_id is not None and not any(pipeline == root_id for pipeline, *_ in known) and (here := made_in()):
        known.append((root_id, here, "~", "~"))  # not made yet: after every time there is
    found: dict[str, set[str]] = {}
    for pipeline, where, since, _ in known:
        for other, there, _, last in known:
            if other != pipeline and there == where and last < since:
                found.setdefault(pipeline, set()).add(other)
                found.setdefault(other, set()).add(pipeline)
    return found


def _add_what_it_shows(record: dict[str, Any], owner: str, body: Any = None) -> None:
    """Add to the ``inputs`` of another pipeline's claim what its text shows and cites the numbers of (:func:`chartbook.crosslinks.inputs_it_rests_on`), which the index of a snapshot from before 0.9.3 does not have."""
    from chartbook.crosslinks import inputs_it_rests_on

    inputs = inputs_it_rests_on(record, owner, body)
    if inputs:
        record["inputs"] = inputs


def _add_reverse_edges(records: Iterable[Any], into: dict[str, list[tuple[str, str]]], named=None) -> None:
    """Add to *into*, for everything a record is made from or links to, that record and how it is reached.

    The lines of a lineage, turned around: ``inputs`` (``depends_on``),
    ``links_out`` (a ``cb:`` link or a ``\\cbcheck``, to the whole asset)
    and the ``inputs`` of a ``provenance``. A project's own index and a
    snapshot's are read the same way.

    :param named: How an input is named in a catalog (:func:`chartbook.hubs.named_in_a_catalog`), for a snapshot's index.
    """
    for rec in records:
        if not isinstance(rec, Mapping) or rec.get("kind") == "Review":
            continue
        rid = rec.get("id")
        if not isinstance(rid, str):
            continue
        for inp in rec.get("inputs") or ():
            if isinstance(inp, str):
                into.setdefault(named(inp) if named else inp, []).append((rid, "depends_on"))
        for linked in rec.get("links_out") or ():
            if isinstance(linked, str):
                # Strip #part so links to a claim part still trace back to the whole claim
                whole = linked.split("#", 1)[0]
                into.setdefault(named(whole) if named else whole, []).append((rid, "cb_link"))
        prov = rec.get("provenance")
        if isinstance(prov, Mapping):
            for pitem in prov.get("inputs") or ():
                if isinstance(pitem, Mapping) and isinstance(pitem.get("ref"), str):
                    ref = pitem["ref"].strip()
                    into.setdefault(named(ref) if named else ref, []).append((rid, "provenance"))


# ---------------------------------------------------------------------------
# Graph helpers: review summary, upstream cone, LCA shared sources, licenses
# ---------------------------------------------------------------------------


def _summarize_reviews(
    asset_id: str,
    record: Optional[Mapping[str, Any]],
    reviews_by_asset: Mapping[str, list[dict[str, Any]]],
    *,
    unprovenanced: bool = False,
) -> AssetReviewSummary:
    kind = str((record or {}).get("kind") or _guess_kind(asset_id))
    summary = AssetReviewSummary(
        asset_id=asset_id,
        kind=kind,
        spec_hash=(record or {}).get("spec_hash") or (record or {}).get("definition_hash"),
        content_hash=(record or {}).get("content_hash"),
        unprovenanced=unprovenanced,
        not_as_stored=list((record or {}).get(reviewed.NOT_AS_STORED) or ()),
    )
    owner = asset_id.rpartition(":")[0]
    covering = [r for r in reviews_by_asset.get(owner, ()) if r.get("scope") == reviews_mod.PIPELINE_SCOPE] if owner else []
    for rev in [*reviews_by_asset.get(asset_id, ()), *covering]:
        word = reviews_mod.is_of(rev)
        current = bool(rev.get("current", False))
        if rev.get("status") == "unbuilt":
            summary.unbuilt.append(rev)
        elif word != reviews_mod.PIPELINE_SCOPE:
            (summary.current if current else summary.stale)[word].append(rev)
        elif current:
            # The whole dependency, reviewed at the pinned commit: each kind of review that this asset takes
            for each in reviews_mod.scopes_of(kind.lower()):
                summary.current[each].append(rev)
        else:
            summary.stale_pipeline.append(rev)

    summary.open_hole = kind == "Claim" and not summary.holds
    return summary


def _guess_kind(asset_id: str) -> str:
    _, sep, local = asset_id.rpartition(":")
    part = local if sep else asset_id
    if "/" not in part:
        return "Dataframe"
    prefix = part.split("/", 1)[0]
    return {
        "claim": "Claim",
        "table": "Table",
        "chart": "Chart",
        "model": "Model",
        "notebook": "Notebook",
        "note": "Note",
        "file": "File",
        "dataframe": "Dataframe",
    }.get(prefix, "Asset")


def _extract_parents(
    asset_id: str,
    records_by_id: Mapping[str, Mapping[str, Any]],
    provenance_by_id: Mapping[str, Mapping[str, Any]],
) -> list[str]:
    """Direct upstream parent IDs of *asset_id* (``inputs`` + ``provenance.inputs``)."""
    parents: list[str] = []
    seen: set[str] = set()
    rec = records_by_id.get(asset_id) or {}
    owner_pipe = str(rec.get("pipeline") or asset_id.rpartition(":")[0])
    for inp in rec.get("inputs") or ():
        if isinstance(inp, str) and inp:
            norm = inp
            try:
                parsed = parse_asset_ref(inp)
                if parsed.is_local and owner_pipe:
                    norm = str(parsed.in_pipeline(owner_pipe))
            except ValueError:
                pass
            if norm not in seen:
                seen.add(norm)
                parents.append(norm)
    prov = provenance_by_id.get(asset_id) or rec.get("provenance")
    if isinstance(prov, Mapping):
        for item in prov.get("inputs") or ():
            if isinstance(item, Mapping) and isinstance(item.get("ref"), str):
                ref_id = item["ref"].strip()
                if ref_id and ref_id not in seen:
                    seen.add(ref_id)
                    parents.append(ref_id)
    return parents


def made_before_the_pins(
    manifest: Mapping[str, Any], base: Path, records: Optional[Iterable[Any]] = None, locked: Any = None,
) -> dict[str, list[str]]:
    """The claims and tables of a pipeline whose numbers were written before its pins moved, each with the pins under it that have moved since, all by ID.

    After ``chartbook lock inputs --update`` and no build, the numbers in
    git and in the text are still those of the data before, and match each
    other. What rests on none of the pins that moved is not named; one with
    no ``depends_on``, or that rests on something with none, may.
    """
    from chartbook import built

    root = str((manifest.get("project") or {}).get("id") or "")
    files: dict[str, Path] = {}
    for section in ("claims", "tables"):
        for name, entry in (manifest.get(section) or {}).items():
            declared = isinstance(entry, dict) and (entry.get("data_path") or (entry.get("path") if section == "tables" else None))
            if isinstance(declared, str) and declared.strip():
                files[str(AssetRef(kind=section[:-1], name=name).in_pipeline(root))] = Path(os.path.normpath(base / declared))
    moved = built.older_than_the_pins(base, files.values(), locked) if files and manifest.get("dependencies") else set()
    if not moved:
        return {}
    by_id = {r["id"]: r for r in (index.build_index(manifest).get("records", []) if records is None else records) if isinstance(r, dict) and isinstance(r.get("id"), str)}
    parents = {aid: _extract_parents(aid, by_id, {}) for aid in by_id}
    older = {}
    for aid in sorted(files):
        above = _compute_ancestors(aid, parents)
        says_nothing = any(not parents[one] for one in (aid, *above) if one in by_id and one.rpartition(":")[0] == root)
        if above & moved or says_nothing:
            older[aid] = sorted(above & moved or moved)
    return older


def made_before_said(older: Mapping[str, Sequence[str]], *, name_them: bool = True) -> str:
    """What to say of numbers that were written before the pins moved (:func:`made_before_the_pins`), in a sentence."""
    kinds = {_shown(aid).rpartition(":")[2].partition("/")[0] for aid in older}
    what = _say.count(len(older), kinds.pop()) if len(kinds) == 1 else f"{len(older):,} claims and tables"
    moved = sorted({_shown(aid) for under in older.values() for aid in under})
    named = f": {_say.a_few([_shown(aid).rpartition(':')[2] for aid in older], 6)}" if name_them else ""
    return f"the pins moved after the last build here ({_say.a_few(moved, 3)}), and the numbers of {what} are still the ones made before that{named}."


def _shown(asset_id: str) -> str:
    """An asset ID as people read it: with its kind (``rates:dataframe/yields``)."""
    try:
        return parse_asset_ref(asset_id).explicit_str()
    except ValueError:
        return asset_id


def is_for_this_project(named_by: Iterable[str], root: str) -> bool:
    """Whether an asset upstream that nothing here describes is wrong here: where one of the project's own assets names it.

    How far a check walks into other projects, with :func:`held_to_the_policy`: what a project names and
    pins is checked; what lies behind what it pins is its owner's to check, in its own project, and is
    where a tree ends here (as :func:`chartbook.sourcing.sources_behind` ends the sources of a chart).
    """
    return any(one.rpartition(":")[0] == root for one in named_by)


def held_to_the_policy(own: Iterable[Mapping[str, Any]], pinned: Iterable[str], described: Mapping[str, Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    """The records that a policy's rules are for: a project's own, and the assets that its ``chartbook.lock`` pins.

    Those are what ``chartbook review add`` takes a review of, so that the audit, ``chartbook run --check``
    and ``chartbook review ls`` ask for no other.

    :param pinned: The assets of the lockfile, by ID.
    :param described: What is known of each asset, by ID.
    """
    own = list(own)
    listed = {one.get("id") for one in own if isinstance(one, Mapping)}
    return [*own, *(described[aid] for aid in pinned if aid not in listed and aid in described)]


#: What to do about a repository that no command here has fetched: the pins stay where they are
_FETCH_IT = "Run `chartbook lock inputs{}`."
#: And about a snapshot that no store here has, which no command can fetch: the check of the pins says where it may be had
_SEE_THE_PINS = "`chartbook lock inputs --check{}` says what to do."


def _unresolved_said(asset_id: str, nodes: Sequence[str], parents_map: Mapping[str, list[str]], unfetched: Mapping[str, str] = MappingProxyType({}), there: str = "") -> str:
    """What to say of an upstream asset a ``depends_on`` names and nothing describes.

    :param unfetched: The dependencies whose pinned version is not on this computer, each with that and what to do: what they declare is not known here.
    :param there: `` --project-dir FOLDER`` for the command (:func:`chartbook.run.in_its_folder`).
    """
    named_by = [_shown(n) for n in nodes if asset_id in parents_map.get(n, ())]
    by = f" (in the depends_on of {', '.join(named_by)})" if named_by else ""
    try:
        ref = parse_asset_ref(asset_id)
    except ValueError:
        ref = None
    if ref is not None and ref.pipeline_id in unfetched:
        return f"{_shown(asset_id)}{by}: {unfetched[ref.pipeline_id]}"
    if ref is not None and not ref.is_local:
        return (
            f"{_shown(asset_id)}{by}: {ref.pipeline_id} declares no {ref.kind} {ref.name!r} at its pin, its folder or "
            f"its repository. Correct the name, or run `chartbook lock inputs --update {ref.pipeline}{there}`."
        )
    return f"{_shown(asset_id)}{by}: not declared in this pipeline."


def _compute_ancestors(
    start: str,
    parents_map: Mapping[str, list[str]],
) -> set[str]:
    """All strict transitive ancestors of *start* (cycle-safe, capped at ``DEEPEST``)."""
    anc: set[str] = set()
    queue: deque[tuple[str, int]] = deque([(p, 1) for p in parents_map.get(start, ())])
    while queue:
        node, depth = queue.popleft()
        if node in anc or depth > DEEPEST:
            continue
        anc.add(node)
        for parent in parents_map.get(node, ()):
            if parent not in anc:
                queue.append((parent, depth + 1))
    return anc


def _detect_shared_sources(
    root_claim_id: str,
    cone_claim_ids: list[str],
    parents_map: Mapping[str, list[str]],
) -> list[SharedSource]:
    """Detect minimal shared ancestors (LCAs) across sibling claims in *root_claim_id*'s cone.

    Two claims are considered siblings if neither is a transitive ancestor of the
    other (so a chain ``A -> B -> D`` is never misreported as A and B "sharing" D).
    In diamond DAGs (``A, B -> D -> E``), ``D`` is reported and ``E`` is pruned
    unless ``E`` is shared by a strictly larger set of claims than ``D``.
    """
    candidates = [cid for cid in cone_claim_ids if cid != root_claim_id]
    if len(candidates) < 2:
        return []

    anc_by_node: dict[str, set[str]] = {}
    all_nodes: set[str] = set(candidates)
    for cid in candidates:
        a = _compute_ancestors(cid, parents_map)
        anc_by_node[cid] = a
        all_nodes.update(a)
    for node in list(all_nodes):
        if node not in anc_by_node:
            anc_by_node[node] = _compute_ancestors(node, parents_map)

    # For every candidate ancestor `s`, find which cone claims reach `s`
    # Include `s` itself only for non-ancestral coverage; count distinct claims whose
    # ancestor set contains `s`, keeping only maximal independent sibling sets.
    reachers: dict[str, set[str]] = {}
    for cid in candidates:
        for anc in anc_by_node[cid]:
            reachers.setdefault(anc, set()).add(cid)

    # Filter to ancestors shared by at least 2 claims that aren't in a single ancestor chain
    shared_sets: dict[str, set[str]] = {}
    for src, claims_reaching in reachers.items():
        if len(claims_reaching) < 2:
            continue
        # Remove any claim in claims_reaching that is already an ancestor of another claim in claims_reaching
        independent = {
            c for c in claims_reaching
            if not any(c in anc_by_node[other] for other in claims_reaching if other != c)
        }
        if len(independent) >= 2:
            shared_sets[src] = independent

    # LCA pruning: drop ancestor `a` if there exists `b != a` where `a in anc(b)` and `shared_sets[a] <= shared_sets[b]`
    minimal: list[SharedSource] = []
    for src, covered in sorted(shared_sets.items()):
        subsumed = any(
            other != src
            and src in anc_by_node.get(other, set())
            and covered <= other_covered
            for other, other_covered in shared_sets.items()
        )
        if not subsumed:
            minimal.append(SharedSource(source_id=src, shared_by=sorted(covered)))
    return minimal


def _check_cone_licenses(
    cone_ids: Sequence[str],
    records_by_id: Mapping[str, Mapping[str, Any]],
    provenance_by_id: Mapping[str, Mapping[str, Any]],
    *,
    within_days: int = check_mod.DEFAULT_WITHIN_DAYS,
    today: Optional[_dt.date] = None,
) -> list[LicenseIssue]:
    ref_today = today or _dt.date.today()  # noqa: DTZ011 - the day it is here
    issues: list[LicenseIssue] = []
    seen: set[tuple[str, str]] = set()

    def _inspect(asset_id: str, raw_exp: Any) -> None:
        if raw_exp is None:
            return
        exp_str = str(raw_exp).strip()
        if not exp_str or exp_str.lower() in check_mod.NO_EXPIRATION_VALUES:
            return
        if (asset_id, exp_str) in seen:
            return
        seen.add((asset_id, exp_str))
        try:
            exp_date = check_mod.parse_expiration(exp_str)
        except ValueError as err:
            issues.append(LicenseIssue(asset_id=asset_id, expiration=exp_str, expired=True, message=str(err)))
            return
        if exp_date is None:
            return
        delta = (exp_date - ref_today).days
        if delta < 0:
            issues.append(
                LicenseIssue(
                    asset_id=asset_id,
                    expiration=exp_str,
                    expired=True,
                    message=f"license expired on {exp_date.isoformat()} ({_say.count(-delta, 'day')} ago).",
                )
            )
        elif delta <= within_days:
            issues.append(
                LicenseIssue(
                    asset_id=asset_id,
                    expiration=exp_str,
                    expired=False,
                    message=f"license expires on {exp_date.isoformat()} (in {_say.count(delta, 'day')}).",
                )
            )

    for aid in cone_ids:
        rec = records_by_id.get(aid) or {}
        _inspect(aid, rec.get("license_expiration"))
        prov = provenance_by_id.get(aid) or rec.get("provenance")
        if isinstance(prov, Mapping):
            for inp in prov.get("inputs") or ():
                if isinstance(inp, Mapping):
                    _inspect(str(inp.get("ref") or aid), inp.get("license_expiration"))

    return issues


# ---------------------------------------------------------------------------
# Policy evaluation ([[policy.reviews]], [policy.units], [policy.required] claims)
# ---------------------------------------------------------------------------


def _reviewer_of(review: Mapping[str, Any]) -> str:
    """Who wrote a review (:func:`chartbook.reviews.reviewer_of`); its own ID where it names nobody."""
    who = reviews_mod.reviewer_of(review.get("fields"))
    if who is not None:
        return f"{'person' if who[1] else 'program'}:{who[0]}"
    return "review:" + str(review.get("id") or id(review))


def _without_withdrawn(revs: Sequence[Mapping[str, Any]]) -> list:
    """*revs* without each current one whose reviewer has since given the same thing another ``verdict``.

    Who approves a number and later rejects it does not vouch for it, and
    the approval's file is still there. A later review of the whole
    dependency speaks for each of its assets; one of an asset also takes
    its reviewer's word back for that asset where they had vouched for the
    whole. Two reviews with one verdict, in two roles say, both stand.
    """
    from chartbook.reviews import PIPELINE_SCOPE

    said_at = reviews_mod.when_said(revs)
    of = [reviews_mod.is_of(review) for review in revs]

    def role(review) -> object:
        return (review.get("fields") or {}).get("role")

    def withdrawn(earlier, position: int) -> bool:
        verdict = (earlier.get("fields") or {}).get("verdict")
        word = of[position]
        return any(
            _reviewer_of(later) == _reviewer_of(earlier)
            and (said_at[at], at) > (said_at[position], position)
            # In another role they speak of something else: replicated as a replicator, approved as an editor
            and (role(later) == role(earlier) or None in (role(later), role(earlier)))
            and (word == PIPELINE_SCOPE or of[at] in (word, PIPELINE_SCOPE))
            and (later.get("fields") or {}).get("verdict") not in (None, verdict)
            for at, later in enumerate(revs) if later.get("current") and later is not earlier
        )

    return [r for position, r in enumerate(revs) if not withdrawn(r, position)]


def _counts_but_for_its_verdict(review: Mapping[str, Any], rule: Mapping[str, Any]) -> bool:
    """Whether a rule would count *review* had its verdict been an approval: it rejects, says a word of its own, or says nothing."""
    fields = review.get("fields") or {}
    if "verdict" in (rule.get("match") or {}) or reviews_mod.approves(fields.get("verdict")):
        return False
    return reviews_mod.match_review_rule({**review, "fields": {**fields, "verdict": "approved"}}, rule)


def evaluate_review_policies(
    records: Sequence[Mapping[str, Any]],
    policy: Optional[Mapping[str, Any]],
    *,
    reviews_by_asset: Optional[Mapping[str, Sequence[Mapping[str, Any]]]] = None,
    root: str = "",
    there: str = "",
    not_here: Collection[str] = (),
) -> list[PolicyViolation]:
    """Evaluate ``[[policy.reviews]]`` and ``[policy.units]`` over *records*.

    :param root: The pipeline that is held to the policy: a finding about
        another pipeline's asset ends with the line that reviews it here.
    :param there: `` --project-dir FOLDER`` for that line (:func:`chartbook.run.in_its_folder`).
    :param not_here: The dependencies whose own reviews count and are not on this computer: of an asset of theirs that
        lacks a review, nothing is known.

    What a policy writes is required: every finding is an error. A review of
    a whole dependency at its pinned commit counts for each of its assets.

    :param reviews_by_asset: The reviews to count, by the asset they are of;
        by default the ``Review`` records among *records*.
    """
    if not policy:
        return []
    from chartbook.missing import _quoted

    severity: Literal["error", "warning"] = "error"

    by_asset: dict[str, list[Mapping[str, Any]]] = {}
    asset_records: list[Mapping[str, Any]] = []
    seen: set[str] = set()
    for rec in records:
        if not isinstance(rec, Mapping):
            continue
        if rec.get("kind") == "Review":
            asset = rec.get("asset")
            if isinstance(asset, str) and reviews_by_asset is None:
                by_asset.setdefault(asset, []).append(rec)
        elif rec.get("kind") in ("Dataframe", "Chart", "Table", "Model", "Notebook", "Note", "File", "Claim"):
            if str(rec.get("id")) not in seen:
                seen.add(str(rec.get("id")))
                asset_records.append(rec)
    if reviews_by_asset is not None:
        by_asset = {k: list(v) for k, v in reviews_by_asset.items()}
    reviews_by_asset = by_asset

    violations: list[PolicyViolation] = []

    # 1. [[policy.reviews]] rules
    for idx, rule in enumerate(policy.get("reviews") or ()):
        kinds = set(rule.get("kinds") or ())
        min_count = int(rule.get("min_count", 1))
        scope = rule["scope"]
        label = str(rule.get("label") or f"policy.reviews[{idx}] ({scope})")
        for rec in asset_records:
            ref_dict = rec.get("ref") if isinstance(rec.get("ref"), Mapping) else {}
            kind_str = str(ref_dict.get("kind") or rec.get("kind", "")).lower()
            if kind_str not in kinds:
                continue
            aid = str(rec.get("id") or "")
            owner = aid.rpartition(":")[0]
            covering = [r for r in reviews_by_asset.get(owner, ()) if r.get("scope") == reviews_mod.PIPELINE_SCOPE]
            matched = [
                r for r in _without_withdrawn([*reviews_by_asset.get(aid, ()), *covering])
                if reviews_mod.match_review_rule(r, rule)
            ]
            # min_count counts people: two reviews by one reviewer are one (a review with no
            # `reviewer` field counts on its own). By the name alone: a review from before 0.9.2 does not
            # say that a program gave it, and was counted beside the one that the program gave since
            reviewers = {_reviewer_of(r).partition(":")[2] for r in matched}
            # Nothing is known to have changed since these: what they are of cannot be read on this computer
            unread = [r for r in _without_withdrawn(reviews_by_asset.get(aid, ())) if r.get("status") == "unbuilt" and reviews_mod.match_review_rule({**r, "current": True}, rule)]
            if len(reviewers) < min_count <= len(reviewers | {_reviewer_of(r).partition(":")[2] for r in unread}):
                violations.append(PolicyViolation(rule=label, asset=aid, severity="warning", message=f"{_not_known_here(unread, rec)}."))
            elif len(reviewers) < min_count and owner in not_here:
                violations.append(PolicyViolation(rule=label, asset=aid, severity="warning", message=f"whether {owner} has the review that this asks for is not known here: its reviews could not be read."))
            elif len(reviewers) < min_count:
                # A review of the whole dependency the rule would count, were it current: said with why it is not
                stale_whole = [
                    r for r in reviews_by_asset.get(owner, ())
                    if r.get("scope") == reviews_mod.PIPELINE_SCOPE and not r.get("current")
                    and reviews_mod.match_review_rule({**r, "current": True}, rule)
                ]
                match_desc = ", ".join(f"{k}={v!r}" for k, v in sorted((rule.get("match") or {}).items()))
                to_review = ["chartbook", "review", "add", _shown(aid), "--scope", scope, "--verdict", "approved"]
                # Reviews the rule would count but for their verdict: said, with how a rule counts a word of one's own
                no_approval = [
                    r for r in _by_reviewer(_without_withdrawn([*reviews_by_asset.get(aid, ()), *covering]))
                    if _counts_but_for_its_verdict(r, rule)
                ]
                own_words = list(dict.fromkeys(
                    str(said) for r in no_approval if (said := (r.get("fields") or {}).get("verdict")) and not to_review_mod.is_a_rejection(said)
                ))
                asks = f"requires >= {min_count} current {scope} {'review' if min_count == 1 else 'reviews'}" + (f" matching {match_desc}" if match_desc else "")
                if to_review_mod.role_asked(rule):
                    to_review += ["--set", f"role={to_review_mod.role_asked(rule)}"]
                violations.append(
                    PolicyViolation(
                        rule=label,
                        asset=aid,
                        severity=severity,
                        review_rule=rule,
                        own_words=own_words,
                        reviews=reviews_by_asset.get(aid, ()),
                        message=(
                            asks
                            + f", found {len(reviewers)}"
                            + (f" ({len(matched)} reviews, by {_say.count(len(reviewers), 'reviewer')}; min_count counts "
                               f"distinct reviewers)" if len(matched) > len(reviewers) else "")
                            + "."
                            + (
                                f" Not counted: {_format_review_tags(no_approval)}." + (f" {_own_words_said(own_words)}" if own_words else "")
                                if no_approval else ""
                            )
                            + "".join(f" {said[0].upper()}{said[1:]}" for said in _stale_pipeline_said(stale_whole[:1]))
                            + (
                                # Another pipeline's asset is reviewed here, and nothing else said how
                                f" To review it here:\n  {' '.join(_quoted(word) for word in to_review)}{there}"
                                if root and owner and owner != root else ""
                            )
                        ),
                    )
                )

    # 2. [policy.units] require_units
    units_policy = policy.get("units") if isinstance(policy.get("units"), Mapping) else None
    if units_policy:
        req_u = units_policy.get("require_units", False)
        req_claims = req_u is True or (isinstance(req_u, list) and "claims" in req_u)
        req_tables = req_u is True or (isinstance(req_u, list) and "tables" in req_u)
        req_series = req_u is True or (isinstance(req_u, list) and "series" in req_u)
        valued = {kind for kind, wanted in (("Claim", req_claims), ("Table", req_tables)) if wanted}
        if valued:
            from chartbook.indexdiff import _leaves

            for rec in asset_records:
                if rec.get("kind") not in valued:
                    continue
                noun = str(rec["kind"]).lower()
                aid = str(rec.get("id") or "")
                vals = rec.get("values")
                if isinstance(vals, Mapping):
                    for k, item in sorted(_leaves(dict(vals)).items()):
                        if isinstance(item, Mapping):
                            if item.get("unit"):
                                continue
                            raw_v = item.get("value", item.get("values"))
                        else:
                            raw_v = item
                        is_num = isinstance(raw_v, (int, float)) and not isinstance(raw_v, bool)
                        if isinstance(raw_v, list):
                            is_num = any(isinstance(x, (int, float)) and not isinstance(x, bool) for x in raw_v)
                        elif isinstance(raw_v, Mapping):
                            is_num = any(isinstance(x, (int, float)) and not isinstance(x, bool) for x in raw_v.values())
                        if is_num:
                            violations.append(
                                PolicyViolation(
                                    rule="policy.units",
                                    asset=f"{aid}#{k}",
                                    severity=severity,
                                    message=f"numeric {noun} value #{k} has no declared unit (policy.units.require_units).",
                                )
                            )
                # A keyed CSV: each numeric column needs a unit in its `units` table
                table = rec.get("table")
                if isinstance(table, Mapping):
                    key_cols = set(table.get("key_cols") or [table.get("key_col")])
                    declared = table.get("units") if isinstance(table.get("units"), Mapping) else {}
                    # Which columns hold numbers, read from every row and column when the index was built
                    # (its rows are a capped preview); a record from before that has only its rows
                    if isinstance(table.get("numeric_columns"), list):
                        numeric_cols = [c for c in table["numeric_columns"] if isinstance(c, str)]
                    else:
                        rows = [r for r in (table.get("rows") or []) if isinstance(r, Mapping)]
                        numeric_cols = [
                            col for col in table.get("columns") or []
                            if any(isinstance(r.get(col), (int, float)) and not isinstance(r.get(col), bool) for r in rows)
                        ]
                    where = "of the claim's CSV table" if noun == "claim" else "of the table"
                    for col in numeric_cols:
                        if col in key_cols or declared.get(col):
                            continue
                        violations.append(
                            PolicyViolation(
                                rule="policy.units",
                                asset=f"{aid}#{col}",
                                severity=severity,
                                message=f"numeric column {col!r} {where} has no declared unit (policy.units.require_units).",
                            )
                        )
        if req_series:
            for rec in records:
                if not isinstance(rec, Mapping) or rec.get("kind") != "Series" or not rec.get("declared"):
                    continue
                if not rec.get("unit"):
                    violations.append(
                        PolicyViolation(
                            rule="policy.units",
                            asset=str(rec.get("id") or ""),
                            severity=severity,
                            message="declared dataframe series has no unit (policy.units.require_units).",
                        )
                    )

    return violations


def _own_words_said(words: Sequence[str]) -> str:
    """What to do about a verdict in a reviewer's own words, which no rule counts unless it names it."""
    return f"A rule counts approvals; to count another verdict, name it in the rule: match = {{ verdict = {words[0]!r} }}."


def rules_not_met(violations: Iterable[PolicyViolation], root: str = "") -> list[tuple[str, str]]:
    """Each rule for reviews that is not met, once: its label, and which assets need what.

    ``("A lead approved how it is made", "claim/a, claim/b and 5 more need a method review as lead")``.
    """
    of_each: dict[tuple, list[PolicyViolation]] = {}
    for one in violations:
        if one.review_rule is not None:
            of_each.setdefault((one.rule, id(one.review_rule)), []).append(one)
    found = []
    for (label, _), those in of_each.items():
        rule = those[0].review_rule or {}
        role, many = to_review_mod.role_asked(rule), int(rule.get("min_count", 1))
        asks = f"{'a' if many == 1 else many} {rule['scope']} review{'' if many == 1 else 's'}{f' as {role}' if role else ''}"
        found.append((label, f"{_say.a_few([_here(one.asset, root) for one in those], 5)} need{'s' if len(those) == 1 else ''} {asks}"))
    return found


def policy_violations(
    manifest: Mapping[str, Any],
    base_dir: Union[str, Path],
    records: Sequence[Mapping[str, Any]],
    policy: Optional[Mapping[str, Any]],
    *,
    store=None,
) -> list[PolicyViolation]:
    """A pipeline's ``[[policy.reviews]]`` and ``[policy.units]`` findings, as ``chartbook run --check`` reports them.

    The rules cover the pipeline's own assets and the dependency assets its
    ``chartbook.lock`` pins. With ``[policy.dependencies] reviews = "adopt"``,
    the reviews each dependency commits of its own assets count too.

    :param records: The pipeline's index records, its reviews among them.
    """
    if not policy:
        return []
    base = Path(base_dir).resolve()
    by_id: dict[str, Mapping[str, Any]] = {
        r["id"]: r for r in records if isinstance(r, Mapping) and isinstance(r.get("id"), str) and r.get("kind") != "Review"
    }
    try:
        locked = lock.read_lock(base)
    except lock.LockError:
        locked = None  # `chartbook run --check` says what is wrong with the lockfile
    pinned = {aid: rec for aid, rec in locked.assets.items() if isinstance(rec, Mapping)} if locked is not None else {}
    by_id = {**pinned, **by_id}
    not_here: set[str] = set()
    reviews_by_asset: dict[str, list[Mapping[str, Any]]] = {}
    for rec in records:
        if isinstance(rec, Mapping) and rec.get("kind") == "Review" and isinstance(rec.get("asset"), str):
            asset = reviews_mod.as_the_lock_names_it(rec["asset"], manifest.get("dependencies"))
            reviews_by_asset.setdefault(asset, []).append(rec)
    if (policy.get("dependencies") or {}).get("reviews") == "adopt":
        adopted, unread = reviews_mod.adopted_reviews(base, by_id, store=store)
        not_here.update(one.not_here for one in unread if one.not_here)
        for line in unread:
            warnings.warn(check_mod.NotLookedAt(line), stacklevel=2)
        for review in reviews_mod.hold_to_the_numbers(manifest, base, adopted, by_id, own=False):
            reviews_by_asset.setdefault(review.asset, []).append(review.to_record())
    return evaluate_review_policies(
        held_to_the_policy(records, pinned, by_id),
        policy,
        reviews_by_asset=reviews_by_asset,
        root=str((manifest.get("project") or {}).get("id") or ""),
        there=in_its_folder(base_dir),
        not_here=not_here,
    )


# ---------------------------------------------------------------------------
# Public Layer 1 Entry Points: audit_claims & impact_analysis
# ---------------------------------------------------------------------------


def _load_pinned_claim_records(
    project_dir: Path,
    manifest: Mapping[str, Any],
    store=None,
    commits: Optional[dict[str, str]] = None,
) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]], set[str]]:
    """Inspect ``chartbook.lock`` + store to populate pinned upstream claim records & provenance stamps.

    :param commits: Filled with the commit each dependency is pinned at, by its ID.
    """
    from chartbook.resolve import ClaimLocation, resolve

    pinned_records: dict[str, dict[str, Any]] = {}
    provenance_by_id: dict[str, dict[str, Any]] = {}
    claims_only_deps: set[str] = set()

    locked = lock.read_lock(project_dir)
    if locked is None:
        return pinned_records, provenance_by_id, claims_only_deps

    for dep in locked.dependencies:
        if dep.get("mode") == "results" and isinstance(dep.get("id"), str):
            claims_only_deps.add(dep["id"])
        at = (dep.get("location") or {}).get("commit") if isinstance(dep.get("location"), Mapping) else None
        if commits is not None and isinstance(dep.get("id"), str) and isinstance(at, str):
            commits[dep["id"]] = at

    for asset_id, lrec in locked.assets.items():
        if not isinstance(lrec, dict):
            continue
        pinned_records[asset_id] = dict(lrec)
        if lrec.get("kind") == "Claim" and lrec.get("content_hash"):
            try:
                loc = resolve(asset_id, kind="claim", start_dirs=[project_dir])
                if isinstance(loc, ClaimLocation):
                    cdata = claims_mod.load_from_location(asset_id, loc)
                    rec_copy = dict(lrec)
                    rec_copy.setdefault("name", cdata.name)
                    rec_copy.setdefault("body", cdata.body)
                    deps_list = cdata.meta.get("depends_on") or cdata.meta.get("derived_from") or []
                    if deps_list:
                        # Normalize upstream claim's local depends_on into its owner pipeline
                        owner = lrec.get("pipeline") or asset_id.rpartition(":")[0]
                        inputs_norm: list[str] = []
                        for df_ref in deps_list:
                            try:
                                parsed = parse_asset_ref(df_ref, require_kind=False)
                                if parsed.is_local:
                                    parsed = parsed.in_pipeline(owner)
                                inputs_norm.append(str(parsed))
                            except ValueError:
                                inputs_norm.append(str(df_ref))
                        rec_copy["inputs"] = inputs_norm
                    _add_what_it_shows(rec_copy, lrec.get("pipeline") or asset_id.rpartition(":")[0])
                    if cdata.meta.get("provenance"):
                        rec_copy["provenance"] = cdata.meta["provenance"]
                        provenance_by_id[asset_id] = cdata.meta["provenance"]
                    if cdata.meta.get("verified_by"):
                        rec_copy.setdefault("verified_by", cdata.meta["verified_by"])
                    pinned_records[asset_id] = rec_copy
            except Exception:  # noqa: BLE001 - lock verification reports missing store objects separately
                pass

    return pinned_records, provenance_by_id, claims_only_deps


#: The fields of an upstream asset's entry that an audit reads: its license and what it was made from.
UPSTREAM_FIELDS = ("license_expiration", "license", "depends_on", "verified_by", "name")


def _upstream_records(project_dir: Path, manifest: Mapping[str, Any], wanted: Iterable[str], store=None, unfetched: Optional[dict] = None) -> dict[str, dict[str, Any]]:
    """The records of other pipelines' assets an audit's cone reaches, read from where each dependency is.

    For each dependency, in order: the index of the snapshot its lockfile
    entry names (or your own build of that commit), as the store holds it;
    else its folder (a ``path`` dependency) at its working state; else its
    repository at the commit the lockfile pins (a ``git`` dependency), read
    from the bare clone with no checkout. Nothing is built and nothing is
    trusted to run. An asset none of them describes is left out: the audit
    says what it can of it from the lockfile alone.

    :param unfetched: Filled with the dependencies of whose version nothing could be read here, as after a clone of a
        project whose lockfile git keeps, each with why and what to do.
    """
    from chartbook import snapshot as snapshot_mod
    from chartbook.manifest import read_merged_manifest, validate_dependencies
    from chartbook.refs import KIND_TABLES

    by_dependency: dict[str, list[AssetRef]] = {}
    for asset_id in wanted:
        try:
            ref = parse_asset_ref(asset_id)
        except ValueError:
            continue
        if not ref.is_local:
            by_dependency.setdefault(ref.pipeline_id, []).append(ref)
    if not by_dependency:
        return {}
    dependencies = manifest.get("dependencies") or {}
    if not all(isinstance(d, Mapping) and ("_resolved_path" in d or "path" not in d) for d in dependencies.values()):
        try:
            dependencies = validate_dependencies(dependencies, project_dir)  # a raw manifest's
        except ValueError:
            return {}
    try:
        locked = lock.read_lock(project_dir)
    except lock.LockError:
        locked = None
    entries = {e.get("id"): e for e in (locked.dependencies if locked else []) if isinstance(e, dict)}
    found: dict[str, dict[str, Any]] = {}

    def from_entries(refs: list[AssetRef], raw: Mapping[str, Any]) -> None:
        for ref in refs:
            table = raw.get(KIND_TABLES.get(ref.kind, ""))
            entry = table.get(ref.name) if isinstance(table, Mapping) else None
            if isinstance(entry, Mapping):
                record = {"id": str(ref), "kind": ref.kind.capitalize(), "pipeline": ref.pipeline_id}
                record.update({k: entry[k] for k in UPSTREAM_FIELDS if k in entry})
                if isinstance(entry.get("depends_on"), list):
                    record["inputs"] = [
                        str(parse_asset_ref(d).in_pipeline(ref.pipeline_id)) if parse_asset_ref(d).is_local else d
                        for d in entry["depends_on"] if isinstance(d, str)
                    ]
                if ref.kind == "claim":
                    _add_what_it_shows(record, str(ref.pipeline_id), entry.get("body"))
                found[str(ref)] = record

    for key, refs in by_dependency.items():
        declared = dependencies.get(key) or {}
        entry = entries.get(key) or {}
        why = f"the version of {key} that is pinned is not in a store here. {_SEE_THE_PINS.format(in_its_folder(project_dir))}"
        # 1. The snapshot the lockfile names, by its index
        if entry.get("snapshot"):
            try:
                from chartbook.multi_store import with_dependencies

                held = with_dependencies(project_dir) if store is None else store
                for taken in lock.read_from(entry, snapshot_mod.readable_snapshots(held)[0]):
                    records, _ = snapshot_mod.stored_index(taken, held)
                    why = ""
                    by_ref = {
                        ((r.get("ref") or {}).get("kind"), (r.get("ref") or {}).get("name")): r
                        for r in records if isinstance(r, dict) and isinstance(r.get("ref"), dict) and not r["ref"].get("part")  # a series is no dataframe
                    }
                    for ref in refs:
                        own = by_ref.get((ref.kind, ref.name))
                        if own is not None:
                            # Its snapshot names its own assets by its own ID; here they go by the name this project has for it
                            theirs = f"{str(own.get('id') or '').partition(':')[0]}:"
                            found[str(ref)] = {**own, "id": str(ref)}
                            if isinstance(own.get("inputs"), list):
                                found[str(ref)]["inputs"] = [f"{key}:{d[len(theirs):]}" if str(d).startswith(theirs) else d for d in own["inputs"]]
                            _add_what_it_shows(found[str(ref)], key)
                    break
            except Exception:  # noqa: BLE001 - a store that cannot be read says nothing here; `chartbook lock inputs --check` says why
                pass
        missing = [ref for ref in refs if str(ref) not in found]
        if not missing:
            continue
        # 2. Its folder, as it is
        if declared.get("_resolved_path"):
            try:
                raw, _ = read_merged_manifest(Path(declared["_resolved_path"]))
                from_entries(missing, raw)
                why = ""
            except (OSError, ValueError):
                pass
        # 3. Its repository, at the commit the lockfile pins
        location = entry.get("location") if isinstance(entry.get("location"), Mapping) else {}
        if not declared.get("_resolved_path") and location.get("kind") == "git" and isinstance(location.get("url"), str) and isinstance(location.get("commit"), str):
            try:
                from chartbook.gitcache import default_git_cache, local_url
                from chartbook.sourcing import manifest_in_a_commit

                cache = default_git_cache()
                url = local_url(location["url"], project_dir)
                held = cache.tree_entries(url, location["commit"])
                from_entries(missing, manifest_in_a_commit(held, functools.partial(cache.read_blobs, url, location["commit"], entries=held)))
                why = ""
            except Exception:  # noqa: BLE001 - a clone that is not fetched says nothing here
                why = why and f"the repository of {key} is not on this computer yet. {_FETCH_IT.format(in_its_folder(project_dir))}"
        if why and entry and key in dependencies and unfetched is not None:
            unfetched[key] = why
    return found


def audit_claims(
    project_dir: Union[str, Path] = ".",
    *,
    target: Optional[str] = None,
    policy: Optional[dict[str, Any]] = None,
    run_verifiers: bool = False,
    auditors: Sequence[str] = (),
    auditor_options: Optional[Mapping[str, Mapping[str, str]]] = None,
    allow_auto_auditors: bool = True,
    store=None,
    within_days: int = check_mod.DEFAULT_WITHIN_DAYS,
    today: Optional[_dt.date] = None,
    allow_untracked: bool = True,
) -> AuditReport:
    """Run Layer 1 deterministic pedigree audit over one claim or every claim of a pipeline/catalog.

    A target is a claim's name or reference (``headline``, ``claim/headline``);
    :func:`audit_assets` audits any kind.
    """
    from chartbook.textcharts import each_figure_once

    with each_figure_once():
        return _audit(
            project_dir, target=target, target_kind="claim", kinds=("Claim",), policy=policy, run_verifiers=run_verifiers,
            auditors=auditors, auditor_options=auditor_options, allow_auto_auditors=allow_auto_auditors, store=store,
            within_days=within_days, today=today, allow_untracked=allow_untracked,
        )


def audit_assets(
    project_dir: Union[str, Path] = ".",
    *,
    target: Optional[str] = None,
    policy: Optional[dict[str, Any]] = None,
    run_verifiers: bool = False,
    auditors: Sequence[str] = (),
    auditor_options: Optional[Mapping[str, Mapping[str, str]]] = None,
    allow_auto_auditors: bool = True,
    store=None,
    within_days: int = check_mod.DEFAULT_WITHIN_DAYS,
    today: Optional[_dt.date] = None,
    allow_untracked: bool = True,
    outputs: bool = True,
    also: Optional[Collection[str]] = None,
) -> AuditReport:
    """Run the Layer 1 audit over one asset of any kind, or every claim and table of a pipeline/catalog.

    A target names its kind: ``claim/headline``, ``table/returns``,
    ``dataframe/rates``, ``acme/rates:claim/spread``.

    :param outputs: Whether the outputs are held against ``chartbook.lock``,
        which hashes each of them. A run has just done so, and asks only
        how the reviews stand (:func:`reviews_to_see`).
    :param also: Assets to report on besides, by their IDs: the charts a
        paper cites. With it, even empty, each asset that one of those
        reported on rests on has a report of its own as well.
    """
    from chartbook.textcharts import each_figure_once

    with each_figure_once():
        return _audit(
            project_dir, target=target, target_kind=None, kinds=("Claim", "Table"), policy=policy, run_verifiers=run_verifiers,
            auditors=auditors, auditor_options=auditor_options, allow_auto_auditors=allow_auto_auditors, store=store,
            within_days=within_days, today=today, allow_untracked=allow_untracked, outputs=outputs, also=also,
        )


#: The faults (:data:`chartbook.units.FAULTS`) of a value that is written and is not the stored one: what to write is known
_NOT_AS_STORED = frozenset({"value", "date", "sign", "text"})


def _record_kind(kind: str) -> str:
    """A reference's kind as a record says it: ``claim`` is ``Claim``."""
    return kind[:1].upper() + kind[1:]


def _project_relative(path, base: Path) -> str:
    """A file of the paper as ``claims check-tex`` names it: relative to the project (``paper/main.tex``), absolute outside it."""
    try:
        return Path(path).resolve().relative_to(base.resolve()).as_posix()
    except (ValueError, OSError):
        return str(path)


def _as_the_check_finds(manifest: dict, base: Path, of_claims: Sequence[Any], not_compared: list) -> list:
    """The problems of the project's links and numbers as ``chartbook run --check`` lists them: one for each mistake, in its order.

    *of_claims* (:func:`chartbook.check.check_claims`) with the ``cb:``
    links that name nothing that can be read, wherever the project has
    text: a claim's or a table's own, a note, a page, the README, a
    notebook, an asset's write-up. A kind misspelled
    (``cb:claims/peak#latest``), a pipeline that is no dependency, a part
    that is none: ``chartbook run --check`` fails each
    (:func:`chartbook.check.check_crosslinks`), and the number behind such
    a link was held to nothing, so the numbers are not known to match. A
    link to an asset that is not there is said once, as the check says it.
    With them, each ``code`` that names no file, which no review would be
    told of (:func:`chartbook.check.check_code`).

    *not_compared* is added each chart whose page could not be held against
    its data, which an audit does not pass over.
    """
    return check_mod.as_listed([*check_mod.check_crosslinks(manifest, base), *check_mod.check_text_charts(manifest, base, not_compared), *not_compared, *check_mod.check_code(manifest, base), *of_claims])


def _audit(
    project_dir: Union[str, Path],
    *,
    target: Optional[str],
    target_kind: Optional[str],
    kinds: tuple[str, ...],
    policy: Optional[dict[str, Any]],
    run_verifiers: bool,
    auditors: Sequence[str],
    auditor_options: Optional[Mapping[str, Mapping[str, str]]],
    allow_auto_auditors: bool,
    store,
    within_days: int,
    today: Optional[_dt.date],
    allow_untracked: bool,
    outputs: bool = True,
    also: Optional[Collection[str]] = None,
) -> AuditReport:
    base = Path(project_dir).resolve()

    def _rel(path) -> str:
        return _project_relative(path, base)

    manifest = load_manifest(base)
    project = manifest["project"]
    root_id = project["id"]
    is_pipeline = project.get("type") == "pipeline"

    # A review file that cannot be read leaves the index with no review at all: said below as a problem, which
    # fails, and not as the index's warning above lines that say `not reviewed`
    built_index = index_without_that_warning(manifest)
    all_records = list(built_index.get("records", []))
    review_problems = _review_file_problems(manifest, base, root_id, all_records) if is_pipeline else []

    records_by_id: dict[str, dict[str, Any]] = {}
    reviews_by_asset: dict[str, list[dict[str, Any]]] = {}
    for rec in all_records:
        if not isinstance(rec, dict):
            continue
        if rec.get("kind") == "Review":
            aid = rec.get("asset")
            if isinstance(aid, str):
                reviews_by_asset.setdefault(reviews_mod.as_the_lock_names_it(aid, manifest.get("dependencies")), []).append(rec)
        elif isinstance(rec.get("id"), str):
            records_by_id[rec["id"]] = rec

    provenance_by_id: dict[str, dict[str, Any]] = {}
    claims_only_deps: set[str] = set()
    pinned_commits: dict[str, str] = {}
    lock_errors_global: list[str] = []
    #: For the text: whether there is no lockfile, and the dependencies nothing pins yet
    no_lockfile, not_pinned = 0, frozenset()
    unfetched: dict[str, str] = {}
    locked: Any = None

    pinned_recs: dict[str, dict[str, Any]] = {}
    if is_pipeline:
        pinned_recs, prov_map, co_deps = _load_pinned_claim_records(base, manifest, store=store, commits=pinned_commits)
        provenance_by_id.update(prov_map)
        claims_only_deps.update(co_deps)
        for aid, prec in pinned_recs.items():
            records_by_id.setdefault(aid, prec)
        # Check lockfile integrity when dependencies exist
        if manifest.get("dependencies"):
            declared = [str(key) for key in manifest["dependencies"]]
            try:
                locked = lock.read_lock(base)
            except lock.LockError:
                locked = None  # said below, by the check of the pins
            else:
                no_lockfile = len(declared) if locked is None else 0
                pinned = {entry.get("id") for entry in locked.dependencies} if locked is not None else set()
                not_pinned = frozenset(key for key in declared if key not in pinned)
                # A review of what nothing pins is compared with nothing: neither current nor out of date
                for aid, given in reviews_by_asset.items():
                    if aid in not_pinned or aid.rpartition(":")[0] in not_pinned:
                        reviews_by_asset[aid] = [{**rec, "status": "unbuilt", "current": False} for rec in given]
            try:
                lreport = lock.verify(base, store, read_results=True, after_a_merge=False)  # a results pin is read from git, nothing written
                for prob in lreport.stops:  # a display file the store cannot give is no part of what is audited
                    where = prob.asset or prob.dependency  # each line names what it is about, as `chartbook lock` says it
                    said = f"{where}: {prob.message}" if where else prob.message
                    if prob.kind == "not_in_store" and prob.dependency in lreport.not_in_store:  # once for all of its pins
                        said = f"{prob.dependency}: {lreport.not_in_store[prob.dependency][0]}."
                    if said not in lock_errors_global:
                        lock_errors_global.append(said)
            except Exception as err:  # noqa: BLE001
                lock_errors_global.append(str(err))

    # Resolve target claim(s)
    if target is not None:
        ref = parse_asset_ref(target, kind=target_kind) if target_kind else parse_asset_ref(target, require_kind=True)
        noun = _record_kind(ref.kind)
        if ref.part is not None:
            raise ValueError(f"Audit target {target!r} must name a whole {ref.kind} (no '#{ref.part}').")
        if ref.is_local:
            if is_pipeline:
                canon_target = str(ref.in_pipeline(root_id))
            else:
                matches = [
                    r["id"]
                    for r in all_records
                    if r.get("kind") == noun and (r.get("ref") or {}).get("name") == ref.name
                ]
                if len(matches) == 1:
                    canon_target = matches[0]
                elif not matches:
                    raise ValueError(f"{noun} {target!r} not found in catalog {root_id!r}.")
                else:
                    raise ValueError(
                        f"{noun} {target!r} is ambiguous across pipelines: {', '.join(sorted(matches))}."
                    )
        else:
            canon_target = reviews_mod.canonical_asset_id(
                ref.explicit_str(), root_id, manifest.get("dependencies") if is_pipeline else None,
                where="chartbook claims audit" if tuple(kinds) == ("Claim",) else "chartbook audit",
            )
        if canon_target not in records_by_id or records_by_id[canon_target].get("kind") != noun:
            raise TargetNotFoundError(f"No {noun.lower()} is named {_shown(canon_target)}.")
        target_ids = [canon_target]
    else:
        target_ids = sorted(
            r["id"] for r in all_records if isinstance(r, dict) and r.get("kind") in kinds and isinstance(r.get("id"), str)
        )

    # Pre-check inline claim checks and tex_files \cbcheck for pipelines
    inline_problems_by_claim: dict[str, list[str]] = {}

    def _cited(raw_ref: str) -> str:
        """The asset a citation names, as the report names it; empty where it names none that can be read."""
        try:
            tref = parse_asset_ref(raw_ref, require_kind=True)
            if tref.is_local:
                return str(AssetRef(kind=tref.kind, name=tref.name).in_pipeline(root_id))
            return reviews_mod.canonical_asset_id(
                str(AssetRef(scope=tref.scope, pipeline=tref.pipeline, kind=tref.kind, name=tref.name)),
                root_id,
                manifest.get("dependencies") if is_pipeline else None,
            )
        except ValueError:
            return ""

    tex_results_all: list[claims_mod.TexCheckResult] = []
    tex_warned: list[str] = []
    tex_notes: list[claims_mod.TexNote] = []
    tex_macro_problems: list[str] = []
    prose_problems: list[str] = []
    #: Those of the report's problems that are a value written in the text that is not the stored one
    not_as_stored: list[str] = []
    #: Where each of them stands in the order every command lists problems in (:meth:`chartbook.check.Problem.in_order`)
    order_of: dict[str, tuple] = {}
    #: Each number cited in the text that is not the stored one, as `chartbook run --check` gives it
    numbers: list[check_mod.Problem] = []
    linked_in_text, not_compared = 0, 0
    if is_pipeline:
        # Its \\cbcheck warnings are said once, in the report (tex_warned), not warned here as well
        read = check_mod.Reading()
        of_claims = check_mod.check_claims(manifest, base, allow_untracked=allow_untracked, tex_warnings=False, reading=read)
        linked_in_text = len(read.cited)
        # As a \\cbcheck of a dependency that is not pinned is: an OK that says nothing of it reads as "compared"
        uncompared = [one for one in read.not_compared if target is None or f"{root_id}:{one.table.replace('claims.', 'claim/', 1)}" in target_ids]
        not_compared = len(uncompared)
        tex_warned.extend(one.format(base) for one in uncompared)
        old_pages: list[check_mod.Problem] = []
        found = _as_the_check_finds(manifest, base, of_claims, old_pages)
        for prob in old_pages:
            # A claim that cites a point of it was held against a page that nothing here says is right
            chart = str(AssetRef(kind="chart", name=prob.table.partition(".")[2]).in_pipeline(root_id))
            for table in dict.fromkeys(one[1] for one in read.cited if one[1].startswith("claims.") and one[4].partition("#")[0] == chart):
                cid = str(AssetRef(kind="claim", name=table.partition(".")[2]).in_pipeline(root_id))
                inline_problems_by_claim.setdefault(cid, []).append(f"its numbers of {_shown(chart).rpartition(':')[2]} are those of a drawn chart that was not compared with its data")
        for prob in found:
            # A claim's own problems, and a table's (duplicate keys, unreadable or untracked data, bounds)
            section, _, cname = prob.table.partition(".")
            if section in ("claims", "tables") and cname:
                cid = str(AssetRef(kind=section[:-1], name=cname).in_pipeline(root_id))
                if prob.line is not None:  # a number in its text, where every command says it: chartbook.toml:12: ...
                    said = prob.format(base)
                    if prob.fault in _NOT_AS_STORED:
                        not_as_stored.append(said)
                        order_of.setdefault(said, prob.in_order())
                else:
                    said = f"{prob.field}: {prob.told()}" if section == "tables" and prob.field else prob.told()
                inline_problems_by_claim.setdefault(cid, []).append(said)
                if prob.fault is not None and (target is None or cid in target_ids):
                    numbers.append(prob)
            elif prob.table == "tex" and prob.fault in (None, "unlisted"):
                # A \cbval, \cbtable or \cbchart that names nothing, a macro that is not ChartBook's, a file with
                # citations that tex_files does not reach: no asset owns it
                # (a \cbcheck that fails has its fault, and is said below, by the asset it cites)
                tex_macro_problems.append(prob.format(base))
            elif prob.table != "tex":
                # A wrong number in a note, a page or a chart's docs: `chartbook run --check` fails it, so this does.
                # Under the claim or table it cites, as one in the paper is, where that is one of those audited
                link = re.search(r"\]\(cb:([^)\s#?]+)", prob.message)
                owner = _cited(link[1]) if link else ""
                if prob.ref and prob.ref.partition("#")[0] in target_ids:  # the value it cites, however the link is written
                    owner = prob.ref.partition("#")[0]
                if prob.line is not None and owner in target_ids and Path(prob.file).suffix != ".toml":
                    inline_problems_by_claim.setdefault(owner, []).append(prob.format(base))
                    if prob.fault in _NOT_AS_STORED:
                        not_as_stored.append(prob.format(base))
                        order_of.setdefault(not_as_stored[-1], prob.in_order())
                else:
                    prose_problems.append(prob.format(base))
                    if prob.fault in _NOT_AS_STORED:
                        not_as_stored.append(prose_problems[-1])
                        order_of.setdefault(not_as_stored[-1], prob.in_order())
                if prob.fault is not None and (target is None or owner in target_ids):
                    numbers.append(prob)
        try:
            tex_files = claims_mod.tex_scan_paths(manifest, base)
            if tex_files:
                tex_results_all = claims_mod.check_tex_files(tex_files, base, follow_inputs=True, notes=tex_notes)
        except ValueError as err:
            inline_problems_by_claim.setdefault("*", []).append(check_mod.Problem(base / "chartbook.toml", "project", "tex_files", str(err)).format(base))

    # Each \cbcheck's claim or table, found once: the asset it is credited to, or none (a typo, a ref not read)
    def _tex_said(tr: claims_mod.TexCheckResult) -> str:
        return check_mod.tex_problem(tr).format(base)  # as `chartbook run --check` and `claims check-tex` say it

    tex_by_asset: dict[str, list[claims_mod.TexCheckResult]] = {}
    tex_unattributed: list[claims_mod.TexCheckResult] = []
    for tr in tex_results_all:
        t_canon = _cited(tr.hit.raw_ref) if tr.hit.problem is None else ""
        if t_canon:
            tex_by_asset.setdefault(t_canon, []).append(tr)
        else:
            tex_unattributed.append(tr)

    # Other pipelines' assets the claims reach and nothing here describes: read from where each dependency is
    if is_pipeline:
        reached: set[str] = set()
        frontier = [*target_ids, *(also or ()), *(p for aid in list(records_by_id) for p in _extract_parents(aid, records_by_id, provenance_by_id))]
        # (chartbook.lock does not say what a dataframe, a table or a chart is made from; of a claim, it is read with its text)
        bare = {aid for aid, rec in records_by_id.items() if aid in pinned_recs and rec.get("kind") != "Claim" and "inputs" not in rec}
        for _ in range(DEEPEST):
            unknown = {aid for aid in frontier if (aid not in records_by_id or aid in bare) and aid not in reached}
            if not unknown:
                break
            reached |= unknown
            upstream = _upstream_records(base, manifest, unknown, store=store, unfetched=unfetched)
            for aid, urec in upstream.items():
                known = records_by_id.get(aid)
                # To what the lockfile says of an asset, what it does not say: its hashes there are those that reviews are held to
                records_by_id[aid] = urec if known is None else {**{key: urec[key] for key in ("inputs", "provenance", *UPSTREAM_FIELDS) if key in urec}, **known}
            frontier = [p for aid in upstream for p in _extract_parents(aid, records_by_id, provenance_by_id)]

    # Build parent adjacency map across all known records + provenance
    parents_map: dict[str, list[str]] = {}
    for aid in list(records_by_id):
        parents_map[aid] = _extract_parents(aid, records_by_id, provenance_by_id)

    # Active policy resolution
    from chartbook.diagnostics import get_active_policy

    active_policy = policy if policy is not None else get_active_policy(manifest)
    adopts = (active_policy.get("dependencies") or {}).get("reviews") == "adopt"
    #: The dependencies whose own reviews count and are not on this computer
    not_here: set[str] = set()
    if adopts:
        adopted, unread = reviews_mod.adopted_reviews(base, records_by_id, store=store)
        not_here.update(one.not_here for one in unread if one.not_here)
        for line in unread:
            warnings.warn(check_mod.NotLookedAt(line), stacklevel=2)
        for review in reviews_mod.hold_to_the_numbers(manifest, base, adopted, records_by_id, own=False):
            reviews_by_asset.setdefault(review.asset, []).append(review.to_record())

    older = made_before_the_pins(manifest, base, all_records, locked) if is_pipeline else {}
    left_older = older_mod.found(base, manifest=manifest) if is_pipeline else []
    older_ids = {str(parse_asset_ref(one.output).in_pipeline(root_id)): one for one in left_older}
    claim_reports: list[ClaimAuditReport] = []
    audited_ids: set[str] = set()
    to_report = deque(dict.fromkeys([*target_ids, *(aid for aid in also or () if aid in records_by_id)]))
    listed = set(to_report)
    while to_report:  # with *also*, it grows by what each rests on
        cid = to_report.popleft()
        rec = records_by_id[cid]
        # Walk transitive upstream cone (BFS, visited set, DEEPEST cap)
        cone_order: list[str] = []
        visited: set[str] = {cid}
        queue: deque[tuple[str, int]] = deque([(p, 1) for p in parents_map.get(cid, ())])
        while queue:
            node, depth = queue.popleft()
            if node in visited or depth > DEEPEST:
                continue
            visited.add(node)
            cone_order.append(node)
            for p in _extract_parents(node, records_by_id, provenance_by_id):
                if p not in visited:
                    queue.append((p, depth + 1))

        if also is not None:
            further = [aid for aid in cone_order if aid in records_by_id and aid not in listed]
            listed.update(further)
            to_report.extend(further)

        # Check unprovenanced mode="results" upstream claims
        unprovenanced_list: list[str] = []
        cone_summaries: list[AssetReviewSummary] = []
        open_holes: list[str] = []
        cone_claim_ids: list[str] = []

        own_summary = _summarize_reviews(cid, rec, reviews_by_asset)
        if target is not None and "method" in own_summary.lapsed:
            code_files = records_by_id.get(root_id, {}).get("code_files") or {}
            own_summary.see_the_change = reviews_mod.see_the_change(reviews_mod.newest_first(own_summary.stale["method"])[0], code_files, base, rec)
        if own_summary.open_hole:
            open_holes.append(cid)

        unresolved: list[str] = []
        unresolved_ids: list[str] = []
        for aid in cone_order:
            arec = records_by_id.get(aid)
            named_by = [one for one in (cid, *cone_order) if aid in parents_map.get(one, ())] if arec is None else []
            # (That a dependency's repository is not on this computer yet is said as that)
            elsewhere = arec is None and is_pipeline and aid.rpartition(":")[0] not in unfetched and not is_for_this_project(named_by, root_id)
            if arec is None and is_pipeline and not elsewhere:
                # Named here, by a depends_on or a text, and described by nothing: not declared there, or not readable
                unresolved.append(_unresolved_said(aid, [cid, *cone_order], parents_map, unfetched, in_its_folder(base)))
                unresolved_ids.append(aid)
            owner_pipe = (arec or {}).get("pipeline") or aid.rpartition(":")[0]
            kind = (arec or {}).get("kind") or _guess_kind(aid)
            # A results-mode claim says what it was made from by its own depends_on, pinned with it
            is_unprov = (
                kind == "Claim"
                and owner_pipe in claims_only_deps
                and not ((arec or {}).get("provenance") or provenance_by_id.get(aid) or (arec or {}).get("inputs"))
            )
            if is_unprov:
                unprovenanced_list.append(aid)
            asum = _summarize_reviews(aid, arec, reviews_by_asset, unprovenanced=is_unprov)
            asum.theirs = is_pipeline and not adopts and owner_pipe != root_id
            if elsewhere:
                asum.read_by, asum.open_hole = next((one.rpartition(":")[0] for one in named_by), owner_pipe), False
            cone_summaries.append(asum)
            if kind == "Claim":
                cone_claim_ids.append(aid)
                if asum.open_hole:
                    open_holes.append(aid)

        # Shared-source minimal LCA detection across cone claims
        shared = _detect_shared_sources(cid, [cid, *cone_claim_ids], parents_map)

        # Inline & TeX errors targeting this claim
        c_inline_errs = list(inline_problems_by_claim.get(cid, ()))
        c_tex_total = 0
        c_tex_errs: list[str] = []
        for tr in tex_by_asset.get(cid, ()):
            c_tex_total += 1
            if not tr.ok:
                c_tex_errs.append(_tex_said(tr))
                numbers.append(check_mod.tex_problem(tr))
                if numbers[-1].fault in _NOT_AS_STORED:
                    not_as_stored.append(c_tex_errs[-1])
                    order_of.setdefault(not_as_stored[-1], numbers[-1].in_order())
            # What is worth saying of a citation that holds (stars past p = 0.10) is a warning
            tex_warned.extend(f"{_rel(tr.hit.file)}:{tr.hit.line}: {said}" for said in tr.warnings)

        # Verifiers (static check always; execute ONLY for local pipeline claims when --run-verifiers is passed)
        verifier_runs: list[VerifierRun] = []
        raw_verifiers = rec.get("verified_by") or []
        is_local_claim = is_pipeline and rec.get("pipeline") == root_id
        for vspec in raw_verifiers:
            if not isinstance(vspec, Mapping):
                continue
            tool, label = verifier_label(vspec)
            note = str(vspec.get("note") or "")
            if not is_local_claim:
                verifier_runs.append(
                    VerifierRun(
                        tool=tool,
                        target=label,
                        status="skipped",
                        message="remote/dependency verifiers are never executed.",
                        note=note,
                    )
                )
            elif run_verifiers:
                verifier_runs.append(run_verifier(vspec, base))
            else:
                serr = check_verifier_static(vspec, base)
                verifier_runs.append(
                    VerifierRun(
                        tool=tool,
                        target=label,
                        status="static_ok" if serr is None else "static_error",
                        message=serr or "",
                        note=note,
                    )
                )

        audited_ids.update([cid, *cone_order])
        # License checks across claim + entire cone
        lic_issues = _check_cone_licenses(
            [cid, *cone_order],
            records_by_id,
            provenance_by_id,
            within_days=within_days,
            today=today,
        )
        for issue in lic_issues:
            issue.behind = is_pipeline and issue.asset_id not in pinned_recs and not is_for_this_project(
                [issue.asset_id, *(one for one in (cid, *cone_order) if issue.asset_id in parents_map.get(one, ()))], root_id)

        claim_reports.append(
            ClaimAuditReport(
                claim_id=cid,
                name=str(rec.get("name") or cid),
                spec_hash=rec.get("spec_hash"),
                content_hash=rec.get("content_hash"),
                inline_ok=not c_inline_errs,
                inline_errors=c_inline_errs,
                tex_checks_total=c_tex_total,
                tex_errors=c_tex_errs,
                lock_errors=list(lock_errors_global),
                made_before_pins=cid in older,
                # Its own, or those its body cites
                has_numbers=rec.get("kind") != "Claim" or bool(rec.get("values") or rec.get("links_out") or c_tex_total),
                older=[older_ids[aid].output for aid in (cid, *cone_order) if aid in older_ids],
                # Where the review files could not be read, nothing is said of its reviews: `not reviewed` would be a guess
                own_reviews=None if any(whole for whole, _ in review_problems) else own_summary,
                cone_assets=cone_summaries,
                open_holes=open_holes,
                shared_sources=shared,
                unprovenanced_upstream=unprovenanced_list,
                verifiers=verifier_runs,
                license_issues=lic_issues,
                unresolved_upstream=unresolved,
                unresolved_ids=unresolved_ids,
                rests_on={} if target is None else {aid: list(parents_map.get(aid, ())) for aid in (cid, *cone_order)},
                pinned_at={aid: pinned_commits[aid.rpartition(":")[0]] for aid in cone_order if aid.rpartition(":")[0] in pinned_commits},
            )
        )

    # Evaluate declarative [policy.reviews] and [policy.units]
    policy_violations = evaluate_review_policies(
        held_to_the_policy(all_records, pinned_recs, records_by_id),
        active_policy,
        reviews_by_asset=reviews_by_asset,
        root=root_id if is_pipeline else "",
        there=in_its_folder(base),
        not_here=not_here,
    )
    for one in claim_reports:
        one.fails_policy = any(v.severity == "error" and v.asset.partition("#")[0] == one.claim_id for v in policy_violations)
    if target is not None:
        # An audit of one claim covers that claim and what it rests on, not the policy's findings on others
        # A finding names an asset, or one value of it (`<id>#<key>`, of require_units)
        policy_violations = [v for v in policy_violations if not v.asset or v.asset.partition("#")[0] in audited_ids]

    # What fails and no audited asset owns: a \cbcheck of no declared claim or table (a typo), one not read,
    # a tex_files pattern refused. Said and failed, as `chartbook run --check` fails them
    report_problems: list[str] = [said for said in inline_problems_by_claim.get("*", ()) if target is not None or said not in prose_problems]
    if target is None:
        # In the order every command lists them: chartbook.toml and the notes (as the check sorted them), then the paper below
        report_problems.extend(prose_problems)
    # Reviews that cannot be read are of every asset; one of an asset that is not declared is of the whole pipeline
    report_problems.extend(said for whole, said in review_problems if whole or target is None)
    tex_of_dependencies = 0
    # A review that lapsed on an asset no claim or table above rests on: a chart, a model, a note, a dataframe
    lapsed: list[AssetReviewSummary] = []
    besides: list[AssetReviewSummary] = []
    if target is None and is_pipeline:
        for aid in sorted(reviews_by_asset):
            if aid in audited_ids or aid not in records_by_id:
                continue
            besides.append(of := _summarize_reviews(aid, records_by_id[aid], reviews_by_asset))
            if of.lapsed:
                lapsed.append(of)
    if target is None:
        credited = set(target_ids)
        for t_canon, trs in tex_by_asset.items():
            if t_canon in credited:
                continue
            tex_of_dependencies += len(trs) if t_canon in records_by_id else 0
            for tr in trs:
                if not tr.ok:
                    report_problems.append(_tex_said(tr))
                    numbers.append(check_mod.tex_problem(tr))
                    if numbers[-1].fault in _NOT_AS_STORED:
                        not_as_stored.append(report_problems[-1])
                        order_of.setdefault(not_as_stored[-1], numbers[-1].in_order())
                tex_warned.extend(f"{_rel(tr.hit.file)}:{tr.hit.line}: {said}" for said in tr.warnings)
                not_compared += tr.unchecked and t_canon not in records_by_id
        report_problems.extend(_tex_said(tr) for tr in tex_unattributed)
        numbers.extend(check_mod.tex_problem(tr) for tr in tex_unattributed if tr.hit.problem is None)
        report_problems.extend(tex_macro_problems)

    # Opt-in chartbook.auditors plugins
    report_warnings: list[str] = list(tex_warned)
    # An \input not read (an export git ignores and the build has not written; a file outside the project)
    # To a person, the files that a build has not written yet are one warning with the line that builds; --json has each
    notes_said = claims_mod.notes_said(tex_notes, base, builds=bool((manifest.get("scripts") or {}).get("build")))
    notes_each = [text for _, each in notes_said for text in each]
    report_warnings.extend(notes_each)
    if is_pipeline:
        left_behind = reviews_mod.unread_old_reviews(manifest, base)
        if left_behind:
            report_warnings.append(left_behind)
    plugin_results: list[AuditorResult] = []
    requested_auditors: list[str] = []
    merged_opts: dict[str, dict[str, str]] = {}

    if allow_auto_auditors:
        try:
            auto_names, auto_opts = config.configured_auditors()
        except ValueError as err:
            auto_names, auto_opts = [], {}
            report_warnings.append(f"Ignoring malformed [auditors] in settings.toml: {err}")
        if auto_names:
            trust_level = None if config.untrusted_source() else config.trust_of(base)
            if trust_level is None:
                msg = (
                    f"Skipping auto-enabled settings.toml {'auditor' if len(auto_names) == 1 else 'auditors'} ({', '.join(auto_names)}) "
                    f"on untrusted folder {base}. Run `chartbook trust` or pass --auditor explicitly."
                )
                report_warnings.append(msg)
                warnings.warn(check_mod.NotLookedAt(msg), stacklevel=2)
            else:
                for aname in auto_names:
                    if aname not in requested_auditors:
                        requested_auditors.append(aname)
                for aname, opts in auto_opts.items():
                    merged_opts[aname] = dict(opts)

    for aname in auditors:
        if aname not in requested_auditors:
            requested_auditors.append(aname)
    for aname, opts in (auditor_options or {}).items():
        merged_opts.setdefault(aname, {}).update({str(k): str(v) for k, v in opts.items()})

    is_trusted = (not config.untrusted_source()) and (config.trust_of(base) == "run")
    for aname in requested_auditors:
        plugin = load_auditor(aname)
        # Always pass a deep copy of the index so plugins remain strictly read-only
        res = plugin.audit(
            copy.deepcopy(built_index),
            base,
            target=target_ids[0] if target is not None else None,
            options=merged_opts.get(aname) or {},
            trusted=is_trusted,
        )
        plugin_results.append(res)

    output_locks_data: Optional[dict[str, Any]] = None
    if is_pipeline and outputs:
        req_outputs = bool((active_policy.get("locks") or {}).get("require_outputs", False))
        try:
            over = lock.verify_outputs(base, manifest=manifest, require_outputs=req_outputs)
            cone_local: Optional[set[tuple[str, str]]] = None
            if target is not None:
                cone_local = set()
                for c_rep in claim_reports:
                    candidate_ids = [c_rep.claim_id, *(ca.asset_id for ca in c_rep.cone_assets)]
                    for cand_id in candidate_ids:
                        try:
                            cref = parse_asset_ref(cand_id, require_kind=False)
                        except ValueError:
                            continue
                        same_pipe = cref.pipeline is None or cref.pipeline_id == root_id
                        if same_pipe:
                            cone_local.add((cref.kind or "dataframe", cref.name))
            if cone_local is not None:
                rel_mismatches = [c for c in over.mismatches if (c.kind, c.name) in cone_local]
                rel_unverifiable = [c for c in over.unverifiable if (c.kind, c.name) in cone_local]
                rel_orphans = [(k, n) for k, n in over.orphans if (k, n) in cone_local]
                rel_drift = [d for d in over.date_col_drift if (d[0], d[1]) in cone_local]
                rel_unlocked = [(k, n) for k, n in over.unlocked if (k, n) in cone_local]
                outputs_ok = (
                    not rel_mismatches
                    and not rel_unverifiable
                    and not rel_orphans
                    and not rel_drift
                    and not (req_outputs and bool(rel_unlocked))
                )
            else:
                rel_unlocked = list(over.unlocked)
                outputs_ok = over.ok
            for chk in over.unbuilt_checks if cone_local is None else [c for c in over.unbuilt_checks if (c.kind, c.name) in cone_local]:
                report_warnings.append(f"output {chk.name}: unbuilt (not verified against chartbook.lock)")
            output_locks_data = {
                "ok": outputs_ok,
                "require_outputs": req_outputs,
                "checks": [
                    {
                        "name": c.name,
                        "kind": c.kind,
                        "status": c.status,
                        "detail": c.detail,
                        "message": lock.format_output_check(c),
                        **({"drift_source": c.drift_source} if c.drift_source else {}),
                        **({"in_cone": (c.kind, c.name) in cone_local} if cone_local is not None else {}),
                    }
                    for c in over.checks
                ],
                "orphans": [
                    {
                        "kind": k,
                        "name": n,
                        **({"in_cone": (k, n) in cone_local} if cone_local is not None else {}),
                    }
                    for k, n in over.orphans
                ],
                "date_col_drift": [
                    {
                        "kind": k,
                        "name": n,
                        "lock_date_col": ldc,
                        "manifest_date_col": mdc,
                        **({"in_cone": (k, n) in cone_local} if cone_local is not None else {}),
                    }
                    for k, n, ldc, mdc in over.date_col_drift
                ],
                "unlocked": [
                    {
                        "kind": k,
                        "name": n,
                        **({"in_cone": (k, n) in cone_local} if cone_local is not None else {}),
                    }
                    for k, n in over.unlocked
                ],
                "skipped_sources": list(over.skipped_sources),
            }
            if req_outputs and rel_unlocked:
                for k, n in rel_unlocked:
                    policy_violations.append(
                        PolicyViolation(
                            asset=f"{root_id}:{k}/{n}",
                            rule="locks.require_outputs",
                            message=f"{k}/{n} is not locked in chartbook.lock outputs ([policy.locks] require_outputs = true).",
                            severity="error",
                        )
                    )
        except Exception as err:  # noqa: BLE001
            output_locks_data = {
                "ok": False,
                "require_outputs": req_outputs,
                "error": str(err),
                "checks": [],
                "orphans": [],
                "date_col_drift": [],
                "unlocked": [],
                "skipped_sources": [],
            }

    warnings_said: Optional[list] = None
    if notes_each:
        as_one = [said for said, _ in notes_said]
        warnings_said = []
        for said in report_warnings:
            if said not in notes_each:
                warnings_said.append(said)
            elif as_one:
                warnings_said.extend(as_one)
                as_one = []
    return AuditReport(
        warnings_said=warnings_said,
        numbers=sorted(check_mod.placed(numbers), key=check_mod.Problem.in_order),
        tex_checks_of_dependencies=tex_of_dependencies,
        linked_in_text=linked_in_text,
        not_compared=not_compared,
        root=root_id,
        claims=claim_reports,
        policy_violations=policy_violations,
        plugin_results=plugin_results,
        warnings=report_warnings,
        problems=report_problems,
        output_locks=output_locks_data,
        reviews_out_of_date=lapsed,
        reviewed_besides=besides,
        not_as_stored=sorted(dict.fromkeys(not_as_stored), key=order_of.__getitem__) if target is None else [],
        no_lockfile=no_lockfile,
        made_before_pins=made_before_said(those, name_them=False) if (those := {c.claim_id: older[c.claim_id] for c in claim_reports if c.made_before_pins}) else "",
        older=left_older if target is None else [one for one in left_older if any(one.output in c.older for c in claim_reports)],
        pins_kept_here_only=lock.kept_here_only(base) if no_lockfile else "",
        not_pinned=not_pinned,
        reviews_not_read=next((said for whole, said in review_problems if whole), ""),
        reviewed_and_gone=sum(1 for whole, _ in review_problems if not whole and target is None),
    )


def reviews_of(project_dir: Union[str, Path]) -> tuple[str, list[AssetReviewSummary], list[str], list[PolicyViolation]]:
    """How the reviews of each asset a pipeline declares stand, as an audit reads them.

    :return: The pipeline's ID, a summary for each of its own assets in the
        order they are declared, then for each asset of a dependency that a
        review recorded here is of or that a rule asks for one of, what is wrong with a review file, and what
        the policy asks for and lacks.
    :raises ValueError: A review file cannot be read: no review is counted until it can be.
    """
    base = Path(project_dir).resolve()
    manifest = load_manifest(base)
    manifest["policy"] = check_mod.active_policy(manifest)[0]  # the catalog's, where the project has none: as the audit
    root_id = manifest["project"]["id"]
    records = [rec for rec in index_without_that_warning(manifest).get("records", []) if isinstance(rec, dict)]
    problems = _review_file_problems(manifest, base, root_id, records)
    unreadable = [said for whole, said in problems if whole]
    if unreadable:
        raise ValueError("\n".join(unreadable))
    reviews_by_asset: dict[str, list[dict[str, Any]]] = {}
    for rec in records:
        if rec.get("kind") == "Review" and isinstance(rec.get("asset"), str):
            reviews_by_asset.setdefault(reviews_mod.as_the_lock_names_it(rec["asset"], manifest.get("dependencies")), []).append(rec)
    kinds = {_record_kind(kind) for kind in KIND_TABLES}
    own = [rec for rec in records if rec.get("kind") in kinds and str(rec.get("id", "")).startswith(f"{root_id}:")]
    violations = policy_violations(manifest, base, records, manifest.get("policy"))
    asked = {one.asset: list(one.reviews) for one in violations if one.review_rule is not None and not one.asset.startswith(f"{root_id}:")}
    reviews_by_asset.update(asked)
    theirs = {asset_id for asset_id in reviews_by_asset if ":" in asset_id and not asset_id.startswith(f"{root_id}:")}
    if theirs:
        with contextlib.suppress(lock.LockError):  # the check of the pins says what is wrong with it
            pinned = lock.read_lock(base)
            own += [
                {**pinned.assets[asset_id], reviewed.NOT_AS_STORED: check_mod.typed_otherwise_where_pinned(base, asset_id)}
                for asset_id in sorted(theirs) if pinned is not None and asset_id in pinned.assets
            ]
    summaries = [_summarize_reviews(rec["id"], rec, reviews_by_asset) for rec in own]
    return root_id, summaries, [said for _, said in problems], violations


def review_state(of: AssetReviewSummary, scope: str) -> str:
    """``current``, ``out of date`` or ``none``: how the reviews of an asset's method, its text or its numbers stand."""
    return "current" if of.current[scope] else "out of date" if of.stale[scope] else "none"


def format_reviews(root: str, assets: Sequence[AssetReviewSummary], todo: Sequence[Any], problems: Sequence[str] = (), there: str = "", wide: Optional[int] = None, how: bool = True, who: Sequence[str] = ()) -> str:
    """What ``chartbook review ls`` prints: what is left to review (:mod:`chartbook.to_review`), or that nothing is reviewed yet.

    :param there: `` --project-dir FOLDER``, for a command to type from another folder.
    :param wide: The width of the terminal, where it is printed at one.
    :param who: What a line to type says of the reviewer, where nobody is at a terminal (:data:`chartbook.to_review.NAME_YOURSELF`).
    """
    if not assets:
        return f"{root} declares no asset to review."
    lines: list = []
    if todo or any(of.holds for of in assets):
        lines += to_review_mod.lines(root, assets, todo, there, who)
        roles = {item.role for item in todo if not item.waits}
        if how and roles:  # the walk leaves out what is asked of a role that nobody said is theirs
            from chartbook.missing import _quoted

            role = next(iter(roles)) if len(roles) == 1 else None
            lines += [("To go through them one at a time:", 0), (f"  chartbook review add --set {_quoted(f'role={role}')}{there}" if role else f"  chartbook review add{there}", None)]
    waiting = [of for of in assets if of.not_here and not of.holds]
    if waiting:
        widest = max(len(_here(of.asset_id, root)) for of in waiting)
        if not lines:
            lines.append((f"Reviews of {root}: {_say.count(len(assets), 'asset')}", None))
        lines += [(f"  · {_here(of.asset_id, root).ljust(widest)}   {_reviews_said(of)}", widest + 7) for of in waiting]
    elif not lines:
        lines += to_review_mod.to_begin(root, assets, there, who)
    lines += _not_counted_said(assets)
    if problems:
        lines.append((f"Reviews of {_say.count(len(problems), 'asset')} that {'is' if len(problems) == 1 else 'are'} not there:", 0))
        lines += [(f"  ! {said}", 4) for said in problems]
    return _folded(lines, wide)


def index_without_that_warning(manifest: dict, **options) -> dict:
    """:func:`chartbook.index.build_index` for what reports a review file that cannot be read as the problem it is: without its warning of the same."""
    with warnings.catch_warnings(record=True) as said:
        warnings.simplefilter("always")
        built = index.build_index(manifest, **options)
    for one in said:
        if "reviews skipped in index" not in str(one.message):
            warnings.warn_explicit(one.message, one.category, one.filename, one.lineno)
    return built


def _review_file_problems(manifest: Mapping[str, Any], base: Path, root_id: str, records: Sequence[Any]) -> list[tuple[bool, str]]:
    """What is wrong with a pipeline's review files, as ``chartbook run --check`` fails it: ``(of every asset, what to say)``.

    A file that cannot be read (git's conflict marks after a merge, a key
    that is not one) leaves no review counted, of any asset. A review of an
    asset that there is not, the pipeline's own or a dependency's, renamed
    or removed since, counts for nothing (:func:`chartbook.reviews.of_no_asset`).
    """
    found: list[tuple[bool, str]] = []
    listed = {r.get("id") for r in records if isinstance(r, Mapping) and r.get("kind") != "Review"}
    read = [r for r in records if isinstance(r, Mapping) and r.get("kind") == "Review"]
    if not read:
        try:
            reviews_mod.load_reviews(manifest, base)
        except ValueError as err:
            said = str(err).replace(f"{base}{os.sep}", "").replace(f"{base.as_posix()}/", "")
            found.append((True, f"{said.rstrip('.')}. No review of {root_id} is counted until it can be read."))
    for file, said in reviews_mod.of_no_asset(read, root_id, listed, manifest.get("dependencies") or {}, base):
        found.append((False, f"{file}: {said}"))
    return found


def _made_in(base: Path) -> tuple:
    """Where a project's pipeline is made, as its snapshots would say it (:attr:`Elsewhere.made_in`)."""
    from chartbook import snapshot

    try:
        code = snapshot.code_of(base)
    except snapshot.SnapshotError:
        return ()  # in no git repository, or one with no commit
    first = snapshot._first_commit(code.top)
    return (first, code.subdirectory) if first else ()


def impact_analysis(
    project_dir: Union[str, Path, None],
    asset_ref: str,
    *,
    command: str = "chartbook audit --impact",
    elsewhere: Iterable[Elsewhere] = (),
) -> ImpactReport:
    """Compute reverse downstream blast radius of *asset_ref* across depends_on, cb: links, and \\cbcheck.

    Uses a ``visited`` set and ``DEEPEST = 64`` cap so cyclic ``cb:`` links
    between notes/claims always terminate safely.

    The project's own assets are read from its folder. Those of other
    pipelines are known as far as *elsewhere* says: an asset found there
    has the ``snapshot`` it is known from, and is listed after the
    project's own. A paper of another pipeline is in no snapshot, so its
    citations are not found.

    With no project (*project_dir* None) the answer is the catalog's alone:
    every pipeline of *elsewhere*, the asset's own among them, and the
    reference has to name its pipeline.

    :param project_dir: The project's folder, or None where none is looked at.
    :param command: The command as typed, which an error names
        (``chartbook audit --impact`` or ``chartbook claims audit --impact``).
    :param elsewhere: The other pipelines of a catalog, each by its newest snapshot's index.
    """
    elsewhere = list(elsewhere)
    base = Path(project_dir).resolve() if project_dir is not None else None
    manifest: Mapping[str, Any] = {}
    root_id, is_pipeline, all_records = None, False, []
    if base is not None:
        manifest = load_manifest(base)
        project = manifest["project"]
        root_id = project["id"]
        is_pipeline = project.get("type") == "pipeline"
        all_records = index.build_index(manifest).get("records", [])
    records_by_id = {
        r["id"]: r for r in all_records if isinstance(r, dict) and isinstance(r.get("id"), str) and r.get("kind") != "Review"
    }

    # A cross-kind command: the reference names its kind (design §2.1)
    typed = parse_asset_ref(asset_ref, require_kind=True)
    if root_id is None:
        canon_source = _named_in_the_catalog(asset_ref, typed, elsewhere, command)
    else:
        canon_source = reviews_mod.canonical_asset_id(
            asset_ref,
            root_id,
            manifest.get("dependencies") if is_pipeline else None,
            where=command,
        )

    # Build reverse edges: parent_id -> list[(child_id, relation)]
    rev_edges: dict[str, list[tuple[str, str]]] = {}
    _add_reverse_edges(all_records, rev_edges)

    pinned_recs: Mapping = {}
    if is_pipeline:
        pinned_recs, _, _ = _load_pinned_claim_records(base, manifest)
        # What is pinned is named by its ID, and a pin holds no links
        _add_reverse_edges(({**prec, "id": pid, "links_out": ()} for pid, prec in pinned_recs.items()), rev_edges)

    # An asset of this project that it does not declare depends on nothing: never "nothing depends on it",
    # which a typo would be told as safe to change
    whose = canon_source.rpartition(":")[0]
    if is_pipeline and canon_source not in records_by_id and canon_source not in rev_edges and canon_source not in pinned_recs:
        import difflib

        if whose != root_id:
            # Another pipeline's, by the same rule: one this project does not pin cannot be told about here
            of_it = [ref for ref in pinned_recs if ref.rpartition(":")[0] == whose]
            if not of_it and whose in (manifest.get("dependencies") or {}):
                raise ValueError(f"{command}: nothing of {whose} is pinned yet. Run `chartbook lock inputs` first.")
            close = difflib.get_close_matches(canon_source, of_it, n=1)
            raise ValueError(
                f"{command}: {asset_ref!r} ({_shown(canon_source)}) is not an asset "
                + (f"chartbook.lock pins from {whose}" if of_it else f"of a pipeline that {root_id} depends on")
                + (f"; did you mean {_shown(close[0])!r}?" if close else ".")
            )
        close = difflib.get_close_matches(canon_source, list(records_by_id), n=1)
        # Suggested as it is typed here: a local reference that names its kind (dataframe/yields)
        suggestion = None
        if close:
            try:
                suggestion = parse_asset_ref(close[0]).explicit_local_name
            except ValueError:
                suggestion = None
        raise ValueError(
            f"{command}: {asset_ref!r} ({_shown(canon_source)}) is not an asset {root_id} declares"
            + (f"; did you mean {suggestion!r}?" if suggestion else ".")
        )

    # The other pipelines of a catalog, by the same lines: this project's own is read from its folder, never from its snapshot
    from chartbook.hubs import dependency_records, named_in_a_catalog

    # One pipeline by its several names: what it was called before its repository was renamed, and, of what this
    # project depends on, its key in [dependencies] where that is not its ID
    others_ids = _by_another_id(root_id, (lambda: _made_in(base)) if is_pipeline else tuple, elsewhere)
    its_id: dict[str, str] = {}
    if is_pipeline:
        with contextlib.suppress(lock.LockError):  # said by the check of the pins
            locked = lock.read_lock(base)
            its_id = {
                one["key"]: one["id"] for one in dependency_records(
                    [{**entry, "key": entry.get("id")} for entry in locked.dependencies] if locked is not None else []
                ) if "key" in one
            }
    keys_of: dict[str, set[str]] = {}
    for key, pipeline_id in its_id.items():
        keys_of.setdefault(pipeline_id, set()).add(key)

    def reached_from(asset: str) -> list[tuple[str, str, str]]:
        """What is made from an asset or links to it, each with how, and the other ID it names the asset's pipeline by."""
        owner, _, local = asset.rpartition(":")
        same = {owner, its_id.get(owner, owner)}
        same |= {key for one in tuple(same) for key in keys_of.get(one, ())}
        before = {other for one in same for other in others_ids.get(one, ())} - same
        names = [(one, "") for one in same] + [(one, one) for one in sorted(before)]
        return [(child, how, by) for one, by in names for child, how in rev_edges.get(f"{one}:{local}" if one else local, ())]

    known_from: dict[str, Elsewhere] = {}
    kind_elsewhere: dict[str, str] = {}
    pipelines_read, not_looked_at = 0, []
    for other in elsewhere:
        if other.pipeline == root_id:
            continue
        if other.not_read:
            not_looked_at.append(f"{_say.printable(other.pipeline)} was not looked at: the index of its newest snapshot ({other.commit[:7]}) {other.not_read}.")
            continue
        pipelines_read += 1
        own = [
            rec for rec in other.records
            if isinstance(rec, Mapping) and isinstance(rec.get("id"), str) and rec.get("pipeline") == other.pipeline and rec.get("publish") is not False
        ]
        about_it = next((rec for rec in other.records if isinstance(rec, Mapping) and rec.get("kind") == "Pipeline" and rec.get("id") == other.pipeline), {})
        # A dependency known by another name (`chartbook add acme/rates --as r`) is in the index under that name, with
        # the ID it was pinned from beside it: read as a catalog's site reads it, or `r:dataframe/yields` is no one's
        _add_reverse_edges(own, rev_edges, named_in_a_catalog(dependency_records(about_it.get("dependencies"))))
        for rec in own:
            if rec["id"] not in records_by_id and rec["id"] not in pinned_recs:
                known_from[rec["id"]] = other
                if isinstance(rec.get("kind"), str):
                    kind_elsewhere[rec["id"]] = rec["kind"]

    if root_id is None and canon_source not in known_from and canon_source not in rev_edges:
        # By the same rule as in a project: an asset that no snapshot has is never told as safe to change
        import difflib

        whose = canon_source.rpartition(":")[0]
        its = next(other for other in elsewhere if other.pipeline == whose)
        close = difflib.get_close_matches(canon_source, [one for one, other in known_from.items() if other is its], n=1)
        raise ValueError(
            f"{command}: {asset_ref!r} is not an asset in the newest snapshot of {_say.printable(whose)} ({its.commit[:7]})"
            + (f"; did you mean {_shown(close[0])!r}?" if close else ".")
        )

    # BFS reverse traversal with visited set and DEEPEST cap
    visited: set[str] = {canon_source}
    impacted_assets: list[dict[str, Any]] = []
    impacted_claims: list[str] = []
    depth_capped = False
    queue: deque[tuple[str, int]] = deque([(canon_source, 0)])

    while queue:
        current, depth = queue.popleft()
        if depth >= DEEPEST:
            if reached_from(current):
                depth_capped = True
            continue
        # Made from it before linked to it, where a record is both: the stronger tie is the one said
        for child, rel, by in sorted(reached_from(current), key=lambda x: (x[0], bool(x[2]), _EDGES.index(x[1]))):
            if child in visited:
                continue
            visited.add(child)
            crec = records_by_id.get(child) or {}
            ckind = str(crec.get("kind") or kind_elsewhere.get(child) or _guess_kind(child))
            found = {"id": child, "kind": ckind, "via": rel, "depth": depth + 1}
            if by:
                found["other_id"] = by
            other = known_from.get(child)
            if other is not None:
                found["snapshot"] = {"pipeline": other.pipeline, "commit": other.commit, "made_at": other.made_at, "store": other.store}
            impacted_assets.append(found)
            if ckind == "Claim":
                impacted_claims.append(child)
            queue.append((child, depth + 1))

    # Scan configured [project] tex_files for \cbcheck hits referencing source or any impacted claim
    impacted_tex: list[dict[str, Any]] = []
    if is_pipeline:
        try:
            tex_files = claims_mod.tex_scan_paths(manifest, base)
        except ValueError:
            tex_files = []
        if tex_files:
            # A \cbcheck cites a claim or a table: either one reached is a citation to look at again
            # (a table only citing what changed is not changed by it: its own cells are not watched then)
            watched = {
                canon_source, *impacted_claims,
                *(a["id"] for a in impacted_assets if a.get("kind") == "Table" and a.get("via") != "cb_link"),
            }
            # And a chart the paper shows (\cbchart), where it or what it is drawn from is what changes
            watched |= {a["id"] for a in impacted_assets if a.get("kind") == "Chart" and a.get("via") != "cb_link"}
            cited = [
                (hit.file, hit.line, f"\\cbcheck{{{hit.written}}}{{{hit.raw_ref}}}", hit.raw_ref, hit.written)
                for hit in claims_mod.scan_tex_cbchecks(tex_files, root_dir=base, follow_inputs=True) if hit.raw_ref
            ]
            cited += [(file, line, macro, ref, "") for file, line, macro, ref in claims_mod.tex_macros(tex_files, base)]
            for file, line, macro, ref, written in sorted(cited, key=lambda one: (str(one[0]), one[1])):
                try:
                    href = parse_asset_ref(ref, require_kind=True)
                    if href.kind not in ("claim", "table", "chart"):
                        continue
                    whole_ref = AssetRef(registry=href.registry, scope=href.scope, pipeline=href.pipeline, kind=href.kind, name=href.name)
                    h_canon = (
                        str(whole_ref.in_pipeline(root_id))
                        if whole_ref.is_local
                        else reviews_mod.canonical_asset_id(
                            whole_ref.explicit_str(), root_id, manifest.get("dependencies")
                        )
                    )
                except ValueError:
                    continue
                if h_canon in watched:
                    try:
                        rel_tex = file.resolve().relative_to(base).as_posix()
                    except ValueError:
                        rel_tex = str(file)
                    impacted_tex.append({"file": rel_tex, "line": line, "macro": macro, "written": written, "ref": ref, "claim": h_canon})

    return ImpactReport(
        source=canon_source,
        # The project's own first, each part in the order it was reached
        impacted_assets=sorted(impacted_assets, key=lambda one: "snapshot" in one),
        impacted_claims=sorted(impacted_claims),
        impacted_tex=impacted_tex,
        depth_capped=depth_capped,
        pipelines_read=pipelines_read,
        not_looked_at=not_looked_at,
        pipeline=root_id or "",
        no_project="" if root_id is not None else "none was named",
    )


def _named_in_the_catalog(asset_ref: str, typed: AssetRef, elsewhere: Sequence[Elsewhere], command: str) -> str:
    """The ID of an asset asked about with no project: its pipeline is one the catalog has, by its ID or by the name its ID ends in."""
    if typed.is_local:
        raise ValueError(f"{command}: {asset_ref!r} names no pipeline, and no project was looked at. Name its pipeline too: PIPELINE:{asset_ref}")
    named = reviews_mod.canonical_asset_id(asset_ref, str(typed.pipeline_id), None, where=command)
    pipeline, _, asset = named.rpartition(":")
    known = [other.pipeline for other in elsewhere]
    found = [one for one in known if one == pipeline] or [one for one in known if one.rpartition("/")[2] == pipeline]
    if len(found) != 1:
        has = f" It has: {', '.join(_say.printable(one) for one in sorted(found or known)[:8])}." if known else ""
        raise ValueError(f"{command}: {'more than one pipeline of the catalog is named' if found else 'the catalog has no pipeline'} {pipeline!r}.{has}")
    its = next(other for other in elsewhere if other.pipeline == found[0])
    if its.not_read:
        raise ValueError(f"{command}: the index of the newest snapshot of {_say.printable(its.pipeline)} ({its.commit[:7]}) {its.not_read}.")
    return f"{found[0]}:{asset}"


# ---------------------------------------------------------------------------
# Terminal formatting
# ---------------------------------------------------------------------------


def _by_reviewer(revs: Sequence[Mapping[str, Any]]) -> list:
    """*revs* with one review per reviewer (:func:`_reviewer_of`), their latest: a person is counted and named once, with what they said last."""
    kept: dict = {}
    for r, at in zip(revs, reviews_mod.when_said(revs)):
        who = _reviewer_of(r)
        if who not in kept or at >= kept[who][1]:
            kept[who] = (r, at)  # in the place of the first
    return [r for r, _ in kept.values()]


def _format_review_tags(revs: Sequence[Mapping[str, Any]]) -> str:
    parts: list[str] = []
    for r in _by_reviewer(revs):
        f = r.get("fields") or {}
        # A file written by hand may name nobody: said as that, never by a word that reads as a name
        who = f.get("reviewer") if isinstance(f.get("reviewer"), str) and f["reviewer"].strip() else "someone unnamed"
        # What they concluded, or "Bob" would read as an approval where Bob rejected it, or said nothing
        kind = reviews_mod.type_shown(f)
        more = [*([str(f["role"])] if f.get("role") else []), *([kind] if kind else []), str(f["verdict"]) if f.get("verdict") else "no verdict"]
        parts.append(f"{who} ({', '.join(more)})" if more else str(who))
    return ", ".join(parts)


def _stale_pipeline_said(revs: Sequence[Mapping[str, Any]]) -> list[str]:
    """Each stale review of a whole dependency, with who wrote it and why it is stale."""
    said = []
    for r in revs:
        why = str(r.get("why") or "the pin is not what it reviewed.")
        said.append(f"the review of the whole dependency by {_format_review_tags([r])} is out of date: {why}")
    return said


def _not_known_here(unread: Sequence[Mapping[str, Any]], record: Optional[Mapping[str, Any]] = None) -> str:
    """That reviews cannot be checked on this computer, and what it takes: nobody is asked to review again for it.

    :param record: The record of what they are of, where who asks has it.
    """
    until = "until this is built or pinned"
    if record is not None and record.get("kind") == "Chart" and not record.get("method_hash"):
        # Its chartbook.lock was written before the chart was, or by hand: no pin says what the dataframe's series are called
        until = "until chartbook.lock says what its series are called. To write that down: `chartbook lock inputs`"
    return f"the review by {_format_review_tags(unread)} cannot be checked {until}"


def _reviews_said(of: AssetReviewSummary) -> str:
    """How an asset's reviews stand, in a few words: who approved what, that one is out of date, or that there is none."""
    called = {word: reviews_mod.called(word, of.kind.lower()) for word in reviews_mod.WORDS}
    said = [
        f"{called[word]} reviewed by {_format_review_tags(revs)}"
        for word, revs in of.current.items() if revs
    ]
    said += [
        f"the review of its {called[word]} is out of date" + _what_changed(of.stale[word], f"its {called[word]}", "they" if called[word] == "numbers" else "it")
        for word in of.lapsed
    ]
    if not said and of.not_here:
        return _not_known_here(of.unbuilt)
    return "; ".join(said) or ("not reviewed here" if of.theirs else "not reviewed")


def _what_changed(stale: Sequence[Mapping[str, Any]], what: str, it: str) -> str:
    """What changed since reviews that are out of date, as the last of them says of itself (:func:`chartbook.reviewed.what_changed`): which number was what, which words were others.

    :param what: What the sentence before this has named, ``its numbers``, which is then *it*, ``they``.
    """
    why = reviews_mod.newest_first(stale)[0].get("why")
    if not isinstance(why, str) or not why:
        return f": {it} changed since"
    return f": {it} changed{why[len(what) + len(' changed'):]}" if why.startswith(f"{what} changed") else f": {why}"


def _folded(lines: Sequence, wide: Optional[int]) -> str:
    """The lines of a report as they are printed: at a terminal, prose folded between words to its width, the rest of a line under its first word.

    :param lines: ``(text, hang)``: how far the rest of a folded line is
        set in; None for a line that is never folded, as a command to
        type is not, nor a row of a table.
    :param wide: The width of the terminal; None for a file, a pipe or a test, where a line is whole.
    """
    import textwrap

    out: list[str] = []
    for text, hang in lines:
        if wide is None or hang is None or len(text) <= wide:
            out.append(text)
            continue
        whole = re.sub(r"`[^`]*`", lambda one: one.group().replace(" ", "\0"), text)  # a command in backticks is never broken
        parts = textwrap.wrap(whole, wide, subsequent_indent=" " * hang, break_long_words=False, break_on_hyphens=False)
        out.extend(part.replace("\0", " ") for part in parts)
    return "\n".join(out)


def _whole_out_of_date(summaries: Iterable[Any]) -> list:
    """The reviews of a whole dependency that are out of date with nothing current in their place, each once, under however many of its assets it stands: no line of an asset says why."""
    whole: dict = {}
    for of in summaries:
        if not of.holds:
            for r in of.stale_pipeline:
                of_what = r.get("asset") or of.asset_id.partition(":")[0]
                whole.setdefault((of_what, _reviewer_of(r), r.get("target_hash")), (of_what, r))
    if not whole:
        return []
    lines = [(f"{_say.count(len(whole), 'review')} of a whole dependency {'is' if len(whole) == 1 else 'are'} out of date:", 0)]
    return lines + [(f"  {of_what}: {said}", 4) for of_what, r in whole.values() for said in _stale_pipeline_said([r])]


def verdicts_not_counted(summaries: Iterable[Any]) -> list[dict[str, Any]]:
    """The verdicts that begin with a word of approval and are no approval, each once, of the current reviews of *summaries*.

    ``verdict`` as its reviewer wrote it, ``taken_back_by`` the words that
    take the approval back (:func:`chartbook.reviews.taken_back_by`), and
    ``review_count`` how many reviews say it. Said once for each such
    verdict, not for each asset: a rule of the policy counts none of them,
    and the reader of ``approved in principle`` beside a name is told so.
    """
    found: dict[str, dict[str, Any]] = {}
    seen: set = set()
    for of in summaries:
        for r in (one for revs in of.current.values() for one in _by_reviewer(revs)):
            verdict = (r.get("fields") or {}).get("verdict")
            back = reviews_mod.taken_back_by(verdict)
            if back is None or (r.get("id") or id(r)) in seen:
                continue
            seen.add(r.get("id") or id(r))
            written = " ".join(verdict.split())
            one = found.setdefault(written.casefold(), {"verdict": written, "taken_back_by": back, "review_count": 0})
            # Written in other capitals it is one verdict, said as one of them whichever asset is read first
            one.update(verdict=max(one["verdict"], written), review_count=one["review_count"] + 1)
    return [found[said] for said in sorted(found)]  # in one order, whichever asset is read first


def _not_counted_said(summaries: Iterable[Any]) -> list:
    """The lines for :func:`verdicts_not_counted`: how many, what counts, and each verdict with the words that take it back."""
    found = verdicts_not_counted(summaries)
    if not found:
        return []
    many = len(found)
    lines: list = [(
        f"{_say.count(many, 'verdict')} {'begins' if many == 1 else 'begin'} as an approval and {'is' if many == 1 else 'are'} not counted as one. "
        "A plain approval counts: `--verdict approved`.", 0,
    )]
    for one in found:
        why = "its question mark" if one["taken_back_by"] == "?" else f'"{one["taken_back_by"]}"'
        lines.append((f'  ! "{_say.printable(one["verdict"])}": {why} takes it back ({_say.count(one["review_count"], "review")})', 4))
    return lines


def _every_summary(report: Any) -> list:
    """Each asset's reviews once, of an :class:`AuditReport`: those audited, what they rest on, and what no claim or table rests on."""
    summaries: dict = {}
    unread_ids = {aid for c in report.claims for aid in c.unresolved_ids}  # nothing is known of what could not be read
    for of in (*(c.own_reviews for c in report.claims), *(a for c in report.claims for a in c.cone_assets), *report.reviews_out_of_date):
        if of is not None and of.asset_id not in unread_ids:
            summaries.setdefault(of.asset_id, of)
    return list(summaries.values())


def _lapsed(of) -> list[tuple]:
    """Each review of an asset that is out of date with none current in its place: of its method, of its text, of the whole dependency."""
    said: list[tuple] = [(of.asset_id, word) for word in of.lapsed]
    if not of.holds:
        # One review of a whole dependency is one review, under however many of its assets it is said
        said += [(r.get("asset"), _reviewer_of(r), r.get("target_hash")) for r in of.stale_pipeline]
    return said


def _mark(c) -> str:
    """The mark a claim's or a table's line starts with.

    A tick says that its checks pass and that it is reviewed, by reviews
    that hold and approve. ``!`` says the checks pass and a review does not
    hold, or is no approval; ``·`` that they pass and nobody reviewed it: a
    tick beside either read as "reviewed and fine".
    """
    own = c.own_reviews
    if not c.ok or c.fails_policy:
        return "✗"
    return "!" if own is None else _mark_of(own)


def _out_of_date(report: "AuditReport") -> int:
    """How many reviews the report says are out of date, each counted once."""
    of_each = [of for c in report.claims for of in (c.own_reviews, *c.cone_assets) if of is not None]
    return len({one for of in (*of_each, *report.reviews_out_of_date) for one in _lapsed(of)})


def reviews_to_see(report: "AuditReport") -> tuple[int, int]:
    """How many reviews a report says are out of date, and how many review rules of the policy are not met.

    What ``chartbook run`` says in one line after a build, counted here
    from the audit's own report so that the two cannot differ: the reviews
    as the audit's first line counts them (:func:`_out_of_date`), and the
    ``[[policy.reviews]]`` rules with a finding that fails the audit, each
    rule once, however many assets it is not met for.
    """
    rules = {v.rule for v in report.policy_violations if v.severity == "error" and not v.rule.startswith(("policy.units", "locks."))}
    return _out_of_date(report), len(rules)


def is_to_review(report: "AuditReport") -> bool:
    """Whether ``chartbook review ls`` has something to list, for a line that names it.

    The reviews a dependency adopts are its own to give again, and that list
    leaves them out unless a rule here asks for one.
    """
    def given_here(revs: Mapping[str, list]) -> dict[str, list]:
        return {word: [r for r in those if not r.get("adopted")] for word, those in revs.items()}

    ours = [replace(of, current=given_here(of.current), stale=given_here(of.stale)) for of in _every_summary(report)]
    return bool(to_review_mod.to_review(ours, report.policy_violations))


def may_say_of_reviews(manifest: Mapping[str, Any], project_dir: Union[str, Path], policy: Optional[Mapping[str, Any]]) -> bool:
    """Whether an audit of a pipeline could say anything of reviews: it records one, or its policy asks for one or adopts those of what it depends on.

    Where none of that is so, no review is out of date and no review rule
    is unmet, and a run asks the audit nothing.
    """
    policy = policy or {}
    if policy.get("reviews") or (policy.get("dependencies") or {}).get("reviews") == "adopt":
        return True
    try:
        return bool(reviews_mod.discover_review_files(manifest, project_dir))
    except (ValueError, OSError):
        return True  # review files that cannot be found as they are declared: the audit says what is wrong


def _here(asset_id: str, root: str) -> str:
    """An asset as the report names it: one of the audited pipeline's own without the pipeline (``claim/peak``)."""
    shown = _shown(asset_id)
    return shown.removeprefix(f"{root}:") if root else shown


def _listed(names: Sequence[str]) -> str:
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


def _chain_said(c, root: str) -> list[str]:
    """What one asset rests on, as a tree: each asset upstream with the commit it is pinned at, and how its reviews stand.

    Drawn where one asset was asked for (``chartbook audit claim/peak``). An
    asset that two branches reach is drawn in full once, and named after that.
    """
    if not any(c.rests_on.values()):
        return []
    of = {a.asset_id: a for a in c.cone_assets}
    rows: list[tuple[str, str]] = []
    drawn: set[str] = {c.claim_id}  # two claims may cite each other

    def draw(aid: str, before: str, last: bool) -> None:
        again = aid in drawn
        drawn.add(aid)
        at = f" at {c.pinned_at[aid][:7]}" if c.pinned_at.get(aid) else ""
        ends = of[aid].read_by if aid in of else None
        said = "above" if again else f"· read by {ends}, not by this project" if ends else f"{_mark_of(of[aid])} {_reviews_said(of[aid])}" if aid in of else "not found"
        rows.append((f"{before}{'└── ' if last else '├── '}{_here(aid, root)}{at}", said))
        below = [] if again else c.rests_on.get(aid, ())
        for position, parent in enumerate(below):
            draw(parent, before + ("    " if last else "│   "), position == len(below) - 1)

    top = c.rests_on.get(c.claim_id, ())
    for position, parent in enumerate(top):
        draw(parent, "", position == len(top) - 1)
    widest = max(len(name) for name, _ in rows)
    return [f"{_here(c.claim_id, root)} rests on:", *(f"  {name.ljust(widest)}   {said}" for name, said in rows)]


#: How an asset's reviews stand (:func:`standing`), each with the mark an audit's line starts with
STANDINGS = {"reviewed": "✓", "out_of_date": "!", "not_approved": "!", "none": "·"}


def standing(of) -> str:
    """How an asset's reviews stand, in one word of :data:`STANDINGS`. The one rule: an audit's marks and a site's badges both say this.

    ``not_approved`` where a current reviewer's last word is no approval,
    ``out_of_date`` where a review of its method or of its text is out of
    date with none current in its place, ``reviewed`` where neither
    is so and a review is current, ``none`` where there is none to count.
    """
    if of.not_approved:
        return "not_approved"
    if _lapsed(of):
        return "out_of_date"
    return "reviewed" if of.holds else "none"


def badge(of) -> str:
    """What a site's badge says of an asset's reviews: how they stand, and of which kinds. ``Reviewed: method, text``, ``Out of date: text``, ``Not reviewed``; never a bare ``Reviewed``. A kind that no person approved says who did, as an audit's line does: ``Reviewed: method, text (ai)``."""
    state = standing(of)
    if state == "none":
        return "Not reviewed"
    lead, words = {
        "not_approved": ("Not approved", of.not_approved), "out_of_date": ("Out of date", of.lapsed),
        "reviewed": ("Reviewed", [word for word, revs in of.current.items() if revs]),
    }[state]
    return f"{lead}: {', '.join(_by_whom(of, word) if state == 'reviewed' else reviews_mod.called(word, of.kind.lower()) for word in words)}"


def _by_whom(of, word: str) -> str:
    """A kind of review that holds, as a badge calls it: with the ``reviewer_type`` of those who approved it where none of them is a person, ``text (ai)``."""
    from chartbook.identity import plain_line

    called = reviews_mod.called(word, of.kind.lower())
    given = [r.get("fields") or {} for r in _by_reviewer(of.current[word])]
    types = [reviews_mod.type_shown(f) for f in given if reviews_mod.approves(f.get("verdict"))]
    if not types or None in types:
        return called
    named: dict[str, str] = {}  # one type, whatever its capitals
    for one in types:
        said = plain_line(one, 30) or "no person"
        named.setdefault(said.casefold(), said)
    return f"{called} ({', '.join(named.values())})"


def _mark_of(of) -> str:
    """The mark of how an asset's reviews stand: they hold, one does not or is no approval, or there is none."""
    return STANDINGS[standing(of)]


def in_force(revs: Sequence[Mapping[str, Any]]) -> list:
    """Those of *revs* that are in force: a reviewer has one review of each kind of an asset, and a later one takes the place of the earlier.

    As the audit names a reviewer once (:func:`_by_reviewer`): of the
    reviews that are current, a reviewer's latest; and of those that are
    not, the latest of a reviewer who has none current of that kind. The
    rest are earlier reviews, which nothing counts.
    """
    groups: dict[tuple, list] = {}
    for r in revs:
        groups.setdefault((r.get("asset"), reviews_mod.is_of(r)), []).append(r)
    kept = []
    for group in groups.values():
        current = _by_reviewer([r for r in group if r.get("current")])
        named = {_reviewer_of(r) for r in current}
        kept += current + _by_reviewer([r for r in group if not r.get("current") and _reviewer_of(r) not in named])
    return kept


#: On the record of an asset of the pipeline's own: each rule of its policy for reviews that is not met for it, as the
#: ``scope`` it asks a review of and the ``rule`` by its label. An audit prints a cross for that asset
RULES_NOT_MET = "review_rules_not_met"


def note_the_rules_not_met(records: Sequence[dict], revs: Sequence[Mapping[str, Any]], policy: Optional[Mapping[str, Any]], root: str) -> None:
    """Note on each of a pipeline's own *records* the rules for reviews that are not met for it (:data:`RULES_NOT_MET`), as its index is made: a site, a catalog too, has the record and not the policy."""
    rules = (policy or {}).get("reviews")
    if not rules:
        return
    unmet = _rules_by_asset(evaluate_review_policies([*records, *revs], {"reviews": rules}, root=root))
    for record in records:
        if record.get("id") in unmet:
            record[RULES_NOT_MET] = unmet[record["id"]]


def note_the_rules_of(records: Sequence[dict], policy: Optional[Mapping[str, Any]], root: str) -> None:
    """:func:`note_the_rules_not_met` of the pipeline *root*, whose own records and reviews are among the *records* of an index."""
    own = [r for r in records if r.get("pipeline") == root]
    note_the_rules_not_met([r for r in own if r.get("kind") != "Review"], [r for r in own if r.get("kind") == "Review"], policy, root)


def _rules_by_asset(violations: Iterable[PolicyViolation]) -> dict[str, list[dict[str, str]]]:
    from chartbook.identity import plain_line

    found: dict[str, list[dict[str, str]]] = {}
    for one in violations:
        if one.review_rule is not None and len(found.setdefault(one.asset, [])) < 20:
            found[one.asset].append({"scope": str(one.review_rule["scope"]), "rule": plain_line(one.rule, 200)})
    return found


def reviews_on_a_page(record: Mapping[str, Any], revs: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """What a site's page of *record* says of its own reviews *revs*, and a list's row of it: how they stand.

    ``state`` is :func:`standing`, ``words`` what the badge says of it
    (:func:`badge`) and ``title`` its tooltip, the words of an audit's
    line. ``in_force`` is how many reviews are in force (:func:`in_force`)
    and ``current`` how many of those are current; ``holds`` names the kinds
    of review that hold and approve, and ``lacks`` those it takes and has none
    of: a claim whose method alone was approved was not read by anyone.
    A review of a whole dependency is on the page of the pipeline that
    recorded it, and is not among an asset's own.

    A kind that a rule of the policy still asks for (:data:`RULES_NOT_MET`)
    is among those it lacks, whoever reviewed it: the audit prints a cross
    for the asset, and its badge is not green. What is reviewed otherwise is
    then ``to_review``, or ``out_of_date`` where a person's approval of that
    kind is out of date and no person has approved it as it is now.
    """
    asset_id = str(record.get("id") or "")
    of = _summarize_reviews(asset_id, record, {asset_id: [r for r in revs if r.get("scope") != reviews_mod.PIPELINE_SCOPE]})
    held = in_force(revs)
    asks = record.get(RULES_NOT_MET) or []
    lacking = [word for word in reviews_mod.WORDS if any(one["scope"] == word for one in asks)]
    holds = [word for word, those in of.current.items() if those and word not in of.not_approved and word not in lacking]
    state, words, title = standing(of), badge(of), _reviews_said(of)
    if lacking and state == "reviewed":
        called = {word: reviews_mod.called(word, of.kind.lower()) for word in reviews_mod.WORDS}
        behind = [word for word in lacking if _a_persons_is_out_of_date(of, word)]
        state = "out_of_date" if behind else "to_review"
        if behind:
            words = f"Out of date: {', '.join(called[word] for word in behind)}"
        else:
            still = ", ".join(called[word] for word in lacking)
            words = f"Reviewed: {', '.join(_by_whom(of, word) for word in holds)}; to review: {still}" if holds else f"To review: {still}"
    if lacking:
        rules = list(dict.fromkeys(one["rule"] for one in asks))
        title += f". The policy asks more of it: {_say.a_few(rules, 3)}"
    return {
        "state": state,
        "words": words,
        "title": title,
        "in_force": len(held),
        "current": sum(1 for r in held if r.get("current")),
        "holds": holds,
        "lacks": [word for word in reviews_mod.scopes_of(of.kind.lower()) if word not in holds],
    }


def _a_persons_is_out_of_date(of: AssetReviewSummary, word: str) -> bool:
    """Whether a person approved this kind of it as it was, and no person has as it is: what a program said since does not take that place."""

    def by_a_person(revs: Iterable[Mapping[str, Any]]) -> bool:
        return any(reviews_mod.is_a_persons(f := r.get("fields") or {}) and reviews_mod.approves(f.get("verdict")) for r in revs)

    before = [*of.stale[word], *(of.stale["numbers"] if word == "method" else ())]
    return by_a_person(before) and not by_a_person(of.current[word])


def reviews_of_pins(manifest: Mapping[str, Any], records: Sequence[Mapping[str, Any]], asked: Iterable[str]) -> dict[str, dict[str, Any]]:
    """Of each of *asked*, the assets of dependencies that a text of this project cites, what a page says of this project's own reviews of it; of one with none here, nothing.

    As :func:`reviews_on_a_page` says it, by the reviews and the policy of
    the project whose site it is: a site has no record of an asset that is
    only pinned.
    """
    from chartbook.config import stored_version_build

    dependencies = manifest.get("dependencies")
    here: dict[str, list] = {}
    for rec in records:
        if rec.get("kind") == "Review" and isinstance(rec.get("asset"), str) and rec.get("scope") != reviews_mod.PIPELINE_SCOPE:
            here.setdefault(reviews_mod.as_the_lock_names_it(rec["asset"], dependencies), []).append(rec)
    named = {one: reviews_mod.as_the_lock_names_it(one, dependencies) for one in asked}
    if not any(name in here for name in named.values()):
        return {}
    policy = dict(manifest.get("policy") or {})
    if stored_version_build():
        policy.pop("dependencies", None)  # a site made from a store reads no other repository
    unmet: dict = {}
    if policy.get("reviews"):
        with contextlib.suppress(OSError, ValueError):
            unmet = _rules_by_asset(policy_violations(manifest, manifest["base_dir"], records, policy))
    return {
        one: reviews_on_a_page({"id": name, "kind": _guess_kind(name), RULES_NOT_MET: unmet.get(name)}, here[name])
        for one, name in named.items() if name in here
    }


def _of_one_audited(c, root: str = "", *, rows: Collection[str] = (), reviewed: bool = True, below: Collection[str] = ()) -> list[str]:
    """What the report says of one claim or table below its line: what is wrong with it alone, and what is upstream that a reader should know.

    What it shares with other lines is said once, in a section below them
    all (:func:`format_audit_report`): an asset upstream that could not be
    read, the pins.

    :param root: The audited pipeline, whose own assets are named without it.
    :param rows: The assets that have a line of their own in the report, which says how their reviews stand.
    :param reviewed: Whether the report has a review of anything: where it has none, what is upstream and not reviewed is said once, below every line.
    :param below: The values written in the text that are not the stored ones, which the report lists together below every line.
    """
    lines = [f"✗ {said}" for said in (*c.inline_errors, *c.tex_errors) if said not in below]
    if c.fails_policy:
        lines.append("✗ the policy asks more of it: see below")
    lines += [f"{'✗' if li.expired and not li.behind else '!'} the license of {li.asset_id}: {li.message}" for li in c.license_issues]
    for v in c.verifiers:
        mark = "✓" if v.status in ("passed", "static_ok") else "✗" if v.status in ("failed", "static_error") else "-"
        lines.append(f"{mark} [{v.tool}] {v.target}: {v.status}" + (f", {v.message}" if v.message else ""))
    behind, not_here, not_reviewed, theirs, no_origin = [], [], [], [], []
    for a in c.cone_assets:
        if a.asset_id in c.unresolved_ids:
            continue  # said with what could not be read
        shown = _here(a.asset_id, root)
        if a.lapsed or (a.stale_pipeline and not a.holds):
            behind.append(shown)  # how, its own line says: among those audited, or among the other assets below
        elif a.not_approved:
            lines.append(f"! {shown}: {_reviews_said(a)}")
        elif a.not_here and not a.holds:
            not_here.append(shown)
        elif a.open_hole:
            (theirs if a.theirs else not_reviewed).append(shown)
        if a.unprovenanced:
            no_origin.append(shown)
    notes = (
        ("!", behind, "with a review out of date"), ("-", not_here, "with a review that cannot be checked until it is built or pinned"),
        ("-", not_reviewed if reviewed else [], "not reviewed"), ("-", theirs if reviewed else [], "not reviewed here"), ("-", no_origin, "with no `depends_on`"),
    )
    for mark, which, what in notes:
        if which:
            more = f" and {len(which) - 3} more" if len(which) > 3 else ""
            lines.append(f"{mark} upstream, {what}: {', '.join(which[:3])}{more}")
    # Two claims it rests on that come from one source are one piece of evidence, not two
    if len(c.shared_sources) <= 1 or c.rests_on:
        # Several of them, among every claim and table, are named in one line below all (:func:`format_audit_report`): the audit of this one says each
        lines += [
            f"- not independent: {_listed([_here(by, root) for by in sh.shared_by])} {'both' if len(sh.shared_by) == 2 else 'all'} "
            f"rest on {_here(sh.source_id, root)}"
            for sh in c.shared_sources
        ]
    return lines


def _checks_said(c, not_pinned: Collection[str] = (), below: Collection[str] = (), no_lockfile: bool = False) -> list[str]:
    """What the checks of one claim or table found, in the few words of its line; nothing where what failed is said under it.

    :param no_lockfile: Whether there is no ``chartbook.lock``, which the report has said first: its words are said here.
    """
    if c.ok:
        return ["numbers match" if c.has_numbers and c.to_dict()["kind"] in ("claim", "table") else "checks pass"]
    said = ["nothing is pinned" if no_lockfile else "the pins do not hold"] if c.lock_errors else []
    if c.made_before_pins:
        said.append("made before the pins moved")
    if c.older:
        its_own = c.older[0] == _shown(c.claim_id).rpartition(":")[2]
        said.append("older than its data" if its_own else f"rests on {_say.a_few(c.older, 3)}, older than {'its' if len(c.older) == 1 else 'their'} data")
    wrong = len({one for one in (*c.inline_errors, *c.tex_errors) if one in below})
    if wrong:
        # Which, and what to write, is with every other below
        said.append(f"{_say.count(wrong, 'value')} written {'is not the stored one' if wrong == 1 else 'are not the stored ones'}")
    # What a dependency with no pin leaves unread follows from that, and is not said again
    if any(aid.rpartition(":")[0] not in not_pinned for aid in c.unresolved_ids):
        said.append("rests on what could not be read")
    return said


def _warnings_said(warned: Sequence[str], pinned_above: bool = False) -> list:
    """The warnings of a report, many of one kind as one: a line for each file and cause, with the lines of the file it is of."""
    groups: dict = {}
    for said in warned:
        at = re.match(r"(?P<file>[^\s:]+|[^:\n]+\.\w+):(?P<line>\d+): (?P<what>.*)$", said, flags=re.S)  # a folder's name may have a blank
        file, line, what = (at["file"], at["line"], at["what"]) if at else ("", "", said)
        if pinned_above:
            what = what.removesuffix(" `chartbook lock inputs` pins it.")  # the line that pins is the first thing the report says
        groups.setdefault((file, what), []).append(line)
    lines: list = [(f"{_say.count(len(groups), 'warning')}:", 0)] if groups else []
    for (file, what), at in groups.items():
        first, *rest = _say.in_parts(what).split("\n")
        lines.append((f"  ! {f'{file}:{_say.a_few(list(dict.fromkeys(at)), 12)}: ' if file else ''}{first}", 4))
        # A line of its own to type stays one; the rest is under the first
        lines += [(f"    {more}", None if more.startswith("  ") else 4) for more in rest]
    return lines


def format_audit_report(report: AuditReport, there: str = "", wide: Optional[int] = None) -> str:
    """An :class:`AuditReport` as a person reads it.

    Whether all is well; what explains many lines, once (no lockfile, pins
    that do not hold); a line for each claim and table, and below each what
    is wrong with it alone; then a section for each thing to do, the most
    urgent first, each with how many and what to type.

    :param there: `` --project-dir FOLDER``, for a command to type from another folder (:func:`chartbook.run.in_its_folder`).
    :param wide: The width of the terminal, where it is printed at one: prose is folded to it (:func:`_folded`).
    """
    lines: list = []
    root = report.root
    rows = {c.claim_id for c in report.claims}
    drawn = any(any(c.rests_on.values()) for c in report.claims)
    # Each asset's reviews once: those audited, what they rest on, and what no claim or table rests on
    unread_ids = {aid for c in report.claims for aid in c.unresolved_ids}  # nothing is known of what could not be read
    summaries: dict = {of.asset_id: of for of in _every_summary(report)}
    reviewed = any(of.holds or of.lapsed or of.stale_pipeline or of.unbuilt for of in summaries.values())
    # The values written in the text that are not the stored ones are one thing to do, listed together: those that cite
    # a claim or a table above, and those that cite what is upstream
    moved = set(report.not_as_stored)

    how_to_pin = False  # whether the line that pins is said at the top
    if report.claims:
        kinds: dict[str, int] = {}
        for c in report.claims:
            kind = c.to_dict()["kind"]
            kinds[kind] = kinds.get(kind, 0) + 1
        has = ", ".join(_say.count(number, kind) for kind, number in kinds.items())
        has += f", {_say.count(report.tex_checks, f'{chr(92)}cbcheck citation')}" if report.tex_checks else ""
        # A bare OK beside a review that no longer holds read as "all reviewed": whether that fails is the policy's to say
        lapsed = _out_of_date(report)
        behind = f", {_say.count(lapsed, 'review')} out of date" if report.ok and lapsed else ""
        lines.append((f"Audit of {root}: {_say.good('OK') if report.ok else _say.bad('FAILED')}{behind} ({has})", None))
        # What explains every line below comes before them, once
        pins = list(dict.fromkeys(said for c in report.claims for said in c.lock_errors))
        if pins and report.no_lockfile:
            how_to_pin = True
            lines += [
                (f"chartbook.lock does not exist, and chartbook.toml declares {_say.count(report.no_lockfile, 'dependency')}, so nothing is pinned.", 0),
                ("What rests on them or cites them is not checked. "
                 + (f"To pin them ({report.pins_kept_here_only}):" if report.pins_kept_here_only else "To pin them, and then commit chartbook.lock:"), 0),
                (f"  chartbook lock inputs{there}", None),
            ]
        elif pins:
            lines += [("The pins that do not hold:", 0), *((line, 4) for line in _say.first(f"  ✗ {said}" for said in pins))]
            lines += [("To see what to do about them:", 0), (f"  chartbook lock inputs --check{there}", None)]
        if report.made_before_pins:
            lines += [(f"{report.made_before_pins[:1].upper()}{report.made_before_pins[1:]}", 0), ("To build with the pins as they are now:", 0), (f"  chartbook run{there}", None)]
        shown = [(_shown(c.claim_id).removeprefix(f"{root}:"), c) for c in report.claims]
        widest = max(len(name) for name, _ in shown)
        for name, c in shown:
            # What the checks found is said in words beside who reviewed it, and the mark is for both (:func:`_mark`)
            checks = _checks_said(c, report.not_pinned, moved, no_lockfile=bool(report.no_lockfile))
            said = "; ".join([*checks, *([] if c.own_reviews is None else [_reviews_said(c.own_reviews)])])
            lines.append((f"  {_mark(c)} {name.ljust(widest) if said else name}{'   ' + said if said else ''}", widest + 7))
            if c.own_reviews is not None and c.own_reviews.see_the_change:
                lines.append((f"      {c.own_reviews.see_the_change}", None))
            under = _of_one_audited(c, root, rows=rows, reviewed=reviewed or drawn, below=moved)
            lines += [(f"      {said}", 8) for said in under]
        for c in report.claims:
            lines += [(line, None) for line in _chain_said(c, root)]
        several = [name for name, c in shown if len(c.shared_sources) > 1 and not c.rests_on]
        if several:
            # No fault of theirs, and nothing failed: worth knowing where two results are read as two pieces of evidence
            one = len(several) == 1
            lines.append((
                f"Note: {several[0] if one else f'{len(several):,} of these'} rest{'s' if one else ''} on things that share a source, "
                f"so those do not confirm each other. To see which:", 0,
            ))
            lines += [(line, None) for line in _say.first((f"  chartbook audit {name}{there}" for name in several), 3)]
        if not reviewed and not drawn:
            # With no review of anything, what is upstream is not reviewed either: once, and not under each line
            bare = dict(
                (_here(a.asset_id, root), a.theirs) for c in report.claims for a in c.cone_assets
                if a.open_hole and not a.not_here and a.asset_id not in rows and a.asset_id not in unread_ids and not a.not_approved
            )
            if bare:
                lines.append((f"{_say.count(len(bare), 'asset')} upstream {'is' if len(bare) == 1 else 'are'} not reviewed{' here' if all(bare.values()) else ''} either: {_say.a_few(list(bare), 6)}", 2))
    elif report.tex_checks or report.linked_in_text or report.not_compared or not report.ok:
        # A report whose numbers are all its dependencies': each of them was checked, and "Nothing to audit" said the opposite
        cited = [_say.count(report.tex_checks, f"{chr(92)}cbcheck citation")] if report.tex_checks else []
        cited += [_say.count(report.linked_in_text, "number linked in its text", "numbers linked in its text")] if report.linked_in_text else []
        nothing = report.ok and not cited  # each number it links is a dependency's that is not pinned: no OK of them
        if report.not_compared:
            cited.append(f"{report.not_compared:,} more not compared" if cited else _say.count(report.not_compared, "number cited in its text not compared", "numbers cited in its text not compared"))
        has = ", ".join([*cited, f"{'and ' if cited else ''}no claim or table of its own"])
        lines.append((f"Audit of {root}: {'nothing checked' if nothing else _say.good('OK') if report.ok else _say.bad('FAILED')} ({has})", None))
    else:
        lines.append((f"Nothing to audit: {root} declares no claim and no table.", 0))

    # How the reviews of what has no line above stand, where one is out of date: the tree has them where one asset was asked for
    others = [of for of in summaries.values() if of.asset_id not in rows and not drawn and of.lapsed]
    if others:
        lines.append((f"{_say.count(len(others), 'other asset')} {'has' if len(others) == 1 else 'have'} a review that is out of date:", 0))
        lines += [(f"  ! {_here(of.asset_id, root)}   {_reviews_said(of)}", 6) for of in others]
    if report.older:
        first, *rest = older_mod.said(report.older)
        lines += [(first, 0), *((line, 4) for line in rest)]
        *how, command = older_mod.to_do(report.older, there)
        lines += [*((line, 0) for line in how), (command, None)]
    if report.output_locks is not None:
        lines += [(line, 4) for line in _output_locks_said(report.output_locks)]

    lines += _apart_said(report, there)

    # What to do, the most urgent first. A value in the text that is not the stored one: each line says what to write
    # In one order in every command: chartbook.toml, then the notes and pages, then the paper, each in the order of the file
    listed_above = {*(one for c in report.claims for one in (*c.inline_errors, *c.tex_errors)), *report.problems}
    wrong = [said for said in dict.fromkeys(report.not_as_stored) if said in listed_above]
    if wrong:
        lines.append((f"{_say.count(len(wrong), 'value')} written in the text {'is not the stored one' if len(wrong) == 1 else 'are not the stored ones'}:", 0))
        lines += [(f"  ✗ {said}", 4) for said in _say.advice_once(wrong)]
    # An asset upstream that nothing describes, once, however many claims rest on it
    unread: dict = {}
    for c in report.claims:
        for aid, said in zip(c.unresolved_ids, c.unresolved_upstream):
            if aid.rpartition(":")[0] not in report.not_pinned:
                unread.setdefault(aid, said)
    if unread:
        typed, fetch, see = "Correct the name, or run `chartbook lock inputs --update ", _FETCH_IT.format(there), _SEE_THE_PINS.format(there)
        lines.append((f"{_say.count(len(unread), 'asset')} upstream could not be read:", 0))
        lines += [(f"  ✗ {said.partition(f' {typed}')[0].removesuffix(f' {fetch}').removesuffix(f' {see}')}", 4) for said in unread.values()]
        if any(said.endswith(fetch) for said in unread.values()):
            lines += [("To fetch it, at the commit that is pinned:", 0), (f"  chartbook lock inputs{there}", None)]
        see_the_pins = f"  chartbook lock inputs --check{there}"
        if any(said.endswith(see) for said in unread.values()) and (see_the_pins, None) not in lines:
            lines += [("To see what to do:", 0), (see_the_pins, None)]
        update = list(dict.fromkeys(said.partition(typed)[2].removesuffix(f"{there}`.") for said in unread.values() if typed in said))
        if update:
            lines.append(("Correct the name, or update the pin:", 0))
            lines += [(f"  chartbook lock inputs --update {one}{there}", None) for one in update]
    rest = [said for said in report.problems if said not in wrong]
    if rest:
        lines.append((f"{_say.count(len(rest), 'problem')} of no one claim or table:", 0))
        lines += [(f"  ✗ {said}", 4) for said in _say.advice_once(rest)]
    lines += _whole_out_of_date(summaries.values())
    lines += _not_counted_said([*summaries.values(), *report.reviewed_besides])
    unmet = rules_not_met(report.policy_violations, root)
    if unmet:
        lines.append((f"{_say.count(len(unmet), 'rule')} of the policy {'is' if len(unmet) == 1 else 'are'} not met:", 0))
        lines += [(f"  ✗ {label}: {said}", 4) for label, said in unmet]
        own_words = [word for v in report.policy_violations for word in v.own_words]
        if own_words:
            lines.append((f"  {_own_words_said(own_words)}", 2))
    findings = [v for v in report.policy_violations if v.review_rule is None]
    if findings:
        lines.append((f"{_say.count(len(findings), 'finding')} of the policy:", 0))
        for v in findings:
            # A review rule by its label, once; what follows the first line of a finding is a command to type
            rule = "" if v.rule.startswith(("policy.units", "locks.")) else f"{v.rule}: "
            first, *more = v.message.split("\n")
            lines.append((f"  {'✗' if v.severity == 'error' else '!'} {_shown(v.asset) if v.asset else ''}: {rule}{first}", 4))
            lines += [(f"    {line}", None) for line in more]
    for pr in report.plugin_results:
        lines.append((f"Auditor {pr.auditor}: {'OK' if pr.ok else 'FAILED'}. {pr.summary}", 0))
        lines += [(f"  [{f.severity}] ({f.code}) {f'{f.asset}: ' if f.asset else ''}{f.message}", 4) for f in pr.findings]
    if (unmet or any(of.lapsed for of in summaries.values())) and is_to_review(report):
        lines += [("To see what is to review:", 0), (f"  chartbook review ls{there}", None)]
    lines += _warnings_said(report.warnings if report.warnings_said is None else report.warnings_said, pinned_above=how_to_pin)
    return _folded(lines, wide)


def versions_apart(report: AuditReport, project_dir: Union[str, Path], store=None) -> list:
    """The pipelines that a claim or a table is made from at two versions, each with the claims and tables it is so of.

    A number may be a year ahead of the one beside it, though each is what
    its pin says and every check passes: a report moved one of its pins, and
    another pipeline it reads was built before that. What the walk cannot
    read is said by the check of the pins, and nothing here.
    """
    from chartbook import lineage
    from chartbook.snapshot import SnapshotError
    from chartbook.store import StoreError

    uses = {c.claim_id: {one.asset_id.rpartition(":")[0] for one in c.cone_assets} - {"", report.root} for c in report.claims}
    if not any(uses.values()):
        return []
    try:
        walked = lineage.walk(project_dir, store=store)
    except (SnapshotError, StoreError, ValueError, OSError):  # a store that is away too: the check of the pins has said so above
        return []
    if not walked.apart():
        return []
    found: dict[str, tuple] = {}
    for claim_id, through in uses.items():
        for apart in walked.apart(through):
            found.setdefault(apart.said(), (apart, []))[1].append(claim_id)
    return list(found.values())


def _apart_said(report: AuditReport, there: str) -> list:
    """Those pipelines as a person reads them: which is read where, what rests on both, and what brings the versions together."""
    from chartbook.missing import _quoted

    lines: list = []
    for apart, of in report.versions_apart:
        first, keys = apart.way()
        lines += [(apart.said(_say.a_few([_here(one, report.root) for one in of])), 0), (first, 0)]
        if keys:
            lines.append((f"  chartbook lock inputs --update {' '.join(_quoted(key) for key in keys)}{there}", None))
    return lines


def _output_locks_said(locks: Mapping) -> list[str]:
    """How the outputs stand beside chartbook.lock: how many match, and a line for each that does not."""

    checks = locks.get("checks") or []
    drifted = [(one["kind"], one["name"]) for one in locks.get("date_col_drift") or []]
    matching = [one for one in checks if one["status"] in ("EXACT", "MATCH", "APPENDED")]
    fine = [one for one in matching if (one["kind"], one["name"]) not in drifted]  # the same rows under another date_col are no match

    def reach(one: Mapping) -> str:
        # Asked of one claim: whether what it says of an output bears on it
        return "" if "in_cone" not in one else " (upstream of this)" if one["in_cone"] else " (not upstream of this)"

    wrong = [f"  ✗ {locks['error']}"] if locks.get("error") else []
    for one in checks:
        if one not in matching:
            said = one.get("message") or f"{'-' if one['status'] == 'UNBUILT' else '✗'} {one['name']}: {one['detail']}"
            wrong.append(f"  {said}{reach(one)}")
    wrong += [f"  ✗ {one['name']} ({one['kind']}): locked, and no longer declared in chartbook.toml{reach(one)}" for one in locks.get("orphans") or []]
    wrong += [
        f"  ✗ {one['name']} ({one['kind']}): {lock.date_col_said(one['manifest_date_col'], one['lock_date_col'])}{reach(one)}"
        for one in locks.get("date_col_drift") or []
    ]
    if locks.get("require_outputs"):
        wrong += [f"  ✗ {one['name']} ({one['kind']}): not locked, and [policy.locks] asks for it{reach(one)}" for one in locks.get("unlocked") or []]
    lines = [f"{_say.count(len(fine), 'output')} {'matches' if len(fine) == 1 else 'match'} chartbook.lock."] if fine else []
    if wrong:
        lines += ["Outputs beside chartbook.lock:" if locks.get("ok", True) else f"The {'other ' if fine else ''}outputs do not match chartbook.lock:", *wrong]
    return lines


#: What an edge of the graph is called where a person reads it
_HOW_IT_IS_REACHED = {"depends_on": "", "cb_link": "by a link", "provenance": "as its source"}
#: The edges, the strongest tie first
_EDGES = ("depends_on", "provenance", "cb_link")


def format_impact_report(report: ImpactReport) -> str:
    """Format an :class:`ImpactReport` as concise terminal text."""


    def rows(items, indent=2):
        # A pipeline's ID is no asset's: read as one, `rates_paper` would show as dataframe/rates_paper
        return _say.rows(
            ((item["id"] if item["kind"] == "Pipeline" else named(item["id"]), _HOW_IT_IS_REACHED.get(item["via"], item["via"]) if item["depth"] == 1 else f"{item['depth']} steps away")
             for item in items),
            indent,
        )

    def named(asset_id):
        # As the audit names them: the project's own without its pipeline, another pipeline's with it
        return _here(asset_id, report.pipeline)

    here = [item for item in report.impacted_assets if "snapshot" not in item]
    elsewhere = [item for item in report.impacted_assets if "snapshot" in item]
    # With no project the asset is named in the catalog's line, and no pipeline there is "another"
    it, other = ("it", "other ") if not report.no_project else (_shown(report.source), "")
    if report.no_project:
        lines = [f"No project was looked at: {report.no_project}."]
    elif not here and not report.impacted_tex:
        lines = [f"Nothing in this project depends on {named(report.source)}: no asset, no citation."]
    else:
        reached = [_say.count(len(here), "asset")] if here else []
        if report.impacted_tex:
            reached.append(_say.count(len(report.impacted_tex), "citation in the paper", "citations in the paper"))
        alone = len(here) + len(report.impacted_tex) == 1
        lines = [f"{' and '.join(reached)} {'depends' if alone else 'depend'} on {named(report.source)}:"]
        lines += rows(here)
        lines += _say.rows((f"{hit['file']}:{hit['line']}", hit["macro"]) for hit in report.impacted_tex)
    # Other pipelines: what the catalog's newest snapshots say, and no more than that
    if report.catalog is None:
        whose = "Other pipelines" if other else "The catalog's pipelines"
        lines.append(f"{whose} were not looked at: {report.catalog_not_read or 'no catalog was read'}.")
    elif not report.pipelines_read:
        lines += report.not_looked_at or [f"The catalog has no {other}pipeline."]
    else:
        limits = "What a pipeline changed since its snapshot is not known here, nor what its paper cites."
        if not elsewhere:
            others = f"the {other}pipeline" if report.pipelines_read == 1 else f"the {report.pipelines_read:,} {other}pipelines"
            lines.append(f"In the catalog, nothing of {others} depends on {it}, by the newest snapshot{'' if report.pipelines_read == 1 else ' of each'}.")
        else:
            snapshots = {(item["snapshot"]["pipeline"], item["snapshot"]["commit"], item["snapshot"]["made_at"]) for item in elsewhere}
            lines.append(
                f"In the catalog, {_say.count(len(elsewhere), 'asset')} of {_say.count(len(snapshots), f'{other}pipeline')} "
                f"{'depends' if len(elsewhere) == 1 else 'depend'} on {it}, by the newest snapshot of each:"
            )
            for pipeline, commit, made_at in sorted(snapshots):
                lines.append(f"  {pipeline} at {commit[:7]}, made {_say.when(made_at)}")
                lines += rows([item for item in elsewhere if item["snapshot"]["pipeline"] == pipeline], 4)
            for by in dict.fromkeys(item["other_id"] for item in elsewhere if item.get("other_id")):
                lines.append(
                    f"That includes what names {_say.printable(by)}: the same repository and folder, by the ID it had before or after a rename (or a fork of it)."
                )
        lines += [*report.not_looked_at, limits]
    if report.depth_capped:
        lines.append(f"What is more than {DEEPEST} steps away was not looked for.")
    return "\n".join(lines)
