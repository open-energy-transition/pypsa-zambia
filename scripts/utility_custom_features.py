# -*- coding: utf-8 -*-
# SPDX-FileCopyrightText: Contributors to PyPSA-Earth
# SPDX-FileCopyrightText: Open Energy Transition gGmbH
#
# SPDX-License-Identifier: AGPL-3.0-or-later


import logging

import geopandas as gpd
import numpy as np
import pandas as pd
import rasterio
from _helpers import read_csv_nafix
from pyproj import Transformer
from rasterio.features import rasterize
from rasterio.mask import mask
from rasterio.transform import from_bounds
from shapely import wkt
from shapely.ops import transform as shapely_transform

logger = logging.getLogger(__name__)


def add_biomass_potential(n, biomass_gdf, costs, geo_crs):
    """Add extendable biomass generators to Zambian buses.

    biomass_gdf comes from biomass.geojson which has province shapes
    and biomass_mw capacity already merged into one file.
    Each bus gets an equal share of its province's total biomass capacity.
    If a bus already has a biomass generator (e.g. added earlier because
    biomass is in extendable_carriers), we just update its p_nom_max
    instead of adding a duplicate.
    """
    zm_buses = n.buses[n.buses.country == "ZM"]
    zm_bus_points = gpd.GeoDataFrame(
        zm_buses,
        geometry=gpd.points_from_xy(zm_buses.x, zm_buses.y),
        crs=geo_crs,
    )
    biomass_gdf = biomass_gdf.to_crs(geo_crs)
    buses_with_biomass = zm_bus_points.sjoin(
        biomass_gdf[["biomass_mw", "geometry"]], how="left"
    ).dropna(subset=["biomass_mw"])
    buses_per_province = buses_with_biomass["index_right"].value_counts()
    bus_count = buses_with_biomass["index_right"].map(buses_per_province)
    p_nom_max = buses_with_biomass["biomass_mw"] / bus_count
    already_exists = (p_nom_max.index + " biomass").isin(n.generators.index)
    buses_to_update = p_nom_max.index[already_exists]
    buses_to_add = p_nom_max.index[~already_exists]
    n.generators.loc[buses_to_update + " biomass", "p_nom_max"] = p_nom_max[
        buses_to_update
    ].values
    n.add(
        "Generator",
        buses_to_add,
        suffix=" biomass",
        bus=buses_to_add,
        carrier="biomass",
        p_nom=0.0,
        p_nom_extendable=True,
        p_nom_max=p_nom_max[buses_to_add],
        capital_cost=costs.at["biomass", "capital_cost"],
        marginal_cost=costs.at["biomass", "marginal_cost"],
    )


def annual_gwh_to_average_mw(energy_gwh, hours_per_year=8760):
    """Convert annual energy in GWh to average power in MW."""
    return energy_gwh * 1000 / hours_per_year


def load_interconnector_data(countries_path, links_path, substations_path, year=None):
    """Load interconnector input data from CSV files.

    If sapp_countries.csv contains a 'year' column, the row set matching
    *year* is selected.  When *year* is None or not present in the data the
    most recent available year is used as a fallback.
    """
    countries = read_csv_nafix(countries_path)

    if "year" in countries.columns:
        available_years = countries["year"].unique()
        if year is None or year not in available_years:
            if year is not None:
                logger.warning(
                    f"No trade data for year {year} in {countries_path}; "
                    f"falling back to {available_years.max()}."
                )
            year = available_years.max()
        countries = countries[countries["year"] == year].drop(columns=["year"])

    return (
        countries,
        read_csv_nafix(links_path),
        read_csv_nafix(substations_path),
    )


def load_trade_dataset(path, country, year, required_columns):
    """Select country-specific and year-specific trade data from a CSV."""
    data = read_csv_nafix(path)

    required = {"country", "year", *required_columns}
    missing = required.difference(data.columns)

    if missing:
        raise ValueError(f"Missing columns in {path}: {sorted(missing)}")

    return data.loc[
        data["country"].eq(country)
        & pd.to_numeric(data["year"], errors="raise").eq(year)
    ].copy()


def load_trade_overrides(
    country,
    year,
    annual_file=None,
    monthly_file=None,
    capacity_file=None,
):
    """Load optional annual volumes, monthly profiles and capacity overrides."""
    annual = None
    monthly = None
    capacities = {}

    if annual_file:
        data = load_trade_dataset(
            annual_file, country, year, ["imports_gwh", "exports_gwh"]
        )

        if len(data) > 1:
            raise ValueError("Duplicate annual trade records.")

        if not data.empty:
            annual = {
                direction: float(data.iloc[0][f"{direction}_gwh"])
                for direction in ("imports", "exports")
            }

    if monthly_file:
        data = load_trade_dataset(
            monthly_file,
            country,
            year,
            ["month", "imports_gwh", "exports_gwh"],
        )

        data["month"] = pd.to_numeric(data["month"], errors="raise")
        data = data.sort_values("month")

        if data["month"].tolist() != list(range(1, 13)):
            raise ValueError(
                f"Expected twelve unique monthly trade records for {country}, {year}."
            )

        monthly = {
            direction: data[f"{direction}_gwh"].astype(float).tolist()
            for direction in ("imports", "exports")
        }

    if capacity_file:
        data = load_trade_dataset(capacity_file, country, year, ["name", "capacity_mw"])

        if data["name"].duplicated().any():
            raise ValueError("Duplicate interconnector capacity records.")

        capacities = data.set_index("name")["capacity_mw"].astype(float).to_dict()

    return annual, monthly, capacities


def get_modelled_country(n):
    """Identify the country represented by a national network."""
    countries = n.buses.country.dropna()
    countries = countries[countries.ne("")].unique()

    if len(countries) != 1:
        raise ValueError("External trade requires a single modelled country.")

    return countries[0]


def find_nearest_bus(n, lat, lon, distance_crs, country):
    """Return the nearest domestic bus to a given latitude and longitude."""
    buses = n.buses[n.buses["country"] == country].copy()
    buses = gpd.GeoDataFrame(
        buses,
        geometry=gpd.points_from_xy(buses["x"], buses["y"]),
        crs="EPSG:4326",
    ).to_crs(distance_crs)
    target_point = (
        gpd.GeoSeries.from_xy([lon], [lat], crs="EPSG:4326")
        .to_crs(distance_crs)
        .iloc[0]
    )
    distances = buses.geometry.distance(target_point)
    return distances.idxmin()


def add_foreign_buses(n, power_pool_countries):
    """Add neighbouring-country buses to the network."""
    for _, row in power_pool_countries.iterrows():
        country = row["country"]
        if country not in n.buses.index:
            n.add("Bus", country, x=row["lon"], y=row["lat"], carrier="AC")
            n.buses.loc[country, "country"] = country
    return n


def add_cross_border_links(n, power_pool_links, substation_dict, distance_crs, country):
    """Add cross-border links to the network."""
    for _, row in power_pool_links.iterrows():
        name = row["name"]
        if row["from_country"] == country:
            lat, lon = substation_dict[name]
            bus0 = find_nearest_bus(n, lat, lon, distance_crs, country)
        else:
            bus0 = row["from_country"]
        if row["to_country"] == country:
            lat, lon = substation_dict[name]
            bus1 = find_nearest_bus(n, lat, lon, distance_crs, country)
        else:
            bus1 = row["to_country"]

        if name not in n.links.index:
            n.add(
                "Link",
                name,
                bus0=bus0,
                bus1=bus1,
                carrier="AC",
                p_nom=row["capacity_mw"],
                efficiency=1.0,
                p_min_pu=-1.0,
            )
    return n


def build_monthly_trade_profiles(snapshots, monthly_trade_profile):
    """Convert monthly energy shares into hourly profiles per annual GWh."""
    if not isinstance(snapshots, pd.DatetimeIndex):
        raise ValueError("Seasonal trade requires datetime snapshots.")

    if snapshots.year.nunique() != 1:
        raise ValueError("Seasonal trade requires a single snapshot year.")

    months = pd.date_range(
        f"{snapshots.year[0]}-01-01",
        periods=12,
        freq="MS",
    )

    hours = pd.Series(
        months.days_in_month * 24,
        index=months.month,
    )

    profiles = {}

    for direction in ("imports", "exports"):
        values = pd.Series(
            monthly_trade_profile[direction],
            index=months.month,
            dtype=float,
        )

        if not (
            values.ge(0).all() and values.lt(float("inf")).all() and values.sum() > 0
        ):
            raise ValueError(f"Invalid monthly {direction} profile.")

        monthly_power = values / values.sum() * 1000 / hours

        profiles[direction] = pd.Series(
            snapshots.month.map(monthly_power),
            index=snapshots,
        )

    return profiles


def add_trade_components(
    n,
    power_pool_countries,
    hours_per_year=8760,
    monthly_trade_profile=None,
):
    """Add trade components with annual or seasonal profiles."""
    profiles = (
        build_monthly_trade_profiles(n.snapshots, monthly_trade_profile)
        if monthly_trade_profile is not None
        else None
    )

    for _, row in power_pool_countries.iterrows():
        country = row["country"]
        if country not in n.buses.index:
            continue

        load_name = f"import_{country}"
        gen_name = f"export_{country}"

        export_power = annual_gwh_to_average_mw(row["demand_gwh"], hours_per_year)
        import_capacity = annual_gwh_to_average_mw(
            row["generation_gwh"], hours_per_year
        )
        import_availability = 1.0

        if profiles is not None:
            export_power = profiles["exports"] * row["demand_gwh"]
            import_power = profiles["imports"] * row["generation_gwh"]
            import_capacity = import_power.max()

            import_availability = (
                import_power / import_capacity if import_capacity > 0 else 0.0
            )

        if load_name not in n.loads.index:
            n.add(
                "Load",
                load_name,
                bus=country,
                carrier="import",
                p_set=export_power,
            )

        if gen_name not in n.generators.index:
            n.add(
                "Generator",
                gen_name,
                bus=country,
                carrier="export",
                p_nom=import_capacity,
                p_max_pu=import_availability,
                marginal_cost=row["marginal_cost"],
            )

    return n


def add_interconnectors(
    n,
    power_pool_countries,
    power_pool_links,
    substations,
    distance_crs,
    hours_per_year=8760,
    direct_only=False,
    capacity_overrides_mw=None,
    monthly_trade_profile=None,
    trade_overrides_gwh=None,
):
    """Add foreign buses, interconnectors, and trade components to the network.

    If direct_only is enabled, retain only direct connections between
    the modelled country and neighbouring countries.
    """
    country = get_modelled_country(n)

    if direct_only:
        mask = power_pool_links["from_country"].eq(country) ^ power_pool_links[
            "to_country"
        ].eq(country)

        logger.info(
            "Excluding %d links outside the modelled country's borders.",
            (~mask).sum(),
        )

        power_pool_links = power_pool_links.loc[mask].copy()

        if capacity_overrides_mw:
            overrides = pd.Series(capacity_overrides_mw, dtype=float)

            unknown = overrides.index.difference(power_pool_links["name"])
            if len(unknown):
                raise ValueError(f"Unknown direct interconnectors: {list(unknown)}")

            if overrides.isna().any() or overrides.le(0).any():
                raise ValueError("Interconnector capacity overrides must be positive.")

            updated = power_pool_links["name"].map(overrides)

            power_pool_links["capacity_mw"] = updated.fillna(
                power_pool_links["capacity_mw"]
            )

        neighbours = power_pool_links["to_country"].where(
            power_pool_links["from_country"].eq(country),
            power_pool_links["from_country"],
        )

        capacities = power_pool_links.groupby(neighbours)["capacity_mw"].sum()
        total_capacity = capacities.sum()

        if total_capacity <= 0:
            raise ValueError("No direct interconnector capacity available.")

        total_imports = power_pool_countries["generation_gwh"].sum()
        total_exports = power_pool_countries["demand_gwh"].sum()

        original_imports = total_imports

        if trade_overrides_gwh is not None:
            total_imports = float(trade_overrides_gwh["imports"])
            total_exports = float(trade_overrides_gwh["exports"])

            if not all(
                np.isfinite(value) and value >= 0
                for value in (total_imports, total_exports)
            ):
                raise ValueError("Invalid annual trade volume overrides.")

        if total_exports * 1000 / hours_per_year > total_capacity:
            raise ValueError("National export demand exceeds direct transfer capacity.")

        if total_imports * 1000 / hours_per_year > total_capacity:
            raise ValueError(
                "National import availability exceeds direct transfer capacity."
            )

        import_cost = (
            (
                power_pool_countries["generation_gwh"]
                * power_pool_countries["marginal_cost"]
            ).sum()
            / original_imports
            if original_imports > 0
            else 0.0
        )

        power_pool_countries = power_pool_countries.loc[
            power_pool_countries["country"].isin(capacities.index)
        ].copy()

        missing = capacities.index.difference(power_pool_countries["country"])

        if len(missing):
            raise ValueError(
                f"Missing country data for direct interconnectors: {list(missing)}"
            )

        shares = power_pool_countries["country"].map(capacities) / total_capacity

        power_pool_countries["generation_gwh"] = shares * total_imports
        power_pool_countries["demand_gwh"] = shares * total_exports
        power_pool_countries["marginal_cost"] = import_cost

        logger.warning(
            "Allocating national trade to direct interconnectors by capacity: "
            "%.2f GWh import availability and %.2f GWh export demand. "
            "These allocations do not represent observed bilateral flows.",
            total_imports,
            total_exports,
        )

    substation_dict = {
        row["name"]: (row["lat"], row["lon"]) for _, row in substations.iterrows()
    }

    n = add_foreign_buses(n, power_pool_countries)
    n = add_cross_border_links(
        n, power_pool_links, substation_dict, distance_crs, country
    )
    n = add_trade_components(
        n,
        power_pool_countries,
        hours_per_year,
        monthly_trade_profile=monthly_trade_profile,
    )

    return n


def map_buses_from_coords(
    n, df, buses_df=None, distance_crs="EPSG:20935", geo_crs="EPSG:4326"
):
    """Find the nearest bus for each row in df using lat/lon.

    Parameters
    ----------
    n : pypsa.Network
        The network whose buses are used for geo-matching.
    df : pd.DataFrame
        Power plant table. Must contain ``lat`` and ``lon`` columns.
    buses_df : pd.DataFrame or None, optional
        Candidate buses for geo-matching. Defaults to all buses in ``n``.
    distance_crs : str, optional
        Geographic CRS used to measure distances.
    geo_crs : str, optional
        Geographic CRS used to construct GeoDataFrames before reprojection.
    """
    candidates = n.buses if buses_df is None else buses_df
    bus_points = gpd.GeoDataFrame(
        index=candidates.index,
        geometry=gpd.points_from_xy(candidates["x"], candidates["y"]),
        crs=geo_crs,
    ).to_crs(distance_crs)
    plant_points = gpd.GeoDataFrame(
        index=df.index,
        geometry=gpd.points_from_xy(df["lon"], df["lat"]),
        crs=geo_crs,
    ).to_crs(distance_crs)

    return plant_points.geometry.apply(
        lambda plant: bus_points.geometry.distance(plant).idxmin()
    )


def disaggregate_plants(
    n, df, name_fallback="plant", buses_df=None, geo_crs="EPSG:4326"
):
    """Rename df rows to real plant names and assign each to its nearest bus.

    Parameters
    ----------
    n : pypsa.Network
        The network whose buses are used for geo-matching.
    df : pd.DataFrame
        Power plant table. Must contain ``lat`` and ``lon`` columns.
        If a ``name`` column is present, its values are used as the plant name
        prefix in the new index; otherwise ``name_fallback`` is used.
    name_fallback : str, optional
        Prefix used in the new index when a plant has no name (default: "plant").
        E.g. ``name_fallback="hydro"`` produces index entries like ``"hydro-3"``.
    buses_df : pd.DataFrame or None, optional
        Candidate buses for geo-matching. Defaults to all buses in ``n``.
    geo_crs : str, optional
        Geographic CRS used to construct GeoDataFrames before reprojection
        (default: ``"EPSG:4326"``). Should match ``config["crs"]["geo_crs"]``.
    """
    new_names = []
    for i in df.index:
        if "name" in df.columns:
            plant_name = df.loc[i, "name"]
            if plant_name is not None and str(plant_name).strip() != "":
                new_name = str(plant_name) + "-" + str(i)
            else:
                new_name = name_fallback + "-" + str(i)
        else:
            new_name = name_fallback + "-" + str(i)
        new_names.append(new_name)
    df.index = new_names
    df["bus"] = map_buses_from_coords(n, df, buses_df=buses_df, geo_crs=geo_crs)
    return df


def save_excluded_components(n, component, busmap, exclude_carriers):
    """
    Save components we want to protect from aggregation.

    Works for any component type: "Generator", "Load", "StorageUnit", etc.
    Pulls out matching rows, remaps their buses, and saves their time-series.

    Parameters
    ----------
    n : pypsa.Network
        The network containing the components to save.
    component : str
        Component type to filter, e.g. ``"Generator"`` or ``"StorageUnit"``.
    busmap : pd.Series
        Maps old bus names to new bus names (as produced by clustering).
    exclude_carriers : list of str
        Carriers whose components should be saved and excluded from aggregation.

    Returns
    -------
    saved : pd.DataFrame
        Static component table for the excluded components, with buses remapped.
    saved_timeseries : dict of str -> pd.DataFrame
        Time-varying attributes (e.g. ``p_max_pu``) for the excluded components.
        Empty dict if none exist.
    """
    if not exclude_carriers:
        return pd.DataFrame(), {}
    component_table = n.df(component)
    if "carrier" not in component_table.columns:
        return pd.DataFrame(), {}
    is_excluded = component_table.carrier.isin(exclude_carriers)
    if not is_excluded.any():
        return pd.DataFrame(), {}
    saved = component_table[is_excluded].copy()
    saved["bus"] = saved["bus"].replace(busmap)
    list_name = n.components[component]["list_name"]
    ts_container = getattr(n, list_name + "_t")
    saved_timeseries = {}
    for attr in ts_container:
        ts_data = getattr(ts_container, attr)
        if ts_data.empty:
            continue
        cols = ts_data.columns.intersection(saved.index)
        if not cols.empty:
            saved_timeseries[attr] = ts_data[cols]
    return saved, saved_timeseries


def restore_excluded_components(n, component, saved_components, saved_timeseries):
    """
    Put protected components back into the network after aggregation
    """
    if saved_components.empty:
        return
    n.add(component, saved_components.index, **saved_components)
    for attr, data in saved_timeseries.items():
        if not data.empty:
            n._import_series_from_df(data, component, attr)


def busmap_keeps_topology(busmap):
    """
    Check if every bus maps to itself.
    """
    return (busmap.index == busmap.values).all()


def add_mining_data(df_gadm, mining_raster_path):
    """
    Add mining electricity demand (GWh/year) to each province.

    Uses a raster with intensity (MWh/km²/year), clips it to each province,
    converts to total demand, and stores results in df_gadm["mining"].
    """
    df_gadm["mining"] = 0.0
    with rasterio.open(mining_raster_path) as src:
        raster_crs = src.crs.to_string()
        # Transformer from shapes CRS (EPSG:4326) to raster CRS
        transformer = Transformer.from_crs("EPSG:4326", raster_crs, always_xy=True)
        # Pixel area in km²
        pixel_size_m = abs(src.transform.a)
        pixel_area_km2 = (pixel_size_m / 1000.0) ** 2
        for idx, row in df_gadm.iterrows():
            geom = row.geometry
            if geom is None or geom.is_empty:
                continue
            # Reproject geometry to raster CRS before masking
            geom_proj = shapely_transform(transformer.transform, geom)
            # Clip raster to province
            clipped, _ = mask(src, [geom_proj], all_touched=True, nodata=0.0)
            intensity = clipped[0]  # MWh/km²/year
            if intensity.max() == 0:
                continue
            # Total demand (GWh/year)
            df_gadm.loc[idx, "mining"] = (intensity * pixel_area_km2).sum() / 1000.0
    return df_gadm


def load_mining_data(
    provincial_demand_path, mining_polygons_path
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Load mining raster input data from CSV files

    Returns:
    --------
    tuple
        Tuple of dataframes containing mining demand and mining polygons
    """
    return (pd.read_csv(provincial_demand_path), pd.read_csv(mining_polygons_path))


def build_mining_raster(
    provincial_demand,
    mining_polygons,
    output_path,
    resolution=1000,
    geo_crs="EPSG:4326",
    area_crs="ESRI:54009",
):
    """
    Create a mining demand raster for Zambia.

    Arguments
    ---------
    provincial_demand: pd.DataFrame
        columns [province, mining_demand_gwh]
    mining_polygons: pd.DataFrame
        columns [province, area_km2, geometry_wkt].
        Each polygon carries a native "province" field, so demand is assigned by
        direct attribute lookup — no spatial intersection is required.
    output_path: str
        path for the output GeoTIFF file
    resolution: int
        raster resolution in units of area_crs (default: 1000 m)
    geo_crs: str
        CRS of the input WKT geometries (default: EPSG:4326)
    area_crs: str
        CRS used for area calculations and raster output (default: ESRI:54009)

    Returns
    -------
    str
        Path to the saved mining demand raster file

    Notes
    -----
    Output values are in MWh/km²/year.
    """

    demand = provincial_demand.set_index("province")
    mines = mining_polygons
    # Total mining area per province
    mines["province_area_km2"] = mines.groupby("province")["area_km2"].transform("sum")
    # Demand intensity
    mines["demand_mwh_per_km2"] = (
        mines["province"].map(demand["mining_demand_gwh"])
        * 1000
        / mines["province_area_km2"]
    )
    # Convert WKT to geometries, then reproject to area_crs for rasterization
    gdf = gpd.GeoDataFrame(
        mines,
        geometry=mines["geometry_wkt"].apply(wkt.loads),
        crs=geo_crs,
    ).to_crs(area_crs)
    # Derive bounding box from reprojected data
    x_min, y_min, x_max, y_max = gdf.total_bounds
    width = round((x_max - x_min) / resolution)
    height = round((y_max - y_min) / resolution)
    transform = from_bounds(x_min, y_min, x_max, y_max, width, height)
    # Rasterize mining demand
    shapes = zip(gdf.geometry, gdf["demand_mwh_per_km2"])

    raster = rasterize(
        shapes,
        out_shape=(height, width),
        transform=transform,
        fill=0,
        dtype="float32",
    )
    # Save raster
    with rasterio.open(
        output_path,
        "w",
        driver="GTiff",
        height=height,
        width=width,
        count=1,
        dtype="float32",
        crs=area_crs,
        transform=transform,
        nodata=0,
    ) as dst:
        dst.write(raster, 1)

    return output_path


def set_existing_thermal_zero_mc(n, base_year, carriers, plant_factors=None):
    """Force-dispatch existing thermal plants and optionally cap their output."""
    mask = (
        n.generators.carrier.isin(carriers)
        & ~n.generators.p_nom_extendable
        & (n.generators.build_year <= base_year)
    )
    n.generators.loc[mask, "marginal_cost"] = 0.0
    logger.info(f"Zero marginal cost applied to: {n.generators.index[mask].tolist()}")

    for pu_constrained_carrier, pu_factor in (plant_factors or {}).items():
        pu_constrained_carrier_mask = mask & (
            n.generators.carrier == pu_constrained_carrier
        )
        n.generators.loc[pu_constrained_carrier_mask, "p_max_pu"] = pu_factor
        logger.info(
            f"Plant factor {pu_factor:.0%} applied to: {n.generators.index[pu_constrained_carrier_mask].tolist()}"
        )


def apply_capital_cost_overrides(costs, config):
    """Set capital costs directly from config, skipping the annuity formula.
    Use this when the costs in the config are already annualised (EUR/MW/year).
    """
    user_capital_costs = config.get("investment_annualised")
    if user_capital_costs is None:
        return costs
    user_capital_costs = pd.Series(user_capital_costs)
    costs.loc[user_capital_costs.index, "capital_cost"] = user_capital_costs
    logger.info(
        f"Using pre-annualised capital costs for: {user_capital_costs.index.tolist()}"
    )
    return costs
