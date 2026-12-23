"""Tests for what the distribution declares, and the build hook that puts the template in it."""

import shutil
import subprocess
from pathlib import Path

import pytest
import tomli

PYPROJECT = Path(__file__).parent.parent / "pyproject.toml"


def _project():
    with open(PYPROJECT, "rb") as f:
        return tomli.load(f)["project"]


def test_the_extras_are_a_store_a_warehouse_and_the_optional_site_tools():
    """The user-facing extras are cloud stores, warehouse drivers, and optional
    site generators (Sphinx and MkDocs, since React is the default in 0.7.0);
    the contributor toolchain is the `dev` dependency group, not an extra.
    """
    extras = _project()["optional-dependencies"]
    assert set(extras) == {"s3", "databricks", "sphinx", "mkdocs"}
    assert [r.split(">")[0] for r in extras["s3"]] == ["boto3"]
    assert [r.split(">")[0] for r in extras["databricks"]] == ["databricks-sql-connector[pyarrow]"]
    assert [r.split(">")[0] for r in extras["mkdocs"]] == ["mkdocs", "mkdocs-material", "mkdocs-jupyter"]
    sphinx_names = {
        r.split(">")[0].split("<")[0].split("=")[0].strip().lower().replace("_", "-")
        for r in extras["sphinx"]
    }
    assert {"sphinx", "myst-nb", "myst-parser", "ablog", "sphinx-book-theme", "pydata-sphinx-theme"} <= sphinx_names


def test_a_kind_of_store_is_an_entry_point():
    """A store is found by the scheme of its URL; the S3 store is registered under `s3`."""
    assert _project()["entry-points"]["chartbook.stores"] == {"s3": "chartbook.stores.s3:S3Store"}


def test_a_backend_is_an_entry_point():
    """A source's backend is found by its name; Databricks is registered under `databricks`."""
    assert _project()["entry-points"]["chartbook.backends"] == {
        "databricks": "chartbook.backends.databricks:DatabricksBackend"
    }


def test_everything_is_a_base_dependency():
    """One install includes data loading, plotting, Markdown AST/templates, and init — without Sphinx."""
    names = {
        requirement.split(">")[0].split("<")[0].split("=")[0].strip().lower()
        for requirement in _project()["dependencies"]
    }
    assert {"polars", "pandas", "plotly", "matplotlib", "jinja2", "markdown-it-py", "cruft", "click"} <= names
    assert "sphinx" not in names


def test_the_build_backend_is_new_enough_for_the_license_files_list():
    """Found by a reviewer: `license-files = [...]` (PEP 639) is read from hatchling 1.27 on,
    and the build requirement named no version."""
    from packaging.requirements import Requirement
    from packaging.version import Version

    with open(PYPROJECT, "rb") as f:
        build_system = tomli.load(f)["build-system"]
    assert isinstance(_project()["license-files"], list)
    (hatchling,) = [Requirement(r) for r in build_system["requires"] if Requirement(r).name == "hatchling"]
    assert not hatchling.specifier.contains(Version("1.26.3"))
    assert hatchling.specifier.contains(Version("1.27.0"))


def test_no_stale_setuptools_manifest():
    """Found by a reviewer: a MANIFEST.in from the setuptools days named folders that do not
    exist; hatchling never read it. What the distribution holds is said in pyproject.toml and
    hatch_build.py, and nowhere else."""
    assert not (PYPROJECT.parent / "MANIFEST.in").exists()


def _build_config():
    with open(PYPROJECT, "rb") as f:
        return tomli.load(f)["tool"]["hatch"]["build"]


def test_the_template_is_put_in_by_the_build_hook_not_a_force_include():
    """A force-include shipped whatever was in template/, git-ignored files too, and an editable
    install copied it into site-packages; the hook ships what git tracks, for a wheel or an sdist."""
    build = _build_config()
    assert "custom" in build["hooks"]
    for target in ("wheel", "sdist"):
        assert "force-include" not in build.get("targets", {}).get(target, {}), target
    assert "force-include" not in build
    assert (PYPROJECT.parent / "template" / "cookiecutter.json").is_file()


def test_the_sdist_keeps_the_source_layout():
    """A wheel built from the sdist is the wheel built from the checkout.

    `packages = ["src/chartbook"]` for every target, and a `sources`
    remapping, made the sdist strip `src/` (hatchling derives a `src/` -> ``
    source from `packages`, and rewrites every path through it); the
    sdist's own pyproject then pointed the wheel at a `src/chartbook` that
    was not there, and the wheel had no code. Only the wheel collapses
    `src/`, by its own `packages`.
    """
    import pathspec

    build = _build_config()
    for option in ("packages", "include", "sources", "only-include"):
        assert option not in build, f"[tool.hatch.build] {option} reaches the sdist too"
    wheel, sdist = build["targets"]["wheel"], build["targets"]["sdist"]
    assert wheel["packages"] == ["src/chartbook"]
    assert "sources" not in wheel
    # Nothing that would make hatchling rewrite the sdist's paths
    assert "packages" not in sdist and "sources" not in sdist
    included = pathspec.GitIgnoreSpec.from_lines(sdist["include"])
    for path in ("src/chartbook/__init__.py", "src/chartbook/skills/SKILL.md", "src/chartbook/built_from.txt"):
        assert included.match_file(path), path
    # The template comes in from hatch_build.py, only the files git tracks
    assert not included.match_file("template/cookiecutter.json")


def test_cookiecutter_is_a_dependency_of_its_own():
    """`chartbook init` renders with it directly, and the template's questions need 2.2's __prompts__."""
    assert "cookiecutter>=2.2" in _project()["dependencies"]


def _hook_module(monkeypatch):
    """hatch_build.py, loaded without hatchling, which only a build has."""
    import importlib.util
    import sys
    import types

    interface = types.ModuleType("hatchling.builders.hooks.plugin.interface")
    interface.BuildHookInterface = object
    for name in ("hatchling", "hatchling.builders", "hatchling.builders.hooks", "hatchling.builders.hooks.plugin"):
        monkeypatch.setitem(sys.modules, name, types.ModuleType(name))
    monkeypatch.setitem(sys.modules, "hatchling.builders.hooks.plugin.interface", interface)
    spec = importlib.util.spec_from_file_location("hatch_build", PYPROJECT.parent / "hatch_build.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


needs_git = pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")


@pytest.fixture
def hook(monkeypatch):
    """The build hook's module, with git insulated from the developer's own configuration."""
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    for role in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{role}_NAME", "Test Author")
        monkeypatch.setenv(f"GIT_{role}_EMAIL", "test@example.com")
    module = _hook_module(monkeypatch)
    # npm stands aside: the shell it would build is the files the hook requires (tested on its own below)
    built_shells = []

    def build_shell(root, out):
        built_shells.append(Path(root))
        for name in module.SHELL_FILES:
            (Path(out) / name).parent.mkdir(parents=True, exist_ok=True)
            (Path(out) / name).write_text("built\n", encoding="utf-8", newline="\n")

    monkeypatch.setattr(module, "build_shell", build_shell)
    module.built_shells = built_shells
    return module


def _git(folder, *arguments):
    return subprocess.run(["git", *arguments], cwd=folder, capture_output=True, text=True, check=True, encoding="utf-8", errors="replace").stdout


def _checkout(folder: Path) -> str:
    """A repository like this one: `src/chartbook/` and a `template/` with an ignored file; its HEAD."""
    (folder / "src" / "chartbook").mkdir(parents=True)
    (folder / "src" / "chartbook" / "__init__.py").write_text("", encoding="utf-8", newline="\n")
    slug = folder / "template" / "{{cookiecutter.project_slug}}"
    slug.mkdir(parents=True)
    (folder / "template" / "cookiecutter.json").write_text('{"project_slug": "x"}\n', encoding="utf-8", newline="\n")
    (slug / "README.md").write_text("# {{ cookiecutter.project_slug }}\n", encoding="utf-8", newline="\n")
    (slug / ".gitignore").write_text(".env\n", encoding="utf-8", newline="\n")
    _git(folder, "init", "--quiet")
    _git(folder, "add", "-A")
    _git(folder, "commit", "--quiet", "-m", "One")
    # Never tracked: the template author's own secrets
    (slug / ".env").write_text("KEY=secret\n", encoding="utf-8", newline="\n")
    return _git(folder, "rev-parse", "HEAD").strip()


class _App:
    """Stands in for hatchling's app, which a hook warns through."""

    def __init__(self):
        self.warnings = []

    def display_warning(self, message):
        self.warnings.append(message)


def _hook_for(hook_module, root, target_name):
    class Hook(hook_module.CustomBuildHook):
        def __init__(self):
            self.root, self.target_name, self.app = str(root), target_name, _App()

    return Hook()


def _run(hook_module, root, target_name, version="standard"):
    """Run the hook's initialize, and not its finalize; return the hook and its build data."""
    build_data = {"force_include": {}}
    built = _hook_for(hook_module, root, target_name)
    built.initialize(version, build_data)
    return built, build_data


def _recorded(build_data, target):
    """What the build puts in as built_from.txt at *target*, read from where the hook wrote it."""
    (source,) = [source for source, shipped in build_data["force_include"].items() if shipped == target]
    return Path(source).read_text(encoding="utf-8")


@needs_git
def test_a_build_ships_the_template_files_git_tracks(hook, tmp_path):
    """Not a force-include of template/: a git-ignored `.env` there went into every wheel, and every project."""
    root = tmp_path / "checkout"
    _checkout(root)
    for target, inside in (("wheel", "chartbook/template"), ("sdist", "template")):
        built, build_data = _run(hook, root, target)
        shipped = sorted(path for path in build_data["force_include"].values() if path.startswith(inside))
        assert shipped == [
            f"{inside}/cookiecutter.json",
            f"{inside}/{{{{cookiecutter.project_slug}}}}/.gitignore",
            f"{inside}/{{{{cookiecutter.project_slug}}}}/README.md",
        ], target
        built.finalize("standard", build_data, "")
    # An editable install renders template/ from the checkout: the hook adds nothing
    _, build_data = _run(hook, root, "wheel", version="editable")
    assert build_data["force_include"] == {}


@needs_git
def test_the_commit_is_written_aside_and_never_into_the_tree(hook, tmp_path):
    """A file written into src/chartbook stayed behind when finalize did not run (Ctrl-C, an error,
    `--hooks-only`), a `git add -A` committed it, and every later build shipped a stale commit."""
    root = tmp_path / "checkout"
    head = _checkout(root)
    for target, shipped in (("sdist", "src/chartbook/built_from.txt"), ("wheel", "chartbook/built_from.txt")):
        built, build_data = _run(hook, root, target)
        assert _recorded(build_data, shipped).strip() == head
        # finalize not run, and the tree is as it was
        assert _git(root, "status", "--porcelain", "--untracked-files=all") == ""
    # Two builds at once each have their own
    first, first_data = _run(hook, root, "wheel")
    second, second_data = _run(hook, root, "wheel")
    first.finalize("standard", first_data, "")
    assert _recorded(second_data, "chartbook/built_from.txt").strip() == head


@needs_git
def test_a_stray_copy_in_the_tree_is_overridden(hook, tmp_path):
    """The force-included file takes the path; one left in src/chartbook does not ship in its place."""
    root = tmp_path / "checkout"
    head = _checkout(root)
    (root / "src" / "chartbook" / "built_from.txt").write_text("0" * 40 + "\n", encoding="utf-8", newline="\n")
    built, build_data = _run(hook, root, "wheel")
    assert _recorded(build_data, "chartbook/built_from.txt").strip() == head
    built.finalize("standard", build_data, "")


@needs_git
def test_a_wheel_built_from_the_sdist_ships_the_sdists_commit(hook, tmp_path):
    """The sdist carries src/chartbook/built_from.txt; built from it, which is no checkout, the wheel ships it as it is."""
    root = tmp_path / "checkout"
    head = _checkout(root)
    built, build_data = _run(hook, root, "sdist")
    unpacked = tmp_path / "chartbook-0.2.0"
    shutil.copytree(root / "src", unpacked / "src")
    (unpacked / "PKG-INFO").write_text("Metadata-Version: 2.4\nName: chartbook\nVersion: 0.2.0\n", encoding="utf-8", newline="\n")
    for source, shipped in build_data["force_include"].items():
        (unpacked / shipped).parent.mkdir(parents=True, exist_ok=True)
        if Path(source).is_dir():
            shutil.copytree(source, unpacked / shipped)
        else:
            shutil.copy2(source, unpacked / shipped)
    built.finalize("standard", build_data, "")
    assert (unpacked / "src" / "chartbook" / "built_from.txt").read_text(encoding="utf-8").strip() == head

    built, build_data = _run(hook, unpacked, "wheel")
    # Its own file goes in with the package; the hook adds only the sdist's template, and its shell
    assert sorted(build_data["force_include"].values()) == [
        "chartbook/template/cookiecutter.json",
        "chartbook/template/{{cookiecutter.project_slug}}/.gitignore",
        "chartbook/template/{{cookiecutter.project_slug}}/README.md",
        "chartbook/web",
    ]
    assert (unpacked / "src" / "chartbook" / "built_from.txt").read_text(encoding="utf-8").strip() == head
    built.finalize("standard", build_data, "")


def _sdist(folder, commit):
    """An unpacked sdist: its PKG-INFO, its code with the commit it records (None: no file), its template."""
    (folder / "src" / "chartbook").mkdir(parents=True)
    (folder / "PKG-INFO").write_text("Metadata-Version: 2.4\nName: chartbook\nVersion: 0.2.0\n", encoding="utf-8", newline="\n")
    if commit is not None:
        (folder / "src" / "chartbook" / "built_from.txt").write_text(commit + "\n", encoding="utf-8", newline="\n")
    (folder / "template").mkdir()
    (folder / "template" / "cookiecutter.json").write_text("{}\n", encoding="utf-8", newline="\n")
    for name in ("index.html", "vendor/myst.js", "vendor/plotly.min.js", "vendor/widgets.js"):  # the React shell, built, as an sdist carries it
        (folder / "shell" / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / "shell" / name).write_text("built\n", encoding="utf-8", newline="\n")
    return folder


@pytest.mark.parametrize("commit", ["", None])
def test_a_build_stops_on_an_sdist_that_records_no_commit(hook, tmp_path, commit):
    """An sdist that records no commit (one made by hand, or by an older hook) builds no wheel: it says so."""
    root = _sdist(tmp_path / "chartbook-0.2.0", commit)
    with pytest.raises(RuntimeError, match="an sdist that records no commit.*Build the sdist from a git checkout"):
        _run(hook, root, "wheel")


def test_a_build_from_an_sdist_with_its_commit_goes_on(hook, tmp_path):
    """The path `uv build` and `python -m build` take for a release: the sdist, then a wheel from it."""
    root = _sdist(tmp_path / "chartbook-0.2.0", "a" * 40)
    built, build_data = _run(hook, root, "wheel")
    assert built.app.warnings == []
    assert sorted(build_data["force_include"].values()) == ["chartbook/template/cookiecutter.json", "chartbook/web"]
    assert hook.built_shells == []  # the sdist's shell: no npm


@needs_git
def test_an_sdist_unpacked_into_a_repository_of_its_own_is_the_sdist(hook, tmp_path):
    """A distribution's packaging may keep the unpacked sdist in git: its commit is the sdist's, not that HEAD."""
    root = _sdist(tmp_path / "chartbook-0.2.0", "a" * 40)
    for command in (["init", "-q"], ["add", "-A"], ["commit", "-q", "-m", "packaging"]):
        subprocess.run(["git", "-C", str(root), *command], check=True, capture_output=True)
    built, build_data = _run(hook, root, "wheel")
    assert built.app.warnings == []
    assert list(build_data["force_include"].values()) == ["chartbook/template/cookiecutter.json", "chartbook/web"]


@needs_git
def test_a_template_git_cannot_say_is_clean_records_no_commit(hook, tmp_path, monkeypatch):
    """If `git status` fails, whether template/ has changes is not known, so no commit is recorded."""
    root = tmp_path / "checkout"
    _checkout(root)
    real = hook.git
    monkeypatch.setattr(hook, "git", lambda where, *arguments: None if arguments[0] == "status" else real(where, *arguments))
    assert hook.commit_of(root) is None


@needs_git
def test_a_template_with_uncommitted_changes_stops_the_build(hook, tmp_path):
    """The commit must say what ships. An untracked file is never shipped, so it does not count."""
    root = tmp_path / "checkout"
    head = _checkout(root)
    (root / "template" / "notes.txt").write_text("mine\n", encoding="utf-8", newline="\n")
    built, build_data = _run(hook, root, "wheel")
    assert _recorded(build_data, "chartbook/built_from.txt").strip() == head
    built.finalize("standard", build_data, "")
    (root / "template" / "cookiecutter.json").write_text("{}\n", encoding="utf-8", newline="\n")
    with pytest.raises(RuntimeError, match="changes git has not committed.*Commit them"):
        _run(hook, root, "wheel")


@needs_git
def test_a_tracked_file_missing_from_disk_stops_the_build(hook, tmp_path, monkeypatch):
    """A sparse checkout, a file deleted and not committed, or git failing to list: the template would be short."""
    root = tmp_path / "checkout"
    _checkout(root)
    (root / "template" / "{{cookiecutter.project_slug}}" / "README.md").unlink()
    with pytest.raises(RuntimeError, match="not on disk"):
        _run(hook, root, "wheel")
    real = hook.git
    monkeypatch.setattr(hook, "git", lambda folder, *arguments: None if "ls-files" in arguments else real(folder, *arguments))
    with pytest.raises(RuntimeError, match="could not list"):
        _run(hook, root, "wheel")


def test_a_git_folder_git_cannot_read_stops_the_build_and_says_the_ways_out(hook, tmp_path):
    """`pip install .` in an image without git, or a folder git does not trust."""
    root = tmp_path / "checkout"
    (root / "src" / "chartbook").mkdir(parents=True)
    (root / "template").mkdir()
    (root / "template" / "cookiecutter.json").write_text("{}\n", encoding="utf-8", newline="\n")
    (root / ".git").mkdir()
    with pytest.raises(RuntimeError, match="has a .git, and git cannot read it") as raised:
        _run(hook, root, "wheel")
    said = str(raised.value)
    assert "Install git" in said and "safe.directory" in said and "from an sdist" in said


def test_a_copy_that_is_neither_a_checkout_nor_an_sdist_stops_the_build(hook, tmp_path):
    """A source zip, or a Docker build whose .dockerignore leaves out .git: no commit can be told, and a stray
    built_from.txt in the tree never ships as if it were one."""
    root = tmp_path / "copy"
    (root / "src" / "chartbook").mkdir(parents=True)
    (root / "src" / "chartbook" / "built_from.txt").write_text("0" * 40 + "\n", encoding="utf-8", newline="\n")
    (root / "template").mkdir()
    (root / "template" / "cookiecutter.json").write_text("{}\n", encoding="utf-8", newline="\n")
    with pytest.raises(RuntimeError, match="neither a git checkout nor an sdist.*clone of the repository.*PyPI"):
        _run(hook, root, "wheel")


@needs_git
@pytest.mark.parametrize("target, shipped", [("wheel", "chartbook/web"), ("sdist", "shell")])
def test_a_build_from_a_checkout_builds_the_shell_aside_and_ships_it(hook, tmp_path, target, shipped):
    """The React shell is built from web/ every time, never taken from the tree, and goes in once:
    under the package in a wheel, beside it in an sdist (whose package files would carry a second copy)."""
    root = tmp_path / "checkout"
    _checkout(root)
    built, build_data = _run(hook, root, target)
    (source,) = [s for s, where in build_data["force_include"].items() if where == shipped]
    assert hook.built_shells == [root]
    assert not Path(source).is_relative_to(root) and (Path(source) / "index.html").is_file()
    built.finalize("standard", build_data, "")
    assert not Path(source).exists()


def test_an_sdist_without_the_shell_builds_with_a_warning(hook, tmp_path):
    """ChartBook works without the shell; only a site with writer = "react" needs it, and says so then."""
    root = _sdist(tmp_path / "chartbook-0.2.0", "a" * 40)
    (root / "shell" / "vendor" / "myst.js").unlink()
    built, build_data = _run(hook, root, "wheel")
    assert "chartbook/web" not in build_data["force_include"].values()
    assert any("an sdist without the React shell (vendor/myst.js missing" in w for w in built.app.warnings)


@needs_git
def test_a_checkout_without_npm_builds_without_the_shell_with_a_warning(hook, tmp_path, monkeypatch):
    """`pip install git+https://…` on a machine without Node still installs ChartBook."""
    root = tmp_path / "checkout"
    _checkout(root)

    def no_npm(root, out):
        raise hook.NpmMissing("npm, which is not installed")

    monkeypatch.setattr(hook, "build_shell", no_npm)
    built, build_data = _run(hook, root, "wheel")
    assert "chartbook/web" not in build_data["force_include"].values()
    assert built.app.warnings == ["npm, which is not installed"]
    built.finalize("standard", build_data, "")


@needs_git
def test_a_shell_that_fails_to_build_stops_the_build_and_leaves_no_folder(hook, tmp_path, monkeypatch):
    root = tmp_path / "checkout"
    _checkout(root)
    made = []

    def fails(root, out):
        made.append(Path(out).parent)
        raise RuntimeError("`npm run build` in web/ failed")

    monkeypatch.setattr(hook, "build_shell", fails)
    with pytest.raises(RuntimeError, match="npm run build"):
        _run(hook, root, "wheel")
    assert made and not made[0].exists()  # finalize is not called when initialize raises


@needs_git
def test_a_shell_built_without_a_file_it_needs_stops_the_build(hook, tmp_path, monkeypatch):
    root = tmp_path / "checkout"
    _checkout(root)
    monkeypatch.setattr(hook, "build_shell", lambda root, out: Path(out, "index.html").parent.mkdir(parents=True) or Path(out, "index.html").write_text("x", encoding="utf-8"))
    with pytest.raises(RuntimeError, match="built without vendor/myst.js, vendor/plotly.min.js, vendor/widgets.js"):
        _run(hook, root, "wheel")


def test_building_the_shell_without_npm_says_what_to_install(monkeypatch, tmp_path):
    module = _hook_module(monkeypatch)
    monkeypatch.setattr(module.shutil, "which", lambda name: None)
    with pytest.raises(module.NpmMissing, match="with npm, which is not installed: .*Install Node 24 or later"):
        module.build_shell(tmp_path, tmp_path / "out")


def test_the_shell_the_hook_requires_is_the_one_the_writer_requires(monkeypatch):
    from chartbook.writers import react

    assert _hook_module(monkeypatch).SHELL_FILES == react.SHELL_FILES


def test_git_ignores_the_shell_built_into_the_package():
    """`npm run build` in web/ builds into src/chartbook/web for development; git never takes it, the hook ships a fresh one."""
    ignored = subprocess.run(
        ["git", "check-ignore", "-q", "src/chartbook/web/index.html"], cwd=PYPROJECT.parent, capture_output=True
    )
    assert ignored.returncode == 0


def _dodo(relative="dodo.py"):
    import importlib.util

    spec = importlib.util.spec_from_file_location("chartbook_dodo", PYPROJECT.parent / relative)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _tasks(module):
    """Every task dict a dodo module defines, a generator's one by one."""
    import inspect

    for name in sorted(dir(module)):
        if not name.startswith("task_"):
            continue
        made = getattr(module, name)()
        yield from (made if inspect.isgenerator(made) else [made])


def test_the_release_build_task_is_a_plain_build():
    """`doit build_package` is `uv build`, which calls the hatchling backend: the hook itself stops a build
    that cannot record its commit, so there is no setting to remember (the maintainer asked why there was
    one; there is not)."""
    assert _dodo().task_build_package()["actions"] == ["uv build"]


def test_plain_doit_runs_each_suite_once():
    """The matrix includes the default Python, so `test` is not a default task beside `test_all`."""
    assert _dodo().DOIT_CONFIG["default_tasks"] == ["build", "test_all"]


@pytest.mark.parametrize("dodo", ["dodo.py", "examples/dodo.py"])
def test_every_task_that_does_something_says_what_it_depends_on(dodo):
    """doit runs a task that declares neither file_dep nor uptodate every time, whatever its task_dep
    say. The maintainer saw build_examples, build_package, the examples' snapshot and their check run
    on a clean tree (2026-10-21). A meta task runs nothing and needs nothing."""
    for task in _tasks(_dodo(dodo)):
        if task.get("actions") is None:
            continue
        assert task.get("file_dep") or task.get("uptodate"), f"{dodo}: {task['name'] if 'name' in task else task}"


def test_the_examples_dodo_builds_every_member_of_its_catalog():
    """The project's dodo takes what the examples' build makes from the examples' dodo, which names its
    pipelines; a member added to the catalog without a build task would leave a target that never
    exists, and the build would run every time, silently."""
    from chartbook.manifest import catalog_member_dirs

    examples = _dodo("examples/dodo.py")
    expected = {path.parent for path in examples.BASE_DIR.glob("*/chartbook.toml")}
    assert set(examples.PIPELINE_DIRS) == expected


class TestTheExamplesKeepToTheirOwnStore:
    """The maintainer, 2026-11-28, on finding the examples at every commit of this repository in his own
    catalog: "Those are supposed to be test pipelines anyway and I don't want those ending up in my real
    catalog." `uv run doit` had made their snapshots in the store his machine's catalog names."""

    def test_every_command_is_given_the_examples_store(self, monkeypatch):
        """Whatever store the machine names, even `CHARTBOOK_STORE` itself."""
        from doit.action import CmdAction

        monkeypatch.setenv("CHARTBOOK_STORE", "/somewhere/a/person/keeps/real/pipelines")
        examples = _dodo("examples/dodo.py")
        actions = [action for task in _tasks(examples) for action in task.get("actions") or []]
        typed_bare = [action for action in actions if isinstance(action, str)]
        assert not typed_bare, f"typed with whatever store the machine names: {typed_bare}"
        commands = [action for action in actions if isinstance(action, CmdAction)]
        assert len(commands) >= 9
        for command in commands:
            assert command.pkwargs["env"]["CHARTBOOK_STORE"] == str(examples.STORE_DIR), command._action

    def test_no_command_makes_the_machines_catalog_over_the_examples_store(self, tmp_path, monkeypatch):
        """A snapshot on a machine with no catalog makes `~/.chartbook/catalog.toml` over the store in use
        (found by review, 2026-11-28): given only the examples' store, the first `uv run doit` of a new
        contributor would have made their own catalog over `examples/_store`, for every later command of
        theirs. Every command is given settings that name the examples' catalog, so none is made."""
        from doit.action import CmdAction

        from chartbook import config

        examples = _dodo("examples/dodo.py")
        commands = [a for task in _tasks(examples) for a in task.get("actions") or [] if isinstance(a, CmdAction)]
        assert commands and all(c.pkwargs["env"]["CHARTBOOK_SYSTEM_SETTINGS"] == str(examples.SETTINGS_FILE) for c in commands)
        assert subprocess.run(["git", "ls-files", "--error-unmatch", "settings.toml"], cwd=examples.BASE_DIR, capture_output=True).returncode == 0
        # As such a command finds it, on a machine whose home has no catalog and no settings
        monkeypatch.setenv("CHARTBOOK_STORE", str(examples.STORE_DIR))
        monkeypatch.setenv("CHARTBOOK_SYSTEM_SETTINGS", str(examples.SETTINGS_FILE))
        assert not config.get_global_catalog_path().exists()
        assert config.get_default_catalog_path() == examples.CATALOG_DIR / "catalog.toml"
        path, made = config.make_default_catalog()
        assert (path, made) == (examples.CATALOG_DIR / "catalog.toml", False)
        assert not config.get_global_catalog_path().exists()

    def test_a_lockfile_that_is_not_as_chartbook_writes_one_is_left_to_the_run(self, tmp_path, monkeypatch):
        import json

        examples = _dodo("examples/dodo.py")
        monkeypatch.setattr(examples, "STORE_DIR", tmp_path / "_store")
        for pin in ({"id": "a/b", "snapshot": ["x"]}, {"id": "a/b", "snapshot": "2026-11-18T09:22:20Z", "location": {"commit": {}}}):
            (tmp_path / "chartbook.lock").write_text(json.dumps({"records": [{"kind": "Pipeline", "dependencies": [pin]}]}), encoding="utf-8")
            assert examples.pinned_elsewhere(tmp_path) is None

    def test_the_store_is_in_the_examples_folder_and_git_ignores_it(self):
        examples = _dodo("examples/dodo.py")
        assert examples.STORE_DIR == examples.BASE_DIR / "_store"
        ignored = subprocess.run(
            ["git", "check-ignore", "-q", str(examples.STORE_DIR / "store.json")], cwd=examples.BASE_DIR
        )
        assert ignored.returncode == 0, "a snapshot of an example would be a source of the examples' build"

    def test_loading_the_dodo_leaves_this_process_its_own_store(self, monkeypatch):
        """The project's dodo and the tests load the file into their own process: nothing is set there."""
        import os

        monkeypatch.delenv("CHARTBOOK_STORE", raising=False)
        _dodo("examples/dodo.py")
        assert "CHARTBOOK_STORE" not in os.environ

    def test_what_is_in_the_store_is_read_from_the_examples_store(self, tmp_path, monkeypatch):
        """The check that brings a snapshot task back reads the examples' store, and no other."""
        elsewhere = tmp_path / "real"
        monkeypatch.setenv("CHARTBOOK_STORE", str(elsewhere))
        examples = _dodo("examples/dodo.py")
        assert examples.store_and_snapshots().splitlines()[0] == str(examples.STORE_DIR)
        assert not elsewhere.exists()

    def test_a_lockfile_that_pins_what_the_store_has_not_is_removed(self, tmp_path, monkeypatch, capsys):
        """An example's lockfile is ignored by git and written by its build. One from when the examples'
        snapshots were made in the machine's own store pins a snapshot the examples' store has not: the
        run would build and the snapshot after it stop, on every machine that built the examples before."""
        import json

        examples = _dodo("examples/dodo.py")
        monkeypatch.setattr(examples, "STORE_DIR", tmp_path / "_store")
        folder = tmp_path / "rate_forecast"
        folder.mkdir()
        pin = {"id": "backofficedev/yield_curve", "location": {"kind": "path", "commit": "5" * 40},
               "snapshot": "2026-11-18T09:22:20.469286Z", "pinned_from": "backofficedev/yield_curve"}
        lockfile = folder / "chartbook.lock"
        lockfile.write_text(json.dumps({"records": [{"kind": "Pipeline", "dependencies": [pin]}]}), encoding="utf-8")
        # Its build is not up to date, whatever its files say: the run that removes the lockfile is typed
        assert examples.pins_are_in_the_store(folder)(None, {}) is False
        assert any(
            getattr(check, "__qualname__", "").startswith("pins_are_in_the_store")
            for check in examples.task_build_rate_forecast()["uptodate"]
        )
        examples.forget_a_pin_of_another_store(folder)
        assert not lockfile.exists()
        assert "does not hold" in capsys.readouterr().out
        assert examples.pins_are_in_the_store(folder)(None, {}) is True  # none now: a first run pins

    def test_a_lockfile_whose_pins_are_in_the_store_is_left(self, tmp_path, monkeypatch, capsys):
        import json
        from types import SimpleNamespace

        from chartbook import snapshot

        examples = _dodo("examples/dodo.py")
        monkeypatch.setattr(examples, "STORE_DIR", tmp_path / "_store")
        held = SimpleNamespace(pipeline="backofficedev/yield_curve", commit="5" * 40, made_at="2026-11-18T09:22:20.469286Z")
        monkeypatch.setattr(snapshot, "readable_snapshots", lambda store: ([held], []))
        folder = tmp_path / "rate_forecast"
        folder.mkdir()
        pin = {"id": "backofficedev/yield_curve", "location": {"kind": "path", "commit": "5" * 40},
               "snapshot": "2026-11-18T09:22:20.469286Z", "pinned_from": "backofficedev/yield_curve"}
        lockfile = folder / "chartbook.lock"
        text = json.dumps({"records": [{"kind": "Pipeline", "dependencies": [pin]}]})
        lockfile.write_text(text, encoding="utf-8")
        assert examples.pins_are_in_the_store(folder)(None, {}) is True
        examples.forget_a_pin_of_another_store(folder)
        assert lockfile.read_text(encoding="utf-8") == text
        assert capsys.readouterr().out == ""
        (folder / "none").mkdir()
        examples.forget_a_pin_of_another_store(folder / "none")  # no lockfile yet: a first build

    def test_the_examples_catalog_names_the_same_store(self):
        from chartbook.multi_store import Stores

        examples = _dodo("examples/dodo.py")
        stores = Stores.configured(examples.CATALOG_DIR / "catalog.toml", ignore_env=True)
        assert [Path(entry.url) for entry in stores.entries] == [examples.STORE_DIR.resolve()]


def test_unchanged_compares_with_what_the_task_left():
    """`unchanged` takes its fingerprint when the task is looked at and again after the task ran: a
    lockfile the build itself writes is up to date on the next run, and one moved by hand runs the
    task."""
    from types import SimpleNamespace

    state = {"lock": ""}
    check = _dodo("examples/dodo.py").unchanged("lock", lambda: state["lock"])
    task = SimpleNamespace(value_savers=[])
    assert check(task, {}) is False  # never ran
    state["lock"] = "written by the build"
    saved = {}
    for saver in task.value_savers:
        saved.update(saver())
    assert saved == {"lock": "written by the build"}
    assert check(task, saved) is True
    state["lock"] = "moved by chartbook lock inputs --update"
    assert check(task, saved) is False


def test_the_dev_group_gives_the_suite_what_the_matrix_gives_it():
    """`uv run pytest` and `hatch test` must see the same packages: the `dev` group covers every
    extra dependency of the hatch-test environment (names, not pins)."""
    import re

    with open(PYPROJECT, "rb") as f:
        document = tomli.load(f)

    def names(requirements):
        # The distribution name alone, as PEP 503 compares it
        return {re.split(r"[\[<>=!~; ]", requirement, maxsplit=1)[0].lower().replace("_", "-") for requirement in requirements}

    matrix = names(document["tool"]["hatch"]["envs"]["hatch-test"]["extra-dependencies"])
    dev = names(document["dependency-groups"]["dev"])
    assert matrix <= dev, f"missing from the dev group: {sorted(matrix - dev)}"
    # And what `uv run pytest -n …` needs, which the page and the CI workflow type: one of hatch's own
    # defaults for its test environments, so no extra dependency there names it
    assert {"doit", "hatch", "pytest", "pytest-xdist"} <= dev


def test_on_windows_a_runs_folder_is_short_and_no_longer_for_a_run_on_several_cores(tmp_path):
    """Found on a hosted Windows runner, 2026-11-21, the first time the suite ran on several cores there:
    each worker's folders are one level deeper (`popen-gw0`, ten characters), and `git add -A` in one
    test's catalog ended 128, git keeping to 260 characters whatever Windows is set to. pytest's own
    folder there is 30 characters before a worker's; the short one was made only where long paths are off."""
    import os

    from tests.fixtures import short_base_folder

    assert short_base_folder(False, False, str(tmp_path)) is None and short_base_folder(False, True, str(tmp_path)) is None
    assert list(tmp_path.iterdir()) == []  # elsewhere pytest's own does, and nothing is made
    one = Path(short_base_folder(True, False, str(tmp_path)))
    several = Path(short_base_folder(True, True, str(tmp_path)))
    assert one.is_dir() and one.parent == tmp_path and one.name.startswith("cbt-") and len(one.name) == 12
    assert several.is_dir() and several.parent == tmp_path and len(several.name) == 4
    # A test's folder under a worker is then within two characters of one under a run of one process
    assert len(os.path.join(several.name, "popen-gw0")) <= len(one.name) + 2
    assert Path(short_base_folder(True, True, str(tmp_path))) != several  # and each run has its own


def test_the_hook_and_init_name_the_file_alike(hook):
    from chartbook import scaffold

    assert hook.BUILT_FROM == scaffold.BUILT_FROM




def test_every_module_compiles_without_a_warning():
    """Found while smoke-testing the 0.2.0 wheel: a docstring held ``\\``` in an ordinary string, and the
    first import printed "invalid escape sequence" to every user (a SyntaxWarning, which a later Python
    makes an error). The suite filters warnings, so it is compiled here with them as errors."""
    import warnings

    for path in sorted((PYPROJECT.parent / "src" / "chartbook").rglob("*.py")):
        if "{{" in str(path):  # the project template's Jinja, rendered before it is Python
            continue
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            compile(path.read_text(encoding="utf-8"), str(path), "exec")


def test_every_public_module_is_on_the_api_page():
    """Found while building the 0.2.0 site: `chartbook.claude_skill` had a page that no table of contents
    reached ("document isn't included in any toctree"). The API page lists modules by hand; a module is
    reached when it or a package above it is listed there (a package's page lists its own modules), or
    when docs_src/conf.py leaves its page out on purpose."""
    import re

    root = PYPROJECT.parent
    src = root / "src"
    listed = set(
        re.findall(
            r"^\.\./apidocs/chartbook/([\w.]+)$",
            (root / "docs_src" / "reference" / "api.md").read_text(encoding="utf-8"),
            re.M,
        )
    )
    left_out = set(
        re.findall(
            r'"apidocs/chartbook/([\w.]+)\.md"',
            (root / "docs_src" / "conf.py").read_text(encoding="utf-8"),
        )
    )
    modules = []
    found = {*(src / "chartbook").rglob("*.py"), *(src / "chartbook").rglob("*.pyi")}  # autodoc2 documents a stub too
    for path in sorted(found):
        if not all(
            (d / "__init__.py").is_file()
            for d in (src / p for p in path.relative_to(src).parents if p != Path("."))
        ):
            continue  # not in a package, so autodoc2 writes no page for it
        parts = path.relative_to(src).with_suffix("").parts
        parts = parts[:-1] if parts[-1] == "__init__" else parts
        if len(parts) > 1 and not any(p.startswith("_") for p in parts[1:]):
            modules.append(".".join(parts))
    modules = sorted(set(modules))  # a module and its stub are one page
    assert modules
    unreached = [
        m
        for m in modules
        if m not in left_out
        and not any(
            ".".join(m.split(".")[:i]) in listed for i in range(2, m.count(".") + 2)
        )
    ]
    assert not unreached, f"add to docs_src/reference/api.md: {unreached}"
