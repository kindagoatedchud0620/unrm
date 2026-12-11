from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from tests.fixturegen import Tree
from tests.fixtures.build import build


@pytest.fixture
def fixture_tree(tmp_path: Path) -> Callable[..., Tree]:
    """fixture_tree("bash_rm") -> finished Tree; pass `tree.claude` as --claude-dir."""

    def make(name: str, seed: int = 0) -> Tree:
        return build(name, tmp_path / name, seed=seed)

    return make
