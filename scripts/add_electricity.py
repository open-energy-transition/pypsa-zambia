# -*- coding: utf-8 -*-
# SPDX-FileCopyrightText:  PyPSA-Earth and PyPSA-Eur Authors
#
# SPDX-License-Identifier: AGPL-3.0-or-later

# -*- coding: utf-8 -*-
"""
Adds electrical generators, load and existing hydro storage units to a base
network.

Relevant Settings
-----------------

.. code:: yaml

    costs:
        output_currency:

    electricity:
        max_hours:
        marginal_cost:
        capital_cost:
        conventional_carriers:
        extendable_carriers:
        include_renewable_capacities_from_OPSD:
        estimate_renewable_capacities_from_capacity_stats:

    renewable:
        hydro:
            carriers:
            hydro_max_hours:
            hydro_max_hours_default:
            hydro_capacities:
            hydro_capital_cost:

    lines:
        length_factor:

.. seealso::
    Documentation of the configuration file ``config.yaml`` at :ref:`costs_cf`,
    :ref:`electricity_cf`, :ref:`load_options_cf`, :ref:`renewable_cf`, :ref:`lines_cf`

Inputs
------

- ``resources/costs.csv``: The database of cost assumptions for all included technologies for specific years from various sources; e.g. discount rate, lifetime, investment (CAPEX), fixed operation and maintenance (FOM), variable operation and maintenance (VOM), fuel costs, efficiency, carbon-dioxide intensity.
- ``data/hydro_capacities.csv``, or the table given by ``hydro_capacities``: Hydropower plant store/discharge power capacities, energy storage capacity, and average hourly inflow by country. Used to estimate ``max_hours`` of hydro reservoirs without a reported duration.

    .. image:: /img/hydrocapacities.png

- ``resources/demand_profiles.csv``: a csv file containing the demand profile associated with buses
- ``resources/shapes/gadm_shapes.geojson``: confer :ref:`shapes`
- ``resources/powerplants.csv``: confer :ref:`powerplants`
- ``resources/profile_{}.nc``: all technologies in ``config["renewables"].keys()``, confer :ref:`renewableprofiles`
- ``networks/base.nc``: confer :ref:`base`

Outputs
-------

- ``networks/elec.nc``:

    .. image:: /img/elec.png
            :width: 75 %
            :align: center

Description
-----------

The rule :mod:`add_electricity` ties all the different data inputs from the preceding rules together into a detailed PyPSA network that is stored in ``networks/elec.nc``. It includes:

- today's transmission topology and transfer capacities (in future, optionally including lines which are under construction according to the config settings ``lines: under_construction`` and ``links: under_construction``),
- today's thermal and hydro power generation capacities (for the technologies listed in the config setting ``electricity: conventional_carriers``), and
- today's load time-series (upsampled in a top-down approach according to population and gross domestic product)

It further adds extendable ``generators`` with **zero** capacity for

- photovoltaic, onshore and AC- as well as DC-connected offshore wind installations with today's locational, hourly wind and solar capacity factors (but **no** current capacities),
- additional open- and combined-cycle gas turbines (if ``OCGT`` and/or ``CCGT`` is listed in the config setting ``electricity: extendable_carriers``)
"""

import geopandas as gpd
import numpy as np
import pandas as pd
import powerplantmatching as pm
import pypsa
import xarray as xr
from _helpers import (
    configure_logging,
    create_logger,
    read_csv_nafix,
    sanitize_carriers,
    sanitize_locations,
    update_p_nom_max,
)
from powerplantmatching.export import map_country_bus
from utility_custom_features import (
    add_biomass_potential,
    disaggregate_plants,
    set_existing_thermal_zero_mc,
)

idx = pd.IndexSlice

from hydro_cascade import (
    match_cascade_plants_to_powerplants,
    validate_cascade_topology,
)
from hydro_utils import resolve_hydraulic_heads

logger = create_logger(__name__)


def _add_missing_carriers_from_costs(n, costs, carriers):
    missing_carriers = pd.Index(carriers).difference(n.carriers.index)
    if missing_carriers.empty:
        return

    emissions_cols = (
        costs.columns.to_series().loc[lambda s: s.str.endswith("_emissions")].values
    )
    suptechs = missing_carriers.str.split("-").str[0]
    emissions = costs.loc[suptechs, emissions_cols].fillna(0.0)
    emissions.index = missing_carriers
    n.add("Carrier", emissions.index, **emissions)


def load_powerplants(
    ppl_fn: str,
    costs: pd.DataFrame = None,
    fill_values: dict = None,
    grouping_years: list = None,
) -> pd.DataFrame:
    """
    Load and preprocess powerplant matching data, fill missing datein/dateout, and assign grouping years.
    Parameters
    ----------
    ppl_fn : str
        Path to powerplant matching csv file.
    costs : pd.DataFrame
        DataFrame containing technology costs.
    fill_values : dict
        Dictionary containing default values for lifetime.
    grouping_years : list
        List of years to group build years into.

    Returns
    -------
    ppl : pd.DataFrame
        Power plant list DataFrame.
    """
    carrier_dict = {
        "ocgt": "OCGT",
        "ccgt": "CCGT",
        "bioenergy": "biomass",
        "ccgt, thermal": "CCGT",
        "hard coal": "coal",
    }
    ppl = (
        read_csv_nafix(ppl_fn, index_col=0, dtype={"bus": "str"})
        .powerplant.to_pypsa_names()
        .powerplant.convert_country_to_alpha2()
        .rename(columns=str.lower)
        .replace({"carrier": carrier_dict})
    )

    # # split wind by technology; offshore uses the generic "offwind" cost entry
    ppl.loc[ppl.technology == "Offshore", "carrier"] = "offwind"
    ppl.loc[ppl.technology == "Onshore", "carrier"] = "onwind"
    ppl.loc[ppl.carrier == "wind", "carrier"] = "onwind"  # unknown technology

    # drop powerplants with null capacity
    null_ppls = ppl[ppl.p_nom <= 0]
    if not null_ppls.empty:
        logger.warning(f"Drop powerplants with null capacity: {list(null_ppls.name)}.")
        ppl = ppl.drop(null_ppls.index)

    # Fill missing datein and dateout columns
    if costs is not None and fill_values is not None:
        ppl = fill_datein_dateout(ppl, costs, fill_values)
    # Fill missing or invalid efficiencies
    if costs is not None:
        ppl = fill_efficiency(ppl, costs)
    # Assign grouping years
    if grouping_years is not None:
        ppl["grouping_year"] = get_grouping_year(ppl["datein"], grouping_years)

    return ppl


def fill_datein_dateout(
    ppl: pd.DataFrame, costs: pd.DataFrame, fill_values: dict
) -> pd.DataFrame:
    """
    Fill missing datein and dateout values in ppl DataFrame.

    Parameters
    ----------
    ppl : pd.DataFrame
        Dataframe containing power plants.
    costs : pd.DataFrame
        DataFrame containing cost assumptions.
    fill_values : dict
        Dictionary containing default values for lifetime.

    Returns
    -------
    ppl : pd.DataFrame
        Power plant list DataFrame with filled missing datein and dateout columns.
    """
    # Fill missing datein with mean build year per technology
    if ppl["datein"].isna().any():
        missing_datein = ppl[ppl["datein"].isna()].index
        mean_datein = ppl.groupby("carrier")["datein"].mean()
        ppl.loc[missing_datein, "datein"] = ppl.loc[missing_datein, "carrier"].map(
            mean_datein
        )
        logger.warning(
            f"Filling missing 'datein' for {len(missing_datein)} powerplants with mean build year per technology."
        )

        # Check if there are still missing datein values after carrier mean filling
        if ppl["datein"].isna().any():
            still_missing = ppl[ppl["datein"].isna()].index
            raise ValueError(
                f"Could not fill 'datein' for {len(still_missing)} powerplants by averaging over technology. Please provide explicit 'datein' values for these powerplants."
            )

    # Fill missing dateout based on lifetime from costs DataFrame
    if ppl["dateout"].isna().any():
        missing_dateout = ppl[ppl["dateout"].isna()].index
        ppl.loc[missing_dateout, "dateout"] = ppl.loc[
            missing_dateout, "datein"
        ] + ppl.loc[missing_dateout, "carrier"].map(costs["lifetime"]).fillna(
            fill_values["lifetime"]
        )
        logger.warning(
            f"Filling missing 'dateout' for {len(missing_dateout)} powerplants based on 'datein' and technology lifetimes."
        )

    return ppl


def fill_efficiency(ppl: pd.DataFrame, costs: pd.DataFrame) -> pd.DataFrame:
    """
    Fill missing or invalid efficiencies in ppl DataFrame.

    Existing efficiencies (e.g. from custom_powerplants.csv) are kept if they
    lie in (0, 1]. Otherwise the default per-carrier value from costs is used.

    Parameters
    ----------
    ppl : pd.DataFrame
        Dataframe containing power plants.
    costs : pd.DataFrame
        DataFrame containing cost assumptions with an "efficiency" column.

    Returns
    -------
    ppl : pd.DataFrame
        Power plant list DataFrame with valid efficiencies.
    """
    missing = ppl["efficiency"].isna()
    invalid = ~ppl["efficiency"].between(0, 1, inclusive="right") & ~missing

    fill = missing | invalid
    ppl.loc[fill, "efficiency"] = ppl.loc[fill, "carrier"].map(costs["efficiency"])

    logger.info(
        f"Using plant-specific efficiencies from powerplants.csv,"
        f"filling {int(missing.sum())} missing efficiencies from the costs file."
    )

    if invalid.any():
        logger.warning(
            f"{int(invalid.sum())} powerplants have efficiencies outside (0, 1];"
            "falling back to default values from the cost table."
        )

    return ppl


def attach_load(n, demand_profiles):
    """
    Add load profiles to network buses.

    Parameters
    ----------
    n: pypsa network

    demand_profiles: str
        Path to csv file of elecric demand time series, e.g. "resources/demand_profiles.csv"
        Demand profile has snapshots as rows and bus names as columns.

    Returns
    -------
    n : pypsa network
        Now attached with load time series
    """
    demand_df = read_csv_nafix(demand_profiles, index_col=0, parse_dates=True)

    n.add("Load", demand_df.columns, bus=demand_df.columns, p_set=demand_df)


def attach_dc_costs(lines_or_links, costs, length_factor=1.0, simple_hvdc_costs=False):
    if lines_or_links.empty:
        return

    if lines_or_links.loc[lines_or_links.carrier == "DC"].empty:
        return

    dc_b = lines_or_links.carrier == "DC"
    if simple_hvdc_costs:
        costs = (
            lines_or_links.loc[dc_b, "length"]
            * length_factor
            * costs.at["HVDC overhead", "capital_cost"]
        )
    else:
        costs = (
            lines_or_links.loc[dc_b, "length"]
            * length_factor
            * (
                (1.0 - lines_or_links.loc[dc_b, "underwater_fraction"])
                * costs.at["HVDC overhead", "capital_cost"]
                + lines_or_links.loc[dc_b, "underwater_fraction"]
                * costs.at["HVDC submarine", "capital_cost"]
            )
            + costs.at["HVDC inverter pair", "capital_cost"]
        )
    lines_or_links.loc[dc_b, "capital_cost"] = costs


def update_transmission_costs(n, costs, length_factor=1.0, simple_hvdc_costs=False):
    n.lines["capital_cost"] = (
        n.lines["length"] * length_factor * costs.at["HVAC overhead", "capital_cost"]
    )

    attach_dc_costs(
        lines_or_links=n.links,
        costs=costs,
        length_factor=length_factor,
        simple_hvdc_costs=simple_hvdc_costs,
    )
    attach_dc_costs(
        lines_or_links=n.lines,
        costs=costs,
        length_factor=length_factor,
        simple_hvdc_costs=simple_hvdc_costs,
    )


def get_grouping_year(build_year: int, grouping_years: list) -> int:
    """
    Map build_year to the nearest grouping year bin.

    Each build year is assigned to the first grouping year that is greater
    than or equal to it (i.e. the right edge of its bin).

    Example:
        grouping_years = [1980, 2000, 2010, 2015, 2020]
        build_year = 2012 → returns 2015
        build_year = 2018 → returns 2020
    """
    indices = np.digitize(build_year, grouping_years, right=True)
    return np.take(grouping_years, indices)


def aggregate_ppl_by_bus_carrier_year(ppl: pd.DataFrame) -> pd.DataFrame:
    """
    Aggregate power plants by (bus, carrier, grouping_year).

    Creates a new carrier name with grouping year suffix (e.g., "CCGT-2020")
    and aggregates capacity and other attributes.

    Parameters
    ----------
    ppl : pd.DataFrame
        Power plant DataFrame with columns: bus, carrier, grouping_year,
        p_nom, efficiency, marginal_cost, datein, dateout and so on.

    Returns
    -------
    pd.DataFrame
        Aggregated power plants with columns: bus, carrier, carrier_gy,
        p_nom, efficiency, marginal_cost, build_year, lifetime.

    Example
    -------
    Input:
        bus    carrier  grouping_year  p_nom
        bus1   CCGT     2015           100
        bus1   CCGT     2015           200
        bus1   CCGT     2020           150

    Output:
        bus    carrier  carrier_gy   p_nom
        bus1   CCGT     CCGT-2015    300
        bus1   CCGT     CCGT-2020    150
    """
    # Add grouping year to carrier name
    ppl = ppl.copy()
    ppl["carrier_gy"] = ppl["carrier"] + "-" + ppl["grouping_year"].astype(str)

    # Group by (bus, carrier_gy) and aggregate
    agg_dict = {
        "carrier": "first",
        "p_nom": "sum",
        "datein": "mean",
        "dateout": "mean",
        "max_hours": "mean",
    }

    if "marginal_cost" in ppl.columns:
        agg_dict["marginal_cost"] = "mean"
    if "capital_cost" in ppl.columns:
        agg_dict["capital_cost"] = "mean"
    if "efficiency" in ppl.columns:
        agg_dict["efficiency"] = "mean"
    if "country" in ppl.columns:
        agg_dict["country"] = "first"

    ppl_grouped = ppl.groupby(["bus", "carrier_gy"]).agg(agg_dict).reset_index()

    # Calculate build_year and lifetime
    ppl_grouped["build_year"] = ppl_grouped["datein"].astype(int)
    ppl_grouped["lifetime"] = (ppl_grouped["dateout"] - ppl_grouped["datein"]).fillna(
        np.inf
    )

    # Set index as "bus carrier_gy"
    ppl_grouped = ppl_grouped.set_index(
        ppl_grouped["bus"] + " " + ppl_grouped["carrier_gy"]
    )

    return ppl_grouped


def aggregate_inflow_by_group(
    ppl: pd.DataFrame,
    ppl_grouped: pd.DataFrame,
    inflow_t: pd.DataFrame,
) -> pd.DataFrame:
    """
    Aggregate inflow time series by (bus, carrier, grouping_year) groups.

    Parameters
    ----------
    ppl : pd.DataFrame
        Original (ungrouped) power plant DataFrame with columns: bus, carrier, grouping_year.
    ppl_grouped : pd.DataFrame
        Aggregated power plant DataFrame with columns: bus, carrier, carrier_gy.
    inflow_t : pd.DataFrame
        Inflow time series DataFrame with plant indices as columns.

    Returns
    -------
    pd.DataFrame
        Aggregated inflow time series with ppl_grouped indices as columns.
    """
    inflow_dict = {}
    for idx in ppl_grouped.index:
        bus = ppl_grouped.at[idx, "bus"]
        carrier_gy = ppl_grouped.at[idx, "carrier_gy"]
        grouping_year = int(carrier_gy.rsplit("-", 1)[1])
        carrier = ppl_grouped.at[idx, "carrier"]

        mask = (
            (ppl["bus"] == bus)
            & (ppl["carrier"] == carrier)
            & (ppl["grouping_year"] == grouping_year)
        )
        original_plants = ppl[mask].index
        valid_plants = original_plants[original_plants.isin(inflow_t.columns)]

        if not valid_plants.empty:
            inflow_dict[idx] = inflow_t[valid_plants].sum(axis=1)

    return pd.DataFrame(inflow_dict, index=inflow_t.index)


def get_irena_targets_for_carrier(
    carrier: str,
    estimate_renewable_capacities_config: dict,
    countries: list,
) -> pd.Series:
    """
    Return IRENA installed capacity targets for a given carrier as a Series
    indexed by country (MW).

    The function reads IRENASTAT installed capacity data using the existing
    `estimate_renewable_capacities` configuration.
    Offshore wind is mapped entirely to offwind-ac.
    """
    if not estimate_renewable_capacities_config:
        return pd.Series(dtype=float)

    stats = estimate_renewable_capacities_config.get("stats")
    year = estimate_renewable_capacities_config.get("year")
    tech_map = estimate_renewable_capacities_config.get("technology_mapping", {})

    if not stats or stats != "irena":
        return pd.Series(dtype=float)

    if not countries or not tech_map:
        return pd.Series(dtype=float)

    # Read IRENASTAT exactly as in the legacy implementation
    capacities = pm.data.IRENASTAT().powerplant.convert_country_to_alpha2()

    missing = list(set(countries).difference(capacities.Country.unique()))
    if missing:
        logger.info(
            f"The countries {missing} are not provided in the IRENA stats and hence not scaled"
        )

    capacities = capacities.query(
        "Year == @year and Technology in @tech_map.keys() and Country in @countries"
    )

    if capacities.empty:
        return pd.Series(0.0, index=countries)

    capacities = capacities.groupby(["Technology", "Country"]).Capacity.sum()

    targets = pd.Series(0.0, index=countries, dtype=float)

    for ppm_technology, techs in tech_map.items():
        # Offshore is entirely mapped to offwind-ac
        mapped_techs = [
            "offwind-ac" if tech == "offwind-dc" else tech for tech in techs
        ]

        if carrier not in mapped_techs:
            continue

        if ppm_technology not in capacities.index.get_level_values(0):
            logger.info(
                f"technology {ppm_technology} is not provided by {stats} and therefore not estimated"
            )
            continue

        targets = targets.add(
            capacities.loc[ppm_technology].reindex(countries, fill_value=0.0),
            fill_value=0.0,
        )

    return targets


def attach_wind_and_solar(
    n: pypsa.Network,
    costs: pd.DataFrame,
    ppl: pd.DataFrame,
    input_files: dict,
    carriers: set,
    extendable_carriers: dict,
    line_length_factor: float,
) -> None:
    """
    Attach wind and solar generators.

    Existing capacities are taken from powerplants.csv and spatialized to buses.
    National capacity gaps with respect to IRENA targets are filled and
    redistributed uniformly across buses within each country.

    Offshore wind is treated entirely as offwind-ac.

    Parameters
    ----------
    n : pypsa.Network
        The PyPSA network to modify.
    costs : pd.DataFrame
        DataFrame containing technology costs.
    ppl : pd.DataFrame
        Power plant DataFrame.
    input_files : dict
        Snakemake input object containing renewable profile files.
    carriers : set
        Set of renewable carriers to be added.
    extendable_carriers : dict
        Dictionary of extendable carriers for different component types.
    line_length_factor : float
        Factor to adjust line lengths for connection cost calculations.

    Returns
    -------
    None
    """
    carriers = set(carriers) - {"hydro"}
    _add_missing_carriers_from_costs(n, costs, carriers)

    df = ppl.rename(columns={"country": "Country"}).copy()

    # Force offshore to offwind-ac
    df.loc[df.carrier == "offwind", "carrier"] = "offwind-ac"

    estimate_cfg = snakemake.params.electricity.get("estimate_renewable_capacities", {})
    countries = snakemake.params.countries

    for carrier in carriers:
        with xr.open_dataset(getattr(input_files, "profile_" + carrier)) as ds:
            if ds.indexes["bus"].empty:
                continue

            supcarrier = carrier.split("-", 2)[0]

            if supcarrier == "offwind":
                underwater_fraction = ds["underwater_fraction"].to_pandas()
                connection_cost = (
                    line_length_factor
                    * ds["average_distance"].to_pandas()
                    * (
                        underwater_fraction
                        * costs.at[carrier + "-connection-submarine", "capital_cost"]
                        + (1.0 - underwater_fraction)
                        * costs.at[carrier + "-connection-underground", "capital_cost"]
                    )
                )
                capital_cost = (
                    costs.at["offwind", "capital_cost"]
                    + costs.at[carrier + "-station", "capital_cost"]
                    + connection_cost
                )

                logger.info(
                    "Added connection cost of {:0.0f}-{:0.0f} {}/MW/a to {}".format(
                        connection_cost.min(),
                        connection_cost.max(),
                        snakemake.config["costs"]["output_currency"],
                        carrier,
                    )
                )
            else:
                capital_cost = costs.at[carrier, "capital_cost"]

            # Existing capacity from powerplants.csv
            ppl_carrier = df.query("carrier == @carrier")

            if not ppl_carrier.empty:
                valid = ppl_carrier[ppl_carrier.bus.isin(n.buses.index)].copy()
                missing = ppl_carrier[~ppl_carrier.bus.isin(n.buses.index)].copy()

                if not missing.empty:
                    bus_coords = n.buses.loc[ds.indexes["bus"], ["x", "y"]]

                    reassigned = 0
                    for _, row in missing.iterrows():
                        if pd.isna(row.lon) or pd.isna(row.lat):
                            continue

                        dist = (bus_coords.x - row.lon) ** 2 + (
                            bus_coords.y - row.lat
                        ) ** 2
                        row.bus = dist.idxmin()
                        valid = pd.concat(
                            [valid, pd.DataFrame([row])], ignore_index=False
                        )
                        reassigned += 1

                    if reassigned > 0:
                        logger.info(
                            f"{carrier}: reassigned {reassigned} plants without valid bus."
                        )

                caps_existing = (
                    valid.groupby("bus")["p_nom"]
                    .sum()
                    .reindex(ds.indexes["bus"], fill_value=0.0)
                )
            else:
                caps_existing = pd.Series(0.0, index=ds.indexes["bus"])

            p_max_pu = ds["profile"].transpose("time", "bus").to_pandas()
            p_nom_max = ds["p_nom_max"].to_pandas()
            weight = ds["weight"].to_pandas()

            # Gap filling using IRENA
            caps_final = caps_existing.copy()

            targets = get_irena_targets_for_carrier(
                carrier=carrier,
                estimate_renewable_capacities_config=estimate_cfg,
                countries=countries,
            )

            if not targets.empty:
                buses_country = n.buses.loc[ds.indexes["bus"], "country"]
                existing_by_country = caps_existing.groupby(buses_country).sum()
                gap_by_country = targets.sub(existing_by_country, fill_value=0.0).clip(
                    lower=0.0
                )

                if gap_by_country.sum() > 0:
                    for country, gap in gap_by_country.items():
                        if gap <= 0:
                            continue

                        buses_c = buses_country[buses_country == country].index
                        if len(buses_c) == 0:
                            logger.warning(
                                f"{carrier}: no buses found for country {country}, "
                                f"cannot redistribute {gap/1e3:.2f} GW from IRENA."
                            )
                            continue

                        add_per_bus = gap / len(buses_c)
                        caps_final.loc[buses_c] += add_per_bus

                existing_total = caps_existing.sum()
                target_total = targets.sum()
                gap_total = caps_final.sum() - caps_existing.sum()

                logger.info(
                    f"{carrier}: existing from powerplants = {existing_total/1e3:.2f} GW, "
                    f"IRENA target = {target_total/1e3:.2f} GW, "
                    f"gap filled = {gap_total/1e3:.2f} GW "
                    f"({100 * gap_total / max(target_total, 1):.1f}% of total)."
                )

            # Add generators
            suffix = " " + carrier

            renewable_lifetime = (
                costs.at["offwind", "lifetime"]
                if supcarrier == "offwind"
                else costs.at[carrier, "lifetime"]
            )

            n.add(
                "Generator",
                ds.indexes["bus"],
                suffix,
                bus=ds.indexes["bus"],
                carrier=carrier,
                p_nom=caps_final,
                p_nom_min=caps_existing,
                p_nom_extendable=carrier in extendable_carriers["Generator"],
                p_nom_max=p_nom_max,
                p_max_pu=p_max_pu,
                weight=weight,
                marginal_cost=costs.at[supcarrier, "marginal_cost"],
                capital_cost=capital_cost,
                efficiency=costs.at[supcarrier, "efficiency"],
                lifetime=renewable_lifetime,
            )


def attach_conventional_generators(
    n: pypsa.Network,
    costs: pd.DataFrame,
    ppl: pd.DataFrame,
    conventional_carriers: list,
    extendable_carriers: dict,
    renewable_carriers: set,
    conventional_config: list,
    conventional_inputs: dict,
    disaggregate_flag: bool = False,
) -> None:
    """
    Add existing conventional generators to the network and extendable conventional generators at all buses.

    Parameters
    ----------
    n : pypsa.Network
        The PyPSA network to modify.
    costs : pd.DataFrame
        DataFrame containing technology costs.
    ppl : pd.DataFrame
        Power plant DataFrame.
    conventional_carriers : list
        List of conventional carriers to be added.
    extendable_carriers : dict
        Dictionary of extendable carriers for different component types.
    renewable_carriers : set
        Set of renewable carriers.
    conventional_config : list
        List of conventional configuration settings.
    conventional_inputs : dict
        Dictionary of conventional input parameters.

    Returns
    -------
    None
    """
    carriers = set(conventional_carriers) | (
        set(extendable_carriers["Generator"]) - set(renewable_carriers)
    )
    _add_missing_carriers_from_costs(n, costs, carriers)

    ppl = ppl.query("carrier in @carriers").join(costs, on="carrier", rsuffix="_r")

    # Adjust fuel costs to power plant-specific efficiencies.
    ppl["marginal_cost"] += ppl["fuel"] * (
        1 / ppl["efficiency"] - 1 / ppl["efficiency_r"]
    )

    if disaggregate_flag:
        disaggregate_plants(n, ppl, name_fallback="plant", geo_crs=geo_crs)
    else:
        ppl = ppl.rename(index=lambda s: "C" + str(s))

    # Aggregate power plants by (bus, carrier, grouping_year)
    ppl_grouped = aggregate_ppl_by_bus_carrier_year(ppl)

    logger.info(
        "Adding {} existing generators with capacities [GW] \n{}".format(
            len(ppl), ppl.groupby("carrier").p_nom.sum().div(1e3).round(2)
        )
    )

    n.add(
        "Generator",
        ppl_grouped["bus"] + " " + ppl_grouped["carrier_gy"],
        carrier=ppl_grouped["carrier"],
        bus=ppl_grouped["bus"],
        p_nom=ppl_grouped["p_nom"],
        p_nom_extendable=False,
        p_nom_min=ppl_grouped["p_nom"],
        p_nom_max=ppl_grouped["p_nom"],
        efficiency=ppl_grouped["efficiency"],
        marginal_cost=ppl_grouped["marginal_cost"],
        capital_cost=ppl_grouped["capital_cost"],
        build_year=ppl_grouped["build_year"],
        lifetime=ppl_grouped["lifetime"],
    )

    thermal_config = snakemake.config["electricity"].get(
        "existing_thermal_dispatch", {}
    )
    if thermal_config.get("enable", False):
        set_existing_thermal_zero_mc(
            n,
            base_year=thermal_config["base_year"],
            carriers=thermal_config["carriers"],
            plant_factors=thermal_config.get("plant_factors"),
        )

    # Add extendable conventional generators
    extendable_conventional = set(extendable_carriers["Generator"]) - set(
        renewable_carriers
    )

    if extendable_conventional:
        for carrier in extendable_conventional:
            carrier_buses = ppl[ppl.carrier == carrier]["bus"].unique()
            n.add(
                "Generator",
                carrier_buses,
                suffix=" " + carrier,
                carrier=carrier,
                bus=carrier_buses,
                p_nom_extendable=True,
                efficiency=costs.at[carrier, "efficiency"],
                marginal_cost=costs.at[carrier, "marginal_cost"],
                capital_cost=costs.at[carrier, "capital_cost"],
                lifetime=costs.at[carrier, "lifetime"],
            )

        logger.info(f"Added extendable {extendable_conventional} generators.")
    else:
        logger.info("No extendable conventional generators configured.")

    for carrier in conventional_config:
        # Generators with technology affected
        idx = n.generators.query("carrier == @carrier").index

        for attr in list(set(conventional_config[carrier]) & set(n.generators)):
            values = conventional_config[carrier][attr]

            if f"conventional_{carrier}_{attr}" in conventional_inputs:
                # Values affecting generators of technology k country-specific
                # First map generator buses to countries; then map countries to p_max_pu
                values = read_csv_nafix(values, index_col=0).iloc[:, 0]
                bus_values = n.buses.country.map(values)
                n.generators[attr].update(
                    n.generators.loc[idx].bus.map(bus_values).dropna()
                )
            else:
                # Single value affecting all generators of technology k indiscriminantely of country
                n.generators.loc[idx, attr] = values


def apply_nuclear_p_max_pu(n, nuclear_p_max_pu):
    """
    Apply country-level static nuclear p_max_pu limits
    based on historical Energy Availability Factor (IAEA, 2022–2024).

    - If country is in CSV: apply p_max_pu
    - If country is NOT in CSV: keep default p_max_pu = 1.0 and warn
    """

    factors = nuclear_p_max_pu.set_index("country")["factor"].div(100.0)

    gens = n.generators[n.generators.carrier.str.startswith("nuclear", na=False)]
    if gens.empty:
        logger.info("No nuclear generators found: skipping nuclear p_max_pu limits.")
        return

    countries = gens.bus.map(n.buses.country)
    values = countries.map(factors)

    # Countries in model but missing in CSV
    missing = countries[values.isna()].dropna().unique()
    if len(missing) > 0:
        logger.warning(
            "No nuclear p_max_pu data for countries %s: "
            "keeping default p_max_pu = 1.0 for their nuclear generators.",
            ", ".join(sorted(missing)),
        )

    valid = values.notna()
    if not valid.any():
        logger.warning(
            "Nuclear p_max_pu CSV provided, but no matching countries found in the model."
        )
        return

    # Apply static constraint
    n.generators.loc[values.index[valid], "p_max_pu"] = values[valid]

    logger.info(
        "Applied static nuclear p_max_pu to %d nuclear generator(s) "
        "(source: IAEA 2022–2024).",
        valid.sum(),
    )


def attach_hydro(
    n: pypsa.Network,
    costs: pd.DataFrame,
    ppl: pd.DataFrame,
    hydro_capacities: str,
    hydro_min_inflow_pu: float = 1.0,
    cascade_plant_ids: set[str] | None = None,
    disaggregate_flag: bool = False,
    modelblocks: bool = False,
) -> None:
    """
    Add existing hydro powerplants to the network as Hydro Storage units, Run-Of-River generators, and Pumped Hydro storage units.

    Parameters
    ----------
    n : pypsa.Network
        The PyPSA network to modify.
    costs : pd.DataFrame
        DataFrame containing technology costs.
    ppl : pd.DataFrame
        Power plant DataFrame.
    hydro_capacities : str
        Path to the table of hydro capacities by country, in the format of ``data/hydro_capacities.csv``.
    hydro_min_inflow_pu : float, optional
        Energy-to-capacity ratio above which hydro plants of unknown technology are reservoirs.

    Returns
    -------
    None
    """
    if "hydro" not in snakemake.params.renewable:
        return
    c = snakemake.params.renewable["hydro"]
    carriers = c.get("carriers", ["run_of_river", "PHS", "reservoir"])

    _add_missing_carriers_from_costs(n, costs, carriers)

    if disaggregate_flag:
        ppl = (
            ppl.query('carrier == "hydro"')
            .assign(ppl_id=lambda df: df.index)
            .reset_index(drop=True)
        )
        disaggregate_plants(n, ppl, name_fallback="hydro", geo_crs=geo_crs)
    else:
        ppl = (
            ppl.query('carrier == "hydro"')
            .assign(ppl_id=lambda df: df.index)
            .reset_index(drop=True)
            .rename(index=lambda s: str(s) + " hydro")
        )

    # Map technology to carrier before aggregation
    tech_to_carrier = {
        "Run-Of-River": "run_of_river",
        "Pumped Storage": "PHS",
        "Reservoir": "reservoir",
    }
    ppl["carrier"] = ppl["technology"].map(tech_to_carrier)

    # Cascade plants with a stable plant_id are kept individual so that they can
    # later be converted to explicit cascade components after clustering.
    if "plant_id" in ppl.columns:
        plant_ids = ppl["plant_id"].fillna("").astype(str).str.strip()
    else:
        plant_ids = pd.Series("", index=ppl.index)

    ppl["plant_id"] = plant_ids
    cascade_plant_ids = set() if cascade_plant_ids is None else set(cascade_plant_ids)

    available_plant_ids = set(plant_ids[plant_ids.ne("")])
    missing_cascade_ids = cascade_plant_ids - available_plant_ids
    if missing_cascade_ids:
        raise ValueError(
            "Cascade topology references unknown plant_id values: "
            + ", ".join(sorted(missing_cascade_ids))
        )

    cascade_mask = plant_ids.isin(cascade_plant_ids)

    # plant_id acts as the cascade marker in downstream workflow steps.
    ppl.loc[~cascade_mask, "plant_id"] = ""

    cascade_carriers = ["reservoir", "run_of_river"] if modelblocks else ["reservoir"]
    invalid_cascade = ppl.loc[cascade_mask & ~ppl["carrier"].isin(cascade_carriers)]
    if not invalid_cascade.empty:
        raise ValueError(
            "Cascade plant_id refers to an unsupported hydro technology. "
            f"Invalid plants: {', '.join(invalid_cascade.index.astype(str))}"
        )

    duplicate_ids = plant_ids[cascade_mask & plant_ids.duplicated(keep=False)]
    if not duplicate_ids.empty:
        raise ValueError(
            "Cascade plant_id values must be unique. Duplicates: "
            + ", ".join(sorted(duplicate_ids.unique()))
        )

    # Pumped hydro does not require natural inflow profiles.
    phs_raw = ppl[ppl["carrier"] == "PHS"]
    phs = (
        aggregate_ppl_by_bus_carrier_year(phs_raw)
        if not phs_raw.empty
        else pd.DataFrame()
    )

    inflow_required = ppl[
        ppl["carrier"].isin(["run_of_river", "reservoir"]) | ppl["technology"].isna()
    ].copy()

    inflow_t = pd.DataFrame(index=n.snapshots)

    cascade_required_mask = inflow_required["plant_id"].isin(cascade_plant_ids)
    standard_inflow_required = inflow_required.loc[~cascade_required_mask]

    # Cascade plants use their dedicated local-inflow profile and therefore
    # must not depend on availability in the standard hydro profile.
    available_ppl = inflow_required.loc[cascade_required_mask].copy()

    if not standard_inflow_required.empty:
        with xr.open_dataarray(snakemake.input.profile_hydro) as inflow:
            found_plants = standard_inflow_required.ppl_id[
                standard_inflow_required.ppl_id.isin(inflow.indexes["plant"])
            ]
            missing_plants = standard_inflow_required.index.difference(
                found_plants.index
            )

            if not missing_plants.empty:
                total_p_nom = standard_inflow_required.p_nom.sum()
                loss_p_nom = standard_inflow_required.loc[missing_plants, "p_nom"].sum()
                logger.warning(
                    f"'{snakemake.input.profile_hydro}' is missing inflow "
                    f"time-series for {len(missing_plants)} hydro plants. "
                    f"Corresponding plants are dropped, corresponding to a "
                    f"total loss of {loss_p_nom:.2f} MW out of "
                    f"{total_p_nom:.2f} MW."
                )

            available_standard_ppl = standard_inflow_required.loc[
                found_plants.index
            ].copy()
            available_ppl = pd.concat(
                [available_standard_ppl, available_ppl],
                axis=0,
            )

            if not found_plants.empty:
                inflow_t = (
                    inflow.sel(plant=found_plants.values)
                    .assign_coords(plant=found_plants.index)
                    .rename({"plant": "name"})
                    .transpose("time", "name")
                    .to_pandas()
                )

    available_cascade_mask = available_ppl["plant_id"].isin(cascade_plant_ids)

    regular_known = available_ppl[
        ~available_cascade_mask
        & available_ppl["carrier"].isin(["run_of_river", "reservoir"])
    ].copy()

    if not regular_known.empty:
        ppl_grouped = aggregate_ppl_by_bus_carrier_year(regular_known)
        ror = ppl_grouped[ppl_grouped["carrier"] == "run_of_river"]
        hydro = ppl_grouped[ppl_grouped["carrier"] == "reservoir"]
        inflow_agg = aggregate_inflow_by_group(
            regular_known,
            ppl_grouped,
            inflow_t,
        )
    else:
        ror = pd.DataFrame()
        hydro = pd.DataFrame()
        inflow_agg = pd.DataFrame(index=inflow_t.index)

    cascade_hydro = available_ppl[
        available_cascade_mask & available_ppl["carrier"].isin(cascade_carriers)
    ].copy()

    if not cascade_hydro.empty:
        cascade_hydro["build_year"] = cascade_hydro["datein"].astype(int)
        cascade_hydro["lifetime"] = (
            cascade_hydro["dateout"] - cascade_hydro["datein"]
        ).fillna(np.inf)
        cascade_hydro = cascade_hydro.set_index("plant_id", drop=False)

        if modelblocks:
            # Hydraulic inflow is attached only after electrical clustering.
            # The StorageUnits are temporary, individually preserved placeholders.
            inflow_cascade = pd.DataFrame(
                0.0, index=n.snapshots, columns=cascade_hydro.index
            )
            cascade_hydro.loc[cascade_hydro.carrier.eq("run_of_river"), "max_hours"] = (
                0.0
            )
        else:
            with xr.open_dataarray(snakemake.input.profile_hydro_cascade) as inflow:
                missing_cascade_profiles = cascade_hydro.index.difference(
                    inflow.indexes["plant"]
                )
                if not missing_cascade_profiles.empty:
                    raise ValueError(
                        "Cascade inflow profile is missing plants: "
                        + ", ".join(missing_cascade_profiles.astype(str))
                    )

                inflow_cascade = (
                    inflow.sel(plant=cascade_hydro.index.tolist())
                    .transpose("time", "plant")
                    .to_pandas()
                )
    else:
        inflow_cascade = pd.DataFrame(index=inflow_t.index)

    tbd = available_ppl[available_ppl.technology.isna()]

    # Heuristics for missing hydro technologies
    if not tbd.empty:
        inflow_pu_limit = inflow_t[tbd.index].mean() / tbd["p_nom"]
        mask_reservoir = inflow_pu_limit >= hydro_min_inflow_pu
        mask_ror = ~mask_reservoir
        to_be_hydro = tbd[mask_reservoir].copy()
        to_be_ror = tbd[mask_ror].copy()

        to_be_hydro.loc[:, "carrier"] = "reservoir"
        to_be_ror.loc[:, "carrier"] = "run_of_river"

        to_be_ror_grouped = aggregate_ppl_by_bus_carrier_year(to_be_ror)
        to_be_hydro_grouped = aggregate_ppl_by_bus_carrier_year(to_be_hydro)

        inflow_agg_ror = aggregate_inflow_by_group(
            to_be_ror,
            to_be_ror_grouped,
            inflow_t,
        )
        inflow_agg_hydro = aggregate_inflow_by_group(
            to_be_hydro,
            to_be_hydro_grouped,
            inflow_t,
        )

        regular_ror = pd.concat(
            [
                regular_known[regular_known["carrier"] == "run_of_river"],
                to_be_ror,
            ]
        )
        regular_hydro = pd.concat(
            [
                regular_known[regular_known["carrier"] == "reservoir"],
                to_be_hydro,
            ]
        )

        ror = (
            aggregate_ppl_by_bus_carrier_year(regular_ror)
            if not regular_ror.empty
            else pd.DataFrame()
        )
        hydro = (
            aggregate_ppl_by_bus_carrier_year(regular_hydro)
            if not regular_hydro.empty
            else pd.DataFrame()
        )

        inflow_agg = (
            pd.concat(
                [inflow_agg, inflow_agg_ror, inflow_agg_hydro],
                axis=1,
            )
            .T.groupby(level=0)
            .sum()
            .T
        )

        logger.info(
            f"Identified {len(tbd)} hydro powerplants with unknown technology.\n"
            f"Hydropower plants with energy-to-capacity ratio "
            f"≥ {hydro_min_inflow_pu} are classified as 'Reservoir'. "
            f"The rest are 'Run-Of-River'.\n"
            f"Reservoir: {mask_reservoir.sum()} \n"
            f"Run-Of-River: {mask_ror.sum()}"
        )

    if not cascade_hydro.empty:
        collision = hydro.index.intersection(cascade_hydro.index)
        if not collision.empty:
            raise ValueError(
                "Cascade plant_id collides with an aggregated hydro component: "
                + ", ".join(collision.astype(str))
            )

        hydro = pd.concat([hydro, cascade_hydro], sort=False)
        inflow_agg = pd.concat([inflow_agg, inflow_cascade], axis=1)

    if "run_of_river" in carriers and not ror.empty:
        n.add(
            "Generator",
            ror.index,
            carrier=ror["carrier"],
            bus=ror["bus"],
            p_nom=ror["p_nom"],
            p_nom_extendable=False,
            efficiency=ror["efficiency"],
            capital_cost=costs.at["run_of_river", "capital_cost"],
            weight=ror["p_nom"],
            p_max_pu=(
                inflow_agg[ror.index]
                .divide(ror["p_nom"], axis=1)
                .where(lambda df: df <= 1.0, other=1.0)
            ),
            build_year=ror["build_year"],
            lifetime=ror["lifetime"],
        )

        logger.info(
            f"Added {len(ror)} run-of-river generators with {ror['p_nom'].sum() / 1e3:.2f} GW"
        )

    if "PHS" in carriers and not phs.empty:
        # fill missing max hours (0 or NaN) to config value and
        # assume no natural inflow due to lack of data
        max_hours = c["PHS_max_hours"]
        phs = phs.replace({"max_hours": {0: max_hours, np.nan: max_hours}})
        n.add(
            "StorageUnit",
            phs.index,
            carrier=phs["carrier"],
            bus=phs["bus"],
            p_nom=phs["p_nom"],
            p_nom_extendable=False,
            capital_cost=costs.at["PHS", "capital_cost"],
            max_hours=phs["max_hours"],
            efficiency_store=np.sqrt(costs.at["PHS", "efficiency"]),
            efficiency_dispatch=np.sqrt(costs.at["PHS", "efficiency"]),
            cyclic_state_of_charge=True,
            build_year=phs["build_year"],
            lifetime=phs["lifetime"],
        )

        logger.info(
            f"Added {len(phs)} PHS storage units with {phs['p_nom'].sum() / 1e3:.2f} GW"
        )

    if modelblocks and "reservoir" not in carriers and not hydro.empty:
        hydro = hydro.loc[hydro.carrier.ne("reservoir")]
    if ("reservoir" in carriers or modelblocks) and not hydro.empty:
        hydro_max_hours = c.get("hydro_max_hours")
        hydro_stats = (
            read_csv_nafix(
                hydro_capacities,
                comment="#",
                na_values=["-"],
                index_col=0,
            )
            .groupby("Country")
            .sum()
        )
        e_target = hydro_stats["E_store[TWh]"].clip(lower=0.2) * 1e6
        e_installed = hydro.eval("p_nom * max_hours").groupby(hydro.country).sum()
        e_missing = e_target - e_installed
        missing_mh_i = hydro.query("max_hours.isnull()").index

        if hydro_max_hours == "energy_capacity_totals_by_country":
            max_hours_country = (
                e_missing / hydro.loc[missing_mh_i].groupby("country").p_nom.sum()
            )

        elif hydro_max_hours == "estimate_by_large_installations":
            max_hours_country = (
                hydro_stats["E_store[TWh]"] * 1e3 / hydro_stats["p_nom_discharge[GW]"]
            )

        max_hours_country.clip(lower=0, inplace=True)

        missing_countries = pd.Index(hydro["country"].unique()).difference(
            max_hours_country.dropna().index
        )
        hydro_max_hours_default = c.get("hydro_max_hours_default", 6.0)
        if not missing_countries.empty:
            logger.warning(
                f"Assuming max_hours={hydro_max_hours_default} for hydro reservoirs in the countries: "
                "{}".format(", ".join(missing_countries))
            )
        hydro_max_hours = hydro.max_hours.where(
            hydro.max_hours > 0, hydro.country.map(max_hours_country)
        ).fillna(hydro_max_hours_default)

        capital_cost = (
            costs.at["reservoir", "capital_cost"]
            if c.get("hydro_capital_cost")
            else 0.0
        )
        marginal_cost = costs.at["reservoir", "marginal_cost"]
        efficiency_dispatch = costs.at["reservoir", "efficiency"]
        if modelblocks:
            reservoir = hydro.carrier.ne("run_of_river")
            hydro_max_hours = hydro_max_hours.where(reservoir, 0.0)
            capital_cost = pd.Series(capital_cost, index=hydro.index).where(
                reservoir, costs.at["run_of_river", "capital_cost"]
            )
            marginal_cost = pd.Series(marginal_cost, index=hydro.index).where(
                reservoir, 0.0
            )
            efficiency_dispatch = pd.Series(
                efficiency_dispatch, index=hydro.index
            ).where(reservoir, hydro.efficiency)

        n.add(
            "StorageUnit",
            hydro.index,
            carrier=hydro["carrier"],
            bus=hydro["bus"],
            p_nom=hydro["p_nom"],
            p_nom_extendable=False,
            max_hours=hydro_max_hours,
            capital_cost=capital_cost,
            marginal_cost=marginal_cost,
            p_max_pu=1.0,  # dispatch
            p_min_pu=0.0,  # store
            efficiency_dispatch=efficiency_dispatch,
            efficiency_store=0.0,
            cyclic_state_of_charge=True,
            inflow=inflow_agg[hydro.index],
            build_year=hydro["build_year"],
            lifetime=hydro["lifetime"],
        )

        if "plant_id" in hydro.columns:
            n.storage_units.loc[hydro.index, "plant_id"] = hydro["plant_id"].fillna("")

        if "damheight_m" in hydro.columns:
            n.storage_units.loc[hydro.index, "dam_height_m"] = hydro["damheight_m"]

        if not cascade_hydro.empty and not modelblocks:
            n.storage_units.loc[cascade_hydro.index, "hydraulic_head_m"] = (
                resolve_hydraulic_heads(cascade_hydro)
            )

        logger.info(
            f"Added {len(hydro)} hydro storage units with {hydro['p_nom'].sum() / 1e3:.2f} GW"
        )


def attach_existing_batteries(
    n: pypsa.Network,
    costs: pd.DataFrame,
    ppl: pd.DataFrame,
    battery_techs: dict,
    max_hours: float,
) -> None:
    """
    Add existing battery storage units from powerplants.csv to the network.

    Currently existing batteries are attached as ``StorageUnit`` components on
    the parent AC bus (see issue #1983 and PR #1990). Revert to a Store+Link
    representation once clustering supports stores and links.

    Parameters
    ----------
    n : pypsa.Network
        The PyPSA network to modify.
    costs : pd.DataFrame
        DataFrame containing technology costs.
    ppl : pd.DataFrame
        Power plant DataFrame.
    battery_techs: dict
        A dictionary mapping of battery and its technology parameters.
    max_hours: float
        Amount of time it takes to fully charge batteries from empty if done at maximum power rate.

    Returns
    -------
    None
    """
    # TODO: support more battery technologies beyond Li
    batteries = ppl.query('carrier == "battery" and technology == "Li"')
    if batteries.empty:
        logger.info("No existing batteries found in powerplants.csv.")
        return

    _add_missing_carriers_from_costs(n, costs, ["battery"])

    # Aggregate batteries by (bus, carrier, grouping_year)
    batteries_grouped = aggregate_ppl_by_bus_carrier_year(batteries)

    lookup_inverter = battery_techs["bicharger"]
    inverter_efficiency = costs.at[lookup_inverter, "efficiency"] ** 0.5

    # TODO: make existing-battery representation selectable (StorageUnit
    # or Store+Link). Currently StorageUnit only, because Store+Link extra buses
    # are treated as isolated AC islands during clustering. See issue #1983.

    n.add(
        "StorageUnit",
        batteries_grouped.index,
        bus=batteries_grouped["bus"],
        carrier=batteries_grouped["carrier"],
        p_nom=batteries_grouped["p_nom"],
        p_nom_extendable=False,
        p_nom_min=batteries_grouped["p_nom"],
        p_nom_max=batteries_grouped["p_nom"],
        capital_cost=costs.at["battery", "capital_cost"],
        max_hours=max_hours,
        efficiency_store=inverter_efficiency,
        efficiency_dispatch=inverter_efficiency,
        cyclic_state_of_charge=True,
        marginal_cost=costs.at["battery", "marginal_cost"],
        build_year=batteries_grouped["build_year"],
        lifetime=batteries_grouped["lifetime"],
    )

    logger.info(
        "Added {} existing batteries defined as StorageUnit with total capacity "
        "{:.2f} GW (max_hours={}).".format(
            len(batteries_grouped), batteries_grouped.p_nom.sum() / 1e3, max_hours
        )
    )


def add_nice_carrier_names(n: pypsa.Network, config: dict) -> None:
    """
    Add nice names and colors to carriers.

    Parameters
    ----------
    n : pypsa.Network
        The PyPSA network to modify.
    config : dict
        The configuration dictionary containing plotting settings.

    Returns
    -------
    None
    """
    carrier_i = n.carriers.index
    nice_names = (
        pd.Series(config["plotting"]["nice_names"])
        .reindex(carrier_i)
        .fillna(carrier_i.to_series().str.title())
    )
    n.carriers["nice_name"] = nice_names
    colors = pd.Series(config["plotting"]["tech_colors"]).reindex(carrier_i)

    if colors.isna().any():
        missing_i = list(colors.index[colors.isna()])
        logger.warning(
            f"tech_colors for carriers {missing_i} not defined " "in config."
        )
    n.carriers["color"] = colors


if __name__ == "__main__":
    if "snakemake" not in globals():
        from _helpers import mock_snakemake

        snakemake = mock_snakemake("add_electricity")

    configure_logging(snakemake)

    n = pypsa.Network(snakemake.input.base_network)
    Nyears = n.snapshot_weightings.objective.sum() / 8760.0

    # Snakemake imports:
    demand_profiles = snakemake.input["demand_profiles"]
    disaggregate_flag = snakemake.params.electricity.get(
        "disaggregate_powerplants", False
    )
    geo_crs = snakemake.config.get("crs", {}).get("geo_crs", "EPSG:4326")

    costs = read_csv_nafix(snakemake.input.tech_costs, index_col=0)
    ppl = load_powerplants(
        snakemake.input.powerplants,
        costs,
        snakemake.params.fill_values,
        snakemake.params.existing_capacities["grouping_years_power"],
    )

    if disaggregate_flag:
        raw_ppl = read_csv_nafix(
            snakemake.input.powerplants, index_col=0, dtype={"bus": "str"}
        )
        name_col = next((c for c in raw_ppl.columns if c.lower() == "name"), None)
        if name_col:
            ppl["name"] = raw_ppl[name_col]
    if "renewable_carriers" in snakemake.params.electricity:
        renewable_carriers = set(snakemake.params.electricity["renewable_carriers"])
    else:
        logger.warning(
            "Missing key `renewable_carriers` under config entry `electricity`. "
            "In future versions, this will raise an error. "
            "Falling back to carriers listed under `renewable`."
        )
        renewable_carriers = set(snakemake.params.renewable)

    extendable_carriers = snakemake.params.electricity["extendable_carriers"]

    if not (set(renewable_carriers) & set(extendable_carriers["Generator"])):
        logger.warning(
            "No renewables found in config entry `extendable_carriers`. "
            "In future versions, these have to be explicitly listed. "
            "Falling back to all renewables."
        )

    conventional_carriers = snakemake.params.electricity["conventional_carriers"]
    attach_load(n, demand_profiles)
    update_transmission_costs(n, costs, snakemake.params.length_factor)
    conventional_inputs = {
        k: v for k, v in snakemake.input.items() if k.startswith("conventional_")
    }
    attach_conventional_generators(
        n,
        costs,
        ppl,
        conventional_carriers,
        extendable_carriers,
        renewable_carriers,
        snakemake.params.conventional,
        conventional_inputs,
        disaggregate_flag=disaggregate_flag,
    )
    attach_wind_and_solar(
        n,
        costs,
        ppl,
        snakemake.input,
        renewable_carriers,
        extendable_carriers,
        snakemake.params.length_factor,
    )
    cascade_plant_ids = set()
    cascade_topology_path = snakemake.input.get("hydro_cascade_topology")
    modelblocks = bool(snakemake.input.get("modelblocks_resources"))
    if modelblocks:
        from modelblocks_adapters.hydropower.output_adapter import (
            modelblocks_plant_mapping,
            select_modelblocks_plants,
        )

        hydro_config = snakemake.params.renewable["hydro"]
        selected = select_modelblocks_plants(
            pd.read_parquet(snakemake.input.modelblocks_resources),
            pd.read_parquet(snakemake.input.modelblocks_turbines),
            pd.read_parquet(snakemake.input.modelblocks_transfers),
            snakemake.config["modules"]["hydropower"]["routing_case"],
            hydro_config.get("carriers", ["run_of_river", "PHS", "reservoir"]),
        )
        mapping = modelblocks_plant_mapping(selected)
        ppl["plant_id"] = ppl.index.astype(str).map(mapping).fillna("")
        cascade_plant_ids = set(mapping)
    elif cascade_topology_path:
        cascade_topology = pd.read_csv(cascade_topology_path)
        validate_cascade_topology(cascade_topology)

        # Keep the original powerplant index so that the resolved stable
        # cascade IDs can be propagated back to the full powerplant table.
        resolution_input = ppl.assign(_cascade_source_index=ppl.index)

        cascade_plants = match_cascade_plants_to_powerplants(
            cascade_topology,
            resolution_input,
        )

        if "plant_id" not in ppl.columns:
            ppl["plant_id"] = ""

        for plant_id, plant in cascade_plants.iterrows():
            ppl.loc[plant["_cascade_source_index"], "plant_id"] = plant_id

        cascade_plant_ids = set(cascade_plants.index)

    attach_hydro(
        n,
        costs,
        ppl,
        snakemake.input.hydro_capacities,
        snakemake.params.renewable["hydro"]["hydro_min_inflow_pu"],
        cascade_plant_ids=cascade_plant_ids,
        disaggregate_flag=disaggregate_flag,
        modelblocks=modelblocks,
    )

    attach_existing_batteries(
        n,
        costs,
        ppl,
        snakemake.params.battery_techs,
        snakemake.params.electricity["max_hours"]["battery"],
    )

    if snakemake.params.electricity.get("biomass_potential"):
        _add_missing_carriers_from_costs(n, costs, ["biomass"])
        biomass_gdf = gpd.read_file(snakemake.input.biomass_geojson)
        add_biomass_potential(n, biomass_gdf, costs, geo_crs)

    apply_nuclear_p_max_pu(
        n,
        read_csv_nafix(snakemake.input.nuclear_p_max_pu),
    )

    update_p_nom_max(n)
    add_nice_carrier_names(n, snakemake.config)

    if not ("weight" in n.generators.columns):
        logger.warning(
            "Unexpected missing 'weight' column, which has been manually added. It may be due to missing generators."
        )
        n.generators["weight"] = pd.Series()

    sanitize_carriers(n, snakemake.config)
    if "location" in n.buses:
        sanitize_locations(n)

    n.meta = snakemake.config

    # Log total installed capacities by carrier (GW)
    gen_caps = (
        n.generators.groupby(n.generators.carrier.str.strip().str.lower())
        .p_nom.sum()
        .div(1e3)
        .rename("Generators [GW]")
    )
    sto_caps = (
        n.storage_units.groupby(n.storage_units.carrier.str.strip().str.lower())
        .p_nom.sum()
        .div(1e3)
        .rename("StorageUnits [GW]")
    )

    summary = pd.concat([gen_caps, sto_caps], axis=1).fillna(0).sort_index()

    if not summary.empty:
        logger.info("\nInstalled capacities summary\n%s", summary.round(2))
    else:
        logger.info("No generators or storage units found.")

    n.export_to_netcdf(snakemake.output[0])
