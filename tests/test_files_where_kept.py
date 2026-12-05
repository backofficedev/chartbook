"""A version of a dataset whose files a store keeps in several snapshot folders is read where they are.

A store of ChartBook 0.5 keeps each file once, usually in the first snapshot that had it, so a
dataset that grew by a year between two snapshots has its files in two
folders. Nothing gathers them into one folder on this machine: readers
take the list of files (``docs_src/design/plan-data-reads.md``). This ChartBook writes every snapshot
complete, and reads a store of 0.5 as it is: the store here is laid out as 0.5 left it
(``tests/store_of_0_5.py``).
"""

import os
import stat
import sys
from pathlib import Path

import polars as pl
import pytest
import tomli_w
from click.testing import CliRunner

from chartbook import assets, config, data, lock, snapshot
from chartbook.cli import main
from chartbook.errors import NoSinglePathError
from chartbook.store import FolderStore
from tests.fixtures import commit_pipeline
from tests.store_of_0_5 import laid_out_as_0_5


@pytest.fixture
def work(tmp_path):
    return tmp_path.resolve()


@pytest.fixture
def store(work, monkeypatch):
    monkeypatch.setenv(config.STORE_ENV_VAR, str(work / "store"))
    return FolderStore(work / "store")


@pytest.fixture
def cache(work, monkeypatch):
    monkeypatch.setenv(config.CACHE_ENV_VAR, str(work / "cache"))
    return work / "cache"


def _write_year(folder: Path, year: int, values: list) -> None:
    part = folder / "_data" / "articles" / f"year={year}"
    part.mkdir(parents=True, exist_ok=True)
    pl.DataFrame({"n": values}).write_parquet(part / "part-0.parquet")
    # And a folder of TSV files, one a year, told apart from CSV by their names
    log = folder / "_data" / "log"
    log.mkdir(parents=True, exist_ok=True)
    (log / f"part-{year}.tsv").write_text("n\tm\n" + "".join(f"{n}\t{n * 10}\n" for n in values), encoding="utf-8", newline="\n")


@pytest.fixture
def grown(work, store, cache):
    """An upstream whose Hive dataset grew by a year between two snapshots, in a store of 0.5, and a downstream pinned to the second."""
    news = work / "news"
    news.mkdir()
    (news / "chartbook.toml").write_text(
        tomli_w.dumps({
            "project": {"id": "news"},
            "dataframes": {
                "articles": {"path": "./_data/articles", "docs": "d"},
                "log": {"path": "./_data/log", "format": "csv", "docs": "d"},
            },
        }),
        encoding="utf-8", newline="\n",
    )
    _write_year(news, 2023, [1, 2])
    commit_pipeline(news)
    snapshot.make(news, store=store)
    _write_year(news, 2024, [3])
    snapshot.make(news, store=store)
    # As ChartBook 0.5 left it: each file once, so the second snapshot's first year is in the first one's folder
    old = laid_out_as_0_5(store.root)
    first, second = sorted(snapshot.all_snapshots(old), key=lambda taken: taken.made_at)
    assert second.path != first.path
    forecast = work / "forecast"
    forecast.mkdir()
    (forecast / "chartbook.toml").write_text(
        tomli_w.dumps({"project": {"id": "forecast"}, "dependencies": {"acme/news": {"path": "../news"}}}),
        encoding="utf-8", newline="\n",
    )
    assert lock.pin(forecast, old).problems == []
    return news, forecast, first, second


@pytest.fixture
def old(grown, store):
    """The store of ``grown``, opened again now that it is laid out as ChartBook 0.5 left it."""
    return FolderStore(store.root)


def _snapshot_folder(taken) -> Path:
    return Path(taken.path).parent.parent


class TestADatasetSpreadOverTwoSnapshots:
    def test_the_store_keeps_the_first_year_in_the_first_snapshots_folder(self, grown, old):
        news, forecast, first, second = grown
        kept = old.files(second.assets["articles"]["content_hash"])
        assert [f.relative for f in kept.files] == ["year=2023/part-0.parquet", "year=2024/part-0.parquet"]
        assert kept.files[0].location == _snapshot_folder(first) / "_data" / "articles" / "year=2023" / "part-0.parquet"
        assert kept.files[1].location == _snapshot_folder(second) / "_data" / "articles" / "year=2024" / "part-0.parquet"
        assert kept.home == _snapshot_folder(second) / "_data" / "articles" and not kept.in_place()
        assert not (_snapshot_folder(second) / "_data" / "articles" / "year=2023").exists()  # kept once

    def test_load_reads_both_years_with_the_hive_key(self, grown):
        news, forecast, first, second = grown
        frame = data.load("news:articles", project_dir=forecast).collect()
        assert sorted(zip(frame["year"].to_list(), frame["n"].to_list())) == [(2023, 1), (2023, 2), (2024, 3)]
        eager = data.load("news:articles", format="polars_eager", project_dir=forecast)
        assert eager.shape == (3, 2)
        pandas = data.load("news:articles", format="pandas", project_dir=forecast)
        assert sorted(pandas["n"].tolist()) == [1, 2, 3] and "year" in pandas.columns

    def test_pandas_gives_the_hive_key_as_a_category_as_it_does_for_a_folder_in_one_place(self, grown):
        """Found in a hunt: the key came back as int64 here, and as a category from the pipeline's own folder."""
        import pandas as pd

        news, forecast, first, second = grown
        pinned = data.load("news:articles", format="pandas", project_dir=forecast)
        own = data.load("articles", format="pandas", project_dir=news)
        assert isinstance(own["year"].dtype, pd.CategoricalDtype)
        assert isinstance(pinned["year"].dtype, pd.CategoricalDtype)
        assert sorted(pinned["year"].cat.categories) == [2023, 2024]
        assert sorted(zip(pinned["year"].astype(int), pinned["n"])) == [(2023, 1), (2023, 2), (2024, 3)]

    def test_a_year_with_a_column_the_first_has_not_is_refused_by_every_read(self, work, store, cache):
        """Found in a hunt: a dataset that gained a column in its second snapshot, kept as an increment,
        raised polars' own error when collected, with advice of a scan option ChartBook takes none of,
        and data.sql read it without the new column. Each read now refuses it, naming the two files by
        their paths inside the dataset, wherever the store keeps them."""
        news = work / "news"
        news.mkdir()
        (news / "chartbook.toml").write_text(
            tomli_w.dumps({"project": {"id": "news"}, "dataframes": {"articles": {"path": "./_data/articles", "docs": "d"}}}),
            encoding="utf-8", newline="\n",
        )
        _write_year(news, 2023, [1, 2])
        commit_pipeline(news)
        snapshot.make(news, store=store)
        part = news / "_data" / "articles" / "year=2024"
        part.mkdir()
        pl.DataFrame({"n": [3], "source": ["wire"]}).write_parquet(part / "part-0.parquet")
        snapshot.make(news, store=store)
        reader = work / "reader"
        reader.mkdir()
        (reader / "chartbook.toml").write_text(
            tomli_w.dumps({"project": {"id": "reader"}, "dependencies": {"acme/news": {"path": "../news"}}}),
            encoding="utf-8", newline="\n",
        )
        assert lock.pin(reader, store).problems == []
        try:
            pl.scan_parquet(sorted(str(f) for f in (news / "_data" / "articles").rglob("*.parquet"))).collect()
        except pl.exceptions.PolarsError:
            pass
        else:
            pytest.skip(f"polars {pl.__version__} reads these files as one table")
        from chartbook.errors import UnreadableTableError

        for read in (
            lambda: data.load("news:articles", project_dir=reader),
            lambda: data.load("news:articles", format="pandas", project_dir=reader),
            lambda: data.sql("select * from {news:articles}", project_dir=reader),
        ):
            with pytest.raises(UnreadableTableError) as error:
                read()
            assert (
                "its files are not read as one table. A table's columns are those of its first file, "
                "year=2023/part-0.parquet, and the reader refuses year=2024/part-0.parquet beside it ("
            ) in str(error.value)

    def test_sql_reads_both_years_with_the_hive_key(self, grown):
        news, forecast, first, second = grown
        counted = data.sql(
            "select year, count(*) as n from {news:articles} group by year order by year", project_dir=forecast
        ).collect()
        assert counted["year"].to_list() == [2023, 2024] and counted["n"].to_list() == [2, 1]
        assert data.ref("news:articles", project_dir=forecast).startswith("read_parquet([")

    def test_a_folder_of_tsv_files_is_read_as_tsv_wherever_each_is_kept(self, grown, old):
        news, forecast, first, second = grown
        kept = old.files(second.assets["log"]["content_hash"])
        assert [f.relative for f in kept.files] == ["part-2023.tsv", "part-2024.tsv"] and not kept.in_place()
        frame = data.load("news:log", project_dir=forecast).collect()
        assert frame.columns == ["n", "m"] and sorted(frame["m"].to_list()) == [10, 20, 30]
        counted = data.sql("select count(*) as n from {news:log}", project_dir=forecast).collect()
        assert counted["n"].to_list() == [3]

    def test_get_data_path_has_no_one_folder_to_give_either(self, grown):
        news, forecast, first, second = grown
        with pytest.raises(NoSinglePathError, match="'news:articles' is a dataset of 2 files, kept in 2 places"):
            data.get_data_path("news", "articles", project_dir=forecast)

    def test_the_glimpses_report_reads_every_file(self, grown):
        from chartbook.create_data_glimpses import get_dataset_report
        from chartbook.resolve import resolve

        news, forecast, first, second = grown
        location = resolve("news:articles", start_dirs=[forecast])
        report = get_dataset_report(location.path, files=location.files, listed=location.listed, inside=location.inside)
        assert "error" not in report, report
        assert report["n_rows"] == 3 and report["file_type"] == "PARQUET"
        assert report["file_size_bytes"] == sum(Path(where).stat().st_size for where in location.inside.values())

    def test_files_lists_each_where_it_is_kept(self, grown, old):
        news, forecast, first, second = grown
        found = data.files("news:articles", project_dir=forecast)
        assert found == [f.location for f in old.files(second.assets["articles"]["content_hash"]).files]
        assert {p.parents[3] for p in found} == {_snapshot_folder(first), _snapshot_folder(second)}
        assert assets.files("news:articles", project_dir=forecast) == found
        table = assets.index("news:articles", project_dir=forecast).collect()
        assert table["path"].to_list() == [str(p) for p in found] and table["year"].to_list() == ["2023", "2024"]

    def test_path_has_no_one_folder_to_give(self, grown, monkeypatch):
        news, forecast, first, second = grown
        with pytest.raises(NoSinglePathError, match="is a dataset of 2 files, kept in 2 places in the store, so there is no one folder") as e:
            data.path("news:articles", project_dir=forecast)
        assert "data.load('news:articles')" in str(e.value) and "data.files('news:articles')" in str(e.value)
        with pytest.raises(NoSinglePathError):
            assets.path("news:articles", project_dir=forecast)
        # The pipeline's own folder is a path, as before: it is where the files are written
        assert data.path("articles", project_dir=news) == news / "_data" / "articles"
        monkeypatch.chdir(forecast)
        result = CliRunner().invoke(main, ["path", "news:articles"])
        assert result.exit_code == 1 and "chartbook path news:articles --files" in result.output
        result = CliRunner().invoke(main, ["path", "news:articles", "--files"])
        assert result.exit_code == 0, result.output
        assert result.stdout.splitlines() == [str(p) for p in data.files("news:articles", project_dir=forecast)]

    def test_nothing_is_written_to_the_cache(self, grown, cache):
        news, forecast, first, second = grown
        data.load("news:articles", project_dir=forecast).collect()
        data.sql("select count(*) from {news:articles}", project_dir=forecast).collect()
        data.files("news:articles", project_dir=forecast)
        assert not (cache / "views").exists()
        written = [p for p in cache.rglob("*") if p.is_file()] if cache.exists() else []
        assert not any(p.suffix == ".parquet" for p in written), written

    def test_a_version_is_laid_out_from_both_folders(self, grown, old, work):
        news, forecast, first, second = grown
        laid = snapshot.materialize(second, work / "laid", old)
        assert (work / "laid" / "_data" / "articles" / "year=2023" / "part-0.parquet").read_bytes() == (
            _snapshot_folder(first) / "_data" / "articles" / "year=2023" / "part-0.parquet"
        ).read_bytes()
        assert (work / "laid" / "_data" / "articles" / "year=2024" / "part-0.parquet").is_file()
        assert laid.left_out == []

    def test_restore_puts_both_years_back(self, grown, old):
        import shutil

        news, forecast, first, second = grown
        shutil.rmtree(news / "_data" / "articles")
        report = snapshot.restore(news, ["articles"], old)
        assert [name for name, *_ in report.put_back] == ["articles"] and report.left == []
        assert pl.read_parquet(news / "_data" / "articles", hive_partitioning=True).shape == (3, 2)

    def test_copying_to_another_store_carries_every_file(self, grown, old, work):
        from chartbook.transfer import copy_snapshot

        news, forecast, first, second = grown
        target = FolderStore(work / "other")
        copy_snapshot(second, old, target)
        content_hash = second.assets["articles"]["content_hash"]
        assert {f.relative: f.location.read_bytes() for f in target.files(content_hash).files} == {
            f.relative: f.location.read_bytes() for f in old.files(content_hash).files
        }
        assert target.verify() == []


class TestAFileKeptUnderItsHash:
    """A bucket's cache keeps a file under its hash, with no ending: what its name tells is told by its path inside the asset."""

    def test_a_tsv_is_read_with_tabs(self, tmp_path):
        from chartbook import formats
        from chartbook.resolve import FileLocation

        kept = tmp_path / "files" / "ab" / "cdef0123"
        kept.parent.mkdir(parents=True)
        kept.write_text("n\tm\n1\t10\n", encoding="utf-8", newline="\n")
        location = FileLocation(kept, format="csv", inside={"log.tsv": kept})
        assert formats.scan_location(location).collect().columns == ["n", "m"]
        assert "delim = '\t'" in formats.sql(location)
        # Under its own name, as before
        plain = tmp_path / "log.tsv"
        plain.write_text("n\tm\n1\t10\n", encoding="utf-8", newline="\n")
        assert formats.scan(plain).collect().columns == ["n", "m"]


class TestTheOldViewsFolderGoes:
    def test_the_first_command_removes_what_0_4_gathered_and_says_so(self, work, cache, monkeypatch):
        view = cache / "views" / ("0" * 64) / "year=2023"
        view.mkdir(parents=True)
        (view / "part-0.parquet").write_bytes(b"gathered")
        os.chmod(view / "part-0.parquet", stat.S_IRUSR)  # read-only, as a view's files were
        (cache / "hashes").mkdir()
        (cache / "hashes" / "x.json").write_text("{}", encoding="utf-8", newline="\n")
        folder = work / "pipeline"
        folder.mkdir()
        (folder / "chartbook.toml").write_text(tomli_w.dumps({"project": {"id": "p"}, "dataframes": {"x": {"path": "./x.parquet", "docs": "d"}}}), encoding="utf-8", newline="\n")
        result = CliRunner().invoke(main, ["path", "x", "--project-dir", str(folder)])
        assert result.exit_code == 0, result.output
        assert not (cache / "views").exists() and (cache / "hashes" / "x.json").is_file()
        assert "Removed" in result.output and "views" in result.output and "reads files where the store keeps them" in result.output
        # Once: the next command has nothing to say, and a views folder a 0.4 install
        # beside this one gathers again is left to it
        assert (cache / ".views-removed").is_file()
        view.mkdir(parents=True)
        (view / "part-0.parquet").write_bytes(b"gathered again")
        result = CliRunner().invoke(main, ["path", "x", "--project-dir", str(folder)])
        assert "Removed" not in result.output and (view / "part-0.parquet").is_file()


class TestWhatTheFinalReviewFound:
    """Found reviewing 0.5.0 before its release."""

    @pytest.mark.skipif(sys.platform == "win32", reason="Windows takes no `*` in a folder's name")
    def test_sql_of_a_spread_dataset_with_a_star_in_a_key(self, work, store, cache):
        """Polars takes `tag=a*` for no key; the check of it read each file's place in the store, which leads elsewhere."""
        news = work / "news"
        news.mkdir()
        (news / "chartbook.toml").write_text(
            tomli_w.dumps({"project": {"id": "news"}, "dataframes": {"tagged": {"path": "./_data/tagged", "docs": "d"}}}),
            encoding="utf-8", newline="\n",
        )
        for tag, n in (("a*", 1), ("b", 2)):
            part = news / "_data" / "tagged" / f"tag={tag}"
            part.mkdir(parents=True)
            pl.DataFrame({"n": [n]}).write_parquet(part / "part-0.parquet")
            if tag == "a*":
                commit_pipeline(news)
            snapshot.make(news, store=store)
        reader = work / "reader"
        reader.mkdir()
        (reader / "chartbook.toml").write_text(
            tomli_w.dumps({"project": {"id": "reader"}, "dependencies": {"acme/news": {"path": "../news"}}}),
            encoding="utf-8", newline="\n",
        )
        # As 0.5 left it, so that the dataset is spread over the two snapshots' folders
        assert lock.pin(reader, laid_out_as_0_5(store.root)).problems == []
        own = data.sql("select n from {tagged} order by n", project_dir=news).collect()
        theirs = data.sql("select n from {news:tagged} order by n", project_dir=reader).collect()
        assert own["n"].to_list() == theirs["n"].to_list() == [1, 2]

    def test_places_of_copies_kept_by_their_hashes(self):
        """An S3 store's copies sit at checked/ab/<hash>, shallower than a deep Hive path: an IndexError, not the error."""
        from chartbook.resolve import _kept_under

        assert _kept_under("year=2024/m=1/part-0.parquet", "/s/pipelines/n/snap/articles/year=2024/m=1/part-0.parquet") == Path("/s/pipelines/n/snap/articles")
        assert _kept_under("a/b/c/d/e/f/g/part-0.parquet", "/c/ab/abcdef") == Path("/c/ab")
