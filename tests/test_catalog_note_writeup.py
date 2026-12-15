from types import SimpleNamespace

from chartbook import hubs


def test_catalog_note_write_up_reads_stored_asset_text(tmp_path):
    note_file = tmp_path / "part1_real_economy.md"
    note_body = "# Part 01: The Real Economy\n\nTrend growth is [2.7%](cb:real_economy:claim/gdp_trend#trend_10y).\n"
    note_file.write_text(note_body, encoding="utf-8", newline="\n")

    class _FakeFiles:
        def by_relative(self):
            return {"notes/part1_real_economy.md": note_file}

    class _FakeStore:
        def files(self, content_hash, pipeline, snapshot=None):
            assert content_hash == "sha256:note123"
            assert pipeline == "backofficedev/midterm_report"
            return _FakeFiles()

    taken = SimpleNamespace(
        pipeline="backofficedev/midterm_report",
        commit="a" * 40,
        made_at="2026-12-14T20:00:00Z",
        documents=None,
    )
    record = {
        "kind": "Note",
        "id": "backofficedev/midterm_report:note/part1_real_economy",
        "content_hash": "sha256:note123",
        "location": {"kind": "file", "path": "./notes/part1_real_economy.md"},
    }
    assert hubs._write_up(record, taken, _FakeStore()) == note_body
