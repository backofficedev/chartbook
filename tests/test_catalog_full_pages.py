"""A catalog's page of an asset is the whole page, its history lists changes, and few snapshots have a site of their own.

The maintainer, 2026-11-28, on his own catalog: "When I click into a dataframe I get this [...] It doesn't
contain the other metadata until you click into a specific snapshot", and, of a list of versions that said
"Nothing changed" four times: "Is this storing snapshots that don't actually change anything? I don't
understand." What he approved that day: the full page from the newest snapshot; a history by change; a
site of its own only for a snapshot that is its pipeline's newest, or pinned, or tagged; and
`chartbook catalog build --all-versions`.
"""

import html
import re

import pytest

from chartbook import index, snapshot, versions
from chartbook.manifest import load_manifest
from chartbook.store import FolderStore
from chartbook.writers.mkdocs import MkDocsWriter
from chartbook.writers.sphinx import SphinxWriter
from chartbook.writers.stored import inert, inert_markdown
from tests.test_model_versions import _git
from tests.test_several_stores import configure, pipeline


def _outside_code(page: str) -> str:
    """A page's Markdown with its code taken out, as CommonMark reads code: fenced blocks, then spans closed by a run of the same length."""
    kept, fence = [], None
    for line in page.split("\n"):
        opened = re.match(r"\s*(`{3,})", line)
        if fence is None and opened and "`" not in line[opened.end():]:
            fence = opened.group(1)
        elif fence is not None:
            if re.fullmatch(rf"\s*{fence}`*\s*", line):
                fence = None
        else:
            kept.append(line)
    text = "\n".join(kept)
    out, i = [], 0
    while i < len(text):
        run = re.match(r"`+", text[i:])
        if not run:
            out.append(text[i])
            i += 1
            continue
        closing = re.search(rf"(?<!`){run.group()}(?!`)", text[i + len(run.group()):])
        if closing is None:
            out.append(run.group())
            i += len(run.group())
        else:
            i += len(run.group()) + closing.end()
    return "".join(out)


def _two_snapshots_of_the_same_data(tmp_path, monkeypatch):
    """A pipeline with a snapshot, and a second at a new commit that changes none of its files; the catalog over them."""
    folder = pipeline(tmp_path)
    store = FolderStore(tmp_path / "store")
    first = snapshot.make(folder, store, made_at="2026-01-01T00:00:00Z").snapshot
    _git(folder, "commit", "--allow-empty", "-m", "A commit that touches nothing of the pipeline's")
    second = snapshot.make(folder, store, made_at="2026-01-02T00:00:00Z").snapshot
    path = configure(tmp_path, monkeypatch, {"mine": {"url": str(store)}})
    return path, first, second


class TestTheWriteUpIsInert:
    """A write-up is someone else's Markdown, from a store others may write to, set into the catalog's own build."""

    def test_its_structure_is_kept(self):
        shown = inert_markdown(
            "# Title\n\n## Description\n\nRates, *weekly*, from **FRED**: see [the series](https://fred.stlouisfed.org/x?a=1).\n\n"
            "- **GDP**: `float64` Nominal GDP\n- CPI\n    1. nested\n\n"
            "| Column | Meaning |\n|---|---|\n| a | first |\n\n```python\nx = 1\n```\n"
        )
        assert "## Title" in shown and "\n# " not in "\n" + shown  # a page has one title, and it is the catalog's
        assert "## Description" in shown
        assert "<em>weekly</em>" in shown and "<strong>FRED</strong>" in shown
        assert '<a href="https://fred.stlouisfed.org/x?a=1">the series</a>' in shown
        assert "- <strong>GDP</strong>&#58; `float64` Nominal GDP" in shown
        assert "    1. nested" in shown
        assert "| Column | Meaning |" in shown and "| a | first |" in shown
        assert "```python\nx = 1\n```" in shown

    @pytest.mark.parametrize(
        "hostile",
        [
            "```{include} /etc/passwd\n```",
            "```{eval-rst}\n.. include:: /etc/passwd\n```",
            ":::{note}\ntext\n:::",
            "{download}`secret </etc/passwd>`",
            "<script>alert(1)</script>",
            "text <img src=x onerror=alert(1)> more",
            "![alt](file:///etc/passwd)",
            "[click](javascript:alert(1))",
            "[click](../../../../etc/passwd)",
            "{{ 7 * 7 }} and {% include 'x' %}",
            "$$\n\\href{javascript:alert(1)}{x}\n$$",
            "| a |\n|---|\n| `x|y` <b>z</b> |",
            "Setext\n===\n\n+ plus list\n\n    indented code",
        ],
    )
    def test_nothing_a_site_tool_would_act_on_is_left(self, hostile):
        shown = inert_markdown(hostile)
        outside_code = _outside_code(shown)
        # No directive, role, template, picture, raw element or link that is not a plain web address
        for forbidden in ("{", "}", "![", "](", "<script", "<img", "<b>", 'href="javascript', 'href=".', "$", ":::", "==="):
            assert forbidden not in outside_code, (forbidden, shown)
        for fence in re.findall(r"(?m)^\s*`{3,}(.*)$", shown):
            assert re.fullmatch(r"[A-Za-z0-9_+-]*", fence), shown
        assert set(re.findall(r"<(/?[a-z]+)", outside_code)) <= {"em", "/em", "strong", "/strong", "a", "/a", "br"}

    def test_a_link_to_a_heading_of_its_own_leads_there(self):
        """`[another section](#math-section)` was a link on the project's own site, and plain text in every catalog."""
        text = "See [the maths](#math-section), [the second](#Costs-1) and [caf\u00e9](#caf%C3%A9).\n\n## Math section\n\n## Costs\n\n## Costs\n\n## Caf\u00e9\n\n## Nobody links here\n"
        shell = inert_markdown(text, as_written=True)
        assert "[the maths](#math-section)" in shell and "[the second](#costs-1)" in shell and "](#caf%C3%A9)" in shell
        assert "<" not in shell
        # Sphinx and MkDocs each name a heading in a way of their own: the place has an ID made here, just before it
        shown = inert_markdown(text)
        assert '<a href="#in-text-math-section">the maths</a>' in shown and '<div id="in-text-math-section"></div>\n\n## Math section' in shown
        assert '<a href="#in-text-costs-1">the second</a>' in shown and shown.index("## Costs") < shown.index('<div id="in-text-costs-1">')
        assert shown.count("<div id=") == 3 and "nobody" not in shown

    @pytest.mark.parametrize("as_written", [True, False])
    @pytest.mark.parametrize("href", ["#nowhere", "#", "#/p/acme--other", "#%2Fp%2Facme", "#reviews", "#%22onclick=alert(1)", "#in-text-costs", "#listed", "page.md#costs", "javascript:alert(1)#costs"])
    def test_a_link_that_names_none_of_its_headings_is_its_words(self, href, as_written):
        shown = inert_markdown(f"[words]({href})\n\n## Costs\n\n## \" onclick=alert(1)\n\n- ## Listed\n", as_written=as_written)
        assert "words" in shown and "](" not in shown and "<a" not in shown and "<div" not in shown, shown

    def test_a_heading_cannot_write_into_the_page(self):
        text = '[a](#x-onmouseoveralert1-b)\n\n## x" onmouseover="alert(1) <b>\n'
        assert '<div id="in-text-x-onmouseoveralert1-b"></div>' in inert_markdown(text)
        assert "[a](#x-onmouseoveralert1-b)" in inert_markdown(text, as_written=True)

    def test_text_is_never_syntax(self):
        assert inert("# not a heading *nor* [a](link) `code` <b>|") == (
            "&#35; not a heading &#42;nor&#42; &#91;a&#93;&#40;link&#41; ‘code‘ ‹b›&#124;"
        )
        assert inert(None) == "" and inert("a\n\tb") == "a b"

    def test_what_is_no_markdown_at_all_is_shown_as_text(self, monkeypatch):
        import markdown_it

        monkeypatch.setattr(markdown_it.MarkdownIt, "parse", lambda *a, **k: 1 / 0)
        assert inert_markdown("some ``` text").startswith("````text\nsome ``` text\n````")


class TestTheIndexCarriesWhatAPageIsMadeOf:
    def test_the_stored_record_its_write_up_and_whether_each_snapshot_changed_it(self, tmp_path, monkeypatch):
        path, first, second = _two_snapshots_of_the_same_data(tmp_path, monkeypatch)
        built = index.build_index(load_manifest(path.parent))
        record = next(r for r in built["records"] if r["kind"] == "Dataframe")
        assert record["stored"]["location"]["path"] and record["stored"]["columns"]
        newest, oldest = record["snapshots"]
        assert (newest["commit"], oldest["commit"]) == (second.commit, first.commit)
        assert newest["changed"] is False and "changed" not in oldest
        assert newest["content_hash"] == oldest["content_hash"] == record["content_hash"]
        own = next(r for r in built["records"] if r["kind"] == "Pipeline")
        assert own["snapshots"][0]["changes"] == 0 and "changes" not in own["snapshots"][1]

    def test_a_pipelines_readme_is_read_from_its_newest_snapshot(self, tmp_path, monkeypatch):
        # His catalog, 2026-11-30: every pipeline's README tab said "This pipeline has no README."
        path, _, second = _two_snapshots_of_the_same_data(tmp_path, monkeypatch)
        readme = (tmp_path / "upstream" / "README.md").read_text(encoding="utf-8")
        built = index.build_index(load_manifest(path.parent))
        own = next(r for r in built["records"] if r["kind"] == "Pipeline")
        assert readme.strip() and own["write_up"] == readme
        from chartbook.writers.react import ReactWriter

        shown = ReactWriter(built, theme="catalog").records[own["id"]]
        assert shown["write_up"] == readme  # the writer's record of a pipeline from the store keeps it
        assert not any("write_up" in r for r in index.published(built)["records"])

    def test_the_published_index_leaves_them_out(self, tmp_path, monkeypatch):
        path, _, _ = _two_snapshots_of_the_same_data(tmp_path, monkeypatch)
        built = index.build_index(load_manifest(path.parent))
        public = index.published(built)
        assert any("stored" in r for r in built["records"])
        assert not any("stored" in r or "write_up" in r for r in public["records"])

    def test_a_stored_record_is_kept_as_plain_json_of_bounded_size(self):
        from chartbook import hubs

        # Deep enough for a table's values three groups down (record > values > 3 groups > leaf > vector), no deeper
        deep = {"a": {"b": {"c": {"d": {"e": {"f": {"g": {"h": {"i": {"j": {"k": "too deep"}}}}}}}}}}}
        kept = hubs.kept_for_a_page({"text": "x" * 50_000, "n": float("nan"), "o": object(), 3: "not a name", **deep})
        assert len(kept["text"]) == hubs.STORED_TEXT and kept["n"] is None and kept["o"] is None and 3 not in kept
        assert kept["a"]["b"]["c"]["d"]["e"]["f"]["g"]["h"]["i"]["j"] is None

    def test_a_write_up_is_read_from_the_snapshots_documents(self, tmp_path, monkeypatch):
        folder = pipeline(tmp_path)
        store = FolderStore(tmp_path / "store")
        taken = snapshot.make(folder, store).snapshot
        named = next(name for name in taken.documents["files"] if name.endswith(".md"))
        assert snapshot.stored_document(taken, store, "./" + named) == (folder / named).read_text(encoding="utf-8")
        for refused in ("../" + named, "/etc/passwd", "no/such.md", None, 3):
            assert snapshot.stored_document(taken, store, refused) is None
        assert snapshot.stored_document(taken, store, named, limit=1) is None


@pytest.mark.parametrize("writer_class", [SphinxWriter, MkDocsWriter])
class TestThePageOfAnAsset:
    def test_a_dataframes_page_is_the_whole_page(self, tmp_path, monkeypatch, writer_class):
        path, first, second = _two_snapshots_of_the_same_data(tmp_path, monkeypatch)
        built = index.build_index(load_manifest(path.parent))
        record = next(r for r in built["records"] if r["kind"] == "Dataframe")
        page = html.unescape(writer_class(built, theme="catalog").page(record))
        sections = dict(re.findall(r"^## ([^\n]+)\n(.*?)(?=^## |\Z)", page, re.M | re.S))
        assert {"Columns", "Provenance", "Dataframe Manifest", "Pipeline Manifest", "History"} <= set(sections)
        assert "| Column | Type |" in sections["Columns"]
        assert record["content_hash"] in sections["Provenance"] and record["stored"]["location"]["path"] in sections["Provenance"]
        assert "Dataframe Name" in sections["Dataframe Manifest"] and "Dataframe Path" in sections["Dataframe Manifest"]
        assert "Pipeline ID" in sections["Pipeline Manifest"]
        assert re.search(rf"As its pipeline’s newest snapshot records it: <a href=[^>]+>`{second.commit[:7]}`</a>, made 2026-01-02", page)
        assert "Unchanged since the snapshot made 2026-01-01." in page

    def test_the_history_lists_changes_and_counts_the_snapshots_that_made_none(self, tmp_path, monkeypatch, writer_class):
        path, first, second = _two_snapshots_of_the_same_data(tmp_path, monkeypatch)
        built = index.build_index(load_manifest(path.parent))
        record = next(r for r in built["records"] if r["kind"] == "Dataframe")
        page = html.unescape(writer_class(built, theme="catalog").page(record))
        history = page.split("## History", 1)[1]
        lines = [line for line in history.splitlines() if line.startswith("- ")]
        assert len(lines) == 1, "one line: the second snapshot changed nothing"
        assert lines[0].startswith("- **2026-01-01**") and "the first snapshot with it" in lines[0]
        assert re.search(rf"the same in 1 later snapshot: <a href=[^>]+>`{second.commit[:7]}`</a>$", lines[0])
        assert "Nothing changed" not in page

    def test_a_snapshot_is_linked_only_where_it_has_a_site(self, tmp_path, monkeypatch, writer_class):
        path, first, second = _two_snapshots_of_the_same_data(tmp_path, monkeypatch)
        built = index.build_index(load_manifest(path.parent))
        own = next(r for r in built["records"] if r["kind"] == "Pipeline")
        own["snapshots"][0]["rendered"] = True
        own["snapshots"][1]["site"] = False
        record = next(r for r in built["records"] if r["kind"] == "Dataframe")
        writer = writer_class(built, theme="catalog")
        page = writer.page(record)
        assert f"versions/acme--upstream/{own['snapshots'][0]['name']}/" in page
        assert own["snapshots"][1]["name"] not in page
        listed = writer.pipeline_page(own["id"])
        assert own["snapshots"][1]["name"] not in listed and f"`{first.commit[:7]}`, made 2026-01-01 00:00 UTC" in listed
        assert "Nothing changed from 1 earlier snapshot" in listed
        (group,) = next(p for p in writer._versions() if p["id"] == own["id"])["groups"]
        assert group["head"]["link"] and [v["link"] for v in group["same"]] == [""]
        assert own["snapshots"][1]["name"] not in writer.catalog_page("cb/versions.md")

    def test_what_a_stored_record_says_is_set_in_as_text(self, tmp_path, monkeypatch, writer_class):
        """Whoever can write to the store wrote the record: no value of it is markup, a directive, or an address of its own making."""
        path, _, _ = _two_snapshots_of_the_same_data(tmp_path, monkeypatch)
        built = index.build_index(load_manifest(path.parent))
        record = next(r for r in built["records"] if r["kind"] == "Dataframe")
        evil = '<script>x</script> `tick` |pipe| ```{include} /etc/passwd``` [l](javascript:1) {download}`a`'
        record["write_up"] = evil
        record["name"] = record["description"] = evil
        record["stored"].update(
            name=evil, pull_method=evil, sources=[evil, 3], providers=evil, tags=[evil], glimpse="rows\n```\n" + evil,
            provider_links=["javascript:alert(1)", 'https://ok.example/"onmouseover="x', "https://fred.stlouisfed.org/"],
            last_dates={"min": evil, "max": evil}, columns=[{"name": evil, "dtype": evil}, "not a column"],
            location={"kind": "file", "path": "a`b|c\n" + evil}, content_hash=evil, files="not a list", row_count="many",
        )
        record["snapshots"][0]["words"] = evil
        own = next(r for r in built["records"] if r["kind"] == "Pipeline")
        own.update(maintainer=evil, contributors=[evil], os_compatibility=evil, scripts={"build": "doit ```\n" + evil})
        page = writer_class(built, theme="catalog").page(record)
        # Outside code, which shows what it holds and nothing more
        outside = _outside_code(page)
        for forbidden in ("<script", 'href="javascript', "](javascript", "{include}", "{download}", 'onmouseover="'):
            assert forbidden not in outside, forbidden
        assert '<a href="https://fred.stlouisfed.org/">' in page
        for fence in re.findall(r"(?m)^(`{3,})(.*)$", page):
            assert re.fullmatch(r"(\{raw\} html|text|sql|python)?", fence[1]), fence

    def test_a_chart_a_model_and_files_have_their_sections(self, tmp_path, monkeypatch, writer_class):
        path, _, _ = _two_snapshots_of_the_same_data(tmp_path, monkeypatch)
        built = index.build_index(load_manifest(path.parent))
        own = next(r for r in built["records"] if r["kind"] == "Pipeline")
        own["snapshots"][0]["rendered"] = True
        chart = next(r for r in built["records"] if r["kind"] == "Chart")
        writer = writer_class(built, theme="catalog")
        page = html.unescape(writer.page(chart))
        for heading in ("## Chart\n", "## Provenance", "## Chart Specs", "## Dataframe Manifest", "## Pipeline Manifest", "## History"):
            assert heading in page, heading
        assert "<iframe" in page and "Chart File" in page
        model = dict(
            chart, kind="Model", id="acme/upstream:model/m", ref={"name": "m", "kind": "model"}, inputs=[],
            stored={"metrics": {"rmse": 0.5, "best": "x"}, "versions": [{"version": "abc", "made_at": "2026-01-01T00:00:00Z", "commit": "a" * 40}],
                    "location": {"kind": "file", "path": "./m.json"}, "files": [{"path": "m.json", "size_bytes": 3}]},
        )
        page = html.unescape(SphinxWriter({**built, "records": [*built["records"], model]}, theme="catalog").page(model))
        for heading in ("## Scores", "## Versions", "## Trained On", "## Files", "## Model Manifest", "## History"):
            assert heading in page, heading
        assert "| rmse | 0.5 |" in page and "| best | x |" in page  # a score may be a word
        files = dict(
            chart, kind="File", id="acme/upstream:file/f", ref={"name": "f", "kind": "file"}, inputs=[],
            stored={"content_hash": "sha256:" + "0" * 64, "size_bytes": 4, "file_count": 1, "extensions": {".txt": 1},
                    "files": [{"path": "a.txt", "size_bytes": 4}], "preview": {"path": "a.txt", "kind": "text", "text": "hi\n```\n"},
                    "location": {"kind": "file", "path": "./f"}},
        )
        page = html.unescape(SphinxWriter({**built, "records": [*built["records"], files]}, theme="catalog").page(files))
        for heading in ("## Files", "## Preview", "## Reading Them", "## Files Manifest", "## History"):
            assert heading in page, heading
        assert "| `a.txt` | 4 bytes |" in page and "````text\nhi\n```\n````" in page


class TestWhichSnapshotsHaveASite:
    INDEX = {
        "records": [
            {"kind": "Pipeline", "id": "a/up", "snapshots": [
                {"commit": "4" * 40, "made_at": "2026-01-04T00:00:00Z"},
                {"commit": "3" * 40, "made_at": "2026-01-03T00:00:00Z"},
                {"commit": "2" * 40, "made_at": "2026-01-02T00:00:00Z", "tags": ["v1"]},
                {"commit": "1" * 40, "made_at": "2026-01-01T00:00:00Z"},
                {"commit": "0" * 40, "made_at": "2025-12-31T00:00:00Z"},
            ]},
            {"kind": "Pipeline", "id": "a/down", "snapshots": [{"commit": "9" * 40, "made_at": "2026-01-05T00:00:00Z"}],
             "dependencies": [{"id": "a/up", "location": {"commit": "1" * 40}, "snapshot": "2026-01-01T00:00:00Z"}]},
            {"kind": "Model", "id": "a/down:model/m", "trained_from": {"a/up:rates": {"commit": "0" * 40, "made_at": "2025-12-31T00:00:00Z"}}},
        ]
    }

    def test_the_newest_the_pinned_the_trained_from_and_the_tagged(self):
        chosen = versions.wanted(self.INDEX)
        assert {moment[1][0] for moment in chosen if moment[0] == "a/up"} == {"4", "2", "1", "0"}  # and not "3"
        assert ("a/down", "9" * 40, "2026-01-05T00:00:00Z") in chosen

    def test_every_one_when_asked(self):
        assert {m[1][0] for m in versions.wanted(self.INDEX, all_versions=True) if m[0] == "a/up"} == set("43210")

    def test_the_others_are_listed_and_not_built(self, tmp_path, monkeypatch):
        path, first, second = _two_snapshots_of_the_same_data(tmp_path, monkeypatch)
        manifest = load_manifest(path.parent)
        built = index.build_index(manifest)
        asked = []
        monkeypatch.setattr(versions, "render", lambda taken, store=None, show_reviews=True, chart_colors=None: asked.append(taken.commit) or versions.Rendered(tmp_path / "none", True))
        monkeypatch.setattr(versions, "_too_deep", lambda rendered, targets: "")
        versions.render_listed(built, store=manifest["stores"])
        own = next(r for r in built["records"] if r["kind"] == "Pipeline")
        assert asked == [second.commit]
        assert [entry.get("site") for entry in own["snapshots"]] == [None, False] and own["snapshots"][0]["rendered"] is True
        asked.clear()
        versions.render_listed(built, store=manifest["stores"], all_versions=True)
        assert asked == [second.commit, first.commit] and "site" not in own["snapshots"][1]


class TestAVersionsPageLeadsBack:
    def test_each_page_gets_one_line_to_the_catalogs_page_of_the_same_thing(self, tmp_path):
        from types import SimpleNamespace

        catalog = tmp_path / "site"
        site = catalog / "versions" / "acme--rates" / "4f2a91c-20260101T000000Z"
        page = site / "cb" / "dataframes" / "acme--rates" / "curve.html"
        other = site / "cb" / "notebooks" / "acme--rates" / "analysis.html"
        chart = site / "_static" / "acme--rates" / "chart.html"
        for file in (page, other, chart, site / "index.html", catalog / "cb/dataframes/acme--rates/curve.html", catalog / "cb/pipelines/acme--rates.html"):
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text('<html><body class="x"><p>as built</p></body></html>', encoding="utf-8")
        taken = SimpleNamespace(commit="4f2a91c" + "0" * 33, made_at="2026-01-01T00:00:00Z")
        versions._lead_back(site, catalog, "acme/rates", taken, newest=False)
        versions._lead_back(site, catalog, "acme/rates", taken, newest=False)  # given once
        said = page.read_text(encoding="utf-8")
        assert said.count(versions._LED_BACK) == 1 and said.index(versions._LED_BACK) < said.index("as built")
        assert ' data-earlier="4f2a91c"' in said  # what the site's own pages tell an earlier snapshot by
        assert "an earlier snapshot of <code>acme/rates</code>: commit <code>4f2a91c</code>, made 2026-01-01 00:00 UTC" in said
        (link,) = re.findall(r'<a href="([^"]+)"', said)
        assert (page.parent / link).resolve() == (catalog / "cb/dataframes/acme--rates/curve.html").resolve()
        (link,) = re.findall(r'<a href="([^"]+)"', other.read_text(encoding="utf-8"))
        assert (other.parent / link).resolve() == (catalog / "cb/pipelines/acme--rates.html").resolve()  # no such page in the catalog
        assert versions._LED_BACK not in chart.read_text(encoding="utf-8")  # a chart's own file, set into pages


def test_the_catalog_builds_a_site_for_the_newest_and_for_every_one_when_asked(tmp_path, monkeypatch):
    from click.testing import CliRunner

    from chartbook.cli import main

    path, first, second = _two_snapshots_of_the_same_data(tmp_path, monkeypatch)
    result = CliRunner().invoke(main, ["catalog", "build", "-f", "--clean", "--no-gc-reminder"])
    assert result.exit_code == 0, result.output
    assert "Building the pages of 1 snapshot. Older ones are only listed:" in result.output
    docs = path.parent / "docs"
    (only,) = (docs / "versions" / "acme--upstream").iterdir()
    assert only.name.startswith(second.commit[:7])
    page = next((docs / "cb" / "dataframes" / "acme--upstream").glob("*.html")).read_text(encoding="utf-8")
    for heading in ("Provenance", "Dataframe Manifest", "Pipeline Manifest", "History"):
        assert f">{heading}<" in page, heading
    assert "the same in 1 later snapshot" in page
    in_version = next((only / "cb" / "dataframes" / "acme--upstream").glob("*.html")).read_text(encoding="utf-8")
    assert "Back to this page in the catalog" in in_version
    every = CliRunner().invoke(main, ["catalog", "build", "-f", "--no-gc-reminder", "--all-versions"])
    assert every.exit_code == 0, every.output
    assert len(list((docs / "versions" / "acme--upstream").iterdir())) == 2
    again = CliRunner().invoke(main, ["catalog", "build", "-f", "--no-gc-reminder"])
    assert again.exit_code == 0, again.output
    assert [folder.name for folder in (docs / "versions" / "acme--upstream").iterdir()] == [only.name]


def test_every_version_is_asked_of_a_catalog_only(tmp_path, monkeypatch):
    from click.testing import CliRunner

    from chartbook.cli import main

    folder = pipeline(tmp_path)
    monkeypatch.chdir(folder)
    result = CliRunner().invoke(main, ["docs", "build", "./docs", "-f", "--all-versions"])
    assert result.exit_code == 1
    assert "--all-versions is for a catalog" in result.output and not (folder / "docs" / "index.html").exists()


class TestWhatAReviewFound:
    """A sub-agent asked to break this, 2026-11-28, did, where the two site tools read Markdown differently and
    where a record's values were of a shape nobody thought of."""

    HOSTILE_IN_A_LIST = "- x\n\n  ```\n  a\n\n  <script>alert(1)</script> [c](javascript:alert(2)) <img src=x onerror=alert(3)>\n  ```\n"

    @pytest.mark.parametrize("text", [HOSTILE_IN_A_LIST, "> ```\n> <script>alert(1)</script>\n> ```\n", "1. a\n\n       indented <script>\n"])
    def test_code_in_a_list_or_a_quotation_is_no_fence(self, text):
        """Python-Markdown (MkDocs) reads a fence only at the left margin: one inside a list or a quotation was
        read as the text it held, and a write-up's script ran in a catalog built with MkDocs."""
        shown = inert_markdown(text)
        assert not re.search(r"(?m)^[ >]+`{3}", shown), shown
        assert "<code>" in shown and "<script" not in shown and "](" not in shown

    def test_python_markdown_reads_no_markup_in_it(self):
        markdown = pytest.importorskip("markdown")
        for text in (self.HOSTILE_IN_A_LIST, "> ```\n> <script>alert(1)</script>\n> ```\n", "- a\n\n      <img src=x onerror=alert(3)>\n"):
            rendered = markdown.markdown(inert_markdown(text), extensions=["fenced_code", "tables"])
            assert "<script" not in rendered and "<img" not in rendered and 'href="javascript' not in rendered, rendered

    def test_lists_keep_their_numbers_their_items_and_what_is_deep(self):
        assert inert_markdown("7. seven\n8. eight\n") == "7. seven\n8. eight\n"
        hundred = inert_markdown("\n".join(f"{n}. item\n\n     more" for n in range(99, 102)) + "\n")
        assert "99. item\n\n    more\n100. item\n\n     more\n101. item\n\n     more\n" == hundred
        # An item that begins with a list has a line of its own first, so that what follows is inside it
        assert inert_markdown("- - a\n\n    b\n") == "- &nbsp;\n\n    - a\n\n        b\n"
        assert "deep text" in inert_markdown(">" * 20 + " deep text\n")
        assert "deep item" in inert_markdown("".join("  " * n + "- level\n" for n in range(14)) + "  " * 14 + "- deep item\n")

    def test_what_is_past_the_limit_is_said_once(self):
        from chartbook.writers import stored

        shown = inert_markdown("- a\n" * (stored.BLOCKS_SHOWN + 500))
        assert shown.count("The rest of this write-up") == 1 and len(shown) < 20 * stored.BLOCKS_SHOWN

    @pytest.mark.parametrize("writer_class", [SphinxWriter, MkDocsWriter])
    def test_a_record_of_another_shape_is_a_page_and_not_a_crash(self, tmp_path, monkeypatch, writer_class):
        path, _, _ = _two_snapshots_of_the_same_data(tmp_path, monkeypatch)
        from chartbook import hubs

        real = snapshot._stored_records

        def poisoned(taken, store):
            records = real(taken, store)
            for record in records:
                if record.get("kind") == "Dataframe":
                    record.update(size_bytes=10**400, row_count=10**400, files=[{"path": "a|b.parquet", "size_bytes": 10**400}, {"path": "c", "size_bytes": 1}], file_count=2)
                if record.get("kind") == "Chart":
                    record.update(kind="Model", id=record["id"].replace(":chart/", ":model/"),
                                  versions=[{"version": "v", "made_at": "2026-01-01T00:00:00Z", "commit": 1234567, "content_hash": record.get("content_hash")}])
                    record["ref"] = dict(record["ref"], kind="model")
            return records

        monkeypatch.setattr(snapshot, "_stored_records", poisoned)
        built = index.build_index(load_manifest(path.parent))
        writer = writer_class(built, theme="catalog")
        for record in built["records"]:
            if record["kind"] in ("Dataframe", "Model"):
                page = writer.page(record)
                assert "## History" in page and "could not be made" not in page
        dataframe = next(r for r in built["records"] if r["kind"] == "Dataframe")
        assert "size_bytes" not in dataframe and dataframe["stored"]["size_bytes"] is None
        assert hubs.kept_for_a_page(2**63) is None and hubs.kept_for_a_page(2**63 - 1) == 2**63 - 1
        # And whatever else a record may hold: one page says so, and the build goes on
        monkeypatch.setattr(writer_class, "_page_from_the_store", lambda self, record: 1 / 0)
        page = writer.page(dataframe)
        assert page.startswith("# ") and "could not be made" in page and "ZeroDivisionError" in page

    def test_a_pipe_in_a_path_is_shown_as_it_is_by_either_site_tool(self, tmp_path, monkeypatch):
        path, _, _ = _two_snapshots_of_the_same_data(tmp_path, monkeypatch)
        built = index.build_index(load_manifest(path.parent))
        record = next(r for r in built["records"] if r["kind"] == "Dataframe")
        record["stored"]["location"] = {"kind": "file", "path": "./a|b.parquet"}
        assert "`./a\\|b.parquet`" in SphinxWriter(built, theme="catalog").page(record).split("## Provenance")[1].split("## Dataframe Manifest")[0]
        assert "`./a|b.parquet`" in MkDocsWriter(built, theme="catalog").page(record).split("## Provenance")[1].split("## Dataframe Manifest")[0]

    def test_an_index_that_cannot_be_read_is_not_one_that_changed_nothing(self, tmp_path, monkeypatch):
        path, first, second = _two_snapshots_of_the_same_data(tmp_path, monkeypatch)
        real = snapshot._stored_records
        monkeypatch.setattr(snapshot, "_stored_records", lambda taken, store: [] if taken.commit == first.commit else real(taken, store))
        built = index.build_index(load_manifest(path.parent))
        own = next(r for r in built["records"] if r["kind"] == "Pipeline")
        assert all("changes" not in entry for entry in own["snapshots"])
        record = next(r for r in built["records"] if r["kind"] == "Dataframe")
        assert "changed" not in record["snapshots"][0] and "words" not in record["snapshots"][0]
        writer = SphinxWriter(built, theme="catalog")
        assert "Nothing changed" not in writer.pipeline_page(own["id"]) and "the same in" not in writer.page(record)

    def test_every_column_is_counted(self, tmp_path, monkeypatch):
        path, _, _ = _two_snapshots_of_the_same_data(tmp_path, monkeypatch)
        real = snapshot._stored_records

        def wide(taken, store):
            records = real(taken, store)
            for record in records:
                if record.get("kind") == "Dataframe":
                    record["columns"] = [{"name": f"c{n}", "dtype": "float64"} for n in range(3000)]
            return records

        monkeypatch.setattr(snapshot, "_stored_records", wide)
        built = index.build_index(load_manifest(path.parent))
        record = next(r for r in built["records"] if r["kind"] == "Dataframe")
        page = SphinxWriter(built, theme="catalog").page(record)
        assert "And 2,500 more columns." in page and "3,000 columns" in html.unescape(page)

    def test_the_line_back_is_in_the_body_and_keeps_the_pages_time(self, tmp_path):
        import os
        from types import SimpleNamespace

        catalog = tmp_path / "site"
        site = catalog / "versions" / "acme--rates" / "4f2a91c-20260101T000000Z"
        page = site / "index.html"
        page.parent.mkdir(parents=True)
        (catalog / "cb" / "pipelines").mkdir(parents=True)
        (catalog / "cb" / "pipelines" / "acme--rates.html").write_text("x", encoding="utf-8")
        page.write_text('<html><head><script>var t="<body class=x>";</script></head><body><p>as built</p></body></html>', encoding="utf-8")
        os.utime(page, (1_700_000_000, 1_700_000_000))
        versions._lead_back(site, catalog, "acme/rates", SimpleNamespace(commit="4f2a91c" + "0" * 33, made_at="2026-01-01T00:00:00Z"), newest=True)
        said = page.read_text(encoding="utf-8")
        assert said.index("</head>") < said.index(versions._LED_BACK) < said.index("as built")
        assert 'var t="<body class=x>";</script>' in said
        assert page.stat().st_mtime == 1_700_000_000


def test_a_stored_record_whose_kind_is_no_text_is_passed_over(tmp_path, monkeypatch):
    """Found by the same review, in code this change did not touch: a kind that cannot be looked up stopped the catalog's index."""
    path, _, _ = _two_snapshots_of_the_same_data(tmp_path, monkeypatch)
    real = snapshot._stored_records
    monkeypatch.setattr(snapshot, "_stored_records", lambda taken, store: [*real(taken, store), {"kind": {}, "id": "x"}, {"kind": ["Dataframe"], "id": 3}])
    built = index.build_index(load_manifest(path.parent))
    assert any(r["kind"] == "Dataframe" for r in built["records"])


@pytest.mark.parametrize("writer_class", [SphinxWriter, MkDocsWriter])
class TestAVersionBuiltByTheReactWriter:
    """A snapshot of a pipeline with writer = "react" has a site of one index.html whose pages are routes: a catalog links those."""

    def _built(self, tmp_path, monkeypatch):
        path, first, second = _two_snapshots_of_the_same_data(tmp_path, monkeypatch)
        built = index.build_index(load_manifest(path.parent))
        own = next(r for r in built["records"] if r["kind"] == "Pipeline")
        for entry in own["snapshots"]:
            entry.update(rendered=True, writer="react")
        return built, own

    def test_an_assets_page_links_its_route_in_the_version(self, tmp_path, monkeypatch, writer_class):
        built, own = self._built(tmp_path, monkeypatch)
        record = next(r for r in built["records"] if r["kind"] == "Dataframe")
        page = html.unescape(writer_class(built, theme="catalog").page(record))
        name = record["ref"]["name"]
        root = f"versions/acme--upstream/{own['snapshots'][0]['name']}/"
        assert f"{root}index.html#/p/acme--upstream/data/{name}" in page
        assert f"{root}cb/" not in page, "a React-built site has no cb/ pages"

    def test_a_pinned_input_links_its_route_in_the_version(self, tmp_path, monkeypatch, writer_class):
        built, own = self._built(tmp_path, monkeypatch)
        record = next(r for r in built["records"] if r["kind"] == "Dataframe")
        held = own["snapshots"][0]
        writer = writer_class(built, theme="catalog")
        link = writer._version_page("cb/dataframes/x/y.md", record["id"], held["commit"], held["made_at"])
        assert link == f"../../../versions/acme--upstream/{held['name']}/index.html#/p/acme--upstream/data/{record['ref']['name']}"
        held["writer"] = None
        assert writer._version_page("cb/dataframes/x/y.md", record["id"], held["commit"], held["made_at"]).endswith(
            f"/cb/dataframes/acme--upstream/{record['ref']['name']}.html"
        )

    def test_a_charts_html_file_is_the_same_file_in_either(self, tmp_path, monkeypatch, writer_class):
        built, own = self._built(tmp_path, monkeypatch)
        writer = writer_class(built, theme="catalog")
        page = "_static/acme--upstream/c.html"
        assert writer._site_of(own["id"], own["snapshots"][0], "", page, "#/p/x").endswith(page)

    def test_render_listed_says_which_writer_built_a_version(self, tmp_path, monkeypatch, writer_class):
        path, first, second = _two_snapshots_of_the_same_data(tmp_path, monkeypatch)
        built = index.build_index(load_manifest(path.parent))
        manifest = load_manifest(path.parent)
        site = tmp_path / "site"
        site.mkdir()
        (site / "index.html").write_text("<html></html>", encoding="utf-8", newline="\n")
        monkeypatch.setattr(versions, "render", lambda taken, store=None, show_reviews=True, chart_colors=None: versions.Rendered(site, built=True))
        versions.render_listed(built, store=manifest["stores"])
        own = next(r for r in built["records"] if r["kind"] == "Pipeline")
        assert all("writer" not in e for e in own["snapshots"])
        (site / "site.js").write_text("window.__CHARTBOOK__ = {};", encoding="utf-8", newline="\n")
        versions.render_listed(built, store=manifest["stores"])
        assert [e.get("writer") for e in own["snapshots"] if e.get("site") is not False] == ["react"]


def test_a_notebooks_pictures_show_on_the_catalogs_own_page_of_it(tmp_path, monkeypatch):
    """``![](../assets/a.png)`` was a broken picture there: the snapshot keeps the file, and only its version's site had it."""
    import json

    from chartbook.writers.react import ReactWriter

    folder = pipeline(tmp_path)
    (folder / "assets").mkdir()
    (folder / "assets" / "a b.png").write_bytes(b"\x89PNG a picture")
    (folder / "assets" / "drawn.svg").write_text("<svg/>", encoding="utf-8", newline="\n")
    (folder / "_output").mkdir(exist_ok=True)
    text = "![One](<../assets/a b.png>) ![Two](../assets/drawn.svg) ![Gone](../assets/gone.png) ![Out](../../secret.png)"
    notebook = {"cells": [{"cell_type": "markdown", "metadata": {}, "source": text}], "metadata": {}, "nbformat": 4, "nbformat_minor": 5}
    (folder / "_output" / "shown.ipynb").write_text(json.dumps(notebook), encoding="utf-8", newline="\n")
    manifest = folder / "chartbook.toml"
    manifest.write_text(
        manifest.read_text(encoding="utf-8") + '\n[notebooks.shown]\nname = "Shown"\ndescription = "A picture."\npath = "_output/shown.ipynb"\n',
        encoding="utf-8", newline="\n",
    )
    _git(folder, "add", "-A", "-f")
    _git(folder, "commit", "--quiet", "-m", "A notebook with pictures")
    store = FolderStore(tmp_path / "store")
    snapshot.make(folder, store, made_at="2026-01-01T00:00:00Z")
    path = configure(tmp_path, monkeypatch, {"mine": {"url": str(store)}})
    built = index.build_index(load_manifest(path.parent))
    record = next(r for r in built["records"] if r["id"] == "acme/upstream:notebook/shown")

    site = tmp_path / "site"
    view = {"key": "k", "from_store": True}
    ReactWriter(built, theme="catalog")._notebook(record, view, site, {})
    assert view["docs_links"] == {
        "../assets/a b.png": "_files/acme--upstream/72c812f6913f/assets/a%20b.png",
        # no SVG from a store, and nothing the snapshot does not hold: a link to one is its words
        "../assets/drawn.svg": "asset:", "../assets/gone.png": "asset:", "../../secret.png": "asset:",
    }
    assert (site / "_files" / "acme--upstream" / "72c812f6913f" / "assets" / "a b.png").read_bytes() == b"\x89PNG a picture"
    assert "_notebook_pictures" not in json.dumps(index.published(built))


def test_a_catalog_has_what_each_column_declares_and_says_when_only_the_pipelines_own_record_changed(tmp_path, monkeypatch):
    path, first, _ = _two_snapshots_of_the_same_data(tmp_path, monkeypatch)
    real = snapshot._stored_records

    def declared(taken, store):
        records = real(taken, store)
        for record in records:
            if record.get("kind") == "Pipeline":
                record["description"] = f"As of {taken.commit}"
        data = next(r for r in records if r.get("kind") == "Dataframe")
        records.append({
            "kind": "Series", "id": f"{data['id']}#rate", "dataframe": data["id"], "column": "rate", "declared": True,
            "description": "The rate", "unit": "percent <b>", "bounds": [1, 2],
        })
        return records

    monkeypatch.setattr(snapshot, "_stored_records", declared)
    built = index.build_index(load_manifest(path.parent))
    record = next(r for r in built["records"] if r["kind"] == "Dataframe")
    assert record["series_meta"] == {"rate": {"description": "The rate", "unit": "percent <b>", "bounds": [1, 2]}}
    own = next(r for r in built["records"] if r["kind"] == "Pipeline")
    assert (own["snapshots"][0]["changes"], own["snapshots"][0]["details"]) == (0, True)
