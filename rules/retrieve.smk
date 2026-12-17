# SPDX-FileCopyrightText:  PyPSA-Earth and PyPSA-Eur Authors
#
# SPDX-License-Identifier: AGPL-3.0-or-later

import os
import requests
from datetime import datetime
from dateutil.relativedelta import relativedelta
from shutil import move, unpack_archive, rmtree, copy2
from zipfile import ZipFile
from scripts._common import dataset_version

country_data = config["costs"].get("country_specific_data", "")
countries = config.get("countries", [])

if country_data and countries == [country_data]:
    cost_directory = f"{country_data}/"
elif country_data:
    cost_directory = f"{country_data}/"
    warnings.warn(
        f"'country_specific_data' is set to '{country_data}', but 'countries' is {countries}. Make sure the '{country_data}' directory exists and that this is intentional."
    )
else:
    cost_directory = ""


if (HYDROBASINS_DATASET := dataset_version("hydrobasins", config))["source"] in [
    "build"
]:

    """
    Rules to download and unzip the data for hydrobasins from HydroBASINS database
    available via https://www.hydrosheds.org/products/hydrobasins

    We are using data from the HydroSHEDS version 1 database
    which is © World Wildlife Fund, Inc. (2006-2022) and has been used herein under license.
    WWF has not evaluated our data pipeline and therefore gives no warranty regarding its
    accuracy, completeness, currency or suitability for any particular purpose.
    Portions of the HydroSHEDS v1 database incorporate data which are the intellectual property
    rights of © USGS (2006-2008), NASA (2000-2005), ESRI (1992-1998), CIAT (2004-2006),
    UNEP-WCMC (1993), WWF (2004), Commonwealth of Australia (2007), and Her Royal Majesty
    and the British Crown and are used under license. The HydroSHEDS v1 database and
    more information are available at https://www.hydrosheds.org.
    """
    suffixes: list = HYDROBASINS_DATASET["region"].split(" ")
    level = config["renewable"]["hydro"]["hydrobasins_level"]

    topology_generation = (
        config["renewable"]["hydro"].get("cascading", {}).get("topology_generation", {})
    )

    def get_hydrobasins(input, output):
        """Merge the hydrobasins files into a single shapefile

        Arguments
        ---------
        input : list
            List of input files to merge
        output : dict
            Dictionary of output files to write the merged shapefile
        """

        import geopandas as gpd
        import pandas as pd

        gpdf_list = []
        logger.info(f"Merging hydrobasins files into: {output}")
        for f_name in input:
            if f_name.endswith(".shp"):
                logger.info(f"Reading hydrobasins file: {f_name}")
                gpdf_list.append(gpd.read_file(f_name))

        merged = gpd.GeoDataFrame(pd.concat(gpdf_list)).drop_duplicates(
            subset="HYBAS_ID", ignore_index=True
        )
        merged.to_file(str(output["shp"]), driver="ESRI Shapefile")

    rule retrieve_hydrobasins:
        message:
            "Retrieving hydrobasins dataset for {wildcards.suffix}"
        input:
            hydro_zip=storage.http(
                f"https://{HYDROBASINS_DATASET['url'].removeprefix('https://').removeprefix('http://')}"
                + "/hybas_{suffix}_lev01-12_v1c.zip",
                keep_local=True,
            ),
        output:
            unzip=directory(
                f"{HYDROBASINS_DATASET['folder']}" + "/hybas_{suffix}_lev01-12_v1c"
            ),
            shp=multiext(
                f"{HYDROBASINS_DATASET['folder']}"
                + "/hybas_{suffix}_lev01-12_v1c"
                + "/hybas_{suffix}_"
                + f"lev{level:02d}_v1c",
                ".dbf",
                ".prj",
                ".sbn",
                ".sbx",
                ".shp",
                ".shp.xml",
                ".shx",
            ),
        run:
            unpack_archive(str(input["hydro_zip"]), output["unzip"])

    rule create_hydrobasins_world:
        message:
            "Aggregate hydrobasins into single dataset"
        input:
            expand(
                f"{HYDROBASINS_DATASET['folder']}"
                + "/hybas_{suffix}_lev01-12_v1c"
                + "/hybas_{suffix}_"
                + f"lev{level:02d}_v1c"
                + "{ext}",
                suffix=suffixes,
                ext=[".dbf", ".prj", ".shp", ".shx"],
            ),
        output:
            shp="data/hydrobasins/hybas_world.shp",
            other=multiext(
                "data/hydrobasins/hybas_world", ".cpg", ".dbf", ".prj", ".shx"
            ),
        run:
            get_hydrobasins(input, output)

    if topology_generation.get("enable", False):
        topology_level = int(topology_generation.get("hydrobasins_level", level))
        if not 1 <= topology_level <= 12:
            raise ValueError(
                "renewable.hydro.cascading.topology_generation."
                "hydrobasins_level must be between 1 and 12."
            )
        topology_hydrobasins_manifest = (
            "data/hydrobasins/"
            f"hybas_cascade_topology_lev{topology_level:02d}.txt"
        )

        rule prepare_hydrobasins_cascade_topology:
            message:
                "Prepare HydroBASINS inputs for cascade topology generation"
            input:
                unpacked=expand(
                    f"{HYDROBASINS_DATASET['folder']}"
                    + "/hybas_{suffix}_lev01-12_v1c",
                    suffix=suffixes,
                ),
            output:
                manifest=topology_hydrobasins_manifest,
            run:
                topology_files = [
                    f"{HYDROBASINS_DATASET['folder']}"
                    + f"/hybas_{suffix}_lev01-12_v1c"
                    + f"/hybas_{suffix}_lev{topology_level:02d}_v1c.shp"
                    for suffix in suffixes
                ]
                missing = [
                    file for file in topology_files if not os.path.exists(file)
                ]
                if missing:
                    raise FileNotFoundError(
                        "Missing HydroBASINS files for cascade topology "
                        f"level {topology_level}: {missing}"
                    )
                with open(output.manifest, "w") as file:
                    file.write("\n".join(topology_files) + "\n")


if (IRENA_DATASET := dataset_version("irena", config))["source"] in ["primary"]:

    rule retrieve_irena_statistics:
        message:
            "Retrieving IRENA energy statistics dataset"
        input:
            irena_xlsx=storage.http(ensure_https(IRENA_DATASET["url"]), keep_local=True),
        output:
            irena_xlsx_local=f"data/IRENA_Statistics_Extract_2025H2.xlsx",
        run:
            copy2(str(input["irena_xlsx"]), output["irena_xlsx_local"])


if (LANDCOVER_DATASET := dataset_version("landcover", config))["source"] in ["primary"]:

    folder = LANDCOVER_DATASET["folder"]
    version = LANDCOVER_DATASET["version"]

    rule retrieve_landcover:
        message:
            "Retrieving landcover dataset"
        input:
            landcover_zip=storage.http(
                ensure_https(LANDCOVER_DATASET["url"]), keep_local=True
            ),
        output:
            unzip=directory(f"{folder}"),
            zips=expand(
                f"{folder}/WDPA_{version}" + "_Public_shp_{index}.zip", index=[0, 1, 2]
            ),
        run:
            unpack_archive(str(input["landcover_zip"]), output["unzip"])

    rule unpack_landcover_zips:
        input:
            zip=f"{folder}/WDPA_{version}" + "_Public_shp_{index}.zip",
        output:
            dir=directory(
                f"data/landcover/world_protected_areas/WDPA_{version}"
                + "_Public_shp_{index}"
            ),
            shp=f"data/landcover/world_protected_areas/WDPA_{version}"
            + "_Public_shp_{index}/WDPA_"
            + f"{version}_Public_shp-points.shp",
        run:
            unpack_archive(str(input["zip"]), output["dir"])

    rule target_landcover:
        input:
            expand(
                f"data/landcover/world_protected_areas/WDPA_{version}_"
                + "Public_shp_{index}"
                + f"/WDPA_{version}_Public_shp-points.shp",
                index=[0, 1, 2],
            ),


# Fallback for configs that do not declare a custom-powerplants version:
# record 514032 is the legacy Zambia powerplants dataset
_custom_ppl_url = (
    dataset_version("custom-powerplants", config)["url"]
    if "custom-powerplants" in config.get("data", {})
    else "https://sandbox.zenodo.org/records/514032/files/custom_powerplants.csv"
)


rule download_custom_powerplants:
    input:
        url=storage.cached_http(
            ensure_https(_custom_ppl_url),
            keep_local=True,
        ),
    output:
        "data/custom_powerplants.csv",
    log:
        "logs/download_custom_powerplants.log",
    run:
        copyfile(str(input["url"]), output[0])


rule download_interconnection_data:
    input:
        substations=storage.cached_http(
            "https://sandbox.zenodo.org/records/471583/files/zm_substations.csv",
            keep_local=True,
        ),
        links=storage.cached_http(
            "https://sandbox.zenodo.org/records/471583/files/sapp_links.csv",
            keep_local=True,
        ),
        countries=storage.cached_http(
            "https://sandbox.zenodo.org/records/565480/files/sapp_countries.csv",
            keep_local=True,
        ),
    output:
        substations="data/zm_substations.csv",
        links="data/sapp_links.csv",
        countries="data/sapp_countries.csv",
    log:
        "logs/download_interconnection_data.log",
    run:
        copyfile(str(input["substations"]), output["substations"])
        copyfile(str(input["links"]), output["links"])
        copyfile(str(input["countries"]), output["countries"])


# Legacy placeholder for retrieving custom line types from an external source.
# Kept for reference until configurable external custom LineType sources are supported.
#
# rule download_line_types:
#     input:
#         url=storage.http(
#             "https://sandbox.zenodo.org/records/473405/files/pypsa_line_types%20%281%29.csv",
#             keep_local=True,
#         ),
#     output:
#         "data/line_types.csv",
#     log:
#         "logs/download_line_types.log",
#     run:
#         copyfile(str(input["url"]), output[0])
#
#
rule retrieve_mining_data:
    input:
        provincial_demand=storage.cached_http(
            "https://sandbox.zenodo.org/records/495635/files/zambia_provincial_mining_demand.csv",
            keep_local=True,
        ),
        mining_polygons=storage.cached_http(
            "https://sandbox.zenodo.org/records/495635/files/zambia_pangaea_mining_polygons.csv",
            keep_local=True,
        ),
    output:
        provincial_demand="data/mining/zambia_provincial_mining_demand.csv",
        mining_polygons="data/mining/zambia_pangaea_mining_polygons.csv",
    log:
        "logs/retrieve_mining_data.log",
    run:
        import os

        os.makedirs("data/mining", exist_ok=True)
        copyfile(str(input["provincial_demand"]), output["provincial_demand"])
        copyfile(str(input["mining_polygons"]), output["mining_polygons"])


rule retrieve_ipp_generation:
    input:
        url=storage.cached_http(
            "https://sandbox.zenodo.org/records/573456/files/Electricity%20generation%20from%20independent%20power%20producers%20%28GWh%29%202013-2025.csv",
            keep_local=True,
        ),
    output:
        "data/validation/ipp_generation.csv",
    log:
        "logs/retrieve_ipp_generation.log",
    run:
        import os

        os.makedirs("data/validation", exist_ok=True)
        copyfile(str(input["url"]), output[0])


rule retrieve_zesco_diesel_generation:
    input:
        url=storage.cached_http(
            "https://sandbox.zenodo.org/records/573462/files/Electricity%20generation%20from%20ZESCO%27s%20Diesel%20power%20plants%20%28GWh%29%202013-2025.csv",
            keep_local=True,
        ),
    output:
        "data/validation/zesco_diesel_generation.csv",
    log:
        "logs/retrieve_zesco_diesel_generation.log",
    run:
        import os

        os.makedirs("data/validation", exist_ok=True)
        copyfile(str(input["url"]), output[0])


rule retrieve_zesco_large_hydro_generation:
    input:
        url=storage.cached_http(
            "https://sandbox.zenodo.org/records/573493/files/Electricity%20generation%20from%20ZESCO%27s%20large%20hydro%20power%20plants%20%28GWh%29%202013-2025.csv",
            keep_local=True,
        ),
    output:
        "data/validation/zesco_large_hydro_generation.csv",
    log:
        "logs/retrieve_zesco_large_hydro_generation.log",
    run:
        import os

        os.makedirs("data/validation", exist_ok=True)
        copyfile(str(input["url"]), output[0])


rule retrieve_zesco_mini_hydro_generation:
    input:
        url=storage.cached_http(
            "https://sandbox.zenodo.org/records/573503/files/Electricity%20generation%20from%20ZESCO%27s%20mini-%20hydro%20power%20plants%20%28GWh%29%202013-2025.csv",
            keep_local=True,
        ),
    output:
        "data/validation/zesco_mini_hydro_generation.csv",
    log:
        "logs/retrieve_zesco_mini_hydro_generation.log",
    run:
        import os

        os.makedirs("data/validation", exist_ok=True)
        copyfile(str(input["url"]), output[0])


if (NATURA_EARTH_DATASET := dataset_version("natura_earth", config))["source"] in [
    "primary",
    "tutorial",
    "archive",
]:

    source = NATURA_EARTH_DATASET["source"]

    rule retrieve_natura_earth:
        message:
            "Retrieving Natura Earth dataset for {source}"
        input:
            natura_zip=http_storage(
                NATURA_EARTH_DATASET["url"],
                keep_local=True,
            ),
        output:
            unzip=directory(f"data/natura_earth/{source}"),
            tiff=f"data/natura_earth/{source}" + "/natura.tiff",
            shp=f"data/natura/natura.tiff",
        run:
            unpack_archive(str(input["natura_zip"]), output["unzip"])
            copy2(os.path.join(output["tiff"]), output["shp"])


if config["enable"].get("retrieve_cutout", False) and (
    (ERA5_CUTOUT := dataset_version("cutout-era5", config))["source"]
    in [
        "primary",
        "tutorial",
    ]
):
    year = int(float(ERA5_CUTOUT["year"]))
    region = ERA5_CUTOUT["region"]

    cutout_output_fl = (
        f"{region}-{year}-tutorial-era5.nc"
        if ERA5_CUTOUT["source"] == "tutorial"
        else f"cutout-{year}-era5.nc"
    )

    rule retrieve_era5_cutout:
        message:
            f"Retrieving ERA5 cutout for region {region} ({year})"
        input:
            cutout=http_storage(
                ERA5_CUTOUT["url"],
                keep_local=True,
            ),
        output:
            f"cutouts/{CDIR}{cutout_output_fl}",
        log:
            f"logs/{RDIR}retrieve_era5_cutout.log",
        benchmark:
            f"benchmarks/{RDIR}retrieve_era5_cutout"
        run:
            copy2(str(input[0]), output[0])


if (ZM_BIOMASS := dataset_version("zm-biomass", config))["source"] in [
    "primary",
    "tutorial",
]:

    rule download_biomass_data:
        input:
            url=storage.cached_http(
                "https://sandbox.zenodo.org/records/505798/files/biomass.geojson",
                keep_local=True,
            ),
        output:
            "data/biomass.geojson",
        log:
            "logs/download_biomass_data.log",
        run:
            copyfile(str(input["url"]), output[0])


GLOFAS_V4_STATIC_MAPS_URL = "https://jeodpp.jrc.ec.europa.eu/ftp/jrc-opendata/CEMS-GLOFAS/LISFLOOD_static_and_parameter_maps_for_GloFAS/v1.1.1_OS-LISFLOOD-v4.x"


rule retrieve_glofas_v4_ldd:
    input:
        source=http_storage(
            GLOFAS_V4_STATIC_MAPS_URL
            + "/Catchments_morphology_and_river_network/ldd_repaired.nc",
            keep_local=True,
        ),
    output:
        "cutouts/hydro/ldd_glofas_v4_0.nc",
    log:
        f"logs/{RDIR}retrieve_glofas_v4_ldd.log",
    run:
        import xarray as xr

        with xr.open_dataset(str(input.source)) as ds:
            ds = ds.rename(
                {
                    "Band1": "ldd",
                    "lat": "latitude",
                    "lon": "longitude",
                }
            )
            ds.to_netcdf(output[0])


rule retrieve_glofas_v4_uparea:
    input:
        source=http_storage(
            GLOFAS_V4_STATIC_MAPS_URL
            + "/Catchments_morphology_and_river_network/upArea_repaired.nc",
            keep_local=True,
        ),
    output:
        "cutouts/hydro/uparea_glofas_v4_0.nc",
    log:
        f"logs/{RDIR}retrieve_glofas_v4_uparea.log",
    run:
        import xarray as xr

        with xr.open_dataset(str(input.source)) as ds:
            ds = ds.rename(
                {
                    "Band1": "uparea",
                    "lat": "latitude",
                    "lon": "longitude",
                }
            )
            ds.to_netcdf(output[0])


rule retrieve_glofas_v4_reservoirs:
    input:
        source=http_storage(
            GLOFAS_V4_STATIC_MAPS_URL
            + "/Lakes_Reservoirs_ID_tables/20220802_reservoirs_Global_03min.nc",
            keep_local=True,
        ),
    output:
        "cutouts/hydro/reservoirs_glofas_v4_0.nc",
    log:
        f"logs/{RDIR}retrieve_glofas_v4_reservoirs.log",
    run:
        copy2(str(input.source), output[0])


GLOFAS_V5_STATIC_MAPS_URL = "https://jeodpp.jrc.ec.europa.eu/ftp/jrc-opendata/CEMS-GLOFAS/LISFLOOD_static_and_parameter_maps_for_GloFAS/v2.1.1_OS-LISFLOOD-v5.x"
GLOFAS_V5_MAPS = {
    "ldd": "Catchments_morphology_and_river_network/ldd_repaired.nc",
    "uparea": "Catchments_morphology_and_river_network/upArea_repaired_correctedmetadata_3000.nc",
    "reservoirs": "Lakes_Reservoirs_ID_tables/20260306_reservoirs_glofas5_03min_longtermrun_thresholdscomputation.nc",
}


rule retrieve_glofas_v5_static:
    input:
        source=lambda wc: http_storage(
            GLOFAS_V5_STATIC_MAPS_URL + "/" + GLOFAS_V5_MAPS[wc.kind], keep_local=True
        ),
    output:
        "cutouts/hydro/{kind}_glofas_v5_0.nc",
    wildcard_constraints:
        kind="ldd|uparea|reservoirs",
    log:
        f"logs/{RDIR}retrieve_glofas_v5_{{kind}}.log",
    run:
        import xarray as xr

        variable = "res" if wildcards.kind == "reservoirs" else wildcards.kind
        with xr.open_dataset(str(input.source)) as ds:
            ds = ds.rename(
                {
                    k: v
                    for k, v in {"lat": "latitude", "lon": "longitude"}.items()
                    if k in ds.dims
                }
            )
            candidates = [
                name
                for name, da in ds.data_vars.items()
                if set(da.dims) == {"latitude", "longitude"}
            ]
            if len(candidates) != 1:
                raise ValueError(
                    f"Expected a single static raster for {wildcards.kind}"
                )
            raster = (
                ds[candidates[0]]
                .transpose("latitude", "longitude")
                .rename(variable)
            )
            ds = raster.to_dataset()
            ds.attrs.update(
                glofas_version="5.0",
                lisflood_static_version="2.1.1",
                source_url=GLOFAS_V5_STATIC_MAPS_URL
                + "/"
                + GLOFAS_V5_MAPS[wildcards.kind],
            )
            ds.to_netcdf(output[0])


if GLOFAS_RETRIEVAL == "ewds":

    rule retrieve_glofas_ewds:
        input:
            powerplants=f"resources/{RDIR}powerplants.csv",
        output:
            GLOFAS_CUTOUT,
        params:
            version=GLOFAS_VERSION,
            snapshots=config["snapshots"],
            search_radius_km=GLOFAS_CONFIG.get("grid_matching", {}).get(
                "search_radius_km", 15.0
            ),
        log:
            f"logs/{RDIR}retrieve_glofas_ewds_{GLOFAS_VERSION_TAG}.log",
        script:
            "../scripts/retrieve_glofas.py"


if (INFLOW_GLOFAS := dataset_version("inflow-glofas", config))["source"] in [
    "primary",
    "tutorial",
]:
    year = int(float(INFLOW_GLOFAS["year"]))
    region = INFLOW_GLOFAS["region"]

    rule retrieve_inflow_glofas:
        message:
            f"Retrieving GloFAS dataset for region {region} ({year})"
        input:
            cutout=http_storage(
                INFLOW_GLOFAS["url"],
                keep_local=True,
            ),
        output:
            f"cutouts/hydro/{region}-{year}-glofas.nc",
        log:
            f"logs/{RDIR}retrieve_inflow_glofas.log",
        benchmark:
            f"benchmarks/{RDIR}retrieve_inflow_glofas"
        run:
            copy2(str(input[0]), output[0])


if (BUNDLE_DATA := dataset_version("bundle_data", config))["source"] in [
    "primary",
    "tutorial",
] and (config["countries"][0] == "ZM"):
    """
      bundle_data_earth:
    countries: [Earth]
    category: common
    destination: "data"
    urls:
      zenodo: https://sandbox.zenodo.org/records/323567/files/bundle_data_earth.zip?download=1
      gdrive: https://drive.google.com/file/d/1P4uMY464lgcp--8fAEYIJbKeNmHdg1Re/view?usp=drive_link
    output:
    - data/eez/eez_v11.gpkg
    - data/gebco/GEBCO_2025_sub_ice.nc
    - data/copernicus/PROBAV_LC100_global_v3.0.1_2019-nrt_Discrete-Classification-map_EPSG-4326.tif
    - data/ssp2-2.6/2030/era5_2013/Africa.nc
    - data/ssp2-2.6/2030/era5_2013/Asia.nc
    - data/ssp2-2.6/2030/era5_2013/Europe.nc
    - data/ssp2-2.6/2030/era5_2013/NorthAmerica.nc
    - data/ssp2-2.6/2030/era5_2013/SouthAmerica.nc
    - data/ssp2-2.6/2030/era5_2013/Oceania.nc
    """

    rule retrieve_bundle_data:
        message:
            f"Retrieving bundle data"
        input:
            bundle=http_storage(
                BUNDLE_DATA["url"],
                keep_local=True,
            ),
        output:
            "data/eez/eez_v11.gpkg",
            "data/gebco/GEBCO_2025_sub_ice.nc",
            "data/copernicus/PROBAV_LC100_global_v3.0.1_2019-nrt_Discrete-Classification-map_EPSG-4326.tif",
            "data/ssp2-2.6/2030/era5_2013/Africa.nc",
            "data/ssp2-2.6/2030/era5_2013/Asia.nc",
            "data/ssp2-2.6/2030/era5_2013/Europe.nc",
            "data/ssp2-2.6/2030/era5_2013/NorthAmerica.nc",
            "data/ssp2-2.6/2030/era5_2013/SouthAmerica.nc",
            "data/ssp2-2.6/2030/era5_2013/Oceania.nc",
        run:
            unpack_archive(str(input["bundle"]), str(f"data"))


if (DEMAND_CAST := dataset_version("demand_cast", config))["source"] in [
    "primary",
    "tutorial",
] and (config["countries"][0] == "ZM"):
    """
    demandcast_full:
        countries: [Earth]
        tutorial: false
        category: el_demand
        destination: "data/demand"
        urls:
        direct: "https://zenodo.org/records/18374352/files/forecasts_on_historical_period.parquet"
        unzip: false
        output:
        - data/demand/forecasts_on_historical_period.parquet
    """

    rule retrieve_demand_cast:
        message:
            f"Retrieving demand cast data"
        input:
            bundle=http_storage(
                DEMAND_CAST["url"],
                keep_local=True,
            ),
        output:
            f"data/demand/forecasts_on_historical_period.parquet",
        run:
            copy2(str(input["bundle"]), str(output[0]))
