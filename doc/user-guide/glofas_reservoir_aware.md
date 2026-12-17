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

The implementation uses three version-specific static GloFAS maps:

- Local drainage directions (LDD).
- Upstream catchment area.
- Reservoir identifiers.

Reservoir plants are matched to reservoir outlet cells using their selected GloFAS grid cells. An immediately upstream or downstream reservoir outlet can also be selected when hydrological connectivity and catchment area compatibility identify a unique candidate.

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

- The static maps must correspond to the GloFAS reanalysis version.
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


## Selecting the GloFAS reanalysis version

The legacy v4 input and all existing ERA5 workflows are unchanged by
default. For the direct EWDS retrieval path, configure:

```yaml
renewable:
  hydro:
    source: custom
    glofas:
      version: "5.0"  # "4.0" also supported by direct retrieval
      retrieval: ewds
      reservoir_aware: true
      bias_correction:
        scaling_method: none
```

The downloader requests consolidated daily mean river discharge through
cdsapi, without atlite. Set up EWDS API credentials and accept the
dataset terms in the EWDS account before using direct retrieval. The
existing model snapshots determine the
requested flow days. EWDS request dates are the start of the averaging
interval; returned valid_time labels are one day later. Request January
1 through December 31 for a full year and expect January 2 through
January 1 of the following year in the response. Complete calendar years
use a single request (following the official EWDS historical retrieval
example); partial years use monthly requests. Validated native-grid
NetCDF chunks are cached using the exact request parameters, then
combined without interpolation or clipping. Output uses the established dis24 variable
name and end-labelled timestamps for compatibility with the current
extractor, which shifts them back one day. The output metadata records
the actual source as daily mean discharge; the variable name is not a
claim that an instantaneous discharge was requested.

The spatial subset covers the hydro inventory plus the configured
matching radius and additional neighbouring cells needed for outlet
matching and reservoir inflow extraction. Both versions use the same
native 0.05 degree grid resolution. The direct cutouts are isolated at
cutouts/hydro/ewds/v4_0/{run}/discharge.nc and
cutouts/hydro/ewds/v5_0/{run}/discharge.nc. Version-specific static maps
are stored separately. In direct mode the catchment-area matcher uses
the corresponding official upstream-area map; the user still supplies
the independent reference catchments. The legacy v4 data source and
atlite.hydro path are preserved when retrieval is legacy. GloFAS v5
requires ewds. ERA5 remains on the existing atlite workflow.

The v5 static map archive is JRC v2.1.1 (DOI 10.2905/JRC.J2J3DQR).
Use ldd_repaired.nc and upArea_repaired_correctedmetadata_3000.nc
from Catchments_morphology_and_river_network. For historical reanalysis
use 20260306_reservoirs_glofas5_03min_longtermrun_thresholdscomputation.nc,
not the general 20250307 reservoir inventory map: the official README
identifies the former as the actual map used in the reanalysis and
threshold computation, omitting four reservoirs. The v5 latitude
extent is 90N to 60S. Reusing the v4 static maps or v4 correction
coefficients with v5 would be inconsistent. Existing bias factors are
not enabled for direct EWDS retrieval; equivalence to the data used
for calibration must be checked for the relevant cutout and period.

### Version comparison protocol

Run both versions through direct EWDS retrieval, rather than comparing
a newly downloaded daily mean against an unverified legacy discharge
variable. Fix the powerplant inventory, snapshot period, independent
catchment reference, matching thresholds, reservoir-aware flag,
cascade topology and routing settings. Keep bias correction disabled.
Compare matched cell coordinates, reported upstream areas, matched
reservoir IDs and inlet/outlet discharge volumes before energy
conversion or shared-water allocation. Compare daily time series on
identical timestamps, monthly and annual volumes, and incremental
cascade inflows. Reservoir IDs are version-specific and must not be
compared as globally stable identifiers. The subsequent dispatch
comparison must retain identical capacities, hydraulic heads, efficiency,
load, topology, multiplier and solver settings. Compare against
independent discharge observations where available before claiming
that v5 is more accurate.

The mocked retrieval verified date alignment across year boundaries
and archive extraction without a double timestamp shift. The 36 existing
GloFAS regression tests also pass with the new reservoir matcher.
For both v4 and v5, native Snakemake retrieval from the validated EWDS
cache and the standard, cascade and potential profile rules completed
successfully (17 December 2026). The resulting discharge datasets are
identical to the live downloads and both standard and cascade profiles
reproduce the independently generated hourly arrays exactly
(8760 snapshots, 14 installations and three cascade inflows).
The separate potential rule preserves its legacy end-labelled daily
interpolation convention; it is not consumed by the dispatch workflow.

Sources (accessed 14 December 2026):

- CEMS, GloFAS historical reanalysis, DOI 10.24381/cds.a4fdd6b9:
  https://ewds.climate.copernicus.eu/datasets/cems-glofas-historical
- ECMWF, EWDS API request examples:
  https://confluence.ecmwf.int/spaces/CEMS/pages/242067432/EWDS+API
- JRC, LISFLOOD static and parameter maps for GloFAS, v2.1.1,
  CC BY 4.0, README and changelog:
  https://jeodpp.jrc.ec.europa.eu/ftp/jrc-opendata/CEMS-GLOFAS/LISFLOOD_static_and_parameter_maps_for_GloFAS/

### Timestamp correction after live EWDS retrieval (14 December 2026)

The first live v4 request selected January 2–31, 2023, and EWDS returned
30 daily valid_time labels January 3–February 1. This established that
the API dates are flow dates, not the end labels previously passed to
the request. The downloader now requests the flow dates and validates
the end labels. The existing downstream one-day shift is unchanged.
The first request took approximately 42 minutes on the EWDS service;
complete calendar years now use one request where possible, and
validated chunks are retained under the version-specific output
directory. The subsequent full-year v5 download confirmed the response schema.

The recovered live v4 response was compared against the archived
zm-2023-glofas.nc on identical native grid coordinates and 30 daily
end labels (3 January–1 February 2023). The arrays match exactly
(maximum absolute difference 0.0). This supports reusing the archived
v4 series for the preliminary 2023 version comparison; it does not
independently verify every day of the archived year. A full-year v5
request for 365 flow days was accepted by EWDS on 14 December 2026.


### Zambia 2023: initial GloFAS 4 and 5 comparison

The full-year EWDS GloFAS 5 download and the three corresponding JRC
v2.1.1 static maps completed successfully on 15 December 2026.
The native series contains 365 flow days (end-labelled 2 January 2023
to 1 January 2024). The comparison uses the archived GloFAS 4 cutout
(previously checked against a 30-day EWDS v4 sample), the same 14
conventional hydropower installations and catchment-area matching.
No bias correction or multiplier is applied to the compared discharges.
All 14 plants snap to the same grid cells in both versions.

The reservoir map changes, however:

* Itezhi-Tezhi: outlet relocates to the selected plant cell in v5,
  with one upstream inlet instead of three (v4 ID 533, v5 ID 397).
* Kariba: v5 reservoir ID 63 is the immediately downstream cell of
  the selected plant cell; the upstream drainage areas agree within
  0.01%. The matcher now checks the directly connected downstream cell
  as well as directly connected upstream cells, requiring a unique
  area-compatible candidate. All v4 extracted profiles remain unchanged
  in this regression, and both Kariba installations resolve to the same
  v5 outlet with two inlets.
* Kafue Gorge Upper: the v4 reservoir ID 612 is absent from the nearby
  v5 reanalysis map (within 0.2 degrees in both coordinates). The
  existing fallback to routed discharge remains. No artificial
  reservoir identifier is assigned.

Annual raw flow volumes, before calibration:

| Plant | v4 inflow (km3) | v5 inflow (km3) |
| --- | ---: | ---: |
| Itezhi-Tezhi | 23.252 | 13.700 |
| Kafue Gorge Upper | 36.767 | 28.088 |
| Kafue Gorge Lower | 36.790 | 27.833 |
| Kariba (shared, counted once) | 67.308 | 40.100 |

The Kariba v5 outlet volume is 42.147 km3. In the Kafue cascade,
the uncorrected signed local discharge at Lower is negative on 326
days with v5; negative volume totals 0.516 km3 and positive volume
0.261 km3. The current clipping procedure retains the positive volume
and removes the negative residuals. In v4 the corresponding negative
volume is zero. This reinforces the need for an explicit water-balance
diagnostic before changing the dispatch methodology.

These changes combine a different hydrological model version and
reservoir representation; they are not evidence that v5 is more
accurate. Historical flow/dispatch validation and a controlled
electricity model comparison are still required. The 36 existing
grid selection, shared inflow and bias correction regression tests
pass after the matcher change. The annual v4 EWDS comparison was completed on 17 December 2026
(see below).

### Zambia 2023: comparison against observations and dispatch

Raw daily flow means were aligned to calendar days (365 paired days).
Monthly means were compared with the actual reported flows in Appendix 4
of the ERB Energy Sector Report 2023. Annual bias uses day-weighted water
volumes; RMSE, correlation and original KGE (correlation, mean ratio and
standard-deviation ratio) use 12 equally weighted monthly means. No
hydrological scaling or bias factors were applied in this comparison.

| Site | Annual volume bias v4 (%) | Annual volume bias v5 (%) | Monthly RMSE v4 (m3/s) | Monthly RMSE v5 (m3/s) | KGE v4 | KGE v5 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Victoria Falls | 52.3 | -2.2 | 1325.81 | 1022.82 | 0.036 | 0.385 |
| Lusiwasi (provisional) | -67.3 | -61.5 | 10.46 | 9.05 | 0.241 | 0.329 |
| Chishimba Falls | -12.8 | 57.9 | 8.85 | 18.13 | 0.652 | 0.068 |
| Musonda Falls | 233.5 | 283.3 | 85.59 | 111.92 | -2.514 | -3.851 |
| Lunzua | 226.4 | 280.6 | 7.73 | 10.15 | -4.830 | -7.347 |
| Shiwanga'ndu | 165.6 | 170.6 | 21.23 | 23.49 | -1.538 | -1.903 |

Lusiwasi is excluded from a firm site-level conclusion because both
installations fail the independent catchment-area match and fall back
to the same nearest cell. The other five sites have no reservoir-aware
extraction adjustment. Large biases may reflect spatial representativeness
or plant diversion and regulation as well as hydrological simulation error.
The Victoria Falls peak month remains February in both simulations,
whereas the reported monthly mean peaks in March.

The Zambezi River Authority (ZRA) independently reports 36.88 km3 at
Victoria Falls and the Kariba water balance for calendar 2023.
Kariba gross inflow includes the lower catchment and rainfall on the lake,
whereas the GloFAS estimate sums upstream discharge cells. The reference
outflow is combined turbine and spillway release for the entire binational
dam, not just Zambia's allocation.

| Quantity (km3) | Reported | v4 | v5 |
| --- | ---: | ---: | ---: |
| Victoria Falls river discharge | 36.88 | 56.17 | 36.07 |
| Kariba gross inflow | 46.18 | 67.31 | 40.10 |
| Kariba release | 29.88 | 61.10 | 42.15 |

The monthly Kariba volumes in ZRA Figure 15 sum to 46.17 km3 of
inflow (rounding versus 46.18 in Table 4) and 29.88 km3 of release.
Monthly inflow RMSE changes from 1598.67 to 1604.99 m3/s and KGE from
-0.280 to -0.242. Release RMSE changes from 1716.07 to 977.28 m3/s
and KGE from -4.091 to -1.998. The release correlation remains negative
(-0.809 versus -0.465); the observed September peak occurs in February
in both simulations. Improved annual volume therefore does not imply
improved seasonal operation. No complete 2023 daily series for the Kafue cascade was available;
historical GRDC climatology cannot substitute for observations from 2023.

A controlled comparison at the same plant-cell coordinates separates
the change in routed discharge from the additional change introduced by
reservoir-aware extraction. Routed discharge itself still contains
the hydrological model's reservoir regulation, so this is not a pure
separation of meteorology and reservoir changes.

| Site | Change at identical routed cell (km3) | Additional extraction change (km3) | Total inflow change (km3) |
| --- | ---: | ---: | ---: |
| Itezhi-Tezhi | -9.29 | -0.26 | -9.55 |
| Kafue Gorge Upper | -8.50 | -0.18 | -8.68 |
| Kafue Gorge Lower | -8.96 | 0.00 | -8.96 |
| Kariba | -21.01 | -6.20 | -27.21 |

The v4 and v5 standard and cascade profiles were generated using the
existing workflow functions, fixed topology, 0.175 multiplier and unchanged
hydraulic conversion. Both regenerated v4 profile arrays reproduce the
cached historical profiles exactly. The isolated v5 run completed the six
native electricity-network rules from add_electricity to solve_network
using the cached non-hydro inputs, with 2920 three-hourly snapshots.
The prepared networks have identical component names, load profiles,
non-hydro parameters, turbine capacities and storage capacities; the
observed differences are hydraulic inflows and RoR availability.

| Annual electricity generation (TWh) | ERB 2023 | v4 | v5 |
| --- | ---: | ---: | ---: |
| Itezhi-Tezhi | 0.829 | 0.407 | 0.240 |
| Kafue Gorge Upper | 7.498 | 6.288 | 4.773 |
| Kafue Gorge Lower | 4.039 | 2.830 | 2.157 |
| Kariba North Bank, including extension | 3.483 | 2.716 | 1.621 |
| Victoria Falls | 0.819 | 0.944 | 0.703 |
| Total hydro | 17.091 | 13.202 | 9.514 |
| Coal | 2.126 | 1.938 | 2.891 |
| Oil (diesel and oil-fired IPP) | 0.009 | 2.011 | 2.011 |

Both runs solve to optimality, but v5 introduces 2.735 TWh of electricity
load shedding at the external export nodes (Zimbabwe, Botswana and
Namibia), compared with zero for v4. No domestic or hydraulic-bus
load shedding occurs. The generation comparison is conditional on
the existing demand, trade and operating assumptions; it is not evidence
that the raw hydrology alone causes all dispatch discrepancies. The
existing 0.175 multiplier was not recalibrated.

### Daily gauge validation and full-year v4 verification (17 December 2026)

The complete direct EWDS v4 download was compared against the archived
v4 cutout on the common native grid (192 latitude by 126 longitude
cells) and the 365 identical end labels from 2 January 2023 to
1 January 2024. All 8,830,080 values match exactly, with identical
missing-value masks and maximum absolute difference 0.0 m3/s. This
confirms the validity of using the archived 2023 v4 discharge in this
comparison, not the equivalence of all archived cutouts globally.

Daily Victoria Falls/Big Tree observations were reconstructed from
the ZRA public 2023 bulletins and their previous-year columns in 2024
bulletins. Dates with conflicting reports were retained only where
exactly one value was independently repeated in both publication years.
One unresolved date (28 March) was excluded rather than interpolated.
The remaining 364 paired days represent 36.831 km3 of reported flow,
consistent with the ZRA annual total of 36.88 km3. ZRA describes Nana's
Farm and Big Tree as the same river reach with negligible intervening
runoff. The Nana's Farm gauge coordinates come from the WARMA 2019/20
yearbook, and its independent catchment area of 524,000 km2 comes from
Scipal et al. (2005). The matched cell (-17.825, 25.675) has an upstream
area of 515,188 km2 in both versions.

| Site, period | Metric | v4 | v5 |
| --- | --- | ---: | ---: |
| Nana's Farm, 364 days | Bias (%) | 51.7 | -0.8 |
| | RMSE (m3/s) | 1401.8 | 1263.4 |
| | KGE | 0.018 | 0.202 |
| | Pearson correlation | 0.501 | 0.392 |
| | Paired volume (km3) | 55.885 | 36.531 |
| | Daily peak (m3/s) | 5233 | 8008 |
| | Daily peak date | 12 Feb | 24 Jan |
| Hook Bridge, 4 days | Bias (%) | 233.4 | 134.5 |
| | RMSE (m3/s) | 113.8 | 65.7 |
| Machiya Ferry, 4 days | Bias (%) | 166.8 | 66.7 |
| | RMSE (m3/s) | 35.3 | 14.1 |

The reported Nana's Farm/Big Tree peak is 2718 m3/s on 27 May.
Both versions peak in February when aggregated monthly, compared with
March in the observations. GloFAS 5 reduces annual volume bias and
RMSE but worsens daily and monthly timing correlation and produces
a substantially higher daily peak. January and February account for
43.5% of the v5 paired flow volume, versus 15.3% in observations.

The eight Kafue observations are from WARMA's 2026 hydrological
bulletins (2023/24 reference drought-year column), not measurements
taken in 2026. Coordinate and catchment-area matching uses the
same cells in both versions, with 95,630 km2 at Hook Bridge and
23,654 km2 at Machiya Ferry. The WARMA yearbook lists 65,091 km2
for Hook Bridge; the Itezhi-Tezhi EIA reports 95,053 km2 for the
same station 4-669, corroborated by the historical Kafue literature
and the mainstem area. The latter was used as the independent
reference. Machiya uses the yearbook's 22,084 km2. Both versions
overestimate the four October/November low-flow observations at
each station; v5 is closer. This small, seasonally restricted sample
is not sufficient for annual bias, seasonal skill or KGE estimates.

### Two-by-two dispatch comparison

All four hydrology/extraction combinations were evaluated with the
same 2023 network, 2920 three-hourly snapshots, 0.175 multiplier and
unchanged hydraulic conversion and model assumptions. The v4
reservoir-aware-off and reservoir-aware-on profiles reproduce their
cached historical arrays exactly. The additional v5 off run used the
same six native electricity-network rules. Prepared network comparisons
verified the same loads, non-hydraulic generation parameters, grid,
turbine capacities and storage capacities.

| Annual quantity (TWh) | v4 off | v4 on | v5 off | v5 on |
| --- | ---: | ---: | ---: | ---: |
| Itezhi-Tezhi | 0.401 | 0.407 | 0.238 | 0.240 |
| Kafue Gorge Upper | 6.201 | 6.288 | 4.755 | 4.773 |
| Kafue Gorge Lower | 2.791 | 2.830 | 2.149 | 2.157 |
| Kariba | 2.464 | 2.716 | 1.621 | 1.621 |
| Total hydropower | 12.818 | 13.202 | 9.486 | 9.514 |
| External export-node load shedding | 0.000 | 0.000 | 2.763 | 2.735 |

All four runs solve to optimality, with zero domestic or hydraulic-bus
load shedding. Switching extraction on adds 0.384 TWh in v4 and
0.028 TWh in v5. Switching from v4 to v5 with extraction disabled
reduces hydropower by 3.332 TWh; with extraction enabled, by 3.688 TWh.
Thus most of the decline is already present in the changed routed
discharge. The additional extraction effect depends on the reservoir
representation (including the absent v5 Kafue Upper reservoir).
Neither comparison separately identifies changes in LISFLOOD
meteorological forcing, calibration, or internal reservoir operation.

### Conclusion

With the current configuration, v5 improves annual mainstem Zambezi
discharge and the limited Kafue low-flow sample, but worsens temporal
correlation, four of five reliably matched ERB sites (Victoria Falls
improves), and the historical hydropower generation comparison.
Keep v4 as the default and v5 available for optional evaluation.
Before recalibrating, obtain complete contemporary gauge series on the
Kafue, assess the downstream flow imbalance, and validate across
multiple hydrological years. Do not equate dispatch fit under an
existing calibration with independent hydrological skill.

References:

- ERB, Energy Sector Report 2023, Appendix 4 and Tables 3-3, 3-4 and
  3-6: https://www.erb.org.zm/wp-content/uploads/files/esr2023.pdf
- ZRA, Annual Report 2023, Table 4 and Figure 15:
  https://www.zambezira.org/sites/default/files/ZAMBEZI%20RIVER%20AUTHORITY%202023%20ANNUAL%20REPORT_24%20June%202024.pdf
- ZRA, Annual Report 2024, Table 1 (Victoria Falls 2023 comparison):
  https://www.zambezira.org/sites/default/files/ZAMBEZI%20RIVER%20AUTHORITY%202024%20ANNUAL%20REPORT_FINAL.pdf
- GRDC data portal: https://portal.grdc.bafg.de/
- Zambia Water Resources Management Authority: https://warma.org.zm/downloads/

- ZRA, daily Victoria Falls / Big Tree bulletins: https://www.zambezira.org/riverflows/victoria-falls-big-tree
  (selected 2023 and 2024 reports: https://www.zambezira.org/hydrology/river-flows/victoria-fallsbig-tree-63,
  https://www.zambezira.org/hydrology/river-flows/victoria-falls-big-tree-260,
  https://www.zambezira.org/node/2317).
  Nana's Farm station note: https://www.zambezira.org/hydrology/river-flows/victoria-falls-nanas-farm-station
- WARMA, Hydrological Yearbook 2019/2020, Tables 9, 10 and 18:
  https://warma.org.zm/wp-content/uploads/2022/12/WARMA-HYDROLOGICAL-YEAR-BOOK-2019-2020.pdf
- WARMA, Hydrological Bulletins 001-004 (October-November 2026),
  Tables 7 and 8: https://warma.org.zm/wp-content/uploads/2026/10/Download_Hydrological-Bulletin_-Edition001_-Oct2026-FINAL-1.pdf,
  https://warma.org.zm/wp-content/uploads/2026/11/Hydrological-Bulletin-Edition002-02.11.2026-FINAL.pdf,
  https://warma.org.zm/wp-content/uploads/2026/11/Hydrological-Bulletin-Edition-003.pdf,
  https://warma.org.zm/wp-content/uploads/2026/11/Hydrological-Bulletin-Edition-004-Nov2026-FINAL-1.pdf
- Scipal et al. (2005), Soil moisture-runoff relation at the catchment
  scale, Table 2: https://doi.org/10.5194/hess-9-173-2005
- Itezhi-Tezhi hydropower EIA, Table 4 (Hook Bridge drainage area):
  https://www.eib.org/files/pipeline/20080263_eia1_en.pdf
