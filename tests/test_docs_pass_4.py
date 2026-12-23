"""What the fourth docs-against-code pass (2026-12-05) found in the code.

- ``chartbook path`` and ``models.path`` read a label that a snapshot leaves
  out (``beef``, which reads as a hash; one naming fewer than twelve digits),
  so a read and a snapshot disagreed on it.
- A dataframe or chart with no write-up stopped ``chartbook run --check`` with
  a line that named neither the file nor the table.
"""

import pytest
import tomli_w
from click.testing import CliRunner

from chartbook import models
from chartbook.cli import main
from chartbook.errors import VersionNotFoundError
from tests.test_model_versions import _version, forecast  # noqa: F401 - fixture


@pytest.mark.parametrize("label, digits", [("short", 8), ("UPPER", 12)])
def test_a_label_a_snapshot_leaves_out_is_not_read(forecast, label, digits):  # noqa: F811
    name = _version(forecast)
    full = models.path(f"m@{name}", project_dir=forecast)  # the version, by its name
    assert full.read_bytes() == b"weights-1"
    from chartbook import snapshot

    hashes = [h for h, _ in snapshot.versions_of(forecast, "model/m")]
    text = (forecast / "chartbook.toml").read_text(encoding="utf-8")
    (forecast / "chartbook.toml").write_text(
        text + f'\n[models.m.aliases]\n{label} = "{(lambda v: v.upper() if label == "UPPER" else v)(hashes[0].split(":", 1)[-1][:digits])}"\n', encoding="utf-8", newline="\n"
    )
    with pytest.raises(VersionNotFoundError) as e:
        models.path(f"m@{label}", project_dir=forecast)
    assert f"the label {label!r} in [models.m.aliases] is not one a snapshot records" in str(e.value)


@pytest.mark.parametrize("table", ["dataframes", "charts"])
def test_no_write_up_is_refused_naming_the_file_and_table(tmp_path, monkeypatch, table):
    (tmp_path / "README.md").write_text("# p\n", encoding="utf-8")
    manifest = {"project": {"id": "acme/p"}, "dataframes": {"out": {"path": "./out.csv", "docs": "d"}}}
    if table == "dataframes":
        del manifest["dataframes"]["out"]["docs"]
    else:
        manifest["charts"] = {"c": {"path": "./c.html", "depends_on": ["dataframe/out"]}}
    (tmp_path / "chartbook.toml").write_text(tomli_w.dumps(manifest), encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    name = "out" if table == "dataframes" else "c"
    # 0.7.0: docs is no longer mandatory; a missing write-up is not refused by itself
    result = CliRunner().invoke(main, ["run", "--check"])
    assert result.exit_code == 0, result.output
    assert f"[{table}.{name}] docs: required" not in result.output
    # ... only when [policy.required] asks for it, naming the file and the table
    manifest["policy"] = {"required": {table: ["docs"]}}
    (tmp_path / "chartbook.toml").write_text(tomli_w.dumps(manifest), encoding="utf-8")
    result = CliRunner().invoke(main, ["run", "--check"])
    assert result.exit_code == 1
    assert f"chartbook.toml: [{table}.{name}] docs: required by the pipeline's policy" in result.output


def test_a_name_that_reads_as_a_hash_is_read_as_one(forecast):  # noqa: F811
    """As a dependant reading the snapshot reads it: `@beef` is the start of a hash, whatever a label says."""
    from chartbook import snapshot

    _version(forecast)
    digits = snapshot.versions_of(forecast, "model/m")[0][0].split(":", 1)[-1]
    text = (forecast / "chartbook.toml").read_text(encoding="utf-8")
    (forecast / "chartbook.toml").write_text(
        text + f'\n[models.m.aliases]\n{digits[:6]} = "000000000000"\n', encoding="utf-8", newline="\n"
    )
    assert models.path(f"m@{digits[:6]}", project_dir=forecast).read_bytes() == b"weights-1"
