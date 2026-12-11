<!--
SPDX-FileCopyrightText: PyPSA-Earth and PyPSA-Eur Authors

SPDX-License-Identifier: CC-BY-4.0
-->

# GloFAS discharge bias correction

Optional annual and monthly multiplicative corrections can be applied to GloFAS discharge before conversion into hydraulic energy. The default method is `none`, preserving the existing behaviour.

Correction factors are supplied through an external CSV and matched using ISO2 country codes and stable power plant identifiers. Shared hydraulic resources must use resource-level identifiers prefixed with `resource:`.

The `discharge_type` column distinguishes routed river discharge from local incremental cascade inflow. In cascading systems, correction is applied after subtracting upstream routed discharge and before conversion to hydraulic energy. Factors calibrated against cumulative discharge must not be directly transferred to incremental catchment inflows.

Annual factors use month 0, while monthly correction requires a complete set of twelve factors. Annual factors are calculated as the ratio of observed to simulated water volumes. Monthly factors are calculated as the ratio of observed to simulated monthly mean discharge.

Where correction factors are available, they replace `hydro.multiplier`. Plants without correction factors retain `hydro.multiplier`. The two corrections are never applied simultaneously.

## Configuration

Select `none`, `annual` or `monthly` through `renewable.hydro.glofas.bias_correction.scaling_method`. When enabled, correction factors are read from `data/hydro/glofas_bias_correction.csv`.

The required CSV columns are `country`, `target_id`, `discharge_type`, `month` and `factor`. Additional provenance columns, such as reference period, data source and grid-matching method, are recommended for reproducibility.

The correction factors must be provided by the user. No country-specific calibration is enabled by default.

## Zambia historical calibration

The factors used in the Zambia validation experiments were derived from the actual monthly river inflows reported in Appendix 4 of the [ERB Energy Sector Report 2023](https://www.erb.org.zm/wp-content/uploads/files/esr2023.pdf), using catchment-area-based GloFAS grid matching.

They cover Victoria Falls, Chishimba Falls, Musonda Falls, Lunzua and Shiwanga'ndu.

These factors constitute an in-sample calibration for 2023, not an independently validated correction for other years. Lusiwasi, Kariba and cascading plants remain uncalibrated pending resolution of hydrological and operational ambiguities.

Setting `hydro.multiplier` to 0.175 retains the previous calibration for plants without individual factors. This multiplier is not an independently validated hydrological correction.

Reservoir-aware discharge extraction, hydraulic head uncertainty, evaporation and transboundary water allocation remain separate modelling considerations.

### Cascading hydropower sensitivity analysis

Historical GRDC observations at Kafue Hook Bridge (station 1591404) were used to investigate the sensitivity of the Kafue cascade to monthly discharge corrections.

Applying these factors to Itezhi-Tezhi alone, or to all three local cascade inflows, increased annual cascade generation from 9.39 TWh to 15.50 TWh. Both experiments eliminated thermal generation in the model, while the second produced substantially more spill without additional electricity generation.

These experiments demonstrate the importance of hydrological calibration but do not establish validated correction factors for the cascade. Spatial transfer of correction factors, reservoir regulation and missing operational constraints limit their applicability.

Hydrological bias correction should remain independent of calibration against electricity generation.
