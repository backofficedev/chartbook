"""What a history says of a model: a snapshot that trained nothing new changed nothing, and one of other data says so.

The snapshot that makes a version writes its index before it is in the store,
so that index does not say what the version was trained on, and the next one
does. A snapshot after a commit of a review alone read "up to date again;
trained on other data", of the same model file and the same data.
"""

import json

import pytest

from chartbook import hubs, indexdiff, snapshot
from chartbook.multi_store import Stores
from chartbook.store import default_store
from tests.test_claims_lock import _commit, _git, _write_toml

TIMES = ["2026-01-01T00:00:00.000000Z", "2026-02-01T00:00:00.000000Z", "2026-03-01T00:00:00.000000Z"]


@pytest.fixture
def history(tmp_path):
    """A model in three snapshots: trained, then a commit that changes only a text file, then trained again on more data."""
    folder = tmp_path.resolve() / "p"
    _write_toml(folder / "chartbook.toml", {
        "project": {"id": "acme/p"},
        "dataframes": {"d": {"path": "./_data/d.csv"}},
        "models": {"m": {"path": "./_models/m.json", "depends_on": ["dataframe/d"]}},
    })
    (folder / ".gitignore").write_text("_data/\n_models/\n", encoding="utf-8", newline="\n")
    (folder / "_data").mkdir()
    (folder / "_models").mkdir()
    _git(folder, "init", "--quiet", "-b", "main")
    for at, (rows, model) in enumerate((("a,1\n", 1), ("a,1\n", 1), ("a,1\nb,2\n", 2))):
        (folder / "_data" / "d.csv").write_text("k,v\n" + rows, encoding="utf-8", newline="\n")
        (folder / "_models" / "m.json").write_text(json.dumps({"fit": model}), encoding="utf-8", newline="\n")
        (folder / "note.txt").write_text(str(at), encoding="utf-8")
        _commit(folder, f"commit {at}")
        snapshot.make(folder, made_at=TIMES[at])
    return folder


class TestTheHistoryOfAModel:
    def test_only_the_snapshot_that_trained_it_on_other_data_says_so(self, history, tmp_path):
        store = default_store()
        folder = tmp_path / "catalog"
        _write_toml(folder / "catalog.toml", {"stores": {"local": {"url": str(store.root)}}})
        made = snapshot.all_snapshots(store)
        records = [{"kind": "Pipeline", "id": "acme/p", "snapshots": [{"commit": t.commit, "made_at": t.made_at} for t in made]}]
        hubs.enrich(records, Stores.configured(folder / "catalog.toml"))
        newest, middle, first = next(r for r in records if r["kind"] == "Model")["snapshots"]
        assert middle["changed"] is False and not middle.get("words")
        assert newest["words"] == "new version; trained on other data"
        listed = {s["made_at"]: s for s in records[0]["snapshots"]}
        assert listed[TIMES[1]]["changes"] == 0
        assert listed[TIMES[2]]["changes"] == 2  # the data and the model


class TestTwoIndexes:
    TRAINED = {"trained_with": {"d": "sha256:1"}, "inputs_now": {"d": "sha256:1"}, "stale_inputs": []}

    @staticmethod
    def _words(before, after, **how):
        record = {"kind": "Model", "id": "acme/p:model/m", "content_hash": "sha256:" + "a" * 64}
        return [c.words for c in indexdiff.diff({"records": [{**record, **before}]}, {"records": [{**record, **after}]}, **how).changed]

    @pytest.mark.parametrize("how", [{}, {"snapshots": True}])
    def test_one_that_does_not_say_is_no_change(self, how):
        assert self._words({}, self.TRAINED, **how) == [] and self._words(self.TRAINED, {}, **how) == []

    def test_what_both_say_is_compared(self):
        moved = {"trained_with": {"d": "sha256:1"}, "inputs_now": {"d": "sha256:2"}, "stale_inputs": ["d"]}
        assert self._words(self.TRAINED, moved) == [["out of date"]]
        assert self._words(moved, self.TRAINED) == [["up to date again"]]
        assert self._words({}, moved) == [["out of date"]]
