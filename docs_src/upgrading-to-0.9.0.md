# Upgrading to 0.9.0

ChartBook 0.9.0 is not released yet: this page grows with it. Stores and `chartbook.toml` need no change. Coming from 0.7 or earlier, do {doc}`upgrading-to-0.8.0` first.

## Once in each project

**1. List pandas, if your code imports it.** ChartBook no longer brings it. Without it, a build stops with `ModuleNotFoundError: No module named 'pandas'`, and `data.load(..., format="pandas")` says that it needs it. Do this before you upgrade:

```bash
uv add pandas            # or add it to requirements.txt
```

**2. Install 0.9.0, build, and commit the lockfile.**

```bash
uv sync --upgrade-package chartbook      # or: pip install -U chartbook
chartbook run
git add chartbook.lock                   # and pyproject.toml and uv.lock, or requirements.txt
git commit -m "Move to ChartBook 0.9"
```

If the project reads a folder or a table from another pipeline, `chartbook run` writes `chartbook.lock` once more in a new form and says so. A folder has one hash in place of a list of its files, so git may show many deleted lines. No pin has moved.

## If you work with others

Upgrade together. ChartBook 0.8.0 reads the new lockfile, but its `chartbook lock inputs --update` writes the long lists back and takes out the hashes of display files.

## If you use `cruft update`

ChartBook no longer brings cruft either. Install it once, as a tool:

```bash
uv tool install cruft    # or: pip install cruft
```

## If a check now fails

`chartbook lineage --check` exits 1 when the store has lost the display file of a table you pinned, such as its `.tex`. So does `chartbook lock --check` if the pinned file can still be put back; otherwise it warns. Run `chartbook lock --check` to see what to do. `chartbook run` prints a warning and goes on, since the table's data is there.

The {doc}`changelog` has the rest.
