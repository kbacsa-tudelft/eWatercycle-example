import matplotlib as mpl
import numpy as np
from affine import Affine

from zeeland.analysis.webmap import BED_CMAP, BED_NORM, to_web_png


def test_to_web_png_bounds_and_transparency(tmp_path):
    # 4 x 4 cells of 1 km near Vlissingen in RD New; one NaN cell must be transparent
    data = np.arange(16, dtype="float32").reshape(4, 4) - 8
    data[0, 0] = np.nan
    t = Affine(1000, 0, 30000, 0, -1000, 389000)
    bounds = to_web_png(data, t, "EPSG:28992", lambda a: BED_CMAP(BED_NORM(a)), tmp_path / "x.png")
    (south, west), (north, east) = bounds
    assert 51.40 < south < north < 51.48 and 3.50 < west < east < 3.62  # around Vlissingen
    img = mpl.image.imread(tmp_path / "x.png")
    assert img[..., 3].min() == 0.0 and img[..., 3].max() == 1.0
