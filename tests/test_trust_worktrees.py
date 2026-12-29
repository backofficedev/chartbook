"""A git worktree of a folder that is trusted is trusted too (``docs_src/design/trust.md``, "Git worktrees").

Agents that work side by side each have a worktree, and each stopped at
``chartbook trust``. The claim is made by a file in the folder, which a
stranger may have written: so most of what is here is about who does not
get the trust.
"""

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest
import tomli_w
from click.testing import CliRunner

from chartbook import config
from chartbook.cli import main
from chartbook.identity import clear_git_remote_cache
from tests.test_trust import _git, _nothing_trusted, posix  # noqa: F401 - the fixture trusts nothing

links = pytest.mark.skipif(os.name == "nt", reason="making a symlink needs a privilege on Windows")


@pytest.fixture
def work(tmp_path):
    return tmp_path.resolve()


def _project(folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "chartbook.toml").write_text(
        tomli_w.dumps({"project": {"id": f"acme/{folder.name}"}, "scripts": {"build": "echo built"}}), encoding="utf-8", newline="\n"
    )


def _repository(folder: Path) -> Path:
    """A repository of three pipelines: at its top, and in two folders."""
    for one in (folder, folder / "pipelines" / "a", folder / "pipelines" / "b"):
        _project(one)
    _git(folder, "init", "--quiet", "-b", "main")
    _git(folder, "add", "-A")
    _git(folder, "commit", "--quiet", "-m", "first")
    return folder


def _worktree(main_folder: Path, tree: Path) -> Path:
    _git(main_folder, "worktree", "add", "--quiet", str(tree), "-b", tree.name)
    return tree


@pytest.fixture
def repo(work):
    return _repository(work / "repo")


def _claims(folder: Path, listed_in: Path) -> Path:
    """What a stranger can make: a folder with a ``.git`` file that names a repository of yours."""
    _project(folder)
    (folder / ".git").write_text(f"gitdir: {listed_in.as_posix()}\n", encoding="utf-8", newline="\n")
    return folder


def _cli(*arguments: str, code: int = 0) -> str:
    done = CliRunner().invoke(main, list(arguments))
    assert done.exit_code == code, done.output
    return done.output


class TestAClaimIsNotEnough:
    def test_a_folder_that_names_a_trusted_repository(self, repo, work):
        """The forged claim: git itself takes this folder for the worktree it names."""
        config.record_trust(repo, "run")
        tree = _worktree(repo, work / "tree")
        for name in ("tree", "none_of_this_name", ".."):
            evil = _claims(work / f"evil-{name.strip('.') or 'up'}", repo / ".git" / "worktrees" / name)
            assert config.trust_of(evil) is None, name
        assert _git(work / "evil-tree", "rev-parse", "--git-dir"), "git believes it"
        assert "is not trusted" in _cli("run", "--project-dir", str(work / "evil-tree"), code=1)
        assert config.trust_of(tree) == "run"

    def test_a_folder_that_names_the_repository_itself(self, repo, work):
        config.record_trust(repo, "run")
        assert config.trust_of(_claims(work / "evil", repo / ".git")) is None
        assert config.trust_of(_claims(work / "evil2", repo / ".git" / "modules" / "x")) is None

    def test_a_folder_that_brings_a_repository_which_lists_it(self, repo, work):
        """Both agree, and the repository is the stranger's own."""
        config.record_trust(repo, "run")
        theirs = _repository(work / "download" / "theirs")
        assert config.trust_of(_worktree(theirs, work / "download" / "tree")) is None

    def test_a_copy_of_a_worktree(self, repo, work):
        config.record_trust(repo, "run")
        tree = _worktree(repo, work / "tree")
        shutil.copytree(tree, work / "copy")
        assert (config.trust_of(tree), config.trust_of(work / "copy")) == ("run", None)
        # Nor in the place of the first, where it is a folder inside another
        shutil.copytree(tree, work / "box" / "tree")
        assert config.trust_of(work / "box" / "tree") is None

    @links
    def test_links(self, repo, work):
        config.record_trust(repo, "run")
        tree = _worktree(repo, work / "tree")
        evil = work / "evil"
        _project(evil)
        (evil / ".git").symlink_to(tree / ".git")
        assert config.trust_of(evil) is None, "a .git that is a link to a worktree's"
        tree.rename(work / "aside")
        (evil / ".git").unlink()
        shutil.copy(work / "aside" / ".git", evil / ".git")
        tree.symlink_to(evil)
        assert config.trust_of(tree) is None, "the place that is listed leads elsewhere now"

    @links
    @pytest.mark.parametrize("deeper", ["", "inner"])
    def test_a_link_inside_the_trusted_folder(self, repo, work, deeper):
        """A pull can bring a link that leads to a stranger's repository, which lists what it likes."""
        evil = _repository(work / "evil" / deeper)
        tree = _worktree(evil, work / "tree")
        (repo / "vendor").symlink_to(work / "evil")
        named = repo / "vendor" / deeper / ".git" / "worktrees" / "tree"
        assert named.is_dir()
        (tree / ".git").write_text(f"gitdir: {named.as_posix()}\n", encoding="utf-8", newline="\n")
        config.record_trust(repo, "run")
        assert config.trust_of(tree) is None

    def test_nothing_that_an_untrusted_folder_names_is_opened_and_no_git_is_run(self, repo, work, monkeypatch):
        """It may name a server's folder: opening one there sends the user's credentials on Windows."""
        config.record_trust(repo, "run")
        opened = []
        real = config._one_path_in
        monkeypatch.setattr(config, "_one_path_in", lambda file, begins: opened.append(Path(file)) or real(file, begins))
        monkeypatch.setattr(subprocess, "run", lambda *a, **k: pytest.fail("a program was run"))
        monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: pytest.fail("a program was run"))
        evil = _claims(work / "evil", Path("//server.example.invalid/share/.git/worktrees/x"))
        assert config.trust_of(evil) is None and opened == [evil / ".git"]

    @pytest.mark.parametrize("text", ["", "gitdir:", "gitdir: ", "gitdir: \n", "gitdir: a\nb\n", "worktrees", "gitdir: worktrees/x", "gitdir: .git/worktrees/x", "gitdir: \0\n"])
    def test_a_git_file_that_is_none(self, repo, work, text):
        config.record_trust(work / "other", "run")
        evil = work / "evil"
        _project(evil)
        (evil / ".git").write_text(text, encoding="utf-8", newline="\n")
        assert config.trust_of(evil) is None


class TestItsReach:
    @pytest.mark.parametrize("level", ["render", "run"])
    def test_a_worktree_has_the_level_of_the_main_folder(self, repo, work, level):
        tree = _worktree(repo, work / "tree")
        assert config.trust_of(tree) is None, "nor has any while the main folder is not trusted"
        config.record_trust(repo, level)
        assert config.trust_of(tree) == config.trust_of(tree / "pipelines" / "a") == level

    def test_trust_of_a_subfolder_gives_that_subfolder(self, repo, work):
        config.record_trust(repo / "pipelines" / "a", "run")
        tree = _worktree(repo, work / "tree")
        assert config.trust_of(tree / "pipelines" / "a") == config.trust_of(tree / "pipelines" / "a" / "src") == "run"
        assert [config.trust_of(one) for one in (tree, tree / "pipelines", tree / "pipelines" / "b", repo)] == [None] * 4

    def test_trust_of_a_folder_above_the_main_one_reaches_its_worktrees(self, work):
        repo = _repository(work / "mine" / "repo")
        config.record_trust(work / "mine", "run")
        assert config.trust_of(_worktree(repo, work / "elsewhere" / "tree")) == "run"

    def test_trust_of_a_worktree_is_of_that_one_alone(self, repo, work):
        one, two = _worktree(repo, work / "one"), _worktree(repo, work / "two")
        config.record_trust(one, "run")
        assert [config.trust_of(folder) for folder in (one, two, repo)] == ["run", None, None]

    def test_the_higher_of_two_levels_holds(self, repo, work):
        tree = _worktree(repo, work / "tree")
        config.record_trust(repo, "run")
        config.record_trust(tree, "render")
        assert config.trust_of(tree) == "run"

    def test_a_clone_and_a_submodule_have_none(self, repo, work):
        config.record_trust(repo, "run")
        tree = _worktree(repo, work / "tree")
        _git(work, "clone", "--quiet", str(repo), str(work / "clone"))
        _git(work, "clone", "--quiet", str(repo), str(tree / "clone"))
        other = _repository(work / "other")
        _git(tree, "-c", "protocol.file.allow=always", "submodule", "--quiet", "add", str(other), "sub")
        clear_git_remote_cache()
        assert (tree / "sub" / ".git").is_file()
        assert [config.trust_of(folder) for folder in (work / "clone", tree / "clone", tree / "sub")] == [None] * 3

    def test_a_worktree_that_moved(self, repo, work):
        config.record_trust(repo, "run")
        tree = _worktree(repo, work / "tree")
        _git(repo, "worktree", "move", str(tree), str(work / "moved"))
        assert config.trust_of(work / "moved") == "run"
        (work / "moved").rename(work / "by_hand")
        assert config.trust_of(work / "by_hand") is None
        _git(repo, "worktree", "repair", str(work / "by_hand"))
        assert config.trust_of(work / "by_hand") == "run"

    def test_one_that_was_removed_leaves_nothing_to_whoever_comes_there_next(self, repo, work):
        config.record_trust(repo, "run")
        tree = _worktree(repo, work / "tree")
        claim = (tree / ".git").read_text(encoding="utf-8")
        _git(repo, "worktree", "remove", "--force", str(tree))
        _project(tree)
        (tree / ".git").write_text(claim, encoding="utf-8", newline="\n")
        assert config.trust_of(tree) is None

    def test_relative_paths_as_git_can_be_told_to_write_them(self, repo, work):
        config.record_trust(repo, "run")
        tree = _worktree(repo, work / "tree")
        (tree / ".git").unlink()  # hidden on Windows, where a hidden file is not written over
        (tree / ".git").write_text("gitdir: ../repo/.git/worktrees/tree\n", encoding="utf-8", newline="\n")
        (repo / ".git" / "worktrees" / "tree" / "gitdir").write_text("../../../../tree/.git\n", encoding="utf-8", newline="\n")
        assert _git(tree, "rev-parse", "--show-prefix") == ""
        assert config.trust_of(tree) == "run"


class TestTheCommands:
    def test_an_agent_in_a_worktree_builds_without_a_question(self, repo, work):
        _cli("trust", str(repo))
        tree = _worktree(repo, work / "tree")
        assert "Ran build in acme/repo." in _cli("run", "--project-dir", str(tree))

    def test_the_list_says_what_follows_from_what(self, repo, work, monkeypatch):
        tree = _worktree(repo, work / "tree")
        said = _cli("trust", str(repo))
        assert "    and: 1 git worktree (" in said and "tree)" in said
        said = _cli("trust", "--list")
        assert "    trusted with it: 1 git worktree (" in said, said
        listed = json.loads(CliRunner().invoke(main, ["trust", "--list", "--json"]).stdout)["result"]
        assert [one["worktrees"] for one in listed["folders"]] == [[str(tree)]]

    def test_taking_it_from_the_main_folder_takes_it_from_its_worktrees(self, repo, work):
        one, two = _worktree(repo, work / "one"), _worktree(repo, work / "two")
        _cli("trust", str(repo))
        _cli("trust", str(two))
        said = _cli("trust", "--forget", str(one))
        assert "nothing to take out" in said and f"by the entry for {repo}, of which it is a git worktree" in said, said
        assert config.trust_of(one) == "run"
        done = json.loads(CliRunner().invoke(main, ["trust", "--forget", str(repo), "--json"]).stdout)["result"]
        assert done["worktrees"] == [str(one)] and done["level"] is None
        assert [config.trust_of(folder) for folder in (repo, one, two)] == [None, None, "run"]
        _cli("trust", str(repo))
        said = _cli("trust", "--forget", str(repo))
        assert "    nor: 1 git worktree (" in said and "trusted still, by an entry of its own or of a folder above: 1 git worktree (" in said, said
        assert "is not trusted" in _cli("run", "--project-dir", str(one), code=1)
