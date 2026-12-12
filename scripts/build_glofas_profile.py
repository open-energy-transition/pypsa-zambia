# SPDX-FileCopyrightText:  PyPSA-Earth and PyPSA-Eur Authors
#
# SPDX-License-Identifier: AGPL-3.0-or-later
"""
Create a custom inflow profile to be used in a modelling workflow
by using GloFAS dataset

Relevant Settings
-----------------
.. code:: yaml

    snapshots:

Inputs
------
- ``resources/powerplants.csv`` is a file with locations of power plants
- ``cutouts/{country}-{year}-glofas.nc`` is GloFAS file used as an input

Outputs
-------

- ``cutouts/profile_hydro_glofas.nc``

Description
-----------
A custom hydro profile is built using GloFAS data on inflow directly
instead of using a usual atlite workflow based on ERA5

"""

import numpy as np
import pandas as pd
import xarray as xr
from _helpers import configure_logging, create_logger
from glofas_bias_correction import apply_discharge_bias_correction
from hydro_utils import resolve_hydraulic_heads

logger = create_logger(__name__)

DEFAULT_DAMHEIGHT_M = 5.0  # default reservoir water height
# HYDRO_MULTIPLIER = 10 * (1e3 * 10.0) / 1e6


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
    """Select nearby GloFAS cells with compatible upstream catchment areas."""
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

        # Restrict the search to nearby latitude rows.
        rows = np.flatnonzero(np.abs(lat - row.lat) <= search_radius_km / 111.0)

        if not len(rows):
            continue

        # Great-circle distance, including longitude wraparound.
        dlat = np.radians(lat[rows] - row.lat)[:, None]
        dlon = np.radians(lon - row.lon)[None, :]

        a = (
            np.sin(dlat / 2) ** 2
            + np.cos(np.radians(row.lat))
            * np.cos(np.radians(lat[rows]))[:, None]
            * np.sin(dlon / 2) ** 2
        )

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


def resolve_glofas_locations(glofas, powerplants, config=None):
    """Resolve plant locations using the configured grid matching method."""
    config = config or {}
    method = config.get("method", "nearest")

    if method == "nearest":
        return powerplants

    if method != "catchment_area":
        raise ValueError(f"Unknown GloFAS grid matching method: {method}")

    if powerplants.empty:
        return powerplants

    import geopandas as gpd

    path = config["catchments"]
    column = config.get("catchment_area_column", "UP_AREA")

    points = gpd.GeoDataFrame(
        geometry=gpd.points_from_xy(powerplants.lon, powerplants.lat),
        crs="EPSG:4326",
    )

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
            powerplants,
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


def extract_glofas_discharge(
    glofas: xr.Dataset,
    powerplants: pd.DataFrame,
    *,
    upstream_area_km2: xr.DataArray | None = None,
    catchment_areas_km2: pd.Series | None = None,
    search_radius_km: float = 15.0,
    area_tolerance: float = 0.20,
    on_unmatched: str = "nearest",
) -> pd.DataFrame:
    """Extract routed GloFAS discharge [m3/s] at hydropower plant locations."""
    if (upstream_area_km2 is None) != (catchment_areas_km2 is None):
        raise ValueError("Both catchment area inputs must be provided.")

    if upstream_area_km2 is not None:
        powerplants = match_glofas_grid_cells(
            glofas,
            powerplants,
            upstream_area_km2,
            catchment_areas_km2,
            search_radius_km=search_radius_km,
            area_tolerance=area_tolerance,
            on_unmatched=on_unmatched,
        )

    if "dis24" not in glofas:
        raise ValueError("GloFAS dataset must contain variable 'dis24'.")

    plant_ids = powerplants.index.to_numpy()

    latitudes = xr.DataArray(
        powerplants["lat"].to_numpy(),
        dims="plant",
        coords={"plant": plant_ids},
    )
    longitudes = xr.DataArray(
        powerplants["lon"].to_numpy(),
        dims="plant",
        coords={"plant": plant_ids},
    )

    discharge_xr = glofas["dis24"].sel(
        latitude=latitudes,
        longitude=longitudes,
        method="nearest",
    )

    if "time" in discharge_xr.dims:
        time_dim = "time"
    elif "valid_time" in discharge_xr.dims:
        time_dim = "valid_time"
    else:
        raise ValueError(
            "GloFAS discharge must contain a 'time' or 'valid_time' dimension."
        )

    discharge = discharge_xr.transpose(time_dim, "plant").to_pandas()
    discharge.index = pd.DatetimeIndex(discharge.index, name="time")

    # GloFAS dis24 timestamps mark the end of the preceding 24-hour
    # averaging period. Shift them to the day represented by the discharge.
    discharge.index = discharge.index - pd.Timedelta(days=1)

    discharge.columns = plant_ids
    discharge.columns.name = "plant"

    return discharge


def extract_reservoir_aware_discharge(
    glofas,
    locations,
    drainage,
    reservoirs,
    upstream_area,
    area_tolerance=0.20,
):
    """Return separate reservoir inflow and routed outflow profiles."""
    from glofas_reservoirs import resolve_reservoir_cells

    matches = resolve_reservoir_cells(
        glofas,
        locations,
        drainage,
        reservoirs,
        upstream_area,
        area_tolerance=area_tolerance,
    )

    inflow = extract_glofas_discharge(glofas, locations)
    outflow = inflow.copy()

    for plant, match in matches.items():
        cells = pd.DataFrame(
            [match["outlet"], *match["inlets"]],
            columns=["lat", "lon"],
        )

        for coordinate, column in [("latitude", "lat"), ("longitude", "lon")]:
            indices = glofas.indexes[coordinate].get_indexer(
                cells[column], method="nearest", tolerance=1e-6
            )
            if (indices < 0).any():
                raise ValueError(
                    f"Reservoir {match['reservoir_id']} extends outside "
                    "the GloFAS cutout or uses an incompatible grid."
                )

        discharge = extract_glofas_discharge(glofas, cells)

        if not np.isfinite(discharge.to_numpy()).all() or (discharge < 0).any().any():
            raise ValueError(f"Invalid discharge for reservoir {match['reservoir_id']}")

        outflow[plant] = discharge.iloc[:, 0]
        inflow[plant] = discharge.iloc[:, 1:].sum(axis=1)

        logger.info(
            "Matched plant %s to reservoir %s with %d inlet cells.",
            plant,
            match["reservoir_id"],
            len(match["inlets"]),
        )

    return inflow, outflow


def extract_glofas_inflow_outflow(
    glofas, locations, reservoir_maps=None, grid_matching=None
):
    """Extract inflow and outflow using the configured reservoir representation."""
    if not reservoir_maps:
        discharge = extract_glofas_discharge(glofas, locations)
        return discharge, discharge

    drainage, reservoirs, upstream_area = reservoir_maps

    with (
        xr.open_dataset(drainage) as ldd,
        xr.open_dataset(reservoirs) as res,
        xr.open_dataset(upstream_area) as area,
    ):
        return extract_reservoir_aware_discharge(
            glofas,
            locations,
            ldd.ldd,
            res.res,
            area.uparea,
            area_tolerance=(grid_matching or {}).get("area_tolerance", 0.20),
        )


def align_glofas_inflow_to_snapshots(
    inflow: pd.DataFrame,
    snapshots: dict,
) -> pd.DataFrame:
    """Align daily GloFAS inflows with the requested hourly snapshots."""
    start = pd.Timestamp(snapshots["start"])
    end = pd.Timestamp(snapshots["end"])
    inclusive = snapshots.get("inclusive", "left")

    snapshots_hourly = pd.date_range(
        start,
        end,
        freq="1h",
        inclusive=inclusive,
    )
    snapshots_daily = pd.DatetimeIndex(snapshots_hourly.normalize().unique())

    missing_days = snapshots_daily.difference(inflow.index)
    if not missing_days.empty:
        preview = ", ".join(str(timestamp) for timestamp in missing_days[:5])
        if len(missing_days) > 5:
            preview += ", ..."
        raise ValueError(
            "GloFAS inflow does not cover the requested snapshot period. "
            f"Missing {len(missing_days)} daily timestamp(s): {preview}"
        )

    ppl_hydro_daily_cut_inflow_df = inflow.loc[snapshots_daily]

    # Preserve the existing linear interpolation between daily GloFAS values.
    # The last daily value is extended over the remaining hours of that day.
    ppl_hydro_daily_cut_inflow_df = (
        ppl_hydro_daily_cut_inflow_df.resample("1h")
        .interpolate(method="linear")
        .reindex(snapshots_hourly)
        .ffill()
    )

    return ppl_hydro_daily_cut_inflow_df


def allocate_shared_hydraulic_inflow(
    discharge: pd.DataFrame,
    plants: pd.DataFrame,
) -> pd.DataFrame:
    """
    Allocate shared river discharge among parallel hydro installations.

    Plants with the same explicit hydraulic_resource_id share one
    hydraulic resource. Discharge is allocated proportionally to installed
    capacity, assuming identical hydraulic heads and discharge profiles.
    """
    if "hydraulic_resource_id" not in plants.columns:
        return discharge

    resource_ids = plants["hydraulic_resource_id"].fillna("").astype(str).str.strip()

    allocated = discharge.copy()

    for resource_id, group in plants.loc[resource_ids.ne("")].groupby(resource_ids):

        if len(group) < 2:
            continue

        capacities = group["p_nom"]
        try:
            heights = resolve_hydraulic_heads(group, default=DEFAULT_DAMHEIGHT_M)
        except ValueError as exc:
            raise ValueError(
                f"Inconsistent hydraulic heads for resource {resource_id!r}."
            ) from exc

        if not np.isfinite(capacities).all() or (capacities <= 0).any():
            raise ValueError(
                f"Invalid capacities for hydraulic resource {resource_id!r}."
            )

        if (
            not np.isfinite(heights).all()
            or (heights <= 0).any()
            or not np.allclose(heights, heights.iloc[0])
        ):
            raise ValueError(
                f"Inconsistent hydraulic heads for resource {resource_id!r}."
            )

        if group["technology"].nunique(dropna=False) != 1 or group["technology"].iloc[
            0
        ] not in ("Reservoir", "Run-Of-River"):
            raise ValueError(
                f"Incompatible hydro technologies for resource {resource_id!r}."
            )

        profiles = discharge.loc[:, group.index]
        reference = profiles.iloc[:, 0]

        # TODO Resolve GloFAS snapping at the shared hydraulic resource level.
        if not np.allclose(
            profiles.to_numpy(),
            reference.to_numpy()[:, None],
        ):
            raise ValueError(
                f"Different discharge profiles for hydraulic resource "
                f"{resource_id!r} across plants {group.index.tolist()}. "
                "Check whether the installations are snapped to different "
                "GloFAS grid cells."
            )

        shares = capacities / capacities.sum()

        allocated[group.index] = profiles.astype(float).mul(shares, axis=1)

        logger.info(
            "Allocated hydraulic resource %s across %d installations: %s",
            resource_id,
            len(group),
            shares.to_dict(),
        )

    return allocated


def extract_inflow_df(
    snapshots: list,
    ppl_df: pd.DataFrame,
    glofas_xr: xr.Dataset,
    inflow_scaling: float,
    grid_matching=None,
    bias_correction=None,
    correction_factors=None,
    multiplier=1.0,
    reservoir_maps=None,
) -> pd.DataFrame:
    """
    Extract inflow for locations of hydropowerplants
    """
    # TODO Account for the case when there is no hydro generation
    # NB 'technology' contains data on 'Reservoir' and 'Run-Of-River'
    ppl_hydro_df = ppl_df.query("carrier=='hydro'")

    # Hydraulic head may be unknown especially for smaller reservoirs
    hydraulic_heads = resolve_hydraulic_heads(
        ppl_hydro_df,
        default=DEFAULT_DAMHEIGHT_M,
    )

    locations = resolve_glofas_locations(glofas_xr, ppl_hydro_df, grid_matching)
    ppl_hydro_inflow_df, _ = extract_glofas_inflow_outflow(
        glofas_xr, locations, reservoir_maps, grid_matching
    )

    ppl_hydro_inflow_df = apply_discharge_bias_correction(
        ppl_hydro_inflow_df,
        ppl_hydro_df,
        bias_correction,
        discharge_type="routed",
        correction_factors=correction_factors,
        multiplier=multiplier,
    )

    # Allocate shared discharge before converting it to energy units.
    ppl_hydro_inflow_df = allocate_shared_hydraulic_inflow(
        ppl_hydro_inflow_df, ppl_hydro_df
    )

    # To get hydro potential inflow must be multiplied by hydraulic head, g and a scaling factor
    # TODO Get rid of a scaling factor
    ppl_hydro_inflow_df = ppl_hydro_inflow_df.mul(hydraulic_heads, axis="columns")
    ppl_hydro_inflow_df = ppl_hydro_inflow_df * inflow_scaling

    return align_glofas_inflow_to_snapshots(ppl_hydro_inflow_df, snapshots)


def transform_to_xr(inflow_df: pd.DataFrame) -> pd.DataFrame:
    """
    Transform dataframe into xarray dataset with structure
    of hydro renewable profile
    """

    tmp_df = inflow_df

    hydro_xr = xr.Dataset(
        data_vars={"inflow": (("plant", "time"), tmp_df.to_numpy().T)},
        coords={
            "plant": tmp_df.columns.to_numpy(),
            "time": tmp_df.index.to_numpy(),
        },
    )

    return hydro_xr


if __name__ == "__main__":
    from add_electricity import load_powerplants

    if "snakemake" not in globals():
        # TODO Avoid excessive import
        from _helpers import mock_snakemake

        snakemake = mock_snakemake("build_glofas_profile")
    configure_logging(snakemake)

    # Inflow to energy units: pho_water * g & W -> MW
    inflow_scaling = (1e3 * 10.0) / 1e6
    if snakemake.params.bias_correction.get("scaling_method", "none") == "none":
        inflow_scaling *= snakemake.params.multiplier

    ppls = load_powerplants(snakemake.input.powerplants)
    glofas_xr = xr.open_dataset(snakemake.input.glofas)

    inflow_ppl_df = extract_inflow_df(
        snapshots=snakemake.params.snapshots,
        ppl_df=ppls,
        glofas_xr=glofas_xr,
        inflow_scaling=inflow_scaling,
        grid_matching=snakemake.params.grid_matching,
        bias_correction=snakemake.params.bias_correction,
        correction_factors=str(snakemake.input.correction_factors) or None,
        reservoir_maps=list(snakemake.input.reservoir_maps),
        multiplier=snakemake.params.multiplier,
    )

    inflow_xr = transform_to_xr(inflow_ppl_df)

    inflow_xr.to_netcdf(snakemake.output.profile)
