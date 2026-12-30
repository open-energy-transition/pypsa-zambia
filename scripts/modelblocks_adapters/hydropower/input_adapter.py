# SPDX-FileCopyrightText: PyPSA-Earth and PyPSA-Eur Authors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Export the model inventory and documented hydraulic assumptions to ModelBlocks."""

import geopandas as gpd
import numpy as np
import pandas as pd
from _helpers import read_csv_nafix, two_2_three_digits_country
from add_electricity import load_powerplants
from hydro_utils import HYDRAULIC_POWER_MW_S_M4, resolve_hydraulic_heads

TECHNOLOGY = {"Reservoir": "reservoir", "Run-Of-River": "run_of_river"}


def prepare_inputs(powerplants, costs, fill_values, shapes):
    """Use the model-filtered inventory, independently of the weather year."""
    plants = load_powerplants(powerplants, costs, fill_values)
    plants = plants.loc[
        plants.carrier.eq("hydro") & plants.technology.isin(TECHNOLOGY)
    ].copy()
    plants.index = plants.index.astype(str)
    plants = plants.assign(
        powerplant_id=plants.index,
        technology=plants.technology.map(TECHNOLOGY),
        output_capacity_mw=plants.p_nom,
        start_year=plants.datein,
        end_year=plants.dateout,
    )
    if "hydraulic_resource_id" not in plants:
        plants["hydraulic_resource_id"] = pd.NA
    inventory = gpd.GeoDataFrame(
        plants[
            [
                "powerplant_id",
                "technology",
                "output_capacity_mw",
                "start_year",
                "end_year",
                "hydraulic_resource_id",
            ]
        ],
        geometry=gpd.points_from_xy(plants.lon, plants.lat),
        crs=4326,
    ).reset_index(drop=True)

    explicit = plants.get("hydraulic_head_m", pd.Series(np.nan, index=plants.index))
    legacy = pd.to_numeric(
        plants.get("damheight_m", pd.Series(np.nan, index=plants.index)),
        errors="coerce",
    )
    has_head = explicit.notna() | legacy.gt(0)
    heads = resolve_hydraulic_heads(plants.loc[has_head]).reindex(plants.index)
    reservoir = plants.technology.eq("reservoir")
    efficiency = plants.efficiency.where(
        ~reservoir, costs.at["reservoir", "efficiency"]
    )
    # The electrical model's storage duration represents hydraulic energy, not
    # observed active reservoir volume. Never infer a common volume by summing
    # member estimates for an explicitly shared reservoir.
    shared = plants.hydraulic_resource_id.fillna("").astype(str).str.strip().ne("")
    gross_mwh_per_m3 = HYDRAULIC_POWER_MW_S_M4 * heads / 3600
    volume = (plants.p_nom * plants.max_hours / gross_mwh_per_m3).where(
        reservoir & ~shared & plants.max_hours.gt(0)
    )
    parameters = pd.DataFrame(
        {
            "powerplant_id": plants.index,
            "net_head_m": heads,
            "turbine_efficiency": efficiency,
            "usable_volume_m3": volume,
            "hydraulic_parameter_source": "Existing model inventory, cost efficiency and reported storage duration (not observed active volume)",
            "net_head_m_quality": np.where(explicit.notna(), "reviewed", "estimated"),
            "turbine_efficiency_quality": "estimated",
            "usable_volume_m3_quality": "estimated",
        }
    ).reset_index(drop=True)
    regions = gpd.read_file(shapes)
    regions = regions.assign(
        shape_id=regions.name.astype(str),
        country_id=regions.name.map(two_2_three_digits_country),
        shape_class="land",
    )[["shape_id", "country_id", "shape_class", "geometry"]].reset_index(drop=True)
    return inventory, parameters, regions


if __name__ == "__main__":
    inventory, parameters, regions = prepare_inputs(
        snakemake.input.powerplants,
        read_csv_nafix(snakemake.input.tech_costs, index_col=0),
        snakemake.params.fill_values,
        snakemake.input.shapes,
    )
    inventory.to_parquet(snakemake.output.inventory)
    parameters.to_parquet(snakemake.output.parameters, index=False)
    regions.to_parquet(snakemake.output.shapes)
