# SPDX-FileCopyrightText: PyPSA-Earth and PyPSA-Eur Authors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Connect the ModelBlocks hydropower interface to the electricity workflow."""

import pandas as pd
import yaml

MODULE_NAME = "hydropower"
HYDRO_MODULE = config["modules"][MODULE_NAME]
HYDRO_DIR = f"resources/{RDIR}modules/{MODULE_NAME}"
HYDRO_INPUT = f"{HYDRO_DIR}/inputs/{{shapes}}"
HYDRO_OUTPUT = f"{HYDRO_DIR}/results/{{shapes}}/{{scenario}}/disaggregated"
HYDRO_TABLES = HYDRO_OUTPUT.format(shapes="model", scenario=HYDRO_MODULE["scenario"])


def hydropower_module_config():
    """Load native module settings and derive shared temporal and spatial inputs."""
    with open(HYDRO_MODULE["config_path"]) as f:
        module_config = yaml.safe_load(f)

    snapshots = pd.date_range(freq="h", **config["snapshots"])
    scenario = module_config["scenarios"][HYDRO_MODULE["scenario"]]
    scenario["years"] = {
        "start": int(snapshots[0].year),
        "end": int(snapshots[-1].year) + 1,
    }
    scenario["crs"] = {
        "projected": config["crs"]["distance_crs"],
        "geographic": config["crs"]["geo_crs"],
    }
    return module_config


if HYDRO_CASCADE.get("topology") or HYDRO_CASCADE.get("topology_generation", {}).get(
    "enable", False
):
    raise ValueError(
        "ModelBlocks requires legacy cascade topology and topology generation to be disabled"
    )

# TODO: Once an official release includes cascading, remove the fork/commit
# override and import modelblocks-org/module_hydropower using version only.
if bool(HYDRO_MODULE.get("version")) == bool(HYDRO_MODULE.get("commit")):
    raise ValueError("Configure exactly one hydropower module version or commit")


rule prepare_modelblocks_hydro:
    input:
        powerplants=f"resources/{RDIR}powerplants.csv",
        tech_costs=f"resources/{RDIR}costs_{config['costs']['year']}_elec.csv",
        shapes=f"resources/{RDIR}shapes/country_shapes.geojson",
    output:
        inventory=f"{HYDRO_INPUT}/powerplants.parquet",
        parameters=f"{HYDRO_INPUT}/hydraulic_parameters.csv",
        shapes=f"{HYDRO_INPUT}/shapes.parquet",
    params:
        fill_values=config["costs"]["fill_values"],
    script:
        "../../scripts/modelblocks_adapters/hydropower/input_adapter.py"


module hydropower:
    pathvars:
        resources=f"{HYDRO_DIR}/resources",
        results=f"{HYDRO_DIR}/results",
        logs=f"logs/{RDIR}modules/{MODULE_NAME}",
        powerplants=f"{HYDRO_INPUT}/powerplants.parquet",
        shapes=f"{HYDRO_INPUT}/shapes.parquet",
        hydraulic_parameters_user=HYDRO_MODULE.get("hydraulic_parameters")
        or f"{HYDRO_INPUT}/hydraulic_parameters.csv",
        cascade_resources=f"{HYDRO_OUTPUT}/cascade_resources.parquet",
        cascade_turbines=f"{HYDRO_OUTPUT}/cascade_turbines.parquet",
        cascade_transfers=f"{HYDRO_OUTPUT}/cascade_transfers.parquet",
        cascade_local_inflow=f"{HYDRO_OUTPUT}/cascade_local_inflow.parquet",
    snakefile:
        github(
            HYDRO_MODULE["repository"],
            path="workflow/Snakefile",
            tag=HYDRO_MODULE.get("version") or None,
            commit=HYDRO_MODULE.get("commit") or None,
        )
    config:
        hydropower_module_config()


use rule * from hydropower exclude all as hydropower_*
