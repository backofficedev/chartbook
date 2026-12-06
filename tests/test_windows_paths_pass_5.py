"""Windows path bugs found by the fifth overnight pass (2026-12-05).

- A network folder with an ``@`` in it (``\\\\nas\\share\\me@corp.com\\store``, WebDAV's
  ``\\\\host@SSL\\DavWWWRoot``) was printed with all up to the ``@`` taken out, as if it were a password.
- ``file://///server/share/store``, as Explorer writes a network folder, was read as ``///server/...``.
"""

import os

import pytest

from chartbook import config
from chartbook.config import shown_store_url, without_credentials


@pytest.mark.parametrize(
    "path",
    [
        r"\\nas\share\me@corp.com\store",
        r"\\fileserver@SSL\DavWWWRoot\sites\team\store",
        r"\\nas@8080\share\store",
        "//nas/share/me@corp.com/store",
        "/Users/me/My Drive (me@gmail.com)/store",
    ],
)
def test_a_folder_with_an_at_sign_is_shown_as_it_is(path):
    assert shown_store_url(path) == path
    said = f"[WinError 5] Access is denied: '{path}\\_chartbook'"
    assert without_credentials(said) == said


@pytest.mark.parametrize(
    "path, shown",
    [
        (r"\\user:secret@host\share", r"\\host\share"),
        ("//user:secret@host/share", "//host/share"),
        ("s3://AKIA:se/cr@bucket/p", "s3://bucket/p"),
        ("https://token@github.com/x", "https://github.com/x"),
    ],
)
def test_a_password_is_still_taken_out(path, shown):
    assert shown_store_url(path) == shown
    assert without_credentials(f"cannot reach {path}: refused") == f"cannot reach {shown}: refused"


def test_explorers_file_url_of_a_network_folder_is_the_share(monkeypatch):
    monkeypatch.setattr(os, "name", "nt")
    assert config._folder_text("file://///server/share/store") == "//server/share/store"
    assert config._folder_text("file:////server/share/store") == "//server/share/store"
    assert config._folder_text("file:///C:/x") == "C:/x"


@pytest.mark.parametrize(
    "said, shown",
    [
        # Review: a percent-encoded `:`, a `://` with no scheme before it, and a user name with no password
        ("//user%3Apw@host/s", "//host/s"),
        ("//user%3apw@host/s", "//host/s"),
        ("://user:pw@host", "://host"),
        ("1://u:pw@h", "1://h"),
        ("//tok@host/share", "//host/share"),
        (r"\\tok@host\s", r"\\host\s"),
        ("//tok@host:445/share", "//host:445/share"),
        (r"\\fs@SSL@443\DavWWWRoot", r"\\fs@SSL@443\DavWWWRoot"),
    ],
)
def test_what_the_review_found_is_hidden(said, shown):
    assert without_credentials(said) == shown
    if not said.startswith(":") and not said[0].isdigit():
        assert shown_store_url(said) == shown


def test_file_urls_of_many_slashes_are_left_to_the_system_off_windows(monkeypatch):
    monkeypatch.setattr(os, "name", "posix")
    assert config._folder_text("file://///srv/store") == "///srv/store"
