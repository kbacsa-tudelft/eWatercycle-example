"""Unstructured D-Flow FM grid of the Zeeland domain, made with MeshKernel (spec Phase 4, Stage A).

1. Rectangular base mesh of `base_cell` m whose west and north edges lie on the open boundary.
2. Refinement inside the estuary box by `estuary_levels` halvings.
3. Wave Courant refinement on the 200 m domain bed level: cells are refined while larger than
   sqrt(g h) * `max_courant_time`, down to `min_edge`. Hanging nodes are connected, which gives
   triangles at the transitions. Flats and land near the coast count as `min_depth` deep; land
   further away counts as deep, so it is not refined before it is cut away.
4. Cells are kept if their centre lies on an active 200 m domain cell, in the largest connected
   part. This is done in Python on the face list and is much faster than MeshKernel's polygon
   deletion (12 min for the islands).
5. Bed level at the nodes: bilinear from the 50 m merged bed level (`mesh2d_node_z`). D-Flow FM
   uses `BedlevType = 3` (mean of the node values).

Usage: python -m zeeland.model.mesh
Writes data/model/dflowfm/zeeland_net.nc, mesh_summary.json and reports/figures/phase4/mesh.png.
"""

import json
import logging
from pathlib import Path

import meshkernel as mkl
import numpy as np
import rasterio
import xarray as xr
from scipy import ndimage, sparse
from scipy.interpolate import RegularGridInterpolator

from zeeland.ingest.common import REPO_ROOT
from zeeland.model.bathymetry import OUT_DIR as BATHY_DIR
from zeeland.model.bathymetry import SOURCES, load_config
from zeeland.model.domain import OUT_DIR as DOMAIN_DIR

log = logging.getLogger(__name__)

OUT_DIR = REPO_ROOT / "data" / "model" / "dflowfm"
NET_FILE = OUT_DIR / "zeeland_net.nc"


def base_mesh(extent: dict, cell: float) -> mkl.MeshKernel:
    """Rectangular mesh covering the extent; west edge at xmin and north edge at ymax exactly."""
    nx = int(np.ceil((extent["xmax"] - extent["xmin"]) / cell))
    ny = int(np.ceil((extent["ymax"] - extent["ymin"]) / cell))
    mk = mkl.MeshKernel(projection=mkl.ProjectionType.CARTESIAN)
    params = mkl.MakeGridParameters(
        num_columns=nx,
        num_rows=ny,
        origin_x=float(extent["xmin"]),
        origin_y=float(extent["ymax"] - ny * cell),
        block_size_x=float(cell),
        block_size_y=float(cell),
    )
    mk.mesh2d_make_rectangular_mesh(params)
    return mk


def refine(mk: mkl.MeshKernel, domain: xr.Dataset, m: dict) -> None:
    x0, y0, x1, y1 = map(float, m["estuary_box"])
    box = np.array([[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]])
    levels = mkl.MeshRefinementParameters(
        refinement_type=mkl.RefinementType.REFINEMENT_LEVELS,
        max_refinement_iterations=m["estuary_levels"],
        min_edge_size=float(m["min_edge"]),
        connect_hanging_nodes=False,
        smoothing_iterations=0,
    )
    mk.mesh2d_refine_based_on_polygon(mkl.GeometryList(box[:, 0].copy(), box[:, 1].copy()), levels)

    active = domain["active"].values.astype(bool)
    near = ndimage.binary_dilation(active, iterations=int(m["land_buffer"] // domain.resolution_m))
    bed = domain["bed_level"].values.astype("float64")
    z = np.where(active, np.minimum(bed, -m["min_depth"]), np.where(near, -m["min_depth"], -50.0))
    # Extend the samples past the extent, so cells on the open boundary are refined like their
    # neighbours instead of staying at the base size.
    pad, res = 10, float(domain.resolution_m)
    z = np.pad(z, pad, mode="edge")
    x = np.concatenate([domain.x.values[0] - res * np.arange(pad, 0, -1), domain.x.values,
                        domain.x.values[-1] + res * np.arange(1, pad + 1)])  # fmt: skip
    y = np.concatenate([domain.y.values[0] + res * np.arange(pad, 0, -1), domain.y.values,
                        domain.y.values[-1] - res * np.arange(1, pad + 1)])  # fmt: skip
    samples = mkl.GriddedSamples(  # y ascending
        x_coordinates=x.copy(),
        y_coordinates=y[::-1].copy(),
        values=z[::-1].ravel().astype("float32"),
    )
    courant = mkl.MeshRefinementParameters(
        refinement_type=mkl.RefinementType.WAVE_COURANT,
        max_courant_time=float(m["max_courant_time"]),
        min_edge_size=float(m["min_edge"]),
        max_refinement_iterations=m["max_levels"],
        connect_hanging_nodes=True,
        smoothing_iterations=0,
    )
    mk.mesh2d_refine_based_on_gridded_samples(samples, courant, use_nodal_refinement=True)


def face_lists(mesh: mkl.Mesh2d) -> list[np.ndarray]:
    ends = np.cumsum(mesh.nodes_per_face)
    return np.split(mesh.face_nodes, ends[:-1])


def face_neighbours(mesh: mkl.Mesh2d) -> np.ndarray:
    """Pairs of faces sharing an edge (from the face node lists; `mesh2d_get` leaves
    `edge_faces` incomplete)."""
    faces = face_lists(mesh)
    owner = np.repeat(np.arange(len(faces)), [len(f) for f in faces])
    edges = np.sort(np.concatenate([np.column_stack([f, np.roll(f, -1)]) for f in faces]), axis=1)
    _, edge_id = np.unique(edges, axis=0, return_inverse=True)
    order = np.argsort(edge_id, kind="stable")
    eid, own = edge_id[order], owner[order]
    shared = np.flatnonzero(eid[1:] == eid[:-1])
    return np.column_stack([own[shared], own[shared + 1]])


def keep_wet(mesh: mkl.Mesh2d, domain: xr.Dataset) -> np.ndarray:
    """Boolean per face: centre on an active domain cell, in the largest connected part."""
    res = float(domain.resolution_m)
    xmin, ymax = domain.x.values[0] - res / 2, domain.y.values[0] + res / 2
    col = np.floor((mesh.face_x - xmin) / res).astype(int)
    row = np.floor((ymax - mesh.face_y) / res).astype(int)
    ny, nx = domain["active"].shape
    inside = (col >= 0) & (col < nx) & (row >= 0) & (row < ny)
    keep = np.zeros(mesh.face_x.size, dtype=bool)
    keep[inside] = domain["active"].values[row[inside], col[inside]] == 1

    pairs = face_neighbours(mesh)
    pairs = pairs[keep[pairs[:, 0]] & keep[pairs[:, 1]]]
    n = mesh.face_x.size
    graph = sparse.coo_matrix((np.ones(len(pairs)), (pairs[:, 0], pairs[:, 1])), shape=(n, n))
    _, labels = sparse.csgraph.connected_components(graph, directed=False)
    counts = np.bincount(labels[keep], minlength=labels.max() + 1)
    keep &= labels == counts.argmax()
    return keep | enclosed(mesh, keep)


def enclosed(mesh: mkl.Mesh2d, keep: np.ndarray, max_faces: int = 4) -> np.ndarray:
    """Small groups (<= max_faces) of dropped faces enclosed by kept faces. Rebuilding the mesh
    turns such a pocket into one irregular, non-orthogonal face, which D-Flow FM rejects; so they
    are kept as their own (dry) cells. Larger holes (islands) stay holes."""
    pairs = face_neighbours(mesh)
    n = mesh.face_x.size
    drop = ~keep
    p = pairs[drop[pairs[:, 0]] & drop[pairs[:, 1]]]
    graph = sparse.coo_matrix((np.ones(len(p)), (p[:, 0], p[:, 1])), shape=(n, n))
    _, labels = sparse.csgraph.connected_components(graph, directed=False)
    neighbours = np.bincount(pairs.ravel(), minlength=n)
    outer = mesh.nodes_per_face > neighbours  # a face with an edge on the mesh boundary
    reaches_outer = np.zeros(labels.max() + 1, dtype=bool)
    reaches_outer[labels[drop & outer]] = True
    size = np.bincount(labels[drop], minlength=labels.max() + 1)
    return drop & ~reaches_outer[labels] & (size[labels] <= max_faces)


def subset(mesh: mkl.Mesh2d, keep: np.ndarray) -> mkl.MeshKernel:
    """New MeshKernel with only the kept faces (nodes and edges rebuilt from the faces)."""
    faces = [f for f, k in zip(face_lists(mesh), keep, strict=True) if k]
    edges = np.unique(
        np.sort(np.concatenate([np.column_stack([f, np.roll(f, -1)]) for f in faces]), axis=1),
        axis=0,
    )
    used, inverse = np.unique(edges, return_inverse=True)
    out = mkl.MeshKernel(projection=mkl.ProjectionType.CARTESIAN)
    out.mesh2d_set(
        mkl.Mesh2d(
            node_x=mesh.node_x[used].copy(),
            node_y=mesh.node_y[used].copy(),
            edge_nodes=inverse.reshape(-1, 2).ravel().astype(np.int32),
        )
    )
    return out


def node_bed_level(x: np.ndarray, y: np.ndarray, bathy_dir: Path = BATHY_DIR) -> np.ndarray:
    with rasterio.open(bathy_dir / "bed_level_nap.tif") as r:
        bed, t = r.read(1).astype("float64"), r.transform
    if r.nodata is not None:
        bed[bed == r.nodata] = np.nan
    gx = t.c + t.a * (np.arange(bed.shape[1]) + 0.5)
    gy = t.f + t.e * (np.arange(bed.shape[0]) + 0.5)  # descending
    missing = np.isnan(bed)
    if missing.any():  # nearest valid value, so edge nodes get a level
        idx = ndimage.distance_transform_edt(missing, return_distances=False, return_indices=True)
        bed = bed[tuple(idx)]
    f = RegularGridInterpolator((gy[::-1], gx), bed[::-1], bounds_error=False, fill_value=None)
    return f(np.column_stack([y, x]))


def face_sources(x: np.ndarray, y: np.ndarray, bathy_dir: Path = BATHY_DIR) -> dict[str, float]:
    """Share of cells (by centre) per bed level source."""
    with rasterio.open(bathy_dir / "bed_level_source.tif") as r:
        src = np.array([v[0] for v in r.sample(zip(x, y, strict=True))])
    return {name: round(float(np.mean(src == code)), 4) for name, code in SOURCES.items()}


def build(cfg: dict, domain_path: Path | None = None):
    m = cfg["dflowfm"]["mesh"]
    domain = xr.open_dataset(
        domain_path or DOMAIN_DIR / f"domain_{cfg['domain']['resolution']}m.nc"
    )
    mk = base_mesh(cfg["extent"], m["base_cell"])
    refine(mk, domain, m)
    mesh = mk.mesh2d_get()
    log.info("refined mesh: %d faces", mesh.face_x.size)
    keep = keep_wet(mesh, domain)
    mk = subset(mesh, keep)
    mesh = mk.mesh2d_get()
    # Land cells fully enclosed by kept cells come back as faces when the mesh is rebuilt.
    log.info("kept %d wet faces (%d enclosed faces restored)", keep.sum(),
             mesh.face_x.size - keep.sum())  # fmt: skip
    return mk, mesh


def write(mk: mkl.MeshKernel, mesh: mkl.Mesh2d, cfg: dict, out: Path = NET_FILE) -> dict:
    import dfm_tools as dfmt

    uds = dfmt.meshkernel_to_UgridDataset(mk, crs=cfg["crs"])
    z = node_bed_level(mesh.node_x, mesh.node_y)
    name = uds.grid.name
    uds[f"{name}_node_z"] = xr.DataArray(z, dims=[uds.grid.node_dimension])
    uds[f"{name}_node_z"].attrs.update(
        {"units": "m", "standard_name": "altitude", "long_name": "bed level (m NAP)",
         "mesh": name, "location": "node"}
    )  # fmt: skip
    out.parent.mkdir(parents=True, exist_ok=True)
    uds.ugrid.to_netcdf(out)

    face_size = np.sqrt(np.abs(face_areas(mesh)))
    summary = {
        "faces": int(mesh.face_x.size),
        "nodes": int(mesh.node_x.size),
        "triangles": int(np.sum(mesh.nodes_per_face == 3)),
        "cell_size_m_percentiles": {
            str(p): round(float(np.percentile(face_size, p)), 1) for p in (1, 10, 50, 90, 99)
        },
        "bed_level_source_share": face_sources(mesh.face_x, mesh.face_y),
        "settings": cfg["dflowfm"]["mesh"],
    }
    (out.parent / "mesh_summary.json").write_text(json.dumps(summary, indent=2))
    return summary


def face_areas(mesh: mkl.Mesh2d) -> np.ndarray:
    areas = []
    for f in face_lists(mesh):
        x, y = mesh.node_x[f], mesh.node_y[f]
        areas.append(0.5 * (np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1))))
    return np.array(areas)


def plot(mesh: mkl.Mesh2d, path: Path) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.collections import PolyCollection

    polys = [np.column_stack([mesh.node_x[f], mesh.node_y[f]]) / 1e3 for f in face_lists(mesh)]
    size = np.sqrt(np.abs(face_areas(mesh)))
    fig, ax = plt.subplots(figsize=(9, 7.5), layout="constrained")
    pc = PolyCollection(polys, array=size, cmap="viridis_r", edgecolors="face", linewidths=0.1)
    pc.set_norm(matplotlib.colors.LogNorm(vmin=100, vmax=1600))
    ax.add_collection(pc)
    ax.autoscale_view()
    ax.set_aspect("equal")
    fig.colorbar(pc, ax=ax, label="cell size (sqrt of area) [m]")
    ax.set_title(f"D-Flow FM grid: {mesh.face_x.size:,} cells")
    ax.set_xlabel("x RD [km]")
    ax.set_ylabel("y RD [km]")
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=150)
    plt.close(fig)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    cfg = load_config()
    mk, mesh = build(cfg)
    summary = write(mk, mesh, cfg)
    log.info("%s", json.dumps({k: summary[k] for k in ("faces", "cell_size_m_percentiles")}))
    plot(mesh, REPO_ROOT / "reports" / "figures" / "phase4" / "mesh.png")


if __name__ == "__main__":
    main()
