import matplotlib as mpl
import numpy as np
from affine import Affine
from pyproj import Transformer

from zeeland.analysis.webmap import BED_CMAP, BED_NORM, to_web_png


def test_to_web_png_bounds_and_transparency(tmp_path):
    # 4 x 4 cells of 1 km near Vlissingen in RD New; one NaN cell must be transparent
    data = np.arange(16, dtype="float32").reshape(4, 4) - 8
    data[0, 0] = np.nan
    t = Affine(1000, 0, 30000, 0, -1000, 389000)
    bounds = to_web_png(data, t, "EPSG:28992", lambda a: BED_CMAP(BED_NORM(a)), tmp_path / "x.png")
    (south, west), (north, east) = bounds
    to_ll = Transformer.from_crs("EPSG:28992", "EPSG:4326", always_xy=True)
    lon, lat = to_ll.transform([30000, 34000, 30000, 34000], [385000, 385000, 389000, 389000])
    # The Web Mercator grid is rounded to whole cells: edges within one 1 km source cell
    dlon, dlat = 0.015, 0.009  # 1 km at 51.4 N
    assert abs(west - min(lon)) < dlon and abs(east - max(lon)) < dlon
    assert abs(south - min(lat)) < dlat and abs(north - max(lat)) < dlat
    img = mpl.image.imread(tmp_path / "x.png")
    assert img[..., 3].min() == 0.0 and img[..., 3].max() == 1.0
