"""Round 6 review of 0.7.0: a regression test for each fix.

Each test names its finding (C1 to C18).
"""

from __future__ import annotations

from pathlib import Path

import pytest
from click.testing import CliRunner

from chartbook import lock
from chartbook.cli import main
from tests.test_claims_lock import _commit, _git, _write_toml
from tests.test_claims_lock import finm_upstream  # noqa: F401 - fixture
from tests.test_review_0_7_0_round5 import _files, _paper, _report, _write, cache, store, work  # noqa: F401 - fixtures


def _cli(*args: str, **kwargs):
    return CliRunner().invoke(main, list(args), catch_exceptions=False, **kwargs)


# C1 --------------------------------------------------------------------------------------------


class TestC1AResultsCommitNotFetchedIsAWarningInACheck:
    """A check fetches nothing: a results pin at a commit git here lacks is not checked, with a warning, and exit 0."""

    def test_a_git_results_dependency_on_a_fresh_machine(self, work, finm_upstream, store, cache, monkeypatch):
        downstream = _report(work, {"git": "../finm_wrds", "mode": "results"})
        lock.pin(downstream, store, git_cache=cache)
        monkeypatch.setenv("CHARTBOOK_STORE", str(work / "empty-store"))
        fresh = work / "fresh-cache"
        monkeypatch.setenv("CHARTBOOK_GIT_CACHE", str(fresh))
        result = _cli("run", "--check", "--project-dir", str(downstream))
        assert result.exit_code == 0, result.output
        assert "warning" in result.output.lower() and "chartbook pin" in result.output
        assert "run --frozen" not in result.output
        tex = _cli("claims", "check-tex", "--project-dir", str(downstream))
        assert tex.exit_code == 0, tex.output
        assert "not checked (not fetched here)" in tex.output and "`chartbook pin` fetches it" in tex.output
        assert not any(fresh.rglob("objects")) if fresh.exists() else True
        # What the message names works: `chartbook pin` fetches it and moves no pin
        before = (downstream / lock.LOCK_FILE).read_bytes()
        assert _cli("pin", "--project-dir", str(downstream)).exit_code == 0
        assert (downstream / lock.LOCK_FILE).read_bytes() == before
        tex = _cli("claims", "check-tex", "--project-dir", str(downstream))
        assert tex.exit_code == 0 and "not checked" not in tex.output, tex.output

    def test_a_path_results_dependency_whose_commit_git_lacks(self, work, finm_upstream, store, monkeypatch):
        downstream = _report(work, {"path": "../finm_wrds", "mode": "results"})
        lock.pin(downstream, store)
        text = (downstream / lock.LOCK_FILE).read_text(encoding="utf-8")
        commit = _git(finm_upstream, "rev-parse", "HEAD")
        _write(downstream / lock.LOCK_FILE, text.replace(commit, "1" * 40))
        monkeypatch.setenv("CHARTBOOK_STORE", str(work / "empty-store"))
        result = _cli("run", "--check", "--project-dir", str(downstream))
        assert result.exit_code == 0, result.output
        assert "git in" in result.output and "fetch` gets it" in result.output
        tex = _cli("claims", "check-tex", "--project-dir", str(downstream))
        assert tex.exit_code == 0, tex.output
        assert "not fetched here" in tex.output and "fetch` gets it" in tex.output


# C2 --------------------------------------------------------------------------------------------


class TestC2CbvalInMacroDefinitionsCommentsAndVerbatimIsNotChecked:
    @pytest.mark.parametrize(
        "tex",
        [
            "\\newcommand{\\rtwo}[1]{\\cbval{claim/fitc}{#1}}\nR2 is \\rtwo{r2}.\n",
            "\\newcommand{\\tbl}[1]{\\cbtable{#1}}\n",
            "\\verb|\\cbval{claim/nope}{x}|\n",
            "\\begin{verbatim}\n\\cbval{claim/nope}{x}\n\\end{verbatim}\n",
            "\\begin{comment}\n\\cbval{claim/nope}{x}\n\\end{comment}\n",
            "\\iffalse\n\\cbval{claim/nope}{x}\n\\cbtable{nope}\n\\fi\n",
            "a & b \\\\% \\cbval{claim/nope}{x}\n",
        ],
    )
    def test_valid_latex_passes(self, work, store, tex):
        folder = _paper(work, tex=tex)
        result = _cli("claims", "check-tex", "--project-dir", str(folder))
        assert result.exit_code == 0, result.output

    def test_a_percent_sign_is_no_comment_and_a_bad_name_after_it_fails(self, work, store):
        folder = _paper(work, tex="5\\% \\cbval{claim/nope}{x}\n\\iffalse x \\fi \\cbval{claim/nope2}{x}\n")
        result = _cli("claims", "check-tex", "--project-dir", str(folder))
        assert result.exit_code == 1
        assert "claim/nope}" in result.output and "claim/nope2" in result.output

    def test_a_cbcheck_in_iffalse_is_not_checked(self, work, store):
        folder = _paper(work, tex="\\iffalse \\cbcheck{9.99}{claim/fitc#r2} \\fi\n\\cbcheck{0.31}{claim/fitc#r2}\n")
        result = _cli("claims", "check-tex", "--project-dir", str(folder))
        assert result.exit_code == 0, result.output
        assert "1 \\cbcheck citation(s) verified" in result.output


# C5 --------------------------------------------------------------------------------------------


class TestC5ScratchStoresArePerCheck:
    def test_one_check_ending_leaves_anothers_scratch_store(self, tmp_path):
        import contextvars
        import threading

        from chartbook import resolve
        from chartbook.store import FolderStore

        inside = threading.Event()
        release = threading.Event()
        seen: dict = {}

        def first_check():
            with resolve.reads_only():
                root = tmp_path / "a"
                root.mkdir()
                resolve._check_state.get()["a"] = FolderStore(root)
                seen["a"] = root
                inside.set()
                release.wait(10)
                seen["a_after_other"] = root.exists()

        thread = threading.Thread(target=contextvars.copy_context().run, args=(first_check,))
        thread.start()
        assert inside.wait(10)
        with resolve.reads_only():
            other = tmp_path / "b"
            other.mkdir()
            resolve._check_state.get()["b"] = FolderStore(other)
        assert not other.exists()  # this check's own, thrown away when it ended
        release.set()
        thread.join(10)
        assert seen["a_after_other"] is True  # the other check's was left alone
        assert not seen["a"].exists()
        assert not resolve.reading_only()

    def test_one_exit_handler_for_every_scratch_store(self, work, finm_upstream, store, monkeypatch):
        import atexit

        from chartbook import resolve

        downstream = _report(work, {"path": "../finm_wrds", "mode": "results"})
        lock.pin(downstream, store)
        monkeypatch.setenv("CHARTBOOK_STORE", str(work / "empty-store"))
        registered = []
        monkeypatch.setattr(resolve, "_scratch_cleanup_registered", False)
        monkeypatch.setattr(atexit, "register", lambda *a, **k: registered.append(a))
        for _ in range(3):
            assert _cli("run", "--check", "--project-dir", str(downstream)).exit_code == 0
        assert len(registered) == 1
        assert resolve._scratch_roots == {}


# C6 --------------------------------------------------------------------------------------------


def test_c6_an_adopted_review_from_before_070_names_its_owner():
    from chartbook import reviews

    record = {"content_hash": "sha256:" + "c" * 64, "spec_hash": "sha256:" + "d" * 64}
    reader = reviews._ReviewReader("acme/rates", {}, {"acme/rates:claim/peak": record}, commits={}, adopted=True)
    old = {"asset": "claim/peak", "target_hash": "sha256:" + "a" * 64, "scope": "value", "definition_hash": "sha256:" + "b" * 64}
    (entry,) = reader.entries({"review": [old]}, "r.toml", "reviews/r.toml", "reviews/r.toml")
    assert "its owner, acme/rates, records it again" in entry.why
    assert "`chartbook review add claim/peak`" not in entry.why


# C7 --------------------------------------------------------------------------------------------


def test_c7_a_results_folder_moved_within_its_repository_is_moved_not_rehashed(work, store):
    repo = work / "mono"
    for sub, value in (("a", 21.2), ("b", 33.3)):
        _write_toml(
            repo / sub / "chartbook.toml",
            {"project": {"id": "finm/wrds"}, "claims": {"credit_spreads": {"body": "x", "data": {"ig_chg": value}}}},
        )
        _write(repo / sub / "README.md", "# x\n")
    _git(repo, "init", "--quiet", "-b", "main")
    _commit(repo, "two folders")
    downstream = _report(work, {"path": "../mono/a", "mode": "results"}, ig="21.2")
    lock.pin(downstream, store)
    text = (downstream / "chartbook.toml").read_text(encoding="utf-8").replace("../mono/a", "../mono/b")
    _write(downstream / "chartbook.toml", text)
    report = lock.update(downstream, store=store)
    statuses = {e.asset: e.status for e in report.events if e.asset}
    assert statuses["finm/wrds:claim/credit_spreads"] == "moved", statuses


# C8, C18 ---------------------------------------------------------------------------------------


def _publishable(work: Path) -> Path:
    folder = _paper(work)
    text = (folder / "chartbook.toml").read_text(encoding="utf-8") + (
        '\n[claims.secret_claim]\npublish = false\nbody = "Hidden [1](#n)."\ndata = { n = 1 }\n'
        '\n[notes.memo]\npath = "./notes/memo.md"\n'
        '\n[charts.c]\npath = "./c.html"\ndocs = "See [the secret](cb:claim/secret_claim)."\n'
    )
    _write(folder / "chartbook.toml", text)
    _write(folder / "c.html", "<p>c</p>\n")
    _write(
        folder / "notes" / "memo.md",
        "# Memo\n\nSee [secret](cb:claim/secret_claim) and [fit](cb:claim/fitc).\n\nAlso [ref][s].\n\n[s]: cb:claim/secret_claim\n",
    )
    _write(folder / "reviews" / "fitc.toml", '[[review]]\nasset = "claim/fitc"\ntarget_hash = "sha256:' + "a" * 64 + '"\nscope = "value"\n')
    _write(folder / "reviews" / "secret.toml", '[[review]]\nasset = "claim/secret_claim"\ntarget_hash = "sha256:' + "b" * 64 + '"\nscope = "value"\n')
    _commit(folder, "publishable")
    return folder


def test_c8_publish_with_review_files_and_nothing_unpublished(work, store):
    folder = _paper(work)
    _write(folder / "reviews" / "fitc.toml", '[[review]]\nasset = "claim/fitc"\ntarget_hash = "sha256:' + "a" * 64 + '"\nscope = "value"\n')
    _commit(folder, "a review")
    out = work / "out"
    result = _cli("publish", "--publish-dir", str(out), "--project-dir", str(folder))
    assert result.exit_code == 0, result.output
    assert (out / "acme" / "paper" / "reviews" / "fitc.toml").read_bytes() == (folder / "reviews" / "fitc.toml").read_bytes()


def test_c8_publish_stages_review_files(work, store):
    folder = _publishable(work)
    memo = folder / "notes" / "memo.md"
    _write(memo, "# Memo\n")
    text = (folder / "chartbook.toml").read_text(encoding="utf-8").replace('docs = "See [the secret](cb:claim/secret_claim)."', 'docs = "c"')
    _write(folder / "chartbook.toml", text)
    out = work / "out"
    result = _cli("publish", "--publish-dir", str(out), "--project-dir", str(folder))
    assert result.exit_code == 0, result.output
    staged = out / "acme" / "paper"
    assert (staged / "reviews" / "fitc.toml").is_file(), sorted(p.relative_to(out).as_posix() for p in out.rglob("*"))
    assert not (staged / "reviews" / "secret.toml").exists()  # its only review is of an asset not staged


def test_c18_allow_unpublished_links_stages_their_label_alone(work, store):
    folder = _publishable(work)
    out = work / "out"
    refused = _cli("publish", "--publish-dir", str(out), "--project-dir", str(folder))
    assert refused.exit_code != 0
    result = _cli("publish", "--publish-dir", str(out), "--project-dir", str(folder), "--allow-unpublished-links")
    assert result.exit_code == 0, result.output
    staged = (out / "acme" / "paper" / "notes" / "memo.md").read_text(encoding="utf-8")
    assert "secret_claim" not in staged
    assert "See secret and [fit](cb:claim/fitc)." in staged and "Also ref." in staged
    manifest = (out / "acme" / "paper" / "chartbook.toml").read_text(encoding="utf-8")
    assert "secret_claim" not in manifest and "See the secret." in manifest


# C9 --------------------------------------------------------------------------------------------


def test_c9_writes_that_change_nothing_leave_the_file_alone(work, store):
    folder = _paper(work, tex="R2 \\cbval{claim/fitc}{r2}.\n")
    _write(folder / "tables" / "fit.toml", "")
    text = (folder / "chartbook.toml").read_text(encoding="utf-8").replace(
        '[claims.fitc]\n', '[claims.fitc]\ndata_path = "./claims/fitc.toml"\n'
    )
    text = text.replace('data = { r2 = 0.31 }', '').replace('[claims.fitc.data]\nr2 = 0.31\n', '')
    _write(folder / "chartbook.toml", text)
    cases = [
        (["claims", "write", "fitc", "--set", "r2=0.31"], folder / "claims" / "fitc.toml"),
        (["tables", "write", "fit", "--set", "r2=0.5"], folder / "tables" / "fit.toml"),
        (["export", "tex", str(folder / "cb.tex")], folder / "cb.tex"),
    ]
    for args, path in cases:
        first = _cli(*args, "--project-dir", str(folder))
        assert first.exit_code == 0, (args, first.output)
        before = path.stat()
        again = _cli(*args, "--project-dir", str(folder))
        assert again.exit_code == 0, (args, again.output)
        after = path.stat()
        assert (before.st_ino, before.st_mtime_ns) == (after.st_ino, after.st_mtime_ns), args
        assert "is unchanged" in again.output and "Wrote" not in again.output, again.output


# C10, C11, C13 ---------------------------------------------------------------------------------


def test_c10_commands_find_the_project_from_a_subfolder(work, store, monkeypatch):
    folder = _paper(work, tex="R2 \\cbcheck{0.31}{claim/fitc#r2}.\n")
    sub = folder / "deep" / "er"
    sub.mkdir(parents=True)
    monkeypatch.chdir(sub)
    for args in (
        ["audit"],
        ["claims", "check-tex"],
        ["ls", "tables"],
        ["ls", "claims"],
        ["export", "tex", "out.tex"],
        ["review", "add", "claim/fitc"],
    ):
        result = _cli(*args)
        assert result.exit_code == 0, (args, result.output)
        assert "No chartbook.toml found" not in result.output
    assert (folder / "reviews" / "fitc.toml").is_file()


def test_c10_the_bare_message_says_what_to_do(tmp_path, monkeypatch):
    from chartbook.manifest import load_manifest

    with pytest.raises(FileNotFoundError, match="--project-dir"):
        load_manifest(tmp_path)


def test_c11_the_write_hint_keeps_project_dir(work, store, monkeypatch):
    folder = _paper(work)
    monkeypatch.chdir(work)
    result = _cli("path", "fitc", "--project-dir", "paper")
    assert result.exit_code == 1
    assert "Write: chartbook path claim/fitc --project-dir paper" in result.output
    result = _cli("restore", "fitc", "--project-dir", "paper")
    assert "Write: chartbook restore claim/fitc --project-dir paper" in result.output


def test_c13_files_written_are_named_from_here_and_quoted(work, store, monkeypatch):
    spaced = work / "my paper"
    spaced.mkdir()
    folder = _paper(spaced)
    elsewhere = work / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    result = _cli("review", "add", "claim/fitc", "--project-dir", str(folder))
    assert result.exit_code == 0, result.output
    assert f"in '{folder / 'reviews' / 'fitc.toml'}'" in result.output or f'in "{folder / "reviews" / "fitc.toml"}"' in result.output
    monkeypatch.chdir(folder)
    result = _cli("review", "add", "claim/fitc", "--scope", "definition")
    assert "in reviews/fitc.toml" in result.output, result.output


# C12 -------------------------------------------------------------------------------------------


def test_c12_a_build_whose_manifest_does_not_load_fails_and_is_not_snapshotted(work, store, monkeypatch):
    folder = _paper(work)
    text = (folder / "chartbook.toml").read_text(encoding="utf-8") + '\n[tables.t9]\ndata_path = "./tables/t9.toml"\n\n[scripts]\nbuild = "true"\n'
    _write(folder / "chartbook.toml", text)
    _write(folder / "tables" / "t9.toml", "[a]\nb = 1\n")
    _commit(folder, "broken table")
    monkeypatch.chdir(folder)
    run = _cli("run")
    assert run.exit_code == 1 and "does not load" in run.output and "[tables.t9]" in run.output
    snap = _cli("snapshot", "--as-is")
    assert snap.exit_code == 1 and "does not load" in snap.output, snap.output
    assert "index not recorded" not in snap.output


# C14, C15 --------------------------------------------------------------------------------------


def _paper_in_a_folder(work: Path, tex: str) -> Path:
    folder = _paper(work)
    text = (folder / "chartbook.toml").read_text(encoding="utf-8").replace('[project]\n', '[project]\ntex_files = ["./tex/main.tex"]\n', 1)
    _write(folder / "chartbook.toml", text)
    _write(folder / "tex" / "main.tex", tex)
    return folder


def test_c14_audit_names_the_paper_from_the_project(work, store):
    folder = _paper_in_a_folder(work, "x\nR2 \\cbcheck{0.99}{claim/fitc#r2}.\n")
    result = _cli("audit", "--project-dir", str(folder))
    assert "tex/main.tex:2" in result.output, result.output


def test_c15_json_keys(work, store):
    import json

    folder = _paper_in_a_folder(work, "R2 \\cbcheck{0.31}{claim/fitc#r2} \\cbval{claim/fitc}{nope} \\cbtable{nope}.\n")
    audit = json.loads(_cli("audit", "--json", "--project-dir", str(folder)).stdout)
    assert "claims" not in audit
    assert {(a["asset"], a["kind"]) for a in audit["assets"]} >= {("acme/paper:claim/fitc", "claim")}
    rows = json.loads(_cli("claims", "check-tex", "--json", "--project-dir", str(folder)).stdout)
    by_kind = {row["kind"]: row for row in rows}
    assert set(by_kind) == {"cbcheck", "cbval", "cbtable"}
    assert by_kind["cbval"]["ref"] == "claim/fitc#nope" and by_kind["cbtable"]["ref"] == "table/nope"
    assert by_kind["cbcheck"]["index"] == 1
    failed = _cli("claims", "get", "claim/nope#x", "--json", "--project-dir", str(folder))
    assert failed.exit_code == 1 and failed.stdout == ""
    reference = (Path(__file__).resolve().parents[1] / "docs_src" / "reference" / "cli.md").read_text(encoding="utf-8")
    assert "`asset`, `kind`, `name`" in reference and "`cbcheck`, `cbval`, `cbtable`, `cbchart`" in reference


# C16 -------------------------------------------------------------------------------------------


def test_c16_the_same_review_again_is_not_written_twice(work, store):
    folder = _paper(work)
    args = ("review", "add", "claim/fitc", "--set", "reviewer=ann", "--project-dir", str(folder))
    assert _cli(*args).exit_code == 0
    again = _cli(*args)
    assert again.exit_code == 0 and "Already recorded" in again.output
    assert (folder / "reviews" / "fitc.toml").read_text(encoding="utf-8").count("[[review]]") == 1
    other = _cli("review", "add", "claim/fitc", "--set", "reviewer=bob", "--project-dir", str(folder))
    assert "Added" in other.output
    # Two entries by one reviewer, written by hand: the audit names and counts her once
    path = folder / "reviews" / "fitc.toml"
    text = path.read_text(encoding="utf-8")
    first = text[: text.index("[[review]]", 1)] if text.count("[[review]]") > 1 else text
    _write(path, text + "\n" + first.replace("reviewed_at", "note = \"again\"\nreviewed_at"))
    out = _cli("audit", "claim/fitc", "--project-dir", str(folder)).output
    line = next(line for line in out.splitlines() if "Reviews:" in line)
    assert "2 current" in line and line.count("ann") == 1, line


# C17 -------------------------------------------------------------------------------------------


def test_c17_a_tables_markdown_links_are_checked_and_an_embed_takes_no_part(work, store):
    folder = _paper(work)
    text = (folder / "chartbook.toml").read_text(encoding="utf-8") + (
        '\n[tables.md]\npath = "./tables/md.md"\n\n[notes.n]\npath = "./notes/n.md"\n'
    )
    _write(folder / "chartbook.toml", text)
    _write(folder / "tables" / "md.md", "| a |\n|---|\n| [x](cb:claim/nope) |\n")
    _write(folder / "notes" / "n.md", "# N\n\n![beta](cb:table/t2#ols/beta)\n")
    result = _cli("run", "--check", "--project-dir", str(folder))
    assert result.exit_code == 1
    assert "claim 'nope' is not declared" in result.output
    assert "an embed draws the whole asset; link the value instead" in result.output


def test_c18_an_autolink_to_an_unpublished_asset_leaves_no_name():
    from chartbook import publish

    text = "See <cb:claim/secret>, [x](cb:claim/secret) and <cb:claim/ok>.\n"
    after = publish._degrade_unpublished_links(text, {("claim", "secret")})
    assert "secret" not in after and "<cb:claim/ok>" in after
