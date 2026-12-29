<!--
SPDX-FileCopyrightText: PyPSA-Earth and PyPSA-Eur Authors

SPDX-License-Identifier: CC-BY-4.0
-->

# Reservoir-aware GloFAS inflow extraction

## Motivation

The existing GloFAS methodology extracts routed river discharge at the grid cell associated with each hydropower plant. For reservoirs explicitly represented in LISFLOOD, this discharge may already reflect reservoir operating rules.

Using regulated outflow as the inflow to a PyPSA reservoir introduces two successive stages of reservoir regulation. The hydrological model determines the release profile, while the energy system model subsequently optimises storage and turbine dispatch.

Reservoir-aware extraction reduces this inconsistency by estimating the inflow upstream of the reservoir and allowing PyPSA to determine its operation.

This limitation originates in the existing GloFAS extraction methodology and was not introduced by cascading hydropower. The ERA5/Atlite runoff-based methodology remains unchanged.

## Methodology

The implementation uses three static GloFAS v4 maps:

- Local drainage directions (LDD).
- Upstream catchment area.
- Reservoir identifiers.

Reservoir plants are matched to reservoir outlet cells using their selected GloFAS grid cells. An immediately upstream reservoir outlet can also be selected when hydrological connectivity and catchment area compatibility are satisfied.

For matched reservoirs, inflow is estimated by summing the routed discharge of all adjacent cells draining directly into the reservoir outlet. Routed outflow is extracted separately at the outlet.

Run-of-river plants and unmatched reservoirs retain the existing discharge extraction methodology.

## Cascading hydropower

For cascading plants, downstream local inflow is calculated as the estimated total inflow at the downstream plant minus the delayed routed outflow of its upstream plants.

Subtracting upstream inflow instead of upstream outflow would neglect the regulation occurring at upstream reservoirs and distort the incremental catchment inflow.

The existing hydraulic routing and optimisation formulation remain unchanged.

## Configuration

Enable reservoir-aware extraction with:

```yaml
renewable:
  hydro:
    source: custom
    glofas:
      reservoir_aware: true
      bias_correction:
        scaling_method: none
```

The option is disabled by default, preserving the existing behaviour. Required static maps are retrieved automatically.

Combining reservoir-aware extraction with annual or monthly bias correction is temporarily unsupported because existing correction factors were not calibrated against reservoir-aware inflows.

## Zambia dispatch comparison

Two historical dispatch experiments were performed for 2023 using identical network inputs, hydraulic heads, installed capacities, cascading topology, three-hourly snapshots and a uniform hydro multiplier of 0.175.

Only the reservoir-aware extraction option was changed.

| Annual generation (TWh) | Disabled | Enabled |
| --- | ---: | ---: |
| Conventional reservoir hydro | 2.479 | 2.730 |
| Run-of-river | 0.947 | 0.947 |
| Itezhi-Tezhi | 0.401 | 0.407 |
| Kafue Gorge Upper | 6.201 | 6.288 |
| Kafue Gorge Lower | 2.791 | 2.830 |
| Total hydropower | 12.818 | 13.202 |
| Coal | 2.322 | 1.938 |
| Oil | 2.011 | 2.011 |

Both scenarios solve to optimality without load shedding. Disabling the new option reproduces the previous baseline results.

Enabling reservoir-aware extraction increases annual hydropower generation by approximately 3% and reduces the objective value by approximately 14%.

No spill occurs in the conventional reservoirs or intermediate cascade spill links. The conventional reservoirs utilise all available hydraulic energy, accounting for turbine efficiency.

These results demonstrate the effect of the extraction methodology, but do not establish improved accuracy against observed electricity generation.

## Limitations and future improvements

- The static maps are specific to GloFAS v4.
- Inflow estimation does not explicitly include local runoff generated within the reservoir outlet cell.
- Reservoir regulation further upstream remains embedded in GloFAS discharge.
- Reservoirs missing from the static maps retain conventional extraction.
- Reservoir identification depends on grid resolution and hydrological matching.
- Hydrological bias correction requires recalibration for the new extraction method.
- Transboundary water allocation, evaporation, reservoir operating constraints and hydraulic head uncertainties remain separate modelling considerations.

## References

- European Commission Joint Research Centre, *LISFLOOD static and parameter maps for GloFAS*, version 1.1.1, OS-LISFLOOD v4.x. [Dataset](https://jeodpp.jrc.ec.europa.eu/ftp/jrc-opendata/CEMS-GLOFAS/LISFLOOD_static_and_parameter_maps_for_GloFAS/v1.1.1_OS-LISFLOOD-v4.x/) (accessed on 12 December 2026).
- European Commission Joint Research Centre, *LISFLOOD documentation: Topography maps*, n.d. [Link](https://ec-jrc.github.io/lisflood-code/4_Static-Maps_topography/).
- European Commission Joint Research Centre, *LISFLOOD documentation: Reservoirs*, n.d. [Link](https://ec-jrc.github.io/lisflood-model/3_03_optLISFLOOD_reservoirs/).

Static maps are provided under CC BY 4.0. Retrieved drainage-direction and upstream-area files are modified by renaming variables and spatial coordinates.

Contains modified Copernicus Emergency Management Service information (2023).
