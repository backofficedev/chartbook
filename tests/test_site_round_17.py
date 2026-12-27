"""Faults a tester met on the two sites, 2026-12-27: what the writers put on the pages of a pipeline and of a catalog."""

import copy
import html
import re

import pytest

from chartbook import indexdiff, texir
from chartbook.build_docs import validate_conf_py_values
from chartbook.check import site_text_refused, site_writer
from chartbook.errors import ValidationError
from chartbook.writers.react import model_versions
from chartbook.writers.stored import inert_markdown

A, B, C = ("sha256:" + letter * 64 for letter in "abc")
COMMITS = {A: "a" * 40, B: "b" * 40, C: "c" * 40}


def _outside_code(shown: str) -> str:
    shown = re.sub(r"(?ms)^(\s*)(`{3,}).*?^\s*\2\s*$", "", shown)
    return re.sub(r"(`+)[^`].*?\1", "", shown)


class TestFootnotesStrikesAndTasks:
    """A note in a catalog showed ``[^1]``, ``~~old~~`` and ``[ ]`` as they are typed."""

    NOTE = "Yields.[^src] More.[^2] ~~Old~~ words.\n\n- [x] done\n- [ ] to *do*\n- plain\n\n[^src]: From the **Board**.\n[^2]: Second.\n"

    def test_the_react_site_gets_what_its_reader_takes(self):
        shown = html.unescape(inert_markdown(self.NOTE, as_written=True))
        assert "Yields.[^1] More.[^2]" in shown
        assert "[^1]: From the <strong>Board</strong>." in shown and "[^2]: Second." in shown
        assert "<del>Old</del>" in shown
        assert "- [x] done" in shown and "- [ ] to <em>do</em>" in shown and "- plain" in shown

    def test_the_site_tools_get_what_every_markdown_has(self):
        shown = html.unescape(inert_markdown(self.NOTE))
        assert "Yields.<sup>1</sup> More.<sup>2</sup>" in shown and "[^" not in shown
        assert "***" in shown and "1. From the <strong>Board</strong>." in shown and "2. Second." in shown
        assert "- ☑ done" in shown and "- ☐ to <em>do</em>" in shown

    def test_a_mark_with_no_footnote_and_a_box_that_is_no_task_are_text(self):
        for as_written in (True, False):
            shown = inert_markdown("See[^gone] and [ ] here.\n\n- [x](javascript:alert(1))\n- [y] no", as_written=as_written)
            assert "[^" not in shown and "[x]" not in shown and "[ ]" not in shown and "☑" not in shown and "](" not in shown

    @pytest.mark.parametrize("as_written", [True, False])
    @pytest.mark.parametrize(
        "hostile",
        [
            "x[^1]\n\n[^1]: <script>alert(1)</script>",
            "x[^1]\n\n[^1]: [click](javascript:alert(1)) ![p](file:///etc/passwd)",
            "x[^1]\n\n[^1]: ```{include} /etc/passwd\n    ```",
            "x[^1]\n\n[^1]:\n    ```{include} /etc/passwd\n    ```",
            'x[^"><img src=x onerror=alert(1)>]\n\n[^"><img src=x onerror=alert(1)>]: a',
            "x^[inline <img src=x onerror=alert(1)> {{ 7 * 7 }}]",
            "~~<script>alert(1)</script>~~ ~~[a](javascript:alert(1))~~",
            "- [x] <img src=x onerror=alert(1)>\n- [ ] [a](../../etc/passwd)\n- [ ] :::{note}",
            "- [ ] ```{eval-rst}\n  .. include:: /etc/passwd\n  ```",
            "x[^1]\n\n[^1]: a\n\n    :::{note}\n    # b\n    :::",
        ],
    )
    def test_nothing_new_is_let_through(self, hostile, as_written):
        shown = inert_markdown(hostile, as_written=as_written)
        outside = _outside_code(shown)
        for forbidden in ("{", "}", "![", "](", "<script", "<img", 'href="javascript', 'href=".', ":::"):
            assert forbidden not in outside, (forbidden, shown)
        for fence in re.findall(r"(?m)^\s*(?:\[\^\d+\]: |[-\d.]+ )?`{3,}(.*)$", shown):
            assert re.fullmatch(r"[A-Za-z0-9_+-]*", fence), shown
        assert set(re.findall(r"<(/?[a-z]+)", outside)) <= {"em", "/em", "strong", "/strong", "a", "/a", "br", "del", "/del", "sup", "/sup", "code", "/code"}
        # a name of its owner's is never written: a footnote is a number
        assert all(re.fullmatch(r"\[\^\d+\]", mark) for mark in re.findall(r"\[\^[^\]]*\]", outside)), shown


def _model(content_hash, versions=(), **over) -> dict:
    return {"kind": "Model", "id": "lab/p:model/ridge", "content_hash": content_hash, "versions": list(versions), **over}


def _version(content_hash, made_at, labels=(), metrics=None) -> dict:
    return {
        "version": content_hash.rpartition(":")[2][:12], "content_hash": content_hash, "made_at": made_at,
        "commit": COMMITS[content_hash], "labels": list(labels), "metrics": metrics or {},
    }


class TestAModelsVersions:
    def _words(self, before, after):
        changed = indexdiff.diff({"records": [before]}, {"records": [after]}, snapshots=True).changed
        return changed[0].words if changed else []

    def test_a_version_is_new_in_the_snapshot_that_made_it(self):
        # A snapshot's index lists the versions before it: the next snapshot was said to have the new one
        one = _model(A)
        two = _model(B, [_version(A, "2026-01-01T00:00:00Z")])
        three = _model(B, [_version(B, "2026-02-01T00:00:00Z"), _version(A, "2026-01-01T00:00:00Z")])
        assert self._words(one, two) == ["new version"]
        assert self._words(two, three) == []

    def test_a_return_to_an_earlier_version_is_not_a_new_one(self):
        two = _model(B, [_version(A, "2026-01-01T00:00:00Z")])
        back = _model(A, [_version(B, "2026-02-01T00:00:00Z"), _version(A, "2026-01-01T00:00:00Z")])
        assert self._words(two, back) == ["an earlier version again"]

    def test_the_table_has_each_version_newest_first_with_its_labels(self):
        # The version the newest snapshot made is in no index yet: its bytes say which it is
        record = _model(
            B, [_version(A, "2026-01-01T00:00:00Z", ["old label"], {"rmse": 0.2})],
            aliases={"champion": A[:20], "challenger": "b" * 12}, metrics={"rmse": 0.1, "note": {"a": 1}},
        )
        snapshots = [
            {"content_hash": B, "made_at": "2026-03-01T00:00:00Z", "commit": "d" * 40},
            {"content_hash": B, "made_at": "2026-02-01T00:00:00Z", "commit": COMMITS[B]},
            {"content_hash": A, "made_at": "2026-01-01T00:00:00Z", "commit": COMMITS[A]},
        ]
        newest, oldest = model_versions(record, snapshots)
        assert (newest["version"], newest["labels"], newest["current"]) == ("b" * 12, ["challenger"], True)
        assert (newest["commit"], newest["made_at"]) == (COMMITS[B], "2026-02-01T00:00:00Z")  # the first snapshot that has it
        assert newest["metrics"] == {"rmse": 0.1}
        assert (oldest["version"], oldest["labels"], oldest["current"], oldest["metrics"]) == ("a" * 12, ["champion"], False, {"rmse": 0.2})

    def test_a_store_that_says_nonsense_is_a_shorter_table(self):
        odd = [3, None, {"version": 1}, {**_version(A, "yesterday")}, {**_version(B, "2026-01-01T00:00:00Z"), "commit": "x; rm"}, {**_version(C, "2026-01-01T00:00:00Z"), "labels": "x", "metrics": [1]}]
        found = model_versions(_model(None, odd, aliases={"a": 3, 4: "c"}), [])
        assert [(v["version"], v["labels"], v["metrics"]) for v in found] == [("c" * 12, [], {})]
        assert model_versions({"kind": "Model", "versions": "x", "stored": 3}, []) == []


class TestAProjectsName:
    NAME = "What Moves the Term Premium? (Working Paper)"

    def _manifest(self, name):
        return {"project": {"name": name}}

    def test_the_default_site_takes_any_name(self):
        for name in (self.NAME, "R&D [draft] {v2} — \"quoted\" / 50%"):
            validate_conf_py_values(self._manifest(name), "pipeline", "react")

    def test_it_still_takes_no_line_end_and_no_book(self):
        for name in ("a\nb", "a\x00b", "a" * 201):
            with pytest.raises(ValidationError):
                validate_conf_py_values(self._manifest(name), "pipeline", "react")

    @pytest.mark.parametrize("writer", ["sphinx", "mkdocs"])
    def test_a_site_tools_configuration_does_not_and_the_message_says_what_to_do(self, writer):
        with pytest.raises(ValidationError) as stopped:
            validate_conf_py_values(self._manifest(self.NAME), "pipeline", writer)
        assert f"the {writer} writer" in stopped.value.hint and "react writer" in stopped.value.hint

    def test_the_check_agrees_with_the_build(self, monkeypatch):
        monkeypatch.delenv("CHARTBOOK_SITE_WRITER", raising=False)
        monkeypatch.delenv("CHARTBOOK_SITE_THEME", raising=False)
        assert site_writer() == "react" and not site_text_refused({"name": self.NAME})
        for writer in ("sphinx", "mkdocs"):
            monkeypatch.setenv("CHARTBOOK_SITE_WRITER", writer)
            assert site_writer() == writer and [key for key, _ in site_text_refused({"name": self.NAME})] == ["name"]


class TestALineUnderPartOfAHead:
    r"""``\cmidrule(lr){3-5}`` was read and not drawn."""

    TABLE = r"""\begin{tabular}{lccccc}\toprule
 & & \multicolumn{3}{c}{Loadings} & \\
\cmidrule(lr){3-5}
Portfolio & $\alpha$ & b & s & h & R2 \\ \midrule
Small & 1 & 2 & 3 & 4 & 5 \\ \cline{2-3}
Big & 1 & 2 & 3 & 4 & 5 \\ \bottomrule
\end{tabular}"""

    def test_the_columns_it_is_under_are_kept(self):
        found = texir.parse(self.TABLE)
        assert [row.get("partial") for row in found["rows"]] == [None, [[3, 5, "lr"]], None, [[2, 3, ""]]]
        assert texir.well_formed(found)

    @pytest.mark.parametrize(
        "written, kept",
        [
            (r"\cmidrule{2-3}\cmidrule(r{2pt}){4-5}", [[2, 3, ""], [4, 5, "r"]]),
            (r"\cmidrule[1pt](l){2-2}", [[2, 2, "l"]]),
            (r"\cmidrule(lr){5-3}", None),
            (r"\cmidrule(lr){x}", None),
            (r"\cmidrule(lr){1-999}", None),
        ],
    )
    def test_what_names_no_columns_draws_nothing(self, written, kept):
        assert texir.parse(self.TABLE.replace(r"\cmidrule(lr){3-5}", written))["rows"][1].get("partial") == kept

    def test_the_other_writers_draw_it(self):
        head = texir.to_html(texir.parse(self.TABLE)).split("Portfolio", 1)
        cells = re.findall(r"<t[hd] [^>]*>", head[0].rsplit("<tr", 1)[1] + head[1].split("</tr>", 1)[0])
        assert ["border-top" in cell for cell in cells] == [False, False, True, True, True, False]

    @pytest.mark.parametrize("bad", ["x", [3], [[3, 5]], [[5, 3, ""]], [[0, 1, ""]], [[1, 10**9, ""]], [[1, 2, "x"]], [[True, 2, ""]], [[1, 2, ""]] * 51])
    def test_a_stores_table_with_an_odd_line_is_not_taken(self, bad):
        found = copy.deepcopy(texir.parse(self.TABLE))
        found["rows"][1]["partial"] = bad
        assert not texir.well_formed(found)


@pytest.mark.parametrize("limit, words", [(40 * 1024 * 1024, "word word"), (100, None)])
def test_a_catalog_reads_a_notebook_up_to_what_the_pipelines_own_site_shows(tmp_path, monkeypatch, limit, words):
    """One of 8 MB or more was "not found when the site was built"; one past the limit is said to be too large."""
    import json

    from chartbook import index, snapshot
    from chartbook.manifest import load_manifest
    from chartbook.store import FolderStore
    from chartbook.writers import react
    from tests.test_lock_by_kind import _git
    from tests.test_several_stores import configure
    from tests.test_site_shows_what_is_declared import _records
    from tests.test_writer_react import stand_in_shell

    stand_in_shell(tmp_path, monkeypatch)
    store = FolderStore(tmp_path / "store")
    catalog = configure(tmp_path, monkeypatch, {"mine": {"url": str(store)}}).parent
    folder = tmp_path / "p"
    folder.mkdir()
    (folder / "README.md").write_text("# P\n", encoding="utf-8")
    cell = {"cell_type": "markdown", "metadata": {}, "source": "word " * 100}
    (folder / "a.ipynb").write_text(json.dumps({"cells": [cell], "metadata": {}, "nbformat": 4, "nbformat_minor": 5}), encoding="utf-8")
    (folder / "chartbook.toml").write_text('[project]\nid = "acme/p"\n[notebooks.a]\npath = "./a.ipynb"\n', encoding="utf-8")
    _git(folder, "init", "-q")
    _git(folder, "add", "-A")
    _git(folder, "commit", "-q", "-m", "a")
    snapshot.make(folder, store)
    monkeypatch.setattr(react, "MAX_DATA_BYTES", limit)
    built = index.build_index(load_manifest(catalog))
    react.ReactWriter(built, theme="catalog").write(tmp_path / "site")
    view = _records(tmp_path / "site")["acme/p:notebook/a"]
    assert (words in view.get("search_text", "")) if words else (view["too_large"] > limit and not view.get("cells"))
    assert "_notebook" not in json.dumps(index.published(built))
