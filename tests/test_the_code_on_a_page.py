"""What an asset's page says of the code that makes it, and when a path there is a link (:func:`chartbook.code.shown`).

tests/test_charts_of_text_on_every_site_in_a_browser.py reads it on the pages of each writer.
"""

from __future__ import annotations

import pytest

from chartbook import code

AT = "a" * 40
FILES = {name: "sha256:1" for name in ("src/pull.py", "src/sql/a.sql", "src/a b#?%.py", "fit.py")}
ON_GITHUB = "https://github.com/acme/rates"


def _shown(said, *, project=None, repo=ON_GITHUB, files=FILES, kind="Dataframe", stored=True, **snapshot):
    taken = {"commit": AT, "made_at": "2027-01-01T00:00:00Z", **snapshot}
    of_it = {"location": {"kind": "store"}, "snapshots": [taken]} if stored else {"location": {"kind": "path"}, "from_snapshot": taken}
    pipeline = {"repo_url": repo, "code_files": files, **of_it, **({"code": project} if project else {})}
    record = {"kind": kind, "stored": {"code": said}} if stored else {"kind": kind, "code": said}
    return {one["path"]: one.get("href") for one in code.shown(record, pipeline)}


@pytest.mark.parametrize("stored", [True, False])
@pytest.mark.parametrize(
    ("said", "path", "leads_to"),
    [
        ("./src/pull.py", "src/pull.py", "blob/{at}/src/pull.py"),
        ("src", "src", "tree/{at}/src"),
        ("src/", "src", "tree/{at}/src"),
        ("src/**/*.sql", "src/**/*.sql", "tree/{at}/src"),
        ("src/sql/a*.sql", "src/sql/a*.sql", "tree/{at}/src/sql"),
        ("*.py", "*.py", "tree/{at}"),
        ("src/a b#?%.py", "src/a b#?%.py", "blob/{at}/src/a%20b%23%3F%25.py"),
    ],
)
def test_a_path_leads_to_the_file_and_a_pattern_to_the_nearest_folder_at_the_commit(stored, said, path, leads_to):
    assert _shown(said, stored=stored) == {path: f"{ON_GITHUB}/{leads_to.format(at=AT)}"}


def test_the_projects_own_code_is_of_each_asset_and_a_pipeline_may_be_in_a_folder_of_its_repository():
    assert _shown(["fit.py"], project="src/pull.py", subdirectory="pipelines/rates") == {
        "fit.py": f"{ON_GITHUB}/blob/{AT}/pipelines/rates/fit.py",
        "src/pull.py": f"{ON_GITHUB}/blob/{AT}/pipelines/rates/src/pull.py",
    }
    assert _shown(["*.py"], subdirectory="pipelines/rates") == {"*.py": f"{ON_GITHUB}/tree/{AT}/pipelines/rates"}
    assert _shown([], project="fit.py", kind="Note") == {}


@pytest.mark.parametrize(
    "but",
    [
        {"repo": None}, {"repo": "TBD"}, {"repo": "/Users/ana/rates"}, {"repo": "https://gitlab.com/acme/rates"}, {"repo": "https://github.com.evil.org/acme/rates"},
        {"repo": "https://github.com/acme/rates/tree/main/x"}, {"repo": "javascript:alert(1)//github.com/acme/rates"},
        {"files": {}}, {"files": None}, {"files": {"src/other.py": "sha256:1"}}, {"commit": "main"}, {"commit": None},
    ],
)
def test_it_is_text_where_the_file_at_that_commit_is_not_known_to_be_on_github(but):
    assert _shown("src/pull.py", **but) == {"src/pull.py": None}


@pytest.mark.parametrize("repo", [f"{ON_GITHUB}.git", f"{ON_GITHUB}/"])
def test_the_address_of_a_repository_is_read_as_git_and_a_person_write_it(repo):
    assert _shown("fit.py", repo=repo) == {"fit.py": f"{ON_GITHUB}/blob/{AT}/fit.py"}


@pytest.mark.parametrize("said", ["/Users/ana/private/pull.py", "../other/pull.py", "C:\\x.py", ".git/config", "", 3, None, {"a": "b"}, ["../x.py", 4]])
def test_a_path_outside_of_the_project_is_not_shown(said):
    assert _shown(said, files={"../other/pull.py": "sha256:1", **FILES}) == {}


def test_a_page_made_from_an_earlier_snapshot_than_the_list_of_files_has_the_text_alone():
    pipeline = {"location": {"kind": "store"}, "snapshots": [{"commit": AT}], "repo_url": ON_GITHUB, "code_files": FILES}
    record = {"kind": "Table", "stored": {"code": "fit.py"}, "shown_from": {"commit": "b" * 40}}
    assert code.shown(record, pipeline) == [{"path": "fit.py"}]
