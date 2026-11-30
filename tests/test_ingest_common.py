from pathlib import Path

import pytest

from zeeland.ingest import common


def test_is_current_tracks_checksum(tmp_path: Path) -> None:
    f = tmp_path / "a.txt"
    assert not common.is_current(f)
    f.write_text("x")
    assert not common.is_current(f)  # exists but never recorded
    common.record(f)
    assert common.is_current(f)
    f.write_text("changed")
    assert not common.is_current(f)


def test_require_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ZT_A", "1")
    monkeypatch.delenv("ZT_B", raising=False)
    assert common.require_env("ZT_A") == {"ZT_A": "1"}
    with pytest.raises(RuntimeError, match="ZT_B"):
        common.require_env("ZT_A", "ZT_B")
