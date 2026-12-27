"""A dataset's Hive keys come from each file's path inside it, never from where the store keeps the file.

A store that keeps each file once, by its bytes, as a folder store of
ChartBook 0.5 and a bucket do: a partition's file can sit at another
partition's path (two partitions of the same bytes, as polars writes them
when it drops the key's column), and an S3 store's copy here is named by its
hash. Found reviewing 0.5.0 (2026-11-01): reads then took 2023 for 2024, or
no key at all. A folder store of this version writes each file at its own
path; one of 0.5 is laid out here by hand (``tests/store_of_0_5.py``).
"""

from pathlib import Path

import polars as pl
import pytest
import tomli_w

from chartbook import config, data, lock, snapshot
from chartbook import store as store_module
from chartbook.store import FolderStore
from tests.fixtures import commit_pipeline
from tests.store_of_0_5 import laid_out_as_0_5


def _partition(folder: Path, year: int, values: list, fmt: str = "parquet") -> None:
    part = folder / "_data" / "articles" / f"year={year}"
    part.mkdir(parents=True, exist_ok=True)
    frame = pl.DataFrame({"n": values})
    if fmt == "parquet":
        frame.write_parquet(part / "part-0.parquet")
    else:
        frame.write_ipc(part / "part-0.arrow")


def _pipelines(work: Path, fmt: str = "parquet", news_id: str = "news", dependency: dict = None) -> tuple:
    news, reader = work / "news", work / "reader"
    news.mkdir()
    reader.mkdir()
    entry = {"path": "./_data/articles", "docs": "Articles by year."}
    if fmt == "ipc":
        entry["format"] = "ipc"
    (news / "chartbook.toml").write_text(
        tomli_w.dumps({"project": {"id": news_id}, "dataframes": {"articles": entry}}), encoding="utf-8", newline="\n"
    )
    (reader / "chartbook.toml").write_text(
        tomli_w.dumps({"project": {"id": "reader"}, "dependencies": dependency or {"acme/news": {"path": "../news"}}}),
        encoding="utf-8", newline="\n",
    )
    return news, reader


def _years(reader: Path) -> tuple:
    loaded = data.load("news:articles", project_dir=reader).collect()
    counted = data.sql(
        "select year, count(*) as rows from {news:articles} group by year order by year", project_dir=reader
    ).collect()
    return sorted(loaded["year"].to_list()), dict(zip(counted["year"].to_list(), counted["rows"].to_list()))


class TestOnAFolderStore:
    @pytest.fixture
    def store(self, tmp_path, monkeypatch):
        monkeypatch.setenv(config.STORE_ENV_VAR, str(tmp_path.resolve() / "store"))
        monkeypatch.setenv(config.CACHE_ENV_VAR, str(tmp_path.resolve() / "cache"))
        return FolderStore(tmp_path.resolve() / "store")

    @pytest.mark.parametrize("across", [False, True], ids=["one snapshot", "two snapshots"])
    def test_two_partitions_of_the_same_bytes_keep_their_own_keys(self, tmp_path, store, across):
        """In a store of ChartBook 0.5, which kept the two as one file."""
        news, reader = _pipelines(tmp_path.resolve())
        _partition(news, 2023, [1, 2])
        commit_pipeline(news)
        if across:
            snapshot.make(news, store=store)
        _partition(news, 2024, [1, 2])  # the same bytes as 2023's file: kept once by 0.5
        snapshot.make(news, store=store)
        assert lock.pin(reader, laid_out_as_0_5(store.root)).problems == []
        files = data.files("news:articles", project_dir=reader)
        assert len(files) == 2 and len(set(files)) == 1  # one file, at 2023's path, for both
        assert _years(reader) == ([2023, 2023, 2024, 2024], {2023: 2, 2024: 2})

    @pytest.mark.parametrize("across", [False, True], ids=["one snapshot", "two snapshots"])
    def test_two_partitions_of_the_same_bytes_are_two_files_in_a_store_of_this_version(self, tmp_path, store, across):
        news, reader = _pipelines(tmp_path.resolve())
        _partition(news, 2023, [1, 2])
        commit_pipeline(news)
        if across:
            snapshot.make(news, store=store)
        _partition(news, 2024, [1, 2])  # the same bytes as 2023's file, and a file of its own all the same
        # Complete: it is a complete snapshot's folder that holds each file at its own path (an increment is below)
        snapshot.make(news, store=store, complete=True)
        assert lock.pin(reader, store).problems == []
        files = data.files("news:articles", project_dir=reader)
        assert [file.parent.name for file in files] == ["year=2023", "year=2024"] and len({file.parents[3] for file in files}) == 1
        assert _years(reader) == ([2023, 2023, 2024, 2024], {2023: 2, 2024: 2})

    def test_in_a_snapshot_kept_as_an_increment_the_two_are_one_file_and_keep_their_own_keys(self, tmp_path, store):
        """The snapshot it builds on has 2023's file, and 2024's is the same bytes: kept there once, under 2023's name."""
        news, reader = _pipelines(tmp_path.resolve())
        _partition(news, 2023, [1, 2])
        commit_pipeline(news)
        first = snapshot.make(news, store=store)
        _partition(news, 2024, [1, 2])
        second = snapshot.make(news, store=store)
        assert second.kept.increment and second.kept.builds_on == first.kept.folder.name
        assert lock.pin(reader, store).problems == []
        files = data.files("news:articles", project_dir=reader)
        assert len(files) == 2 and {file.parent.name for file in files} == {"year=2023"}
        assert {file.parents[3] for file in files} == {first.kept.folder}
        assert _years(reader) == ([2023, 2023, 2024, 2024], {2023: 2, 2024: 2})

    def test_the_rows_come_partition_by_partition(self, tmp_path, store):
        """As before the two were one file. They came a row of each in turn, in an order that changed from run to run."""
        news, reader = _pipelines(tmp_path.resolve())
        _partition(news, 2022, [5])
        for year in (2023, 2024, 2025):
            _partition(news, year, list(range(50)))
        commit_pipeline(news)
        snapshot.make(news, store=store)
        assert lock.pin(reader, laid_out_as_0_5(store.root)).problems == []
        assert len(set(data.files("news:articles", project_dir=reader))) == 2
        expected = [(2022, 5), *((year, n) for year in (2023, 2024, 2025) for n in range(50))]
        for _ in range(5):
            assert data.load("news:articles", project_dir=reader).select("year", "n").collect().rows() == expected

    def test_a_dataset_whose_files_sit_at_their_own_paths_is_read_as_before(self, tmp_path, store):
        news, reader = _pipelines(tmp_path.resolve())
        _partition(news, 2023, [1, 2])
        commit_pipeline(news)
        snapshot.make(news, store=store)
        _partition(news, 2024, [3])
        snapshot.make(news, store=store)
        assert lock.pin(reader, store).problems == []
        assert _years(reader) == ([2023, 2023, 2024], {2023: 2, 2024: 1})


class TestOnAnS3Store:
    pytest.importorskip("moto")

    @pytest.fixture
    def client(self, monkeypatch):
        from tests.mocked_s3 import mocked_s3

        with mocked_s3(monkeypatch) as client:
            yield client

    @pytest.mark.parametrize("fmt", ["parquet", "ipc"])
    def test_the_keys_are_read_on_another_machine(self, tmp_path, client, monkeypatch, fmt):
        from tests.mocked_s3 import URL
        from tests.test_model_versions import _commit, _git

        work = tmp_path.resolve()
        news, reader = _pipelines(work, fmt, news_id="acme/news", dependency={"news": {"path": "../news"}})
        _partition(news, 2023, [1, 2], fmt)
        _partition(news, 2024, [3], fmt)
        _partition(news, 2025, [1, 2], fmt)  # 2023's bytes
        _git(work, "init", "--quiet", "-b", "main")
        (work / ".gitignore").write_text("_data/\nchartbook.lock\n", encoding="utf-8", newline="\n")
        _commit(work)
        store_module._plugin_store_class.cache_clear()
        monkeypatch.setenv(config.STORE_ENV_VAR, URL)
        monkeypatch.setenv(config.CACHE_ENV_VAR, str(work / "machine-a"))
        snapshot.make(news)
        assert {e.status for e in lock.pin(reader).events if e.asset} == {"pinned"}
        monkeypatch.setenv(config.CACHE_ENV_VAR, str(work / "machine-b"))
        assert _years(reader) == ([2023, 2023, 2024, 2025, 2025], {2023: 2, 2024: 1, 2025: 2})
