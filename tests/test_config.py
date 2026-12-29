"""Keys from .env, when several sources ask for theirs at the same moment."""

from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

import pytest

from core import config

NAME = "PEOPLE_FINDER_TEST_KEY"


def test_every_source_that_asks_at_once_gets_its_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / ".env").write_text(f"{NAME}=made-up\n", encoding="utf-8")
    monkeypatch.setattr(config, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(config, "_loaded", False)
    monkeypatch.setenv(NAME, "")  # so that the value loaded here is removed again
    monkeypatch.delenv(NAME)
    read = Path.read_text

    def slowly(path: Path, encoding: str | None = None) -> str:
        time.sleep(0.1)
        return read(path, encoding=encoding)

    monkeypatch.setattr(Path, "read_text", slowly)
    together = Barrier(4)

    def ask(_: int) -> str | None:
        together.wait()
        return config.env(NAME)

    with ThreadPoolExecutor(max_workers=4) as pool:
        assert list(pool.map(ask, range(4))) == ["made-up"] * 4
