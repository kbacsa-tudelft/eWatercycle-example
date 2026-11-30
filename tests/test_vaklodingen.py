from zeeland.ingest import vaklodingen


def test_overlaps_domain_in_rd() -> None:
    # Vlissingen ~ (30000, 385000) RD is inside; Groningen ~ (233000, 582000) is not.
    assert vaklodingen.overlaps((25000, 35000), (380000, 390000))
    assert not vaklodingen.overlaps((230000, 240000), (580000, 590000))
