# chartbook-cli

The `chartbook` command, which runs a data science project's scripts, locks what it reads, keeps snapshots of what it makes, and builds its site and catalog. Install it once, for all your projects:

```bash
uv tool install chartbook-cli     # or: pipx install chartbook-cli
```

A project whose own scripts read data through ChartBook adds the small package to its environment:

```bash
uv add chartbook                  # or: pip install chartbook
```

`chartbook-cli` keeps its libraries to itself, so your project chooses its own version of polars and the rest.

[Documentation](https://backofficedev.github.io/chartbook) · [Source](https://github.com/backofficedev/chartbook)
