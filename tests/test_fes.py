import pytest

from zeeland.ingest import fes


def test_requires_credentials_before_connecting(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("AVISO_USER", raising=False)
    monkeypatch.delenv("AVISO_PASSWORD", raising=False)

    def no_connect(*args, **kwargs):
        raise AssertionError("must not connect without credentials")

    monkeypatch.setattr(fes.asyncssh, "connect", no_connect)
    with pytest.raises(RuntimeError, match="AVISO_USER"):
        fes.ingest("fes2014", list_only=True)


def test_both_versions_have_folder_and_citation() -> None:
    assert set(fes.FOLDERS) == set(fes.CITATIONS) == {"fes2014", "fes2022"}
