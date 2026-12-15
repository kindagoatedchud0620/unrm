from __future__ import annotations

from hypothesis import given
from hypothesis import strategies as st

from tests.fixturegen import hunks
from unrm.engine.api import Source
from unrm.engine.records import strip_read_prefixes
from unrm.engine.replay import UNKNOWN, Ev, apply_hunks, apply_ops, partial_text, run, step

line = st.text(alphabet=st.characters(blacklist_characters="\n"), max_size=12)
text = st.lists(line, min_size=1, max_size=20).map("\n".join)


def render(body: str, start: int, arrow: bool) -> str:
    pre = (lambda n: f"{n:>6}→") if arrow else (lambda n: f"{n}\t")
    return "\n".join(pre(start + i) + x for i, x in enumerate(body.split("\n")))


@given(text, st.integers(1, 5000), st.booleans(), st.booleans())
def test_read_prefix_round_trip(body: str, start: int, arrow: bool, reminder: bool) -> None:
    msg = render(body, start, arrow)
    if reminder:
        msg += "\n\n<system-reminder>\nnote\n</system-reminder>\n"
    got = strip_read_prefixes(msg)
    assert got is not None
    first, lines = got
    assert first == start and "\n".join(lines) == body
    assert render("\n".join(lines), first, arrow) == render(body, start, arrow)


def test_read_prefix_rejects_unprefixed_lines() -> None:
    assert strip_read_prefixes("1\tok\nnot numbered") is None
    assert strip_read_prefixes("1\ta\n3\tgap") is None


@given(text, line, line)
def test_edit_matches_str_replace(body: str, old: str, new: str) -> None:
    got, note = apply_ops(body, [(old, new, True)])
    if old and old in body:
        assert got == body.replace(old, new)
    elif old:
        assert got is None and note


@given(text, text)
def test_hunks_round_trip(a: str, b: str) -> None:
    assert apply_hunks(a, hunks(a, b)) == b


def ev(kind: str, path: str | None, data: object = None, **kw: object) -> Ev:
    return Ev(kind, path, kw.pop("source", Source.WRITE), data, **kw)  # type: ignore[arg-type]


def test_edit_on_unknown_and_absent() -> None:
    s, d = step(UNKNOWN, ev("edit", "/f", (None, [("a", "b", False)], None, False)))
    assert s == UNKNOWN and d[0].note
    s, _ = step(("A",), ev("edit", "/f", (None, [("", "new\n", False)], None, False)))
    assert s == ("E", "new\n")


def test_base_mismatch_warns_and_replaces() -> None:
    s, d = step(("E", "x\n"), ev("edit", "/f", ("y\n", [("y", "z", False)], None, False)))
    assert s == ("E", "z\n")
    assert d[0].source is Source.ORIGINAL_FILE and d[0].warnings


def test_hunks_conflict_makes_unknown() -> None:
    bad = hunks("a\n", "c\n")
    s, _ = step(("E", "a\n"), ev("edit", "/f", (None, [("a", "b", False)], bad, False)))
    assert s == UNKNOWN


def test_partial_content_convention() -> None:
    s, _ = step(UNKNOWN, ev("range", "/f", (3, ["c", "d"], 10), source=Source.READ_PARTIAL))
    assert partial_text(s) == "c\nd\n"
    s, _ = step(s, ev("range", "/f", (9, ["i", "j"], 10), source=Source.READ_PARTIAL))
    assert partial_text(s) == "c\nd\ni\nj"  # line 10 is the last; it had no newline
    s, _ = step(UNKNOWN, ev("range", "/f", (2, ["b", ""], 3), source=Source.READ_PARTIAL))
    assert partial_text(s) == "b\n" and sorted(s[1]) == [2]


def test_soft_events_never_create_files() -> None:
    logs = run([ev("unknown", "/x", soft=True), ev("rm_tree", "/y", False)])
    assert logs == {}


def test_rm_tree_and_dir_mv() -> None:
    logs = run(
        [
            ev("full", "/d/a", ("a", None)),
            ev("full", "/d/s/b", ("b", None)),
            ev("full", "/other", ("o", None)),
            ev("mv", None, (["/d"], "/e", None, False), source=Source.BASH_MV),
            ev("rm_tree", "/e/s", True, source=Source.BASH_RM),
        ]
    )
    assert logs["/e/a"].state == ("E", "a")
    assert logs["/d/a"].state == ("A",)
    assert logs["/e/s/b"].state == ("A",)
    assert logs["/other"].state == ("E", "o")
