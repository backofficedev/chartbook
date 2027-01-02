"""The reference grammar: one parser from text to a structured address.

An asset is addressed by a *reference*::

    [registry/][scope/]pipeline : [kind/]name [#part] [@rev]

Each separator asks a different question, read left to right:

``/``
    One level down: registry, then scope, then pipeline; kind, then name.
``:``
    "From this pipeline, take...". Everything before it says *which
    pipeline*; everything after says *what inside it*. A reference with no
    colon is local: it names an asset of the pipeline you are in.
``#``
    "...this part of it": a column of a dataframe, a file inside a model.
``@``
    "...at this revision": a version of the asset.

The kind defaults to ``dataframe``, because data is what gets passed
around; every other kind says what it is. So ``treasury_rates`` is a
dataframe, ``chart/gdp`` a chart, ``model/rate_forecaster`` a model and
``file/filings`` a files asset.

This module only *parses and formats*. It accepts the whole grammar, and
knows nothing about which parts of it can be resolved yet; that is
:mod:`chartbook.resolve`'s business. Everything inside ChartBook should
carry an :class:`AssetRef`, not a string, once a reference has been read.

The specification, with the reasoning and the prior art, is
``docs_src/design/references.md``.
"""

from __future__ import annotations

import contextlib
import contextvars
import re
from dataclasses import asdict, dataclass, replace
from typing import Optional, Union

from chartbook.identity import (
    ID_COMPONENT_PATTERN,
    looks_like_registry,
    split_registry,
)

#: Every kind of asset, in the singular, as it is written in a reference.
#: The first is the default for legacy wire IDs.
KINDS = ("dataframe", "chart", "table", "notebook", "note", "model", "file", "claim")

#: The kind a reference names when it does not say (wire compatibility).
DEFAULT_KIND = "dataframe"

#: The ``chartbook.toml`` table that declares assets of each kind.
KIND_TABLES = {
    "dataframe": "dataframes",
    "chart": "charts",
    "table": "tables",
    "notebook": "notebooks",
    "note": "notes",
    "model": "models",
    "file": "files",
    "claim": "claims",
}

#: An example ``path`` per table, used when telling someone what to add.
PATH_EXAMPLES = {
    "dataframes": "./_data/{name}.parquet",
    "charts": "./_output/{name}.html",
    "tables": "./_output/{name}.tex",
    "notebooks": "./_output/{name}.ipynb",
    "notes": "./docs_src/{name}.md",
    "models": "./_models/{name}.joblib",
    "files": "./_data/{name}/",
    "claims": "./claims/data/{name}.toml",
}

# A part may be a path inside the asset, so it may contain "/"
_PART_PATTERN = re.compile(r"^[A-Za-z0-9._/-]+\Z")
# A revision may be an algorithm-qualified hash, so it may contain ":"
_REV_PATTERN = re.compile(r"^[A-Za-z0-9._:-]+\Z")
# A registry is a host, which may carry a port
_REGISTRY_PATTERN = re.compile(r"^[A-Za-z0-9._:-]+\Z")


class KindMismatchError(ValueError):
    """Raised when a reference names one kind of asset and another was expected.

    Attributes:
        found: The kind the reference names.
        expected: The kind the caller asked for.
    """

    def __init__(self, text: str, found: str, expected: str, hint: str = ""):
        self.found = found
        self.expected = expected
        message = f"Reference {text!r} names a {found}, but a {expected} was expected."
        super().__init__(f"{message} {hint}".strip())


@dataclass(frozen=True, kw_only=True)
class AssetRef:
    """A parsed reference to an asset: the address as named fields.

    This is the form to pass around in code and to write as JSON. The text
    form is for people, command lines and ``chartbook.toml``; ``str()`` of
    an ``AssetRef`` gives it back, and :func:`parse_asset_ref` reads it.

    The fields are in the order they are written. An ``AssetRef`` is checked
    when it is made, so one that exists is well-formed.

    Attributes:
        registry: The registry that resolves the pipeline, if given.
        scope: The pipeline's scope (its organization), if given.
        pipeline: The name of the pipeline that declares the asset, or None
            for a local reference (an asset of the pipeline you are in).
        kind: What kind of asset it is; one of :data:`KINDS`.
        name: The asset's name: its key in its table of ``chartbook.toml``.
        part: A part inside the asset, if one is addressed.
        rev: The revision of the asset, if one is pinned.
    """

    registry: Optional[str] = None
    scope: Optional[str] = None
    pipeline: Optional[str] = None
    kind: str = DEFAULT_KIND
    name: str
    part: Optional[str] = None
    rev: Optional[str] = None

    def __post_init__(self):
        _check_kind(self.kind)
        if not isinstance(self.name, str) or not ID_COMPONENT_PATTERN.match(self.name):
            raise ValueError(
                f"Invalid asset name {self.name!r}. A name is a key of "
                f"chartbook.toml, matching [A-Za-z0-9._-]+."
            )
        for label, value in (("pipeline", self.pipeline), ("scope", self.scope)):
            if value is not None and not ID_COMPONENT_PATTERN.match(value):
                raise ValueError(
                    f"Invalid {label} {value!r} in a reference. Expected a name "
                    f"matching [A-Za-z0-9._-]+."
                )
        if self.scope is not None and self.pipeline is None:
            raise ValueError("A reference with a scope needs a pipeline.")
        if self.registry is not None:
            if self.scope is None:
                raise ValueError(
                    "A reference with a registry needs a scope and a pipeline: "
                    "'registry/scope/pipeline:asset'."
                )
            if not _REGISTRY_PATTERN.match(self.registry) or not looks_like_registry(
                self.registry
            ):
                raise ValueError(
                    f"Invalid registry {self.registry!r} in a reference. A "
                    f"registry is a host name: it contains '.' or ':', or is "
                    f"'localhost'."
                )
        if self.part is not None and not _PART_PATTERN.match(self.part):
            raise ValueError(
                f"Invalid part {self.part!r} after '#' in a reference. A part "
                f"is a name made of letters, digits, '.', '_', '-' and '/'."
            )
        if self.rev is not None and not _REV_PATTERN.match(self.rev):
            raise ValueError(
                f"Invalid revision {self.rev!r} after '@' in a reference. A "
                f"revision is a version name, tag or hash, e.g. '@v3'."
            )

    @property
    def is_local(self) -> bool:
        """True if the reference names no pipeline, so means the current one."""
        return self.pipeline is None

    @property
    def pipeline_id(self) -> Optional[str]:
        """The pipeline's ID, ``scope/name`` or a bare ``name``; None if local."""
        if self.pipeline is None:
            return None
        return f"{self.scope}/{self.pipeline}" if self.scope else self.pipeline

    @property
    def table(self) -> str:
        """The ``chartbook.toml`` table that declares assets of this kind."""
        return KIND_TABLES[self.kind]

    @property
    def local_name(self) -> str:
        """The asset within its pipeline (wire ID): ``name``, or ``kind/name``."""
        return self.name if self.kind == DEFAULT_KIND else f"{self.kind}/{self.name}"

    @property
    def explicit_local_name(self) -> str:
        """The asset within its pipeline, always with explicit ``kind/name``."""
        return f"{self.kind}/{self.name}"

    def in_pipeline(self, pipeline_id: str) -> "AssetRef":
        """This reference, qualified with the pipeline that declares the asset.

        Turns a local reference from a manifest into the fully qualified one
        an index or a lockfile holds.

        :param pipeline_id: The pipeline's ID: ``name``, ``scope/name`` or
            ``registry/scope/name``.
        :raises ValueError: If *pipeline_id* is not a pipeline ID.
        """
        registry, unqualified = split_registry(pipeline_id)
        components = unqualified.split("/")
        if len(components) > 2:
            raise ValueError(
                f"Invalid pipeline id {pipeline_id!r}. Expected 'name', "
                f"'scope/name' or 'registry/scope/name'."
            )
        return replace(
            self,
            registry=registry,
            scope=components[0] if len(components) == 2 else None,
            pipeline=components[-1],
        )

    def explicit_str(self) -> str:
        """The human-facing text of the reference: always includes explicit ``kind/name``.

        Use this for CLI output, error messages, UI copy buttons, and writing
        user-authored TOML files (such as ``[[review]] asset``). Use ``str()``
        for persisted ``chartbook/v1`` wire IDs.
        """
        text = self.explicit_local_name
        if self.pipeline is not None:
            prefix = self.pipeline_id
            if self.registry:
                prefix = f"{self.registry}/{prefix}"
            text = f"{prefix}:{text}"
        if self.part:
            text += f"#{self.part}"
        if self.rev:
            text += f"@{self.rev}"
        return text

    def __str__(self) -> str:
        """The canonical text of the reference.

        The default kind is left out, so a dataframe is written without a
        prefix. Parsing the result gives back an equal ``AssetRef``.
        """
        text = self.local_name
        if self.pipeline is not None:
            prefix = self.pipeline_id
            if self.registry:
                prefix = f"{self.registry}/{prefix}"
            text = f"{prefix}:{text}"
        if self.part:
            text += f"#{self.part}"
        if self.rev:
            text += f"@{self.rev}"
        return text

    def to_dict(self) -> dict:
        """The reference as a plain dictionary, for JSON.

        ``kind`` and ``name`` are always present; the other fields only when
        set. Keys are in the order the address is written.
        """
        return {
            key: value
            for key, value in asdict(self).items()
            if value is not None or key in ("kind", "name")
        }

    @classmethod
    def from_dict(cls, fields: dict) -> "AssetRef":
        """Build a reference from :meth:`to_dict`'s form, checking it."""
        unknown = set(fields) - set(cls.__dataclass_fields__)
        if unknown:
            raise ValueError(f"Unknown reference fields: {sorted(unknown)}")
        if "name" not in fields:
            raise ValueError("A reference needs a 'name'.")
        return cls(**{k: v for k, v in fields.items() if v is not None})


def _check_kind(kind: str, text: Optional[str] = None) -> str:
    """Validate a kind word, suggesting the singular if a plural was given."""
    if kind in KINDS:
        return kind
    where = f" in reference {text!r}" if text else ""
    hint = ""
    if isinstance(kind, str) and kind.endswith("s") and kind[:-1] in KINDS:
        hint = f" Did you mean {kind[:-1]!r}? Kinds are written in the singular."
    elif isinstance(kind, str):
        import difflib

        hint = "".join(f" Did you mean {near!r}?" for near in difflib.get_close_matches(kind, KINDS, n=1))
    raise ValueError(
        f"Unknown kind {kind!r}{where}. The kinds are: {', '.join(KINDS)}.{hint}"
    )


def _split_asset(text: str, original: str, has_pipeline: bool) -> tuple:
    """Split the asset half of a reference, ``[kind/]name``, into its two parts."""
    segments = text.split("/")
    if len(segments) == 1:
        return None, segments[0]
    if len(segments) == 2:
        first, name = segments
        if first in KINDS:
            return first, name
        plural = first.endswith("s") and first[:-1] in KINDS
        if not has_pipeline and not plural:
            # Most likely scope/pipeline, written where an asset was wanted
            raise ValueError(
                f"Reference {original!r} does not name an asset. With no ':', "
                f"the word before '/' must be a kind ({', '.join(KINDS)}). If "
                f"{text!r} is a pipeline, name an asset in it: '{text}:<asset>'."
            )
        _check_kind(first, original)
    raise ValueError(
        f"Reference {original!r} is not an asset reference. An asset is 'name' "
        f"or 'kind/name'; one in another pipeline is 'scope/pipeline:name'."
    )


#: The pipeline folder a reference with no kind is looked up in, to say which kind it is (:func:`declared_in`)
_looking_in: "contextvars.ContextVar[Optional[str]]" = contextvars.ContextVar("chartbook_refs_looking_in", default=None)


@contextlib.contextmanager
def declared_in(project_dir):
    """While a command reads the pipeline in *project_dir*: a reference written with no kind is said with the kinds it declares the name as."""
    token = _looking_in.set(str(project_dir))
    try:
        yield
    finally:
        _looking_in.reset(token)


def kindless_said(original: str, pipeline_text: Optional[str], name: str, part: Optional[str], rev: Optional[str]) -> str:
    """What to say of a reference written with no kind: the kinds the pipeline declares the name as, where that is known.

    A ``#part`` addresses a value, which a claim, a table or a chart holds: only
    those are offered then. Where nothing says which kind the name is, the
    kinds are listed, and none is put first as the one meant.
    """
    prefix = f"{pipeline_text}:" if pipeline_text is not None else ""
    suffix = (f"#{part}" if part else "") + (f"@{rev}" if rev else "")
    allowed = ("claim", "table", "chart") if part else KINDS
    found: list = []
    looking_in = _looking_in.get()
    if looking_in is not None:
        try:
            from chartbook.resolve import declared_kinds

            found = [k for k in declared_kinds(name, pipeline_text, looking_in) if k in allowed]
        except Exception:  # noqa: BLE001 - nothing to read there: the kinds are listed
            found = []
    said = f"Reference {original!r} must include an explicit asset kind"
    if len(found) == 1:
        return f"{said}: write '{prefix}{found[0]}/{name}{suffix}'."
    if found:
        return f"{said}: {name!r} is declared as {len(found)} kinds; write one of " + ", ".join(
            f"'{prefix}{k}/{name}{suffix}'" for k in found
        ) + "."
    if part:
        return (
            f"{said}: a #part names a value, which a claim, a table or a chart holds: write "
            f"'{prefix}claim/{name}{suffix}', '{prefix}table/{name}{suffix}' or '{prefix}chart/{name}{suffix}' (or "
            f"'{prefix}dataframe/{name}{suffix}' for a dataframe's series). The kinds are: {', '.join(KINDS)}."
        )
    return (
        f"{said}: write '{prefix}dataframe/{name}{suffix}' for a dataframe (or "
        f"{prefix}chart/{name}{suffix}, {prefix}table/{name}{suffix}, "
        f"{prefix}claim/{name}{suffix}, ...). The kinds are: {', '.join(KINDS)}."
    )


def parse_asset_ref(
    text: Union[str, AssetRef],
    kind: Optional[str] = None,
    *,
    require_kind: bool = False,
) -> AssetRef:
    """Parse the text of a reference to an asset.

    The whole grammar is accepted. Whether a given reference can be
    *resolved* yet is a separate question, answered by
    :func:`chartbook.resolve.resolve`.

    :param text: The reference, e.g. ``"dataframe/treasury_rates"``,
        ``"chart/gdp"`` or ``"ftsfr/fed_yield_curve:model/forecaster@v3"``.
        An ``AssetRef`` is checked against *kind* and returned.
    :param kind: The kind the caller expects. A reference that names no kind
        takes this one; a reference that names a different kind is an error.
        When None and *require_kind* is False, a reference that names no kind
        defaults to ``"dataframe"`` (for ``chartbook/v1`` wire compatibility).
    :param require_kind: If True and *kind* is None, refuse references without
        an explicit ``kind/`` prefix. Used on all user-authored cross-kind
        surfaces (``depends_on``, ``cb:`` links/embeds, ``[[review]]``,
        ``\\cbcheck``, ``assets.*`` without ``kind=``, cross-kind CLI).
    :returns: The parsed reference.
    :raises KindMismatchError: If the reference names a kind other than *kind*.
    :raises ValueError: If the text does not follow the grammar, or lacks an
        explicit kind when *require_kind* is True and *kind* is None.
    """
    if kind is not None:
        _check_kind(kind)

    if isinstance(text, AssetRef):
        if kind is not None and text.kind != kind:
            raise KindMismatchError(str(text), text.kind, kind)
        return text

    if not isinstance(text, str):
        raise ValueError(f"A reference must be text, not {type(text).__name__}.")

    original = text
    text = text.strip()
    if not text:
        raise ValueError("A reference cannot be empty.")

    # Right to left: the revision, then the part, then pipeline : asset
    rev = None
    if "@" in text:
        text, rev = text.rsplit("@", 1)
        if not _REV_PATTERN.match(rev):
            raise ValueError(
                f"Reference {original!r} has an invalid revision after '@'. "
                f"A revision is a version name, tag or hash, e.g. '@v3'."
            )

    part = None
    if "#" in text:
        text, part = text.split("#", 1)
        if not _PART_PATTERN.match(part):
            dashed = "-".join(part.split())
            raise ValueError(
                f"Reference {original!r} has an invalid part after '#'. A part "
                f"is a name made of letters, digits, '.', '_', '-' and '/'."
                + (f" Write a name with a space in it with a dash: '#{dashed}'." if _PART_PATTERN.match(dashed) else "")
            )

    # The asset never contains a colon, so the last one divides the two. (A
    # registry may: localhost:5000/acme/rates:treasury_rates.)
    pipeline_text = None
    if ":" in text:
        pipeline_text, text = text.rsplit(":", 1)

    if not text:
        # Only a pipeline, a part or a revision: nothing for them to be of
        only = [
            what
            for what, given in (
                ("a pipeline", pipeline_text is not None),
                ("a part", part is not None),
                ("a revision", rev is not None),
            )
            if given
        ]
        example = (
            f"{pipeline_text + ':' if pipeline_text else ''}treasury_rates"
            f"{'#' + part if part else ''}{'@' + rev if rev else ''}"
        )
        said = " and ".join(only) if len(only) < 3 else f"{', '.join(only[:-1])} and {only[-1]}"
        raise ValueError(
            f"Reference {original!r} names no asset: it is only {said}. "
            f"A reference is '[pipeline:][kind/]name[#part][@rev]', and the name "
            f"is never left out: {example!r}, say."
        )

    explicit_kind, name = _split_asset(text, original, pipeline_text is not None)
    if not ID_COMPONENT_PATTERN.match(name):
        raise ValueError(
            f"Invalid asset name {name!r} in reference {original!r}. A name is "
            f"a key of chartbook.toml, matching [A-Za-z0-9._-]+."
        )

    if explicit_kind is None and kind is None and require_kind:
        raise ValueError(kindless_said(original, pipeline_text, name, part, rev))
    if explicit_kind is None:
        resolved_kind = kind or DEFAULT_KIND
    elif kind is not None and explicit_kind != kind:
        raise KindMismatchError(original, explicit_kind, kind)
    else:
        resolved_kind = explicit_kind

    registry = scope = pipeline = None
    if pipeline_text is not None:
        registry, unqualified = split_registry(pipeline_text)
        components = unqualified.split("/")
        if len(components) > 2 or not all(
            ID_COMPONENT_PATTERN.match(c) for c in components
        ):
            raise ValueError(
                f"Reference {original!r} has an invalid pipeline "
                f"{pipeline_text!r} before the ':'. A pipeline is 'name', "
                f"'scope/name' or 'registry/scope/name'."
            )
        pipeline = components[-1]
        scope = components[0] if len(components) == 2 else None

    return AssetRef(
        registry=registry,
        scope=scope,
        pipeline=pipeline,
        kind=resolved_kind,
        name=name,
        part=part,
        rev=rev,
    )


def declared_kinds_of(manifest: dict) -> dict:
    """Each name a manifest declares, with the kinds it declares it as: ``{"yields": ["dataframe"], ...}``."""
    out: dict = {}
    for kind, table in KIND_TABLES.items():
        entries = manifest.get(table)
        if isinstance(entries, dict):
            for name in entries:
                out.setdefault(str(name), []).append(kind)
    return out


def legacy_ref_explicit(text: str, kind: Optional[str], declared: dict) -> tuple:
    """A reference from a key of before 0.7.0 (``dataframe``, ``trained_on``, ``inputs``, ``derived_from``), with its kind.

    *kind* is the kind the old key named (``dataframe`` for all but
    ``derived_from``, which named none). A reference that says its kind
    keeps it. One with no kind, under ``derived_from``, takes the kind the
    manifest declares the name as (*declared*, from
    :func:`declared_kinds_of`); it is never taken for a dataframe because it
    says nothing.

    :returns: ``(text, None)`` with the kind written, or ``(text as it was,
        why)`` where the kind cannot be known: the name is declared as no
        kind, or as more than one, or it is another pipeline's.
    """
    text = text.strip()
    try:
        if kind is not None:
            return parse_asset_ref(text, kind=kind).explicit_str(), None
        return parse_asset_ref(text, require_kind=True).explicit_str(), None
    except KindMismatchError as error:
        return text, str(error)
    except ValueError as error:
        try:
            ref = parse_asset_ref(text)
        except ValueError:
            return text, str(error)
    if not ref.is_local:
        return text, f"{text!r} is another pipeline's asset, whose kind this manifest does not say"
    kinds = declared.get(ref.name, [])
    if len(kinds) == 1:
        return replace(ref, kind=kinds[0]).explicit_str(), None
    if kinds:
        return text, f"{ref.name!r} is declared as {' and '.join(kinds)}"
    return text, f"{ref.name!r} is not declared in this manifest"
