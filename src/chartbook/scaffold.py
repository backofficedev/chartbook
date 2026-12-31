"""What ``chartbook init`` renders, and what it does after.

``chartbook init`` renders a project from the cookiecutter template, which
is the ``template/`` folder of ChartBook's own repository
(:data:`TEMPLATE_REPOSITORY`, :data:`TEMPLATE_DIRECTORY`). It lives beside
the code so that a command the template uses and the command itself change
in one pull request, and so that the tests here build a freshly rendered
project. It comes with the package (a wheel carries it as
``chartbook/template``; a source checkout has it beside ``src/``), so the
template a project gets is always the one this ChartBook was made with, and
rendering it needs no network (:func:`find_template`, :func:`render`).

It is rendered with cookiecutter, and ``.cruft.json`` is written as cruft
writes it, naming the repository on GitHub, its ``template`` folder and the
commit the template is at (:func:`template_commit`), so ``cruft update`` and
``cruft check`` follow the template from there; with no commit known there
is no ``.cruft.json``, and ``chartbook init`` says how to make one. cruft is
no dependency of ChartBook: whoever updates a project installs it. cruft
itself would clone the template, which a wheel's folder is not. A source
checkout renders only the files git tracks in ``template/``, as a wheel
built from it ships.

With ``--git`` it also runs ``git init`` and makes the first commit; with
``--github`` it then creates a GitHub repository and pushes that commit.
These are the same three commands every time, run here through ``git`` and
``gh`` as subprocesses, with the user's existing configuration and login.

Everything that can be checked is checked *before* the template is rendered
(:func:`preflight`), so a missing tool or login fails with nothing created.
"""

from __future__ import annotations

import contextlib
import importlib.resources
import logging
import os
import re
import shutil
import stat
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator, Optional

from chartbook import jsonfile

INITIAL_COMMIT_MESSAGE = "Initial commit from chartbook init"

#: The first branch's name when the user's git configuration does not set one.
DEFAULT_BRANCH = "main"

#: A project rendered by cruft carries this file at its root.
CRUFT_MARKER = ".cruft.json"

#: The repository the project template is in: ChartBook's own.
TEMPLATE_REPOSITORY = "https://github.com/backofficedev/chartbook"

#: The folder of that repository that is the template.
TEMPLATE_DIRECTORY = "template"

#: The file a built package carries the commit it was built from in, beside
#: its modules (written by ``hatch_build.py`` at the repository's root).
BUILT_FROM = "built_from.txt"


class ScaffoldError(Exception):
    """A step of ``chartbook init --git``, or ``--github``, could not be done.

    The message says what to do about it. Nothing here is a bug to report
    with a traceback: it is a missing tool, a missing login, or a command
    that git or gh refused.
    """


def _run(command: list[str], cwd: Optional[Path] = None) -> subprocess.CompletedProcess:
    """Run a git or gh command, capturing its output."""
    from chartbook.identity import _git_environment

    return subprocess.run(command, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace", env=_git_environment())


def _detail(result: subprocess.CompletedProcess) -> str:
    """The part of a failed command's output worth showing."""
    return (result.stderr or result.stdout or "").strip()


def github_host() -> str:
    """The host ``gh`` will create the repository on."""
    return os.environ.get("GH_HOST") or "github.com"


def enclosing_repository(cwd: Path) -> Optional[str]:
    """Return the root of the git repository *cwd* is inside, if any.

    A project created there with ``--git`` becomes a repository nested in
    that one, which is legitimate but worth saying out loud.
    """
    result = _run(["git", "rev-parse", "--show-toplevel"], cwd=cwd)
    return result.stdout.strip() if result.returncode == 0 else None


def preflight(cwd: Path, use_github: bool) -> None:
    """Check everything ``--git`` (and ``--github``) needs, before anything exists.

    :param cwd: The directory the project will be created in.
    :param use_github: Whether a GitHub repository will be created too.
    :raises ScaffoldError: Naming the fix, if a tool, an identity or a login
        is missing.
    """
    if shutil.which("git") is None:
        raise ScaffoldError(
            "git is not installed, or not on PATH. Install it from "
            "https://git-scm.com/downloads and try again."
        )

    # The first commit needs an author; git says so only at commit time
    if _run(["git", "var", "GIT_AUTHOR_IDENT"], cwd=cwd).returncode != 0:
        raise ScaffoldError(
            "git does not know who you are, so it cannot make the first commit. "
            "Set your identity and try again:\n"
            '    git config --global user.name "Your Name"\n'
            '    git config --global user.email "you@example.com"'
        )

    if not use_github:
        return

    if shutil.which("gh") is None:
        raise ScaffoldError(
            "--github needs the GitHub CLI (gh), which is not installed or not "
            "on PATH. Install it from https://cli.github.com, run 'gh auth "
            "login', and try again."
        )

    host = github_host()
    if _run(["gh", "auth", "status", "--hostname", host], cwd=cwd).returncode != 0:
        raise ScaffoldError(
            f"--github needs gh to be logged in to {host}, and it is not. "
            f"Run 'gh auth login' and try again."
        )


def _package_dir() -> Path:
    """This package's folder, as installed."""
    return Path(str(importlib.resources.files("chartbook")))


def find_template(package_dir: Optional[Path] = None) -> Path:
    """The project template that came with this ChartBook: the folder holding ``cookiecutter.json``.

    A wheel carries it in the package as ``chartbook/template``. A source
    checkout, which an editable install runs from, has it as ``template/``
    beside ``src/``.

    :param package_dir: The package's folder; this ChartBook's by default.
    :raises ScaffoldError: If neither is there, as in a broken install.
    """
    package_dir = Path(package_dir) if package_dir is not None else _package_dir()
    candidates = [package_dir / TEMPLATE_DIRECTORY]
    if package_dir.parent.name == "src":
        candidates.append(package_dir.parent.parent / TEMPLATE_DIRECTORY)
    for candidate in candidates:
        if (candidate / "cookiecutter.json").is_file():
            return candidate
    from chartbook._installs import install_line

    raise ScaffoldError(
        f"This ChartBook has no project template.\nIt is not in {' or '.join(map(str, candidates))}. Install ChartBook again:\n  {install_line(again=True)}"
    )


def _git(checkout: Path, *arguments: str) -> Optional[str]:
    """What git says in *checkout*, or None if it fails; without the environment's git location variables."""
    from chartbook.gitcache import GIT_LOCATION_VARIABLES

    environment = {k: v for k, v in os.environ.items() if k not in GIT_LOCATION_VARIABLES}
    try:
        result = subprocess.run(
            ["git", "-C", str(checkout), *arguments], capture_output=True, text=True, env=environment, timeout=30, encoding="utf-8", errors="replace"
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return result.stdout if result.returncode == 0 else None


@dataclass(frozen=True)
class TemplateSource:
    """Where this ChartBook's template is, and what is known of the commit it is at.

    ``checkout`` is the git checkout of ChartBook a source install runs
    from, whose tracked files of ``template/`` are what is rendered; None
    for a template that came in a package, or in an unpacked sdist, which
    holds those files and no others. ``why`` says why no commit is known,
    when none is.
    """

    template: Path
    checkout: Optional[Path]
    commit: Optional[str]
    why: str = ""


def _recorded(package_dir: Path) -> Optional[str]:
    """The commit a build recorded beside the package's modules; None if none was, or it was empty."""
    recorded = package_dir / BUILT_FROM
    if not recorded.is_file():
        return None
    return recorded.read_text(encoding="utf-8").strip() or None


def template_source(package_dir: Optional[Path] = None) -> TemplateSource:
    """Where the template is (:func:`find_template`), and the commit of ChartBook's repository it is at.

    A built package records the commit (``built_from.txt``, written at build
    time), as does an unpacked sdist, beside its modules. A source checkout
    is asked with git for its ``HEAD``, without the environment's git
    location variables, as other reads of a repository here are; a
    ``template/`` with changes git has not committed to tracked files is at
    no commit (a file git does not track is never rendered, and does not
    count).

    :raises ScaffoldError: For a source tree whose tracked files cannot be
        told: one with a ``.git`` that git cannot read (git missing, or a
        folder git does not trust), or one with neither a ``.git`` of its
        own nor the ``PKG-INFO`` of an sdist (a copy of a checkout, which may
        hold an ``.env`` that was never meant to be rendered).
    """
    package_dir = Path(package_dir) if package_dir is not None else _package_dir()
    template = find_template(package_dir)
    if template.parent == package_dir:
        commit = _recorded(package_dir)
        return TemplateSource(template, None, commit, "" if commit else "this ChartBook was built without recording it")
    root = template.parent
    if not (root / ".git").exists():
        if (root / "PKG-INFO").is_file():
            commit = _recorded(package_dir)
            return TemplateSource(
                template, None, commit, "" if commit else "the sdist this ChartBook was installed from did not record it"
            )
        raise ScaffoldError(
            f"{root} has neither a .git nor the PKG-INFO of an sdist, so ChartBook cannot tell which files of "
            f"its template/ git tracks, and it renders only those. Render from a git checkout of ChartBook, "
            f"or install ChartBook from PyPI or from a wheel."
        )
    top = _git(root, "rev-parse", "--show-toplevel")
    if not top or Path(top.strip()).resolve() != root.resolve():
        from chartbook.missing import _quoted

        raise ScaffoldError(
            f"To render the template from the source checkout {root}, ChartBook asks git which of its files "
            f"git tracks, which are all it renders, and git cannot read the checkout. Install git; or, if git "
            f"does not trust the folder, run `git config --global --add safe.directory {_quoted(root)}`."
        )
    changed = _git(root, "status", "--porcelain", "--untracked-files=no", "--", TEMPLATE_DIRECTORY)
    if changed is None:
        return TemplateSource(template, root, None, "git could not say whether its template/ has changes")
    if changed.strip():
        return TemplateSource(template, root, None, "its template/ has changes git has not committed")
    head = (_git(root, "rev-parse", "HEAD") or "").strip()
    return TemplateSource(template, root, head or None, "" if head else "the checkout it runs from has no commit")


def template_commit(package_dir: Optional[Path] = None) -> Optional[str]:
    """The commit of ChartBook's repository that the template is at, or None if it is not known (:func:`template_source`)."""
    return template_source(package_dir).commit


def _is_template_repository(url: str) -> bool:
    """Whether a remote's URL is :data:`TEMPLATE_REPOSITORY`, in whichever form git was given it."""
    from chartbook.identity import remote_to_web_url

    return remote_to_web_url(url).lower() == TEMPLATE_REPOSITORY.lower()


def commit_is_pushed(commit: str, package_dir: Optional[Path] = None) -> Optional[bool]:
    """Whether *commit* is on GitHub, as far as the source checkout knows: True, False, or None if it cannot tell.

    ``cruft update`` clones the template from GitHub, so the commit that
    ``.cruft.json`` names must be there. It counts as there when a branch of
    a remote that is :data:`TEMPLATE_REPOSITORY` (a fork's is not), or a
    tag (a clone of one release has only that), holds it. A built package
    cannot tell.
    """
    import re

    checkout = template_source(package_dir).checkout
    if checkout is None:
        return None
    configured = _git(checkout, "config", "--get-regexp", r"^remote\..*\.url$") or ""
    remotes = [
        found.group(1)
        for line in configured.splitlines()
        if (found := re.match(r"remote\.(.+)\.url\s+(\S+)$", line.strip())) and _is_template_repository(found.group(2))
    ]
    places = [f"refs/remotes/{name}/" for name in remotes] + ["refs/tags/"]
    holding = _git(checkout, "for-each-ref", "--contains", commit, "--format=%(refname)", *places)
    if holding is None:
        return None
    return bool(holding.strip())


@contextlib.contextmanager
def _template_to_render(source: TemplateSource) -> Iterator[Path]:
    """The template as a package ships it: in a source checkout, only the files git tracks.

    A wheel built from the checkout carries those files and no others
    (``hatch_build.py``), so a source install renders the same set: a
    git-ignored ``.env`` or ``.ipynb_checkpoints/`` in ``template/`` is not
    rendered, while a change to a tracked file is, at its content on disk.

    :raises ScaffoldError: If git cannot list them, or lists one that is not
        on disk (a sparse checkout, a file deleted and not committed).
    """
    checkout = source.checkout
    if checkout is None:
        yield source.template
        return
    listed = _git(checkout, "ls-files", "-z", "--", TEMPLATE_DIRECTORY)
    if listed is None:
        raise ScaffoldError(f"git could not list the files of {source.template}, which are what is rendered.")
    names = [name for name in listed.split("\0") if name]
    missing = [name for name in names if not (checkout / name).is_file()]
    if missing:
        raise ScaffoldError(
            f"git tracks files of {source.template} that are not on disk (a sparse checkout, or a file deleted "
            f"and not committed), so the template would be rendered without them: {', '.join(missing[:5])}"
        )
    with tempfile.TemporaryDirectory(prefix="chartbook-template-") as scratch:
        for name in names:
            target = Path(scratch) / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(checkout / name, target)
        yield Path(scratch) / TEMPLATE_DIRECTORY


def _make_writable(project_dir: Path) -> None:
    """Let the owner write all that was rendered.

    cookiecutter copies the template's file modes, so a template installed
    read-only (a Nix store, a locked tree on a cluster) made a read-only
    project.
    """
    for root, folders, files in os.walk(project_dir):
        for name in [*folders, *files]:
            path = Path(root) / name
            if not path.is_symlink():
                path.chmod(path.stat().st_mode | stat.S_IWUSR)
    project_dir.chmod(project_dir.stat().st_mode | stat.S_IWUSR)


@dataclass(frozen=True)
class Rendered:
    """A project :func:`render` made.

    Its folder; the template commit its ``.cruft.json`` names, None when it
    has none, and then ``why``; whether that commit is on GitHub as far as
    the checkout ChartBook runs from knows (None when that cannot be told);
    and the answers to the template's questions, which ``cruft link`` takes.
    """

    project_dir: Path
    commit: Optional[str]
    pushed: Optional[bool] = None
    why: str = ""
    answers: Optional[dict] = None

    def link_command(self, commit: str = "<commit>") -> str:
        """The `cruft link` that gives the project a ``.cruft.json`` once the commit is known, with its answers."""
        import shlex

        command = [
            "cruft", "link", TEMPLATE_REPOSITORY, "--directory", TEMPLATE_DIRECTORY,
            "--checkout", commit, "--no-input", "--extra-context", jsonfile.dumps(self.answers or {}),
        ]
        # The placeholder stays as it is, for the reader to replace
        return " ".join(part if part == "<commit>" else shlex.quote(part) for part in command)


def render(
    output_dir: Path,
    no_input: bool = False,
    answers: Optional[dict] = None,
    package_dir: Optional[Path] = None,
) -> Rendered:
    """Render a new project from the template that came with this ChartBook, into *output_dir*.

    The questions are asked as cookiecutter asks them (``no_input`` takes
    the defaults, and *answers*, by name), and the template's hooks run.
    The author's name and email are git's by default (:func:`git_author`),
    and empty where it has none, never a placeholder: the project's files
    then leave the author out.
    The project's environment files ask for the template's
    ``_chartbook_version``, which is this ChartBook's version (a test keeps
    the two equal). Then ``.cruft.json`` is written as ``cruft create``
    writes it, when the template's commit is known; with none, there is no
    commit for ``cruft update`` to start from, and no file.

    :raises ScaffoldError: If the template cannot be rendered from where it
        is (:func:`template_source`), the project's folder is there
        already (:class:`ProjectExistsError`), or the project's name or the
        author's is one the new project's site would refuse
        (:func:`_refuse_names_the_site_does_not_take`); nothing is written.
    :raises cookiecutter.exceptions.CookiecutterException: If cookiecutter
        refuses otherwise, as when a hook stops it (the template's own hooks
        print why).
    """
    from cookiecutter.config import get_user_config
    from cookiecutter.exceptions import OutputDirExistsException
    from cookiecutter.generate import generate_context, generate_files
    from cookiecutter.prompt import prompt_for_config

    package_dir = Path(package_dir) if package_dir is not None else _package_dir()
    source = template_source(package_dir)
    commit = source.commit
    # A hook that stops it is said by the hook, and by chartbook init after
    # it; cookiecutter's log of it would add a traceback, printed by Python's
    # last-resort handler or by whatever handles the root logger
    logger = logging.getLogger("cookiecutter")
    quiet, propagated = logging.NullHandler(), logger.propagate
    logger.addHandler(quiet)
    logger.propagate = False
    try:
        with _template_to_render(source) as template:
            context = generate_context(
                context_file=str(template / "cookiecutter.json"),
                default_context=get_user_config()["default_context"],
                extra_context=answers or {},
            )
            for key, value in context["cookiecutter"].items():
                if isinstance(value, str) and not key.startswith("_"):
                    context["cookiecutter"][key] = _of_one_line(value)
            # Whose project it is, as git knows it, where neither *answers* nor the person's own cookiecutter settings say
            for key, value in git_author(Path(output_dir)).items():
                if context["cookiecutter"].get(key) == "":
                    context["cookiecutter"][key] = value
            # What was given, before cookiecutter fills in the rest: it would read a brace in it as part of the template
            _refuse_names_the_site_does_not_take({key: context["cookiecutter"][key] for key in answers or {} if key in context["cookiecutter"]}, asked=not no_input)
            with _answers_of_one_line():
                context["cookiecutter"] = prompt_for_config(context, no_input)
            _refuse_names_the_site_does_not_take(context["cookiecutter"], asked=not no_input)
            # The answers, as `cruft link` takes them again: its private variables are the template's
            given = {key: value for key, value in context["cookiecutter"].items() if not key.startswith("_")}
            # What cruft adds, so that the context is the one `cruft create` would record
            context["cookiecutter"]["_template"] = TEMPLATE_REPOSITORY
            context["cookiecutter"]["_commit"] = commit
            folder = Path(output_dir) / str(context["cookiecutter"].get("project_slug", ""))
            there = os.path.lexists(folder)
            try:
                project_dir = Path(
                    generate_files(
                        repo_dir=str(template), context=context, overwrite_if_exists=False, output_dir=str(output_dir)
                    )
                )
            except OutputDirExistsException:
                raise ProjectExistsError(folder, asked=not no_input) from None
            except BaseException:  # Ctrl-C, or a full disk: half a project is not left, which the next `init` would refuse for
                if not there and folder.is_dir():
                    _make_writable(folder)
                    shutil.rmtree(folder, ignore_errors=True)
                raise
    finally:
        logger.removeHandler(quiet)
        logger.propagate = propagated
    _make_writable(project_dir)
    if commit is None:
        return Rendered(project_dir, None, why=source.why, answers=given)
    write_cruft_file(project_dir, context, commit)
    return Rendered(project_dir, commit, commit_is_pushed(commit, package_dir), answers=given)


#: The template's questions whose answers become ``[project]`` values the site's configuration is
#: written from: the answer's name, the key it becomes, what a message calls it, and its question.
SITE_TEXT_ANSWERS = (
    ("project_name", "name", "project name", "first"),
    ("author_name", "maintainer", "name", "fourth"),
)


def _of_one_line(answer: str) -> str:
    """An answer without what a terminal puts in one unseen: an arrow key (``ESC [ D``), another control character. No TOML file may hold them, and a line end is a space."""
    answer = re.sub(r"\x1b(?:\[[0-9;?]*[ -/]*[@-~]|O.)?", "", answer)
    return re.sub(r"[\x00-\x08\x0e-\x1f\x7f]", "", re.sub(r"[\t\n\r\x0b\x0c]+", " ", answer))


@contextlib.contextmanager
def _answers_of_one_line() -> Iterator[None]:
    """While cookiecutter asks its questions, each answer is cleaned as it is given (:func:`_of_one_line`), since the next question's default is made from it: the folder's name from the project's. One with nothing left is the default."""
    from cookiecutter import prompt

    asks, shows = prompt.read_user_variable, prompt.Prompt

    class Prompt(shows):
        def render_default(self, default):
            """What Enter gives, after the question. Of nothing, cookiecutter's own shows ``()``."""
            shown = super().render_default(default)
            return shown if default != "" else type(shown)("(Enter leaves it empty)", "prompt.default")

    def ask(name, default, *args, **kwargs):
        answer = asks(name, default, *args, **kwargs)
        if not isinstance(answer, str):
            return answer
        kept = _of_one_line(answer)
        return kept if kept.strip() or not answer.strip() else default

    prompt.read_user_variable, prompt.Prompt = ask, Prompt
    try:
        yield
    finally:
        prompt.read_user_variable, prompt.Prompt = asks, shows


def git_author(folder: Path) -> dict:
    """The answers ``author_name`` and ``author_email`` as git has them in *folder*, ``user.name`` and ``user.email``.

    "" where git has none, is not there, or has one that the new project's
    files or its site would not take: nobody typed it here, so nothing
    stops for it.
    """
    from chartbook.check import site_text_refused

    found = {}
    for answer, key in (("author_name", "user.name"), ("author_email", "user.email")):
        try:
            result = _run(["git", "config", "--get", key], cwd=folder)
        except OSError:  # no git
            return {"author_name": "", "author_email": ""}
        found[answer] = _of_one_line(result.stdout.strip()) if result.returncode == 0 else ""
    name, email = found["author_name"], found["author_email"]
    if re.search(r"\{\{|\{%|\{#", name) or list(site_text_refused({"maintainer": name})):
        found["author_name"] = ""
    if not re.fullmatch(r"""[^\s<>"\\{}@(),;:]+@[\w.-]+""", email):
        found["author_email"] = ""
    return found


def _instead(asked: bool, at_the_question: str, from_the_name: bool = True) -> str:
    """How another answer is given: at its question, or, where ``--name`` left nothing to ask, by what the answer was made from."""
    if asked:
        return f"Run `chartbook init` again and {at_the_question}"
    return "Run `chartbook init` again " + ("with another --name" if from_the_name else "without --name, which asks for each answer")


def _refuse_names_the_site_does_not_take(answers: dict, asked: bool = True) -> None:
    """Stop, before anything is written, on a project name or an author's name the new project's own site would refuse.

    The template writes both into ``chartbook.toml`` (``[project] name``
    and ``maintainer``), and `chartbook docs build` validates them before
    it writes the site's configuration: a project named ``Rates (2024)``
    was made, and its first build stopped on its name. The rule and the
    hint are the build's own (:func:`chartbook.check.site_text_refused`).

    :param asked: Whether the questions were asked, and not answered by ``--name``.
    :raises ScaffoldError: Naming the answer, why it is refused, and the
        question to answer otherwise.
    """
    from chartbook.check import site_text_refused

    questions = {key: (answer, called, question) for answer, key, called, question in SITE_TEXT_ANSWERS}
    project = {key: answers.get(answer) for answer, key, _, _ in SITE_TEXT_ANSWERS}
    slug = answers.get("project_slug")
    if isinstance(slug, str) and not re.fullmatch(r"[a-z][a-z0-9_]*", slug):
        # The template's own hook asks this too, of a project made by cruft; but by then a folder may have been made
        raise ScaffoldError(
            f"{slug!r} cannot be the project's folder name. It must start with a lowercase letter, and have only lowercase "
            f"letters, numbers and underscores. Nothing was created. "
            + _instead(asked, "at the second question press Enter to take the name offered, or type one like 'my_project'") + "."
        )
    if isinstance(slug, str) and slug:
        # The folder's name, and the pipeline's ID while it has no remote: one every system can name folders after
        from chartbook.identity import _sanitize_component, portable_pipeline_id

        try:
            portable_pipeline_id(_sanitize_component(slug))
        except ValueError as error:
            raise ScaffoldError(
                f"The project's folder name {slug!r} cannot be used: {error} Nothing was created. "
                + _instead(asked, "type another folder name at the second question") + "."
            ) from None
    for key, value in project.items():
        # The template's own marks: cookiecutter would read what is between them as part of the template
        if isinstance(value, str) and re.search(r"\{\{|\{%|\{#", value):
            _, called, question = questions[key]
            raise ScaffoldError(
                f"The {called} {value!r} cannot be used: a brace followed by {{, % or # is read by the project's template. "
                f"Nothing was created. {_instead(asked, f'give another at the {question} question', key == 'name')}."
            )
    for key, error in site_text_refused(project):
        _, called, question = questions[key]
        hint = f" {error.hint}" if error.hint else ""
        raise ScaffoldError(
            f"The {called} {project[key]!r} cannot be used: {error}, and the new project's site could not be "
            f"built with it.{hint} Nothing was created. {_instead(asked, f'give another at the {question} question', key == 'name')}."
        )


class ProjectExistsError(ScaffoldError):
    """The folder the project would be rendered into is there already; nothing was changed."""

    def __init__(self, folder: Path, asked: bool = True):
        self.folder = Path(folder)
        super().__init__(
            f"{self.folder} is there already, so nothing was changed. "
            + _instead(asked, "give another folder name at the second question") + ", or move that folder."
        )


def write_cruft_file(project_dir: Path, context: dict, commit: str) -> Path:
    """Write ``.cruft.json`` as ``cruft create`` does, naming the template on GitHub.

    ``cruft update`` and ``cruft check`` read it, and clone the template from
    :data:`TEMPLATE_REPOSITORY` at ``commit``. It has no ``skip``, as
    ``cruft create`` writes none: ``cruft update`` adds the project's own
    skips to one that is there, again on every run.
    """
    state = {
        "template": TEMPLATE_REPOSITORY,
        "commit": commit,
        "checkout": None,
        "context": context,
        "directory": TEMPLATE_DIRECTORY,
    }
    path = Path(project_dir) / CRUFT_MARKER
    # cruft's own layout (cruft._commands.utils.cruft.json_dumps)
    path.write_text(jsonfile.dumps(state, ensure_ascii=False, indent=2, separators=(",", ": ")) + "\n", encoding="utf-8", newline="\n")
    return path


def git_init_and_commit(project_dir: Path) -> None:
    """Make *project_dir* a git repository holding one commit of everything in it.

    The project's own ``.gitignore`` (the template ships one) decides what
    "everything" means.

    :raises ScaffoldError: If a git command fails, saying which.
    """
    # Name the first branch "main" unless the user has said what they want.
    # Unconfigured, git still calls it "master" and prints a hint about it,
    # and a repository pushed to GitHub keeps whatever name it arrives with.
    chosen = _run(["git", "config", "--get", "init.defaultBranch"], cwd=project_dir)
    if chosen.returncode == 0 and chosen.stdout.strip():
        init_attempts = [["git", "init"]]
    else:
        # The second is for a git too old to know the option
        init_attempts = [["git", "init", f"--initial-branch={DEFAULT_BRANCH}"], ["git", "init"]]

    def failed(command, result):
        return ScaffoldError(
            f"'{' '.join(command[:2])}' failed in {project_dir}:\n"
            f"{_detail(result)}\n"
            f"The project itself was created. Fix the problem above, and "
            f"finish by hand in that folder:\n  git init\n  git add --all\n  git commit"
        )

    command, *others = init_attempts
    result = _run(command, cwd=project_dir)
    for command in others if result.returncode != 0 else []:
        result = _run(command, cwd=project_dir)
    if result.returncode != 0:
        raise failed(command, result)

    for command in (
        ["git", "add", "--all"],
        ["git", "commit", "-m", INITIAL_COMMIT_MESSAGE],
    ):
        result = _run(command, cwd=project_dir)
        if result.returncode != 0:
            raise failed(command, result)


def github_create_and_push(project_dir: Path, public: bool = False) -> str:
    """Create a GitHub repository for *project_dir* and push its commit.

    The repository is named after the directory, belongs to the account gh is
    logged in as, and becomes the ``origin`` remote.

    :param project_dir: A git repository with at least one commit.
    :param public: Create a public repository. Private by default.
    :returns: The new repository's URL.
    :raises ScaffoldError: If gh fails, with the command to finish by hand.
    """
    command = [
        "gh",
        "repo",
        "create",
        project_dir.name,
        "--public" if public else "--private",
        "--source",
        ".",
        "--remote",
        "origin",
        "--push",
    ]
    result = _run(command, cwd=project_dir)
    if result.returncode != 0:
        raise ScaffoldError(
            f"gh could not create the GitHub repository:\n"
            f"{_detail(result)}\n"
            f"The project and its first commit are in {project_dir}. Fix the "
            f"problem above and finish from that directory with:\n"
            f"    {' '.join(command)}"
        )
    # gh prints the URL, then whatever git said while pushing
    lines = [line.strip() for line in result.stdout.splitlines() if line.strip()]
    urls = [line for line in lines if line.startswith(("https://", "http://"))]
    return urls[0] if urls else (lines[0] if lines else "")
