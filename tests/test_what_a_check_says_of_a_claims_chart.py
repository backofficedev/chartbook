"""What ``chartbook run --check`` says of a chart that is right by itself: that a claim's limits leave out the very point it cites, and no ``units`` where each line has one."""

from __future__ import annotations

from pathlib import Path

import pytest
from click.testing import CliRunner

from chartbook import hubs
from chartbook.cli import main
from chartbook.diagnostics import build_diagnostics
from chartbook.manifest import load_manifest
from tests.test_a_claim_shows_a_chart import PROJECT, _project

#: The slope is 0.32 in January 2024 and 1.64 in January 2025, and the 10-year, on the right axis, is 4.12 and 4.24
OLD, NEW, RIGHT = "[0.32 pct](cb:chart/slope#slope/2024-01-01)", "[1.64 pct](cb:chart/slope#slope/2025-01-01)", "[4.24 pct](cb:chart/slope#dgs10/2025-01-01)"


def _check(folder: Path) -> str:
    done = CliRunner().invoke(main, ["run", "--check", "--allow-untracked", "--project-dir", str(folder)])
    assert done.exit_code == 0, done.output
    return done.output


def _claim(tmp_path: Path, cites: str, limits: str, *, by: str = "body") -> Path:
    """The claim that cites points of the chart and shows it with limits, its text in the manifest or in a file."""
    text = f"It was {cites}."
    if by == "shown_by":
        query = ", ".join(f'{one.partition("=")[0]} = {one.partition("=")[2]}' for one in limits.split("&"))
        return _project(tmp_path, f"shown_by = [{{ asset = \"chart/slope\", {query} }}]\n", project=PROJECT.replace("The curve has sloped upward since 2024.", text))
    shown = f"{text}\n\n![](cb:chart/slope?{limits})\n"
    if by == "body_path":
        tmp_path.mkdir(exist_ok=True)
        (tmp_path / "upward.md").write_text(shown, encoding="utf-8", newline="\n")
        return _project(tmp_path, "", project=PROJECT.replace('body = "The curve has sloped upward since 2024."', 'body_path = "upward.md"'))
    return _project(tmp_path, "", project=PROJECT.replace('"The curve has sloped upward since 2024."', f"'''{shown}'''"))


@pytest.mark.parametrize("by", ["body", "body_path"])
@pytest.mark.parametrize("cites, limits, key, point", [
    (NEW, "y_range=0..1", "y_range=0..1", "slope/2025-01-01"), (OLD, "y_range=0.5..2", "y_range=0.5..2", "slope/2024-01-01"),
    (OLD, "x_range=2024-06..2025-12", "x_range=2024-06..2025-12", "slope/2024-01-01"), (NEW, "x_range=..2024-12", "x_range=..2024-12", "slope/2025-01-01"),
    (RIGHT, "y2_range=4..4.2", "y2_range=4..4.2", "dgs10/2025-01-01"), (f"{OLD} and then {NEW}", "x_range=2024-01..2025-12&y_range=0..1", "y_range=0..1", "slope/2025-01-01"),
])
def test_limits_that_leave_out_a_point_that_the_claim_cites_are_said(tmp_path, by, cites, limits, key, point):
    """A claim of 370 bps showed its chart to 300, and nothing said so."""
    said = _check(_claim(tmp_path, cites, limits, by=by))
    (line,) = [line for line in said.splitlines() if "leaves the point out" in line]
    assert line.startswith("Warning: [claims.upward]: the text cites “") and f"the point {point} of chart/slope" in line and f"out: {key}." in line
    assert ": OK (" in said  # it was looked at, and it is the author's choice


def test_those_of_shown_by_are_too(tmp_path):
    said = _check(_claim(tmp_path, NEW, "y_range=[0, 1]", by="shown_by"))
    assert "the point slope/2025-01-01 of chart/slope, and the chart that it shows leaves the point out: y_range=0..1." in said


@pytest.mark.parametrize("cites, limits", [
    (f"{OLD} and then {NEW}", "x_range=2024..2025&y_range=0..2"), (OLD, "x_range=2024-01..2024-01"), (NEW, "y_range=..1.64&y2_range=4.3..5"),
    ("[2.85 pct](cb:chart/slope#slope/2025-12-01)", "x_range=2025-12-01.."), ("[the chart](cb:chart/slope)", "y_range=0..1"),
])
def test_a_point_within_the_limits_is_passed_over(tmp_path, cites, limits):
    done = CliRunner().invoke(main, ["run", "--check", "--allow-untracked", "--project-dir", str(_claim(tmp_path, cites, limits))])
    assert "leaves the point out" not in done.output


# --- units -------------------------------------------------------------------------------------------

WITHOUT = PROJECT.replace('series.dgs10 = { name = "10-year", unit = "pct" }', 'series.dgs10 = { name = "10-year" }').replace('series.dgs2 = { name = "2-year", unit = "pct" }', 'series.dgs2 = { name = "2-year" }')


@pytest.mark.parametrize("project, asked", [(PROJECT, {"drawn"}), (WITHOUT, {"drawn", "slope"})])
def test_units_is_recommended_only_where_a_line_has_no_unit(tmp_path, project, asked):
    """Its axes say the units of its lines: `units` would say them again."""
    folder = _project(tmp_path, project=project.replace('y.slope = "dgs10 - dgs2"', 'y.slope = "dgs10 - dgs2"' if project is PROJECT else 'y.slope = { formula = "dgs10 - dgs2" }'))
    rows = {row.identifier: row.missing_fields.split(", ") for row in build_diagnostics(load_manifest(folder), lists=("recommended",)) if row.object_type == "chart"}
    assert {name for name, missing in rows.items() if "units" in missing} == asked
    assert all("frequency" in missing for missing in rows.values())
    said = _check(folder)
    assert ("units" in next(line for line in said.splitlines() if "[charts.slope]" in line)) == ("slope" in asked)


def test_a_catalog_says_the_same_of_a_snapshot():
    words = {"lines": {"a": {"name": "A", "unit": "pct"}}}
    assert "units" in hubs.metadata_present({"kind": "Chart", "name": "C", "drawn_words": words})
    words["lines"]["b"] = {"name": "B", "unit": None}
    assert "units" not in hubs.metadata_present({"kind": "Chart", "name": "C", "drawn_words": words})
