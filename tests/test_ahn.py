from zeeland.ingest import ahn


def test_rd_bounds_are_tile_aligned_and_cover_vlissingen() -> None:
    xmin, ymin, xmax, ymax = ahn.rd_bounds()
    for v in (xmin, ymin, xmax, ymax):
        assert v % ahn.TILE == 0 or v in ahn.COVERAGE_EXTENT
    assert xmin <= 30000 < xmax and ymin <= 385000 < ymax  # Vlissingen in RD


def test_tiles_count_matches_bounds() -> None:
    xmin, ymin, xmax, ymax = ahn.rd_bounds()
    n = len(range(xmin, xmax, ahn.TILE)) * len(range(ymin, ymax, ahn.TILE))
    assert len(ahn.tiles()) == n
