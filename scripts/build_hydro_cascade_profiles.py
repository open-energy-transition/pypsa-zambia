#!/usr/bin/env python

# SPDX-FileCopyrightText: PyPSA-Earth and PyPSA-Eur Authors
#
# SPDX-License-Identifier: AGPL-3.0-or-later

"""
Build hydrological profiles for cascaded hydropower plants.

Profiles are derived from either ERA5 runoff or GloFAS discharge and converted
to plant-level local hydraulic inflows, excluding water already represented by
upstream cascade plants.
"""

import logging
import math

import atlite
import geopandas as gpd
import numpy as np
import pandas as pd
import xarray as xr
from _helpers import configure_logging
from atlite import hydro as hydrom
from build_glofas_profile import (
    align_glofas_inflow_to_snapshots,
    extract_glofas_inflow_outflow,
)
from dask.distributed import Client
from glofas_bias_correction import apply_discharge_bias_correction
from hydro_cascade import (
    load_hydro_powerplants,
    match_cascade_plants_to_powerplants,
    validate_cascade_topology,
)
from hydro_utils import resolve_glofas_locations, resolve_hydraulic_heads

logger = logging.getLogger(__name__)


def build_era5_cascade_hydraulic_inflow(
    cutout,
    resource,
    hydro_powerplants,
    topology_path,
    correction_factor=1.0,
    multiplier=1.0,
    clip_min_inflow=None,
):
    """
    Build local natural hydraulic inflow profiles for cascade reservoirs.

    The full upstream catchments determined by atlite are decomposed into
    local catchments so that runoff already represented by upstream cascade
    reservoirs is not counted again downstream.

    Returns
    -------
    hydraulic_inflow : pandas.DataFrame
        Local hydraulic inflow in MW, indexed by time and cascade plant ID.
    cascade_profile_indices : dict
        Mapping from cascade plant IDs to hydro profile indices.
    """
    topology = pd.read_csv(topology_path)
    topology["upstream"] = topology["upstream"].astype(str).str.strip()
    topology["downstream"] = topology["downstream"].astype(str).str.strip()
    validate_cascade_topology(topology)

    resolution_input = hydro_powerplants.assign(
        _cascade_profile_index=hydro_powerplants.index
    )

    cascade_powerplants = match_cascade_plants_to_powerplants(
        topology,
        resolution_input,
    )

    cascade_profile_indices = cascade_powerplants["_cascade_profile_index"].to_dict()

    show_progress = resource.get("show_progress", False)
    flowspeed = resource.get("flowspeed", 1.0)
    weight_with_height = resource.get("weight_with_height", False)

    basins = hydrom.determine_basins(
        resource["plants"],
        resource["hydrobasins"],
        show_progress=show_progress,
    )

    matrix = cutout.indicatormatrix(basins.shapes)
    matrix_normalized = np.nan_to_num(
        matrix / matrix.sum(axis=1),
        nan=0.0,
        posinf=0.0,
        neginf=0.0,
    )

    runoff_kwargs = {
        key: value
        for key, value in resource.items()
        if key
        not in {
            "plants",
            "hydrobasins",
            "flowspeed",
            "weight_with_height",
            "show_progress",
        }
    }

    basin_water_volume = cutout.runoff(
        matrix=matrix_normalized,
        index=basins.shapes.index,
        weight_with_height=weight_with_height,
        show_progress=show_progress,
        capacity_factor=True,
        **runoff_kwargs,
    )

    # ERA5 runoff is expressed as water depth per timestep. Multiplication by
    # basin area gives the corresponding water volume per timestep.
    basin_water_volume *= xr.DataArray(basins.shapes.to_crs(dict(proj="cea")).area)

    local_basins = build_local_cascade_basins(
        basins,
        topology,
        cascade_profile_indices,
    )

    local_water_volume = (
        correction_factor
        * hydrom.shift_and_aggregate_runoff_for_plants(
            local_basins,
            basin_water_volume,
            flowspeed=flowspeed,
            show_progress=show_progress,
        )
    )

    local_water_volume = (
        local_water_volume.transpose("time", "plant")
        .to_pandas()
        .rename(
            columns={
                profile_index: plant_id
                for plant_id, profile_index in cascade_profile_indices.items()
            }
        )
    )

    discharge = water_volume_to_discharge(local_water_volume)

    hydraulic_heads = resolve_hydraulic_heads(cascade_powerplants)

    hydraulic_inflow = discharge_to_hydraulic_inflow(
        discharge,
        hydraulic_heads,
    )

    if clip_min_inflow is not None:
        hydraulic_inflow = hydraulic_inflow.where(
            hydraulic_inflow >= clip_min_inflow,
            0,
        )

    hydraulic_inflow *= multiplier

    return hydraulic_inflow, cascade_profile_indices


def build_local_cascade_discharge(
    discharge: pd.DataFrame,
    topology: pd.DataFrame,
    routing_hours: pd.Series,
    upstream_outflow: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """Remove routed upstream outflow from downstream cascade inflows."""
    if upstream_outflow is None:
        upstream_outflow = discharge

    if not upstream_outflow.index.equals(discharge.index):
        raise ValueError("Inflow and outflow timestamps must match.")

    if not upstream_outflow.columns.equals(discharge.columns):
        raise ValueError("Inflow and outflow plant identifiers must match.")
    if len(discharge.index) < 2:
        raise ValueError("At least two discharge timesteps are required.")

    timesteps = discharge.index.to_series().diff().dropna()
    timestep = pd.Timedelta(timesteps.iloc[0])

    if not (timesteps == timestep).all():
        raise ValueError("GloFAS discharge must have a regular timestep.")

    timestep_hours = timestep / pd.Timedelta(hours=1)

    local_discharge = discharge.copy()

    for edge in topology.itertuples(index=False):
        upstream = str(edge.upstream).strip()
        downstream = str(edge.downstream).strip()

        edge_key = (upstream, downstream)
        hours = float(routing_hours.loc[edge_key])
        lag_steps = math.floor(hours / timestep_hours + 0.5)

        # Match atlite's cyclic time routing via xarray.DataArray.roll.
        routed_upstream = pd.Series(
            np.roll(upstream_outflow[upstream].to_numpy(), lag_steps),
            index=discharge.index,
        )

        local_discharge[downstream] = local_discharge[downstream] - routed_upstream

    negative_mask = local_discharge < 0.0

    if negative_mask.any().any():
        for plant_id in local_discharge.columns[negative_mask.any(axis=0)]:
            negative = local_discharge[plant_id].clip(upper=0.0).abs().sum()
            positive = local_discharge[plant_id].clip(lower=0.0).sum()
            share = negative / positive if positive > 0 else float("nan")

            logger.warning(
                "Clipping %d negative local-discharge values for %s "
                "(negative volume is %.3f%% of positive volume).",
                int(negative_mask[plant_id].sum()),
                plant_id,
                100.0 * share,
            )

    return local_discharge.clip(lower=0.0)


def build_local_cascade_basins(
    basins,
    topology: pd.DataFrame,
    cascade_profile_indices: dict[str, object],
):
    """
    Restrict cascade plants to their local HydroBASINS catchments.

    For each downstream reservoir, basins already draining through an
    immediately upstream cascade reservoir are removed. Travel-time delays
    from the cascade topology are intentionally not used here: runoff routing
    remains the responsibility of atlite.
    """
    topology = topology.copy()
    topology["upstream"] = topology["upstream"].astype(str).str.strip()
    topology["downstream"] = topology["downstream"].astype(str).str.strip()
    validate_cascade_topology(topology)

    cascade_profile_indices = {
        str(plant_id).strip(): index
        for plant_id, index in cascade_profile_indices.items()
    }

    cascade_ids = set(topology["upstream"]).union(topology["downstream"])
    missing = sorted(cascade_ids - set(cascade_profile_indices))
    if missing:
        raise ValueError(
            "Cascade plants are missing from the hydro basin mapping: "
            + ", ".join(missing)
        )

    ordered_ids = dict.fromkeys(
        topology["upstream"].tolist() + topology["downstream"].tolist()
    )
    local_plants = basins.plants.loc[
        [cascade_profile_indices[plant_id] for plant_id in ordered_ids]
    ].copy()

    for downstream, connections in topology.groupby("downstream", sort=False):
        downstream_index = cascade_profile_indices[downstream]
        downstream_basins = list(basins.plants.at[downstream_index, "upstream"])
        downstream_basin_set = set(downstream_basins)
        local_basin_set = set(downstream_basins)

        for upstream in connections["upstream"]:
            upstream_index = cascade_profile_indices[upstream]
            upstream_basin_set = set(basins.plants.at[upstream_index, "upstream"])

            if not upstream_basin_set.issubset(downstream_basin_set):
                raise ValueError(
                    f"Cascade topology {upstream} -> {downstream} "
                    "is inconsistent with the HydroBASINS drainage topology."
                )

            local_basin_set.difference_update(upstream_basin_set)

        local_plants.at[downstream_index, "upstream"] = [
            hid for hid in downstream_basins if hid in local_basin_set
        ]

    return type(basins)(
        local_plants,
        basins.meta,
        basins.shapes,
    )


def water_volume_to_discharge(water_volume: pd.DataFrame) -> pd.DataFrame:
    """Convert water volume per timestep [m3] to discharge [m3/s]."""
    time_index = pd.DatetimeIndex(water_volume.index)

    if len(time_index) < 2:
        raise ValueError(
            "At least two hydro-profile timesteps are required "
            "to convert runoff to discharge."
        )

    timesteps = time_index.to_series().diff().dropna()
    timestep = pd.Timedelta(timesteps.iloc[0])

    if not (timesteps == timestep).all():
        raise ValueError("Hydro runoff profiles must have a regular timestep.")

    timestep_seconds = timestep.total_seconds()
    if timestep_seconds <= 0:
        raise ValueError("Hydro runoff timestep must be positive.")

    return water_volume / timestep_seconds


def discharge_to_hydraulic_inflow(
    discharge: pd.DataFrame,
    hydraulic_heads: pd.Series,
    multiplier: float = 1.0,
) -> pd.DataFrame:
    """
    Convert discharge [m3/s] to hydraulic inflow [MW].

    This follows the existing PyPSA-Earth GloFAS convention:
    discharge * hydraulic head * rho_water * g / 1e6 * multiplier,
    with rho_water = 1000 kg/m3 and g = 10 m/s2.
    """
    missing = sorted(set(discharge.columns) - set(hydraulic_heads.index))

    if missing:
        raise ValueError(
            "Missing hydraulic heads for cascade plants: "
            + ", ".join(map(str, missing))
        )

    if multiplier <= 0:
        raise ValueError("multiplier must be positive.")

    scaling = (1e3 * 10.0) / 1e6 * multiplier

    return (
        discharge.mul(
            hydraulic_heads[discharge.columns],
            axis="columns",
        )
        * scaling
    )


def warn_shared_glofas_cells(glofas, locations, topology):
    """Report connected cascade plants assigned to the same GloFAS cell."""
    lat_idx = glofas.indexes["latitude"].get_indexer(locations.lat, method="nearest")
    lon_idx = glofas.indexes["longitude"].get_indexer(locations.lon, method="nearest")

    cells = dict(zip(locations.index, zip(lat_idx, lon_idx)))

    for edge in topology.itertuples(index=False):
        upstream = str(edge.upstream).strip()
        downstream = str(edge.downstream).strip()

        if cells[upstream] == cells[downstream]:
            logger.warning(
                "Cascade plants %s and %s share the same GloFAS grid cell. "
                "Local incremental discharge may not be resolved.",
                upstream,
                downstream,
            )


def build_glofas_cascade_hydraulic_inflow(
    glofas: xr.Dataset,
    hydro_powerplants: pd.DataFrame,
    topology_path,
    multiplier: float = 1.0,
    grid_matching=None,
    bias_correction=None,
    correction_factors=None,
    reservoir_maps=None,
    geo_crs="EPSG:4326",
):
    """Build local hydraulic inflow from routed GloFAS discharge."""
    topology = pd.read_csv(topology_path)
    topology["upstream"] = topology["upstream"].astype(str).str.strip()
    topology["downstream"] = topology["downstream"].astype(str).str.strip()
    validate_cascade_topology(topology)

    cascade_powerplants = match_cascade_plants_to_powerplants(
        topology,
        hydro_powerplants,
    )

    routing_hours = topology.set_index(["upstream", "downstream"])[
        "travel_time_hours"
    ].astype(float)

    locations = resolve_glofas_locations(
        glofas, cascade_powerplants, grid_matching, geo_crs=geo_crs
    )
    warn_shared_glofas_cells(glofas, locations, topology)
    discharge, outflow = extract_glofas_inflow_outflow(
        glofas, locations, reservoir_maps, grid_matching
    )

    local_discharge = build_local_cascade_discharge(
        discharge,
        topology,
        routing_hours,
        upstream_outflow=outflow,
    )

    hydraulic_heads = resolve_hydraulic_heads(cascade_powerplants)

    local_discharge = apply_discharge_bias_correction(
        local_discharge,
        cascade_powerplants,
        bias_correction,
        discharge_type="local",
        correction_factors=correction_factors,
        multiplier=multiplier,
    )

    hydraulic_inflow = discharge_to_hydraulic_inflow(
        local_discharge,
        hydraulic_heads,
        multiplier=(
            multiplier
            if (bias_correction or {}).get("scaling_method", "none") == "none"
            else 1.0
        ),
    )

    return hydraulic_inflow, routing_hours


def build_glofas_cascade_profile_file(
    powerplants_path,
    topology_path,
    glofas_path,
    hydro_config,
    snapshots,
    output_path,
    correction_factors=None,
    reservoir_maps=None,
    geo_crs="EPSG:4326",
):
    """Build and write cascade hydraulic inflow profiles from GloFAS."""
    hydro_powerplants = load_hydro_powerplants(powerplants_path)
    glofas = xr.open_dataset(glofas_path)

    hydraulic_inflow, _ = build_glofas_cascade_hydraulic_inflow(
        glofas=glofas,
        hydro_powerplants=hydro_powerplants,
        topology_path=topology_path,
        multiplier=hydro_config.get("multiplier", 1.0),
        grid_matching=hydro_config.get("glofas", {}).get("grid_matching"),
        bias_correction=hydro_config.get("glofas", {}).get("bias_correction"),
        correction_factors=correction_factors,
        reservoir_maps=reservoir_maps,
        geo_crs=geo_crs,
    )

    hydraulic_inflow = align_glofas_inflow_to_snapshots(hydraulic_inflow, snapshots)

    profile = xr.DataArray(
        hydraulic_inflow.to_numpy().T,
        dims=("plant", "time"),
        coords={
            "plant": hydraulic_inflow.columns.astype(str),
            "time": hydraulic_inflow.index,
        },
        name="inflow",
    )

    profile.to_netcdf(output_path)


def build_era5_cascade_profile_file(
    powerplants_path,
    hydrobasins_path,
    topology_path,
    cutout_path,
    hydro_config,
    output_path,
    nprocesses=1,
):
    """Build and write plant-level hydraulic inflow profiles for hydro cascades."""
    hydrobasins = gpd.read_file(hydrobasins_path)
    hydro_powerplants = load_hydro_powerplants(powerplants_path)

    hydro_points = gpd.GeoDataFrame(
        hydro_powerplants,
        index=hydro_powerplants.index,
        geometry=gpd.points_from_xy(
            hydro_powerplants.lon,
            hydro_powerplants.lat,
        ),
        crs="EPSG:4326",
    ).to_crs(hydrobasins.crs)

    matched = gpd.sjoin(
        hydro_points,
        hydrobasins,
        predicate="within",
        how="left",
    )

    hydro_powerplants = pd.DataFrame(
        hydro_points.loc[matched.index_right.dropna().index].drop(columns="geometry")
    )

    resource = hydro_config["resource"].copy()
    resource.pop("method", None)

    resource["hydrobasins"] = hydrobasins
    resource["plants"] = hydro_powerplants.rename(columns={"country": "countries"})[
        ["lon", "lat", "countries"]
    ]

    resource["plants"]["installed_hydro"] = True

    client = (
        Client(n_workers=nprocesses, threads_per_worker=1) if nprocesses > 1 else None
    )

    try:
        resource["dask_kwargs"] = {"scheduler": client}

        cutout = atlite.Cutout(cutout_path)

        hydraulic_inflow, _ = build_era5_cascade_hydraulic_inflow(
            cutout=cutout,
            resource=resource,
            hydro_powerplants=hydro_powerplants,
            topology_path=topology_path,
            correction_factor=hydro_config.get("correction_factor", 1.0),
            multiplier=hydro_config.get("multiplier", 1.0),
            clip_min_inflow=hydro_config.get("clip_min_inflow"),
        )

        profile = xr.DataArray(
            hydraulic_inflow.to_numpy().T,
            dims=("plant", "time"),
            coords={
                "plant": hydraulic_inflow.columns.astype(str),
                "time": hydraulic_inflow.index,
            },
            name="inflow",
        )

        profile.to_netcdf(output_path)

    finally:
        if client is not None:
            client.close()


def build_hydro_cascade_profile_file(
    powerplants_path,
    hydrobasins_path,
    topology_path,
    cutout_path,
    hydro_config,
    output_path,
    snapshots=None,
    nprocesses=1,
    correction_factors=None,
    reservoir_maps=None,
    geo_crs="EPSG:4326",
):
    """Build a cascade inflow profile using the configured hydrological source."""
    source = hydro_config.get("source", "era5")

    if source == "custom":
        if snapshots is None:
            raise ValueError(
                "Snapshots are required for custom GloFAS cascade profiles."
            )

        build_glofas_cascade_profile_file(
            powerplants_path=powerplants_path,
            topology_path=topology_path,
            glofas_path=cutout_path,
            hydro_config=hydro_config,
            snapshots=snapshots,
            output_path=output_path,
            correction_factors=correction_factors,
            reservoir_maps=reservoir_maps,
            geo_crs=geo_crs,
        )
        return

    if source != "era5":
        raise ValueError(
            f"Unsupported cascading hydro source: {source!r}. "
            "Expected 'era5' or 'custom'."
        )

    build_era5_cascade_profile_file(
        powerplants_path=powerplants_path,
        hydrobasins_path=hydrobasins_path,
        topology_path=topology_path,
        cutout_path=cutout_path,
        hydro_config=hydro_config,
        output_path=output_path,
        nprocesses=nprocesses,
    )


if __name__ == "__main__":
    if "snakemake" not in globals():
        from _helpers import mock_snakemake

        snakemake = mock_snakemake("build_hydro_cascade_profile")

    configure_logging(snakemake)

    build_hydro_cascade_profile_file(
        powerplants_path=snakemake.input.powerplants,
        hydrobasins_path=snakemake.input.hydrobasins,
        topology_path=snakemake.input.topology,
        cutout_path=snakemake.input.cutout,
        hydro_config=snakemake.params.hydro,
        output_path=snakemake.output.profile,
        snapshots=snakemake.config["snapshots"],
        nprocesses=int(snakemake.threads),
        correction_factors=str(snakemake.input.correction_factors) or None,
        reservoir_maps=list(snakemake.input.reservoir_maps),
        geo_crs=snakemake.params.geo_crs,
    )
