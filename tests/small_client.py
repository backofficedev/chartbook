"""An environment with less in it than this one: a project's, that has ChartBook and few of the libraries ChartBook can use.

It is a virtual environment of its own, so its ``sys.prefix`` is not this
one's, which is how one environment is told from another. It installs
nothing: its packages are this environment's, less the ones named, which
are not found in it, just as if they were not installed.
"""

import os
import sys
import sysconfig
import venv
from pathlib import Path

import chartbook

#: What only the tool brings, and what a project has only if it asked for it.
HEAVY = ("chartbook_cli", "duckdb", "pyarrow", "numpy", "pandas", "jinja2", "markdown_it", "cookiecutter", "openpyxl")

_LESS = '''\
"""Read by Python as it starts: the libraries this environment does without are found nowhere."""
import sys

WITHOUT = frozenset({without!r})


class Less:
    """A finder of modules that does not find some of them."""

    def __init__(self, finder):
        self.finder = finder

    def __getattr__(self, name):
        return getattr(self.finder, name)

    def find_spec(self, name, path=None, target=None):
        return None if name.partition(".")[0] in WITHOUT else self.finder.find_spec(name, path, target)


sys.meta_path[:] = [Less(finder) for finder in sys.meta_path]
'''


def make_environment(folder: Path, without=HEAVY) -> Path:
    """Make one in *folder*, and give its Python."""
    venv.EnvBuilder(with_pip=False, symlinks=os.name != "nt").create(folder)
    windows = os.name == "nt"
    if windows:
        packages = folder / "Lib" / "site-packages"
    else:
        (packages,) = folder.glob("lib/python*/site-packages")
    # More than one folder of packages where `uv run --with` has laid an environment over another, the upper one first
    installed = [path for path in sys.path if Path(path).name == "site-packages"]
    borrowed = [Path(chartbook.__file__).resolve().parent.parent, *installed, sysconfig.get_path("purelib"), sysconfig.get_path("platlib")]
    lines = dict.fromkeys(str(path) for path in borrowed)
    # A line that begins `import` is run as Python starts. Not a sitecustomize.py: some Pythons (Homebrew's) have one already
    (packages / "borrowed.pth").write_text("\n".join([*lines, "import _does_without"]) + "\n", encoding="utf-8", newline="\n")
    (packages / "_does_without.py").write_text(_LESS.format(without=tuple(without)), encoding="utf-8", newline="\n")
    return folder / "Scripts" / "python.exe" if windows else folder / "bin" / "python"
