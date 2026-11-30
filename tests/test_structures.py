from zeeland.ingest.structures import _normalise, quote_found


def test_quote_found_handles_whitespace_case_and_ellipsis() -> None:
    text = _normalise("De dikte van een pijler\n bedraagt hier   5,50 m bedraagt; verder")
    assert quote_found("de dikte van een pijler … 5,50 m bedraagt", text)
    assert not quote_found("de dikte van een pijler … 6,00 m", text)
