# SPDX-FileCopyrightText: PyPSA-Earth and PyPSA-Eur Authors
#
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Shared utilities for hydropower modelling."""

import logging

import numpy as np
import pandas as pd
import xarray as xr

logger = logging.getLogger(__name__)

WATER_DENSITY_20C_KG_M3 = 998.2
GRAVITY_M_S2 = 9.80665

# Convert discharge [m3/s] times head [m] to hydraulic power [MW].
HYDRAULIC_POWER_MW_S_M4 = WATER_DENSITY_20C_KG_M3 * GRAVITY_M_S2 / 1e6


def resolve_hydraulic_heads(
    plants: pd.DataFrame,
    legacy_column: str = "damheight_m",
    default: float | None = None,
) -> pd.Series:
    """
    Resolve effective hydraulic heads in metres.

    Explicit hydraulic heads take precedence over legacy dam heights.
    Missing explicit values fall back to legacy dam heights.
    An optional default is used for missing or zero legacy values.
    Explicitly supplied invalid hydraulic heads raise an error.
    """
    plants = plants.rename(columns=str.lower)
    legacy_column = legacy_column.lower()

    heads = pd.to_numeric(
        plants.get(
            legacy_column,
            pd.Series(np.nan, index=plants.index),
        ),
        errors="coerce",
    ).astype(float)

    if default is not None:
        heads = heads.replace(0, np.nan).fillna(default)

    if "hydraulic_head_m" in plants.columns:
        raw = plants["hydraulic_head_m"]

        supplied = raw.notna() & raw.astype(str).str.strip().ne("")

        explicit = pd.to_numeric(raw, errors="coerce")

        invalid = supplied & (explicit.isna() | ~np.isfinite(explicit) | explicit.le(0))

        if invalid.any():
            raise ValueError(
                "Invalid explicit hydraulic heads for plants: "
                + ", ".join(map(str, plants.index[invalid]))
            )

        heads.loc[supplied] = explicit.loc[supplied]

    invalid = heads.isna() | ~np.isfinite(heads) | heads.le(0)

    if invalid.any():
        raise ValueError(
            "Missing or invalid hydraulic heads for plants: "
            + ", ".join(map(str, plants.index[invalid]))
        )

    return heads.rename("hydraulic_head_m")


def match_glofas_grid_cells(
    glofas: xr.Dataset,
    powerplants: pd.DataFrame,
    upstream_area_km2: xr.DataArray,
    catchment_areas_km2: pd.Series,
    *,
    search_radius_km: float = 15.0,
    area_tolerance: float = 0.20,
    on_unmatched: str = "nearest",
) -> pd.DataFrame:
    """
    Select the nearest GloFAS cell with a compatible upstream catchment area.

    Compare the reference area for each plant (e.g. the upstream area at
    the outlet of its HydroBASINS polygon) with the upstream areas of cells
    within the search radius. Select the closest cell within the relative
    area tolerance; otherwise apply the configured unmatched-cell policy.
    """
    if not np.isfinite(search_radius_km) or search_radius_km <= 0:
        raise ValueError("Search radius must be positive.")
    if not 0 <= area_tolerance < 1:
        raise ValueError("Area tolerance must be in [0, 1).")
    if on_unmatched not in {"nearest", "raise"}:
        raise ValueError("Unsupported unmatched-cell policy.")

    lat = glofas.latitude.values
    lon = glofas.longitude.values

    # Require consistent grids rather than interpolating catchment areas.
    area = (
        upstream_area_km2.sel(
            latitude=lat,
            longitude=lon,
            method="nearest",
            tolerance=1e-6,
        )
        .transpose("latitude", "longitude")
        .values
    )

    reference = pd.to_numeric(
        catchment_areas_km2.reindex(powerplants.index),
        errors="coerce",
    )

    selected = powerplants[["lat", "lon"]].astype(float).copy()
    selected["status"] = "no_match"

    for plant, row in powerplants.iterrows():
        ref = reference.loc[plant]

        if not np.isfinite(ref) or ref <= 0:
            selected.loc[plant, "status"] = "missing_area"
            continue

        # Restrict the search to nearby latitude rows. One degree of latitude
        # corresponds to approximately 111 km on Earth's surface.
        rows = np.flatnonzero(np.abs(lat - row.lat) <= search_radius_km / 111.0)

        if not len(rows):
            continue

        # Haversine great-circle distance, including longitude wraparound.
        dlat = np.radians(lat[rows] - row.lat)[:, None]
        dlon = np.radians(lon - row.lon)[None, :]

        a = (
            np.sin(dlat / 2) ** 2
            + np.cos(np.radians(row.lat))
            * np.cos(np.radians(lat[rows]))[:, None]
            * np.sin(dlon / 2) ** 2
        )

        # 6371 km is Earth's mean radius; the factor 2 gives the central angle.
        distance = 6371.0 * 2 * np.arcsin(np.sqrt(np.clip(a, 0, 1)))
        local_area = area[rows, :]

        compatible = (
            (distance <= search_radius_km)
            & np.isfinite(local_area)
            & (local_area > 0)
            & (np.abs(local_area / ref - 1) <= area_tolerance)
        )

        if compatible.any():
            i, j = np.unravel_index(
                np.where(compatible, distance, np.inf).argmin(),
                distance.shape,
            )
            selected.loc[plant, ["lat", "lon"]] = lat[rows[i]], lon[j]
            selected.loc[plant, "status"] = "matched"

    unmatched = selected.index[selected.status != "matched"]

    if len(unmatched):
        message = f"No hydrological grid match for: {unmatched.tolist()}"
        if on_unmatched == "raise":
            raise ValueError(message)
        logger.warning("%s. Falling back to nearest cells.", message)

    return selected


def resolve_glofas_locations(glofas, powerplants, config=None, *, geo_crs="EPSG:4326"):
    """
    Resolve plant locations using the configured grid matching method.

    For catchment matching, identify the polygon containing each plant and
    use its upstream area as a reference. Return coordinates on the GloFAS
    geographic grid (WGS84).
    """
    config = config or {}
    method = config.get("method", "nearest")

    if method not in {"nearest", "catchment_area"}:
        raise ValueError(f"Unknown GloFAS grid matching method: {method}")

    if powerplants.empty or (method == "nearest" and geo_crs == "EPSG:4326"):
        return powerplants

    import geopandas as gpd

    points = gpd.GeoDataFrame(
        geometry=gpd.points_from_xy(powerplants.lon, powerplants.lat),
        crs=geo_crs,
    )

    # GloFAS distances and grid coordinates are in geographic degrees.
    geographic_points = points.geometry.to_crs("EPSG:4326")
    grid_locations = powerplants.assign(
        lon=geographic_points.x.to_numpy(),
        lat=geographic_points.y.to_numpy(),
    )
    if method == "nearest":
        return grid_locations

    path = config["catchments"]
    column = config.get("catchment_area_column", "UP_AREA")
    crs = gpd.read_file(path, rows=1).crs
    if crs is None:
        raise ValueError("Catchment dataset requires a valid CRS.")

    points = points.to_crs(crs)

    basins = gpd.read_file(path, bbox=tuple(points.total_bounds))[[column, "geometry"]]

    joined = gpd.sjoin(points, basins, how="left", predicate="within")

    # Ambiguous polygon assignments are treated as missing references.
    unique = joined.loc[~joined.index.duplicated(keep=False)]
    reference = unique[column].reindex(points.index)
    reference.index = powerplants.index

    with xr.open_dataset(config["upstream_area"]) as ds:
        # GloFAS upstream area is expressed in square metres.
        area = (
            ds["uparea"].sel(
                latitude=glofas.latitude.values,
                longitude=glofas.longitude.values,
                method="nearest",
                tolerance=1e-6,
            )
            / 1e6
        )

        matched = match_glofas_grid_cells(
            glofas,
            grid_locations,
            area,
            reference,
            search_radius_km=config.get("search_radius_km", 15.0),
            area_tolerance=config.get("area_tolerance", 0.20),
            on_unmatched=config.get("on_unmatched", "nearest"),
        )

    return powerplants.assign(
        lat=matched.lat,
        lon=matched.lon,
    )
