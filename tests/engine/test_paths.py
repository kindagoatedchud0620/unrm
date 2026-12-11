from __future__ import annotations

import posixpath

from hypothesis import given
from hypothesis import strategies as st

from unrm.engine.paths import canon, group_key

segment = st.sampled_from(["a", "b", "..", ".", "", "c d", "é", "private", "tmp", "var"])
path = st.lists(segment, max_size=8).map(lambda xs: "/" + "/".join(xs))


@given(path)
def test_canon_idempotent_and_absolute(p: str) -> None:
    c = canon(p)
    assert c is not None and c.startswith("/")
    assert canon(c) == c
    assert ".." not in c.split("/")


@given(st.text(max_size=30), st.text(max_size=30))
def test_canon_never_crashes(p: str, cwd: str) -> None:
    c = canon(p, "/" + cwd)
    if c is not None:
        assert "\x00" not in c and canon(c) == c


def test_aliases_and_relative() -> None:
    assert canon("/private/tmp/x") == "/tmp/x"
    assert canon("/private/var/f/../g") == "/var/g"
    assert canon("/private/etc") == "/etc"
    assert canon("/privateer/x") == "/privateer/x"
    assert canon("./pkg/../rel.py", "/w/p") == "/w/p/rel.py"
    assert canon("../../etc/passwd", "/work/proj") == "/etc/passwd"
    assert canon("//double//slash") == "/double/slash"
    assert canon("rel") is None  # no cwd


def test_rejects_nul_and_surrogates() -> None:
    assert canon("/a/b\x00c") is None
    assert canon("/a/\udcff") is None


def test_windows_keys() -> None:
    assert canon("C:\\Users\\x\\f.txt") == "C:/Users/x/f.txt"
    assert canon("rel.txt", "C:\\Users\\x\\proj") == "C:/Users/x/proj/rel.txt"
    assert canon("\\\\?\\C:\\a\\..\\b") == "C:/b"
    assert group_key("C:/A") == group_key("c:/a")


def test_group_key_is_stable() -> None:
    nfd = "/x/cafe\u0301"
    assert group_key(group_key(nfd)) == group_key(nfd)
    assert posixpath.basename(canon(nfd) or "") == "cafe\u0301"  # display spelling kept
