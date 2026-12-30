<!--
SPDX-FileCopyrightText:  PyPSA-Earth and PyPSA-Eur Authors

SPDX-License-Identifier: CC-BY-4.0
-->

# Configuration

PyPSA-Earth imports the configuration options originally developed in [PyPSA-Eur](https://pypsa-eur.readthedocs.io/en/latest/index.html) and here reported and adapted.
The options here described are collected in a `config.yaml` file located in the root directory.
Users should copy the provided default configuration (`config.default.yaml`) and amend
their own modifications and assumptions in the user-specific configuration file (`config.yaml`);
confer installation instructions at [installation](../home/installation.md).

  Credits to PyPSA-Eur developers for the initial drafting of the configuration documentation here reported

## Keeping your config up to date

PyPSA-Earth loads ``config.default.yaml`` first and then merges your ``config.yaml`` on top (see the ``configfile`` entries in the Snakefile). You therefore only need to list settings in ``config.yaml`` that differ from the defaults—a small override file is enough for most studies.

When you upgrade to a new version, open the updated ``config.default.yaml`` and check what changed: new keys, renamed paths, or reorganised sections. Compare it with your ``config.yaml`` and copy across any new defaults you want to use, or move keys you still override to their new locations. The [release notes](../releases/release-notes.md) summarise breaking config changes per release.

Some deprecated key names are migrated automatically when the workflow starts; if Snakemake prints a ``FutureWarning`` about an old path, update your ``config.yaml`` to the new key and remove the obsolete one. See [Renamed keys](#renamed-keys) for the full mapping. For study-specific settings you can also pass extra files with ``snakemake --configfile my_study.yaml`` instead of growing a single ``config.yaml``.

### Renamed keys

The table below lists all keys that have been renamed or moved. The old keys still work (their values are copied to the new location), but you should update your ``config.yaml`` to avoid future breakage.

| Old key (deprecated) | New key |
|---|---|
| `electricity.co2limit` | `co2.limit` |
| `electricity.co2base` | `co2.base` |
| `electricity.automatic_emission` | `co2.automatic_emission.enable` |
| `electricity.automatic_emission_base_year` | `co2.automatic_emission.base_year` |
| `electricity.custom_powerplants` *(scalar `false`, `merge` or `replace`)* | `electricity.custom_powerplants.method` |
| `costs.emission_prices.co2` | `co2.emission_price` |
| `co2_budget.enable` | `co2.budget.enable` |
| `co2_budget.override_co2opt` | `co2.budget.override_co2opt` |
| `co2_budget.year` | `co2.budget.year` |
| `co2_budget.co2base_value` | `co2.budget.base_value` |
| `sector.solar_thermal` *(bool flag)* | `sector.solar_thermal_collector.enable` |
| `sector.solar_cf_correction` | `sector.solar_thermal_collector.cf_correction` |
| `solar_thermal.clearsky_model` | `sector.solar_thermal_collector.clearsky_model` |
| `solar_thermal.orientation` | `sector.solar_thermal_collector.orientation` |
| `clean_osm_data_options` | `osm.clean_osm_data` |
| `build_osm_network` | `osm.build_osm_network` |
| `cluster_options` | `clustering` |
| `scenario.demand` *(list/string wildcard)* | `demand_data.scenario` *(single string; lists with more than one value error)* |
| `export.h2export` *(list)* | `export.h2export` *(single scalar TWh/year; multi-value lists error)* |

Migrations run automatically via ``migrate_config`` in ``scripts/_helpers.py``; see also the [release notes](../releases/release-notes.md) when upgrading.

## Top-level configuration

Version, tutorial mode, logging, and optional custom Snakemake rules (``# META`` banner in ``config.default.yaml``).

```yaml
--8<-- "configtables/snippets/meta.yaml"
```

{{ read_csv('configtables/meta.csv') }}

## Study setup

Options under the **STUDY SETUP** banner in ``config.default.yaml``: region, run namespacing, [scenario wildcards](wildcards.md), model time range, and output directories.

Region and foresight mode.

```yaml
--8<-- "configtables/snippets/study_setup.yaml"
```

{{ read_csv('configtables/study_setup.csv') }}

### run

It is common conduct to analyse energy system
optimisation models for **multiple scenarios** for
a variety of reasons,
e.g. assessing their sensitivity towards changing
the temporal and/or geographical resolution or
investigating how
investment changes as more ambitious greenhouse-gas
emission reduction targets are applied.

The `run` section is used for running and storing
scenarios with different configurations which are
not covered by [wildcards](wildcards.md). It
determines the path at which resources, networks
and results are stored. Therefore the user can run
different configurations within the same directory.
If a run with a non-empty name should use cutouts
shared across runs, set `shared_cutouts` to `true`.

```yaml
--8<-- "configtables/snippets/run.yaml"
```

{{ read_csv('configtables/run.csv') }}

### scenario

The `scenario` section is an extraordinary section of the config file
that is strongly connected to the [wildcards](wildcards.md) and is designed to
facilitate running multiple scenarios through a single command

```bash
snakemake -j 1 solve_all_networks
```

For each wildcard, a **list of values** is provided. The rule `solve_all_networks` will trigger the rules for creating `results/networks/elec_s{simpl}_{clusters}_ec_l{ll}_{opts}.nc` for **all combinations** of the provided wildcard values as defined by Python's [itertools.product(...)](https://docs.python.org/2/library/itertools.html#itertools.product) function that snakemake's [expand(...) function](https://snakemake.readthedocs.io/en/stable/snakefiles/rules.html#targets) uses.

An exemplary dependency graph (starting from the simplification rules) then looks like this:

![Image](https://raw.githubusercontent.com/pypsa-meets-earth/documentation/main/doc/img/scenarios.png)

```yaml
--8<-- "configtables/snippets/scenario.yaml"
```

{{ read_csv('configtables/scenario.csv') }}

### snapshots

Specifies the temporal range for the historical weather data, which is used to build the energy system model. It uses arguments to [pandas.date_range](https://pandas.pydata.org/pandas-docs/stable/reference/api/pandas.date_range.html). The date range must be in the past (before 2022). A well-tested year is 2013.

```yaml
--8<-- "configtables/snippets/snapshots.yaml"
```

{{ read_csv('configtables/snapshots.csv') }}

### Output directories

Default paths for solved networks, summaries, and plots. Top-level keys at the end of the study setup block in ``config.default.yaml`` (not nested under ``run``). Rarely changed in day-to-day runs.

```yaml
--8<-- "configtables/snippets/output_paths.yaml"
```

{{ read_csv('configtables/output-paths.csv') }}

## External modules

```yaml
--8<-- "configtables/snippets/modules.yaml"
```

{{ read_csv('configtables/modules.csv') }}

The `modules` section selects the version and native configuration file of each integrated module. Registering a module here does not activate its workflow. Module-specific settings remain in separate files under `configs/modules/`. See [ModelBlocks integration](modelblocks-integration.md) for the integration procedure and versioning conventions.

## Data retrieval

Switches in ``enable`` for downloading databundles, OSM data, cutouts, and building inputs locally. Set most retrieve flags to ``true`` for the first run.

```yaml
--8<-- "configtables/snippets/data_retrieval.yaml"
```

{{ read_csv('configtables/data_retrieval.csv') }}

## Geography & shapes

Coordinate systems, regional shapes, subregions, land-cover exclusions, OpenStreetMap, clustering, and optional augmented connectivity (``# GEOGRAPHY & SHAPES`` in ``config.default.yaml``).

### crs

Defines the coordinate reference systems (crs).

```yaml
--8<-- "configtables/snippets/crs.yaml"
```

{{ read_csv('configtables/crs.csv') }}

### build_shape_options

Specifies the options to build the shapes in
which the region of interest (`countries`) is
divided.

```yaml
--8<-- "configtables/snippets/build_shape_options.yaml"
```

{{ read_csv('configtables/build_shape_options.csv') }}

### subregion

If enabled, this option allows a region of interest (`countries`) to be redefined into subregions,
which can be activated at various stages of the workflow. Currently, it is used in `simplify_network` and `cluster_network` rule.

```yaml
--8<-- "configtables/snippets/subregion.yaml"
```

{{ read_csv('configtables/subregion.csv') }}

The names of subregions are arbitrary. Its sizes are determined by how many GADM IDs that are included in the list.
A single country can be divided into multiple subregions, and a single subregion can include GADM IDs from multiple countries.
If the same GADM ID appears in different subregions, the first subregion listed will take precedence over that region.
The remaining GADM IDs that are not listed will be merged back to form the remaining parts of their respective countries.
For example, consider the Central District of Botswana, which has a GADM ID of `BW.3`. To separate this district from the rest of the country, you can select:

> **See `config.default.yaml` for the full configuration.**

There are several formats for GADM IDs depending on the version, so before using this feature, please review the `resources/shapes/gadm_shape.geojson` file which can be created using the command:

```bash
snakemake -j 1 build_shapes
```

!!! note
    The rule `build_shapes` currently use [Version 4.1](https://geodata.ucdavis.edu/gadm/gadm4.1/gpkg/) for their GADM data. This may change in the future.

### natura

Land-cover exclusion raster settings. Only relevant when ``enable.build_natura_raster`` is ``true``.

```yaml
--8<-- "configtables/snippets/natura.yaml"
```

{{ read_csv('configtables/natura.csv') }}

### osm

OpenStreetMap ([OSM](https://wiki.osmfoundation.org/wiki/Main_Page)) pipeline settings live under the ``osm`` block: ``osm.clean_osm_data`` filters raw downloads; ``osm.build_osm_network`` merges buses and lines into the base-network CSV inputs. If your config still uses the old top-level names, see [Renamed keys](#renamed-keys).

```yaml
--8<-- "configtables/snippets/osm.yaml"
```

{{ read_csv('configtables/osm.csv') }}

### clustering

Specifies the options to simplify and cluster the
network. This is done in two stages, first using
the rule `simplify_network` and then using the
rule `cluster_network`. For more details on this
process, see the [PyPSA-Earth paper](https://www.
sciencedirect.com/science/article/pii/
S0306261923004609), section 3.7.

```yaml
--8<-- "configtables/snippets/clustering.yaml"
```

{{ read_csv('configtables/clustering.csv') }}

### augmented_line_connection

If enabled, it increases the connectivity of the
network. It makes the network graph
[k-edge-connected](https://en.wikipedia.org/wiki/
K-edge-connected_graph), i.e.,
if fewer than k edges are removed, the network
graph stays connected. It uses the
[k-edge-augmentation](https://networkx.org/
documentation/stable/reference/algorithms/
generated/networkx.algorithms.connectivity.
edge_augmentation.k_edge_augmentation.
html#networkx.algorithms.connectivity.
edge_augmentation.k_edge_augmentation)
algorithm from the [NetworkX](https://networkx.
org/documentation/stable/index.html) Python
package.

```yaml
--8<-- "configtables/snippets/augmented_line_connection.yaml"
```

{{ read_csv('configtables/augmented_line_connection.csv') }}


## Network & resources

Base network assembly, demand, electricity grid, weather and renewables, costs and emissions, and Monte Carlo settings (``# NETWORK & RESOURCES`` in ``config.default.yaml``).

### base_network

Specifies the minimum voltage magnitude in the base network and the offshore substations.

```yaml
--8<-- "configtables/snippets/base_network.yaml"
```

{{ read_csv('configtables/base_network.csv') }}

### load_options

Specifies the options to estimate future electricity demand (load). Different years might be considered for weather and the socioeconomic pathway (GDP and population growth), to enhance modelling capabilities.

```yaml
--8<-- "configtables/snippets/load_options.yaml"
```

{{ read_csv('configtables/load_options.csv') }}

The snapshots date range (`snapshots\start` - `snapshots\end`) must be in the `weather_year`.

### electricity

Specifies the options for the rule `add_electricity`. This includes options across several features, including but not limited to: voltage levels, electricity carriers available, renewable capacity estimation, operational reserve, storage parameters. See the table below for more details.

```yaml
--8<-- "configtables/snippets/electricity.yaml"
```

{{ read_csv('configtables/electricity.csv') }}

Carriers in `conventional_carriers` must not also be in `extendable_carriers`.

### lines

Specifies electricity line parameters.

```yaml
--8<-- "configtables/snippets/lines.yaml"
```

{{ read_csv('configtables/lines.csv') }}

### links

Specifies Link parameters. Links are a fundamental component of [PyPSA](https://pypsa.readthedocs.io/en/latest/components.html) .

```yaml
--8<-- "configtables/snippets/links.yaml"
```

{{ read_csv('configtables/links.csv') }}

### transformers

Specifies transformers parameters and types.

```yaml
--8<-- "configtables/snippets/transformers.yaml"
```

{{ read_csv('configtables/transformers.csv') }}

### atlite

Define and specify the `atlite.Cutout` used for calculating renewable potentials and time-series. All options except for `features` are directly used as [cutout parameters](https://atlite.readthedocs.io/en/latest/ref_api.html#cutout).

{{ read_csv('configtables/atlite.csv') }}

### renewable

Specifies the options to obtain renewable potentials in every cutout. These are divided in five different renewable technologies: onshore wind (`onwind`), offshore wind with AC connection (`offwind-ac`), offshore wind with DC connection (`offwind-dc`), solar (`solar`), and hydropower (`hydro`).

#### onwind

```yaml
--8<-- "configtables/snippets/renewable_onwind.yaml"
```

{{ read_csv('configtables/onwind.csv') }}

#### offwind-ac

```yaml
--8<-- "configtables/snippets/renewable_offwind-ac.yaml"
```

{{ read_csv('configtables/offwind-ac.csv') }}

#### offwind-dc

```yaml
--8<-- "configtables/snippets/renewable_offwind-dc.yaml"
```

{{ read_csv('configtables/offwind-dc.csv') }}

#### solar

```yaml
--8<-- "configtables/snippets/renewable_solar.yaml"
```

{{ read_csv('configtables/solar.csv') }}

#### hydro

```yaml
--8<-- "configtables/snippets/renewable_hydro.yaml"
```

> **See `config.default.yaml` for the full configuration.**

{{ read_csv('configtables/hydro.csv') }}

#### csp

```yaml
--8<-- "configtables/snippets/renewable_csp.yaml"
```

> **See `config.default.yaml` for the full configuration.**

{{ read_csv('configtables/csp.csv') }}

### storage technologies

Specifies storage technologies mapping. Specifies storage technologies mapping. Each storage carrier can either be defined either as Stores or StorageUnit as shown in `electricity: extendable_carriers:`

!!! note
    When those carrier are defined as Store:

    - The storage component is represented by a dedicated storage component with its own bus, as well as separate charging and discharging links. Each component has its own costs and efficiencies.
    - Charging and discharging capacities are optimized independently from the storage energy capacity (except for the default `battery` configuration).
    - The optimized storage capacity is expressed in MWh.
    - A Store is best suited for technologies where charging and discharging power can be sized independently of the storage energy capacity.

    When those carrier are defined as StorageUnit:

    - The storage component is represented as a single component, with charging, discharging, and storage costs combined.
    - Charging and discharging capacities are tied to the storage capacity through the `max_hours` parameter.
    - The optimized capacity is expressed in MW. To obtain the corresponding energy capacity in MWh, multiply the optimized capacity by `max_hours`.
    - A StorageUnit is best suited for technologies where charging and discharging power have a fixed relationship to the storage energy capacity.

!!! warning
    In order to define storages as StorageUnit, define it's `max_hours` in `electricity: max_hours:`

The following storage technologies are available for implementation in the model. Users may also define additional storage technologies, provided that the necessary technology cost data is included:

{{ read_csv('configtables/storage_techs_abb.csv') }}

```yaml
--8<-- "configtables/snippets/storage_techs.yaml"
```

{{ read_csv('configtables/storage_techs.csv') }}

### costs

Specifies the cost assumptions of the technologies considered. Cost information is obtained from the config file and the file `data/costs.csv`, which can also be modified manually.

```yaml
--8<-- "configtables/snippets/costs.yaml"
```

{{ read_csv('configtables/costs.csv') }}

!!! note
    To change cost assumptions in more detail (i.e. other than `marginal_cost`), consider modifying cost assumptions directly in `data/costs.csv` as this is not yet supported through the config file.
    You can also build multiple different cost databases. Make a renamed copy of `data/costs.csv` (e.g. `data/costs-optimistic.csv`) and set the variable `COSTS=data/costs-optimistic.csv` in the `Snakefile`.

    The `marginal costs` or in this context `variable costs` of operating the assets is important for realistic operational model outputs.
    It can define the curtailment order of renewable generators, the dispatch order of generators, and the dispatch of storage units.
    If not appropriately set, the model might output unrealistic results. Learn more about this in
    [Parzen et al. 2023](https://www.sciencedirect.com/science/article/pii/S2589004222020028) and in
    [Kittel et al. 2022](https://www.sciencedirect.com/science/article/pii/S2589004222002723).

### co2

Carbon dioxide policy settings: emission caps and carbon prices (via `Co2L`/`Ep` wildcards), automatic emission extraction, and optional planning-horizon budgets in sector-coupled runs.

```yaml
--8<-- "configtables/snippets/co2.yaml"
```

{{ read_csv('configtables/co2.csv') }}

### monte_carlo

Specifies the options for Monte Carlo sampling.

```yaml
--8<-- "configtables/snippets/monte_carlo.yaml"
```

{{ read_csv('configtables/monte-carlo.csv') }}

## Sector options

Options under the **SECTOR OPTIONS** banner in ``config.default.yaml``: hydrogen policy and export, sector demand inputs, custom data overrides, brownfield capacity grouping, and sector coupling settings.

### policy_config

Specifies energy-policy options for hydrogen, for example temporal matching and additionality constraints.

```yaml
--8<-- "configtables/snippets/policy_config.yaml"
```

{{ read_csv('configtables/policy_config.csv') }}

### export

Specifies hydrogen export demand, storage, and shipping profile settings.

```yaml
--8<-- "configtables/snippets/export.yaml"
```

{{ read_csv('configtables/export.csv') }}

### demand_data

Specifies sector-coupled demand inputs (UNSD energy balances and related years).

```yaml
--8<-- "configtables/snippets/demand_data.yaml"
```

{{ read_csv('configtables/demand_data.csv') }}

### custom_data

Specifies which custom datasets are used to replace or supplement the default model data. For full details see [Custom Data Integration](custom-data.md).

```yaml
--8<-- "configtables/snippets/custom_data.yaml"
```

{{ read_csv('configtables/custom_data.csv') }}

### existing_capacities

Vintage grouping and thresholds for brownfield power and heating capacities in ``add_existing_baseyear`` and related rules.

```yaml
--8<-- "configtables/snippets/existing_capacities.yaml"
```

{{ read_csv('configtables/existing_capacities.csv') }}

### sector

Specifies the options for sector coupling, i.e. the integration of the electricity system with other sectors such as heating and transport.

#### top-level

Carrier toggles, fossil-fuel supply settings (`gas`, `coal`, `lignite`, `oil`), hydrogen, and ammonia.

```yaml
--8<-- "configtables/snippets/sector_toplevel.yaml"
```

{{ read_csv('configtables/sector_toplevel.csv') }}

#### heat sector

Solar thermal collector settings live under ``sector.solar_thermal_collector`` (not ``sector.solar_thermal``). Deprecated solar-thermal keys are listed in [Renamed keys](#renamed-keys).

```yaml
--8<-- "configtables/snippets/sector_heat.yaml"
```

{{ read_csv('configtables/sector_heat.csv') }}

#### land transport sector

```yaml
--8<-- "configtables/snippets/sector_land_transport.yaml"
```

{{ read_csv('configtables/sector_land_transport.csv') }}

#### biomass sector

```yaml
--8<-- "configtables/snippets/sector_biomass.yaml"
```

{{ read_csv('configtables/sector_biomass.csv') }}

#### electricity distribution grid

```yaml
--8<-- "configtables/snippets/sector_electricity_distribution_grid.yaml"
```

{{ read_csv('configtables/sector_electricity_distribution_grid.csv') }}

#### shipping & aviation sector

```yaml
--8<-- "configtables/snippets/sector_shipping_aviation.yaml"
```

{{ read_csv('configtables/sector_shipping_aviation.csv') }}

#### ccus & conversion options

```yaml
--8<-- "configtables/snippets/sector_ccus.yaml"
```

{{ read_csv('configtables/sector_ccus.csv') }}

#### industry options

```yaml
--8<-- "configtables/snippets/sector_industry.yaml"
```

{{ read_csv('configtables/sector_industry.csv') }}

#### powerplants options

```yaml
--8<-- "configtables/snippets/sector_powerplants.yaml"
```

{{ read_csv('configtables/sector_powerplants.csv') }}

## Solving

Solving defaults are split across two files. The dedicated **`configs/solving.default.yaml`** holds optimization options (``solving.options``), the memory limit (``solving.mem``), and named solver presets (``solving.solver_options``). **`config.default.yaml`** keeps only the active solver choice under **SOLVING** (``solving.solver``: ``name`` and ``options``, for example ``gurobi-default``).

Snakemake merges ``configfile:`` entries in order (see the Snakefile): ``config.default.yaml`` (``solving.solver`` only), then **`configs/solving.default.yaml`**, and finally your ``config.yaml``. Later files override earlier keys at the same path, so you can override any solving setting in ``config.yaml`` (or with ``snakemake --configfile …``).

### solver

```yaml
--8<-- "configtables/snippets/solving_solver.yaml"
```

{{ read_csv('configtables/solving-solver.csv') }}

### options

```yaml
--8<-- "configtables/snippets/solving_options.yaml"
```

{{ read_csv('configtables/solving-options.csv') }}

### solver_options

Named presets used by ``solving.solver.options`` in ``configs/solving.default.yaml`` (for example ``gurobi-default`` or ``highs-default``). Override individual keys from ``config.yaml`` if needed.

```yaml
--8<-- "configtables/snippets/solving_solver_options.yaml"
```

## Plotting

The dedicated **`configs/plotting.default.yaml`** holds all plotting defaults, including map layout, plot thresholds, technology groupings, carrier colours, and display names.

Snakemake loads **`configs/plotting.default.yaml`** after ``config.default.yaml`` and before your ``config.yaml`` (see the Snakefile). Later files override earlier keys at the same path, so you can override any plotting setting under ``plotting`` in ``config.yaml`` (or with ``snakemake --configfile …``).

```yaml
--8<-- "configtables/snippets/plotting.yaml"
```

{{ read_csv('configtables/plotting.csv') }}

# From PyPSA-Earth to PyPSA-ZM

Zambia-specific configuration lives under `configs/zambia_configs/`, layered on
top of PyPSA-Earth's own `config.default.yaml` the same way `config.yaml`
normally would: each file only states what *differs* from the layer beneath
it, and Snakemake merges the layers in order

## Config layering
 - `config.default.yaml` (PyPSA-Earth's own generic defaults)
 - `config.zm.default.yaml` (Zambia-wide defaults applied at every run)
 - `config.zm.validation_dispatch.yaml` (dispatch-mode overrides)
 - `config.zm.cap_exp_base.yaml` (capacity-expansion overrides)
 - `scenarios_zambia/config.zm.cap_exp_{year}.yaml` (per-year diff)

`config.zm.default.yaml` is loaded unconditionally by the Snakefile, it's the
one file every Zambia run shares, whether dispatch or capacity expansion. It
should only hold values that are genuinely the same for both modes (data
source versions, line types, country selection, base costs). Anything
specific to one mode belongs in that mode's own file instead, even if it
means restating a key. A value that quietly falls back to a setting tuned
for a different mode is a common source of unexpectedly surprising results.

`config.zm.validation_dispatch.yaml` and `config.zm.cap_exp_base.yaml` sit on
top of the shared default and are pulled in explicitly, not automatically:

```bash
# dispatch validation
snakemake -j 1 solve_all_networks --configfile configs/zambia_configs/config.zm.validation_dispatch.yaml


# capacity expansion (all four planning years)
snakemake -j 1 run_all_scenarios
```

Capacity-expansion scenarios add one more layer: each
scenarios_zambia/config.zm.cap_exp_{year}.yaml file is a diff against
config.zm.cap_exp_base.yaml (declared via its own run.base_config key),
merged at run time by rule run_scenario. A scenario diff should only
contain what's different for that year,  powerplants_filter, demand
scale, costs.year, and similar not a restatement of anything the base
config already provides.

## Naming Convention
Every Zambia-specific config file follows `config.zm.<name>.yaml`, mirroring
PyPSA-Earth's own `config.<name>.yaml` pattern (e.g. `config.tutorial.yaml`)
while making it unambiguous at a glance which files are Zambia-specific. All
of them live under `configs/zambia_configs/`

Before adding a key to any of these files, check whether it already resolves
correctly by inheritance. The exception is a small number of settings such as non-extendable
transmission and generation in dispatch mode, for instance, which are worth
restating explicitly even though they're technically inherited, because the
cost of forgetting them is high and the cost of the duplication is one line

## Hydro Modelling

Zambia's electricity system is dominated by large hydropower reservoirs. Accurate
water flow data are therefore the single most important input to the model.

PyPSA-Earth's default approach uses ERA5 weather reanalysis processed by
[Atlite](https://github.com/PyPSA/atlite/) to derive runoff-based inflow
estimates. Use of ERA5 as a data source is also inherited in PyPSA-Zambia as well. However, PyPSA-Zambia also provides an alternative: inflow profiles built directly
from [GloFAS](https://global-flood.emergency.copernicus.eu/) river discharge
data, which measures actual river flow at the coordinates of each hydro plant
rather than estimating it from atmospheric variables.

The approach is controlled by a single config key in the `renewable.hydro` block:

```yaml
renewable:
  hydro:
    source: era5     # standard PyPSA-Earth approach using atlite
    # source: custom  # use GloFAS data instead
```

When `source: custom`, the `add_electricity` rule reads the hydro profile from
`data/hydro_profiles/glofas_profile.nc` rather than the atlite-generated
`resources/.../profile_hydro.nc`. The GloFAS profile itself is built by the
`build_glofas_profile` rule (`scripts/build_glofas_profile.py`), which reads
a GloFAS dataset (`cutouts/zm-{year}-glofas.nc`) and extracts discharge
time-series at the location of each hydro plant.

Pre-built GloFAS datasets for multiple years are available via the `inflow-glofas`
databundle entry in `configs/zambia_configs/config.zm.validation_dispatch.yaml`:

```yaml
  inflow-glofas:
    source: primary
    version: v1.0
    year: 2013   # adjust to match the weather year in use
```

### Automatic cascade topology detection

When automatic cascade topology generation is enabled, the workflow infers
hydraulic connections between eligible hydropower plants from the HydroBASINS
drainage topology. Each plant is assigned to a HydroBASINS sub-basin and the
`NEXT_DOWN` chain is followed until the first downstream sub-basin containing
another eligible plant is reached. The two plants are then considered directly
connected in the inferred cascade topology.

The detection is based on the following assumptions:

- plant coordinates correctly locate each hydropower plant within its
  corresponding HydroBASINS sub-basin;
- the HydroBASINS downstream topology is a suitable approximation of the natural
  hydraulic connectivity between plants;
- intermediate sub-basins without another modelled hydropower plant can be
  traversed until the next downstream plant is found;
- the first eligible plant encountered downstream is the direct downstream
  neighbour in the inferred cascade;
- plants located within the same HydroBASINS polygon cannot be reliably ordered
  from HydroBASINS alone and are reported as ambiguous rather than assigned
  automatically.

The inferred topology follows the natural downstream drainage path rather than
requiring plants to lie on the same named river. For example, a plant on a
tributary can be hydraulically upstream of a plant located below a confluence.

The resulting topology should therefore be interpreted as a hydrologically
inferred topology, not as a complete reconstruction of hydropower infrastructure.
Engineered connections that are not represented by the natural drainage network,
such as canals, tunnels, diversions, pumping connections, or inter-basin
transfers, cannot be inferred automatically.

The current automatic cascade topology workflow identifies reservoir
hydropower plants, matching the reservoir-only downstream cascade
representation. Run-of-river plants are outside the current scope.

### Experimental ModelBlocks cascade backend

Set `renewable.hydro.cascading.enable: true` and `backend: modelblocks` to import the hydropower module via Snakemake. Disable legacy topology generation and clear any explicit legacy topology. The existing backend remains the default. The [external module configuration](#external-modules) selects the native module settings, routing case, reservoir parameters and version. During development, the repository and exact commit are temporarily pinned to the fork providing the cascade interface; remove these overrides once an official release includes cascading. See [ModelBlocks integration](modelblocks-integration.md) for the common architecture.

The input adapter exports the existing PyPSA powerplant inventory, hydraulic assumptions and country shapes. The module returns the public cascade resource, turbine, transfer and local inflow tables. The electrical workflow preserves plant identifiers through clustering; the output adapter then materializes a water-volume store per hydraulic resource, with individual turbine links and routing of turbine and spill releases. Turbines sharing a hydraulic resource use the same store. Only complete, connected cascades with resolved transfers are selected; other plants retain standard hydro modelling. Reported storage durations and available head estimates are not observations of active storage. A reviewed Parquet parameter table can be supplied through `modules.hydropower.hydraulic_parameters`.

The prototype supports fixed existing turbine capacities and regular chronological snapshots dividing the native inflow interval. All requested snapshots must have valid local inflow and receiving-time delivery fractions. Reservoir cyclicity is inherited from the storage units. Initial noncyclic storage can be converted from hydraulic energy for single-plant reservoirs; a shared reservoir requires an explicit common volume for nonzero initial storage. With `cyclic_delay: false`, the initial water in transit is zero and releases arriving after the horizon leave the represented period. With `cyclic_delay: true`, releases wrap around the horizon. Neither option represents observed pre-horizon release history. Time segmentation is not supported. The existing hydro multiplier is applied to uncorrected module inflows only; module bias correction must not be combined with a second non-unit multiplier. Delayed links require PyPSA 1.2 or newer. Electricity summaries and capacity maps exclude water-only assets and report turbine output in electrical units; hydraulic volumes remain available in the solved network.

#### Legacy workflow replacement

| Legacy rule or script | Status with the ModelBlocks backend |
| --- | --- |
| `build_hydro_cascade_topology` / `build_hydro_cascade_topology.py` | Replaced by the module's public hydraulic topology and resource outputs. |
| `build_hydro_cascade_profile` / `build_hydro_cascade_profiles.py` | Replaced by the module's public local inflow and transfer outputs. |
| `build_glofas_profile` / `build_glofas_profile.py` | Retained for conventional hydro outside selected cascades when configured. |
| `build_renewable_profiles` / `build_renewable_profiles.py` | Retained for other renewables and conventional hydro. |
| `hydro_cascade.py` | Retained as host-model construction logic and shared between both backends. |

No legacy script is deleted while the fallback is required. Full replacement of conventional hydro profiles requires equivalent inflow coverage and validation, including the existing normalization options.

#### Upstream integration roadmap

The common integration architecture follows [PyPSA-Eur #2252](https://github.com/PyPSA/pypsa-eur/pull/2252) and [PyPSA-Eur #100](https://github.com/open-energy-transition/pypsa-eur/pull/100), which proposes replacing Eur's conventional hydro profile rules with a released ModelBlocks workflow. The Zambia prototype extends this approach to physically connected cascades. The proposed carrier harmonization in [PyPSA-Earth #2231](https://github.com/pypsa-meets-earth/pypsa-earth/pull/2231) is the corresponding first step for Earth.

Earth already has a closely related electricity workflow. Port the module configuration and adapters, preserve selected plant identities during simplification and clustering, add hydraulic resource construction and apply the water-unit safeguards in temporal aggregation, solving and reporting. Eur has the proposed module import infrastructure, but its per-bus inflow aggregation must be extended to retain plant-level hydraulic connectivity for cascading. For both models, validate conventional fallback, temporal routing, statistics and plotting, and sector-coupled and multi-period workflows before making ModelBlocks the default. Snakemake and PyPSA version requirements must be supported by the respective host environments.

## Power Plant Data

PyPSA-Earth populates generators from the global
[powerplantmatching](https://github.com/PyPSA/powerplantmatching) database.
PyPSA-Zambia replaces this with a curated inventory of Zambian plants in
`data/custom_powerplants.csv`, activated by:

```yaml
electricity:
  custom_powerplants: replace
```

The file contains named plants - Kafue Gorge Upper (990 MW), Kariba North Bank
(720 MW), Itezhi Tezhi (120 MW), Victoria Falls (108 MW), and others - with
individual lat/lon coordinates, commission and decommission years, and reservoir
parameters. The `powerplants_filter` config key controls which plants are active
for a given study year. The parameter `DateIn` specifies the year the plant was commissioned (came online/started generation) while `DateOut` gives the year of decommision of the power plant.

So `DateIn <= 2024` means "only include plants that were built by 2024." while So `DateOut >= 2024` means "only include plants that haven't retired yet by 2024."
The `!= DateOut` parts are handling nulls. In pandas, NaN != NaN is true, so `DateOut != DateOut` is a way of saying "or the retirement date is unknown/missing." It's a quirk of how pandas evaluates query strings. In plain English it means "treat a missing date as still active."

```yaml
electricity:
  powerplants_filter: (DateOut >= 2024 or DateOut != DateOut) and (DateIn <= 2024 or DateIn != DateIn)
```

### Plant disaggregation

By default, PyPSA-Earth aggregates all generators at a bus into a single entry
during network simplification, which loses individual plant identities. The
`disaggregate_powerplants` feature preserves named plants through simplification,
enabling validation against plant-level generation data:

```yaml
electricity:
  disaggregate_powerplants: true
  exclude_carriers: [coal, oil, reservoir, run_of_river, PHS, biomass]
```

The `exclude_carriers` list tells the simplification step which carriers must not
be re-aggregated. This is required whenever `disaggregate_powerplants: true`.

## Demand Modelling

### Spatial disaggregation

PyPSA-Earth distributes electricity demand across buses using GDP and population
density. In Zambia, the copper mining sector is a dominant electricity consumer
whose spatial distribution differs significantly from population. PyPSA-Zambia
adds a mining-weighted component:

```yaml
load_options:
  demand_weights:
    mining: 0.76   # fraction of demand attributed to mining intensity
    gdp: 0.24
  zambia_demand_distribution: true
```

When `zambia_demand_distribution: true`, a mining raster is built from
`data/mining/zambia_provincial_mining_demand.csv` and
`data/mining/zambia_pangaea_mining_polygons.csv` via the `build_mining_raster`
rule, and used alongside GDP to disaggregate load spatially.

### Demand source

The config key `load_options.source` selects the demand dataset:

```yaml
load_options:
  source: gegis       # default PyPSA-Earth source
  # source: demandcast  # DemandCast alternative
```

For capacity expansion scenarios, the `scale` parameter adjusts total demand to
a target year projection:

```yaml
load_options:
  scale: 2.64   # IRP 2030 demand (41,925 GWh) / DemandCast base (15,909 GWh)
```

## External electricity trade and interconnectors

The model represents cross-border electricity exchanges using explicit interconnectors and external trade components. The implementation is country-independent and currently supports single-country networks.

### Configuration

Interconnectors are added in `scripts/prepare_network.py` through `add_interconnectors()` in `scripts/utility_custom_features.py`.

```yaml
validation:
  interconnectors:
    enable: true
    direct_only: false
    countries_file: path/to/regional_countries.csv
    links_file: path/to/interconnectors.csv
    substations_file: path/to/substations.csv
    seasonal_trade: false
    annual_trade_file: null
    monthly_trade_profiles: null
    capacity_overrides_file: null
```

### Modelling methodology

With `direct_only: false`, the full interconnector topology of the regional power pool is retained. With `direct_only: true`, only connections crossing the borders of the modelled country are retained.

In regional mode, import availability and export demand remain assigned to the countries specified in the regional dataset. In direct mode, foreign-to-foreign connections are removed and trade must be redistributed to avoid losing the volumes assigned to non-neighbouring countries. The national totals are obtained by summing the regional dataset and allocated across direct neighbours in proportion to their aggregate interconnector capacities. This preserves the same aggregate import availability and export demand in both modes unless annual overrides are applied. Capacity shares are a proxy for allocation, not a reconstruction of observed bilateral exchanges. Import marginal costs are calculated as a weighted average using the original import volumes.

Optional annual trade and transfer capacity overrides are selected by country and snapshot year. They allow the baseline dataset to be updated using alternative historical data or scenario assumptions. If no matching override is available, the original dataset values are retained.

With `seasonal_trade: false`, annual import availability and export demand are represented as constant average power, preserving the original model behaviour. With `seasonal_trade: true`, their annual totals are retained but distributed across the year according to separate monthly import and export profiles:

1. Divide the monthly energy values for each direction by their annual sum to obtain monthly shares.
2. Multiply each share by the selected annual trade volume and convert the resulting monthly energy to average power using the number of hours in the corresponding calendar month.
3. For exports, use the resulting power profile as the load demand. For imports, set the generator nominal capacity to the maximum import power over the snapshots and divide the import power profile by that maximum to obtain its time-dependent per-unit availability (`p_max_pu`). The generator remains dispatchable up to this limit.

This approach uses the monthly dataset to describe the seasonal shape and the annual dataset to determine the overall energy volume. The original monthly energy amounts are not necessarily retained, for example when the monthly and annual datasets differ in coverage.

### Input dataset formats

| Configuration option | Required CSV columns |
| --- | --- |
| `countries_file` | country, lat, lon, generation_gwh, demand_gwh, marginal_cost |
| `links_file` | from_country, to_country, name, capacity_mw |
| `substations_file` | name, lat, lon |
| `annual_trade_file` | country, year, imports_gwh, exports_gwh |
| `monthly_trade_profiles` | country, year, month, imports_gwh, exports_gwh |
| `capacity_overrides_file` | country, year, name, capacity_mw |

Country identifiers use ISO alpha-2 codes. The modelled country is inferred from the domestic network buses.

The regional country dataset may additionally contain a year column. Monthly profiles require twelve unique monthly records for the selected country and year.

Annual trade and capacity overrides are optional and applied only in direct mode. Alternative topology and capacity assumptions can be represented through separate CSV files.

Dataset provenance is recorded in the [data inventory](../data_inventory.csv).

### Limitations

- Capacity-based allocation approximates national trade rather than observed bilateral physical flows.
- Imports remain dispatchable and may offset export demand at foreign buses. Gross physical exchanges are therefore not independently enforced.
- Multi-country external trade allocation is not yet supported.
- Seasonal profiles preserve annual energy volumes for complete, consistently weighted calendar-year simulations.

### Zambia case study

Zambia participates in the Southern African Power Pool (SAPP). The historical dispatch validation uses the following input datasets:

```yaml
validation:
  interconnectors:
    enable: true
    direct_only: true
    countries_file: data/sapp_countries.csv
    links_file: data/sapp_links.csv
    substations_file: data/zm_substations.csv
    seasonal_trade: true
    annual_trade_file: data/trade_annual.csv
    monthly_trade_profiles: data/trade_monthly.csv
    capacity_overrides_file: data/interconnector_capacity_overrides.csv
```

The annual trade volumes are derived from the UN Energy Statistics Yearbook 2023 (national electricity imports and exports). Monthly profiles are based on ZESCO statistics published by the Energy Regulation Board. Since the latter do not necessarily cover all national operators, only their seasonal shape is used and scaled to the national annual totals. Historical transfer capacities are derived from the Zambia Integrated Resource Plan 2023, Table 6.4.

The following sections document the selection of these inputs and the assumptions specific to the Zambia case study.

#### SAPP data cross-check for 2023

The [interconnector review in #432](https://github.com/open-energy-transition/pypsa-zambia/issues/432#issuecomment-7037966435)
was compared against Zambia IRP 2023, Table 6.4.

| Interconnector | Decision |
| --- | --- |
| Kariba North-South | Retain aggregated capacity of 1400 MW, confirmed by IRP. |
| CEC-Copperbelt | Replace 600 MW with 460 MW, aggregating Luano-Karavia and Michelo-Karavia. |
| Sesheke-Zambezi | Retain the IRP naming and update capacity from 300 to 230 MW. |
| Victoria Falls-Hwange | Not independently confirmed as operational. IRP lists Livingstone-Hwange as planned. |
| Kazungula | Retain the original 70 MW assumption pending capacity verification. |
| ZiZaBoNa and TAZA | Exclude planned connections from the 2023 topology. |
| Matimba-Phokoje, Phokoje-Insukamini, Francistown-Marvel, Nzhelele-Triangle | Excluded in direct mode. |
| Songo-Bindura, Cahora Bassa, Arnot-Maputo, Komatipoort-Ressano Garcia | Excluded in direct mode. |
| Camden-Edwaleni, Edwaleni-Maputo, Eskom-LEC | Excluded in direct mode. |
| Aries-Kokerboom, Aggeneis-Harib, Caprivi | Excluded in direct mode, avoiding the incorrect representation of Caprivi as a cross-border link. |
| Matambo-Phombeya, ANNA | Outside the 2023 direct Zambia topology. |

#### Reviewed regional interconnector dataset

The original Zenodo dataset remains the default for backward
compatibility. The reviewed regional topology can be selected using:

```yaml
validation:
  interconnectors:
    links_file: data/interconnector_links.csv
```

The reviewed dataset corrects country pairs, voltages and capacities,
removes the incorrectly represented Caprivi HVDC connection and
includes additional documented regional interconnectors.

Capacity sources are recorded in the `capacity_basis` column:

- `IRP_2023`: Zambia Integrated Resource Plan 2023, Table 6.4.
- `SAPP_thermal`: [SAPP Transfer Limits](https://www.sapp.co.zw/transfer-limits).
- `Eskom_nominal`: [Apollo-Cahora Bassa nominal capacity](https://www.eskom.co.za/heritage/the-rationale-behind-the-apollo-cahora-bassa-scheme/).
- `legacy_unverified`: retained assumption for Kazungula.

Thermal limits are used as capacity proxies, not as verified
simultaneous operational transfer limits for 2023.

Potentially duplicated or geographically ambiguous connections
are excluded pending further verification. Planned projects and
countries outside the existing trade dataset are not added.

For Cahora Bassa, the nominal capacity of 1920 MW is retained
instead of the SAPP applicable transfer limit of 700 MW.
The four direct Zambian connections remain consistent with the
validated S5 configuration. Additional direct connections require
separate historical verification.

The reviewed topology remains a simplified country-level
representation rather than a complete SAPP transmission model.

#### Representativeness of seasonal trade profiles

The ERB Energy Sector Report 2023 reports 7.27 GWh traded by
GreenCo on the SAPP market, compared with approximately 3955 GWh
of combined regional imports and exports by ZESCO.
This supports using ZESCO's seasonal profiles as a proxy, although
the statistics do not establish complete national coverage.

The [ERB Cost of Service Study 2021](https://www.erb.org.zm/wp-content/uploads/files/CoSS/Cost-of-Service-Study-Task-4-Long-Term-Transmission-Expansion-Plan.pdf#page=98)
identifies Kazungula-Kasane as a 12 km, 66 kV radial connection
subject to thermal limitations, but does not quantify its
transfer capacity. The original 70 MW assumption
is therefore retained.

#### Operational transfer limits

The [SAPP Transfer Limits](https://www.sapp.co.zw/transfer-limits)
database distinguishes thermal, voltage, stability and applicable
transfer limits.

| Interconnector | IRP 2023 capacity (MW) | SAPP applicable transfer limit (MW) |
| --- | ---: | ---: |
| Kariba North–Kariba South | 1400 | 428 |
| Sesheke–Zambezi | 230 | 180 |

Operational transfer limits may be more representative of actual
transfer capabilities than installed interconnector capacities.
However, the reference year and applicability of the published
SAPP limits to the 2023 historical validation could not be established.

The IRP capacities are therefore retained for the historical
validation. Incorporating historically consistent operational
transfer limits remains a potential improvement for future
dispatch validation.

## Biomass Potential

PyPSA-Zambia can model biomass as an extendable generation carrier with
province-level potential constraints derived from land-use data. The feature is
enabled by:

```yaml
electricity:
  biomass_potential: true
```

When enabled, `add_biomass_potential()` in `scripts/utility_custom_features.py`
reads `data/biomass.geojson`, which contains province shapes with total biomass
capacity in MW sourced from Pangaea. Each network bus receives a share of its
province's total capacity as its `p_nom_max`, preventing the optimiser from
building more biomass than the land base can sustainably support.

If biomass is also listed in `extendable_carriers.Generator`, the optimiser can
invest in new biomass capacity up to that provincial limit. If it is not listed
as extendable, existing biomass plants are still subject to the `p_nom_max`
constraint.

Biomass potential is disabled by default (`biomass_potential: false`) in
capacity expansion base configs and must be enabled explicitly.

## Forced Thermal Dispatch

In capacity expansion runs, existing coal and oil plants would normally compete
against cheaper renewables on marginal cost, potentially being left largely idle.
In practice it is possible to operate these plants as baseload assets - their capital costs are sunk and they are needed to hedge against hydro shortfalls.

The `existing_thermal_dispatch` feature replicates this by setting marginal cost
to zero for qualifying thermal plants, ensuring the optimiser always dispatches
them before anything else:

```yaml
electricity:
  existing_thermal_dispatch:
    enable: true
    base_year: 2025
    carriers: [coal, oil]
```

The function `set_existing_thermal_zero_mc()` in
`scripts/utility_custom_features.py` applies a zero marginal cost to any
non-extendable generator whose carrier is in the list and whose
`build_year <= base_year`. This applies only to existing plants - any new
capacity the solver chooses to build is not affected.

## Future Scenarios

Four planning horizon configurations are provided in `configs/zambia_configs/scenarios_zambia/`:

| Config file | Horizon | Demand scale | Fleet |
|---|---|---|---|
| `config.zm.cap_exp_2025.yaml` | 2025 | 1.44× (base) | Plants with `DateIn <= 2025` |
| `config.zm.cap_exp_2030.yaml` | 2030 | 2.64× | Plants with `DateIn <= 2030` |
| `config.zm.cap_exp_2040.yaml` | 2040 | 3.75× | Plants with `DateIn <= 2040` |
| `config.zm.cap_exp_2050.yaml` | 2050 | 4.76× | Plants with `DateIn <= 2050` |

Demand scale factors are derived from Zambia's Integrated Resource Plan (IRP)
projected national demand divided by the DemandCast base year value of 15,909 GWh.

All four capacity expansion configs (`config.zm.cap_exp_{year}.yaml`) inherit shared settings from `configs/zambia_configs/config.zm.cap_exp_base.yaml`.
Each scenario diff only overrides some parameters including `powerplants_filter`, `extendable_carriers`,
`load_options.scale`, and `costs.year`.

To run all four scenarios in sequence:

```bash
snakemake -j 1 run_all_scenarios
```

Each scenario is solved independently and its results saved under
`results/{scenario_name}/`.

## Cross-Scenario Comparison

After running multiple scenarios, the `compare_scenarios` rule reads solved
networks and produces stacked bar charts of installed capacity, generation mix,
and CO₂ emissions across all scenarios side by side.

The comparison is configured in the `plotting.scenario_comparison` block:

```yaml
plotting:
  scenario_comparison:
    output_name: "cap_exp_zambia"
    scenario_filter:
      - "cap_exp_zambia_2025"
      - "cap_exp_zambia_2030"
      - "cap_exp_zambia_2040"
      - "cap_exp_zambia_2050"
    label_map:
      cap_exp_zambia_2025: "cap_exp 2025"
      cap_exp_zambia_2030: "cap_exp 2030"
      cap_exp_zambia_2040: "cap_exp 2040"
      cap_exp_zambia_2050: "cap_exp 2050"
```

To run the comparison:

```bash
snakemake -j 1 compare_scenarios
```

Outputs are saved to `results/comparison_plots/{output_name}/`.
