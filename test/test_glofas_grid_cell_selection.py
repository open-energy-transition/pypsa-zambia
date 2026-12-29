# SPDX-FileCopyrightText: PyPSA-Earth and PyPSA-Eur Authors
#
# SPDX-License-Identifier: AGPL-3.0-or-later

import numpy as np
import pandas as pd
import pytest
import xarray as xr
from build_glofas_profile import (
    extract_glofas_discharge,
    match_glofas_grid_cells,
)


@pytest.fixture
def inputs():
    ds = xr.Dataset(
        {
            "dis24": (
                ("time", "latitude", "longitude"),
                [[[1.0, 100.0]], [[2.0, 200.0]]],
            )
        },
        coords={
            "time": pd.date_range("2023-01-02", periods=2),
            "latitude": [0.0],
            "longitude": [0.0, 0.05],
        },
    )

    area = xr.DataArray(
        [[30.0, 10000.0]],
        dims=["latitude", "longitude"],
        coords={
            "latitude": ds.latitude,
            "longitude": ds.longitude,
        },
    )

    plants = pd.DataFrame(
        {"lat": [0.0], "lon": [0.0]},
        index=["plant_a"],
    )

    reference = pd.Series({"plant_a": 10000.0})

    return ds, plants, area, reference


def test_default_nearest_is_preserved(inputs):
    ds, plants, _, _ = inputs
    result = extract_glofas_discharge(ds, plants)

    np.testing.assert_allclose(result["plant_a"], [1, 2])
    assert result.index[0] == pd.Timestamp("2023-01-01")


def test_hydrological_matching(inputs):
    ds, plants, area, reference = inputs

    result = extract_glofas_discharge(
        ds,
        plants,
        upstream_area_km2=area,
        catchment_areas_km2=reference,
    )

    np.testing.assert_allclose(result["plant_a"], [100, 200])


@pytest.mark.parametrize("reference_area", [np.nan, 50000.0])
def test_unmatched_fallback(inputs, reference_area):
    ds, plants, area, reference = inputs
    reference[:] = reference_area

    result = extract_glofas_discharge(
        ds,
        plants,
        upstream_area_km2=area,
        catchment_areas_km2=reference,
        on_unmatched="nearest",
    )

    pd.testing.assert_frame_equal(
        result,
        extract_glofas_discharge(ds, plants),
    )


def test_search_radius(inputs):
    ds, plants, area, reference = inputs

    with pytest.raises(ValueError, match="No hydrological grid match"):
        match_glofas_grid_cells(
            ds,
            plants,
            area,
            reference,
            search_radius_km=1.0,
            on_unmatched="raise",
        )


def test_incompatible_grid(inputs):
    ds, plants, area, reference = inputs
    area = area.assign_coords(longitude=[0.01, 0.06])

    with pytest.raises(KeyError):
        match_glofas_grid_cells(ds, plants, area, reference)


def test_missing_matching_input(inputs):
    ds, plants, area, _ = inputs

    with pytest.raises(ValueError, match="Both catchment area inputs"):
        extract_glofas_discharge(
            ds,
            plants,
            upstream_area_km2=area,
        )


@pytest.mark.parametrize("ambiguous", [False, True])
def test_polygon_based_matching(inputs, tmp_path, ambiguous):
    import geopandas as gpd
    from build_glofas_profile import resolve_glofas_locations
    from shapely.geometry import box

    ds, plants, area, _ = inputs

    area_path = tmp_path / "upstream_area.nc"
    (area * 1e6).rename("uparea").to_netcdf(area_path)

    polygon = box(-0.02, -0.02, 0.02, 0.02)
    n = 2 if ambiguous else 1

    catchments = gpd.GeoDataFrame(
        {"reference_area": [10000.0] * n},
        geometry=[polygon] * n,
        crs="EPSG:4326",
    )

    catchment_path = tmp_path / "catchments.gpkg"
    catchments.to_file(catchment_path, driver="GPKG")

    config = {
        "method": "catchment_area",
        "upstream_area": str(area_path),
        "catchments": str(catchment_path),
        "catchment_area_column": "reference_area",
        "on_unmatched": "raise",
    }

    if ambiguous:
        with pytest.raises(ValueError, match="No hydrological grid match"):
            resolve_glofas_locations(ds, plants, config)

        config["on_unmatched"] = "nearest"
        result = resolve_glofas_locations(ds, plants, config)
        assert result.loc["plant_a", "lon"] == 0.0
    else:
        result = resolve_glofas_locations(ds, plants, config)
        assert result.loc["plant_a", "lon"] == 0.05

    assert plants.loc["plant_a", "lon"] == 0.0


@pytest.mark.parametrize("downstream_lon, shared", [(0.01, True), (0.05, False)])
def test_shared_cascade_cells(inputs, caplog, downstream_lon, shared):
    from build_hydro_cascade_profiles import warn_shared_glofas_cells

    ds, _, _, _ = inputs

    locations = pd.DataFrame(
        {"lat": [0.0, 0.0], "lon": [0.0, downstream_lon]},
        index=["upstream", "downstream"],
    )

    topology = pd.DataFrame({"upstream": ["upstream"], "downstream": ["downstream"]})

    warn_shared_glofas_cells(ds, locations, topology)

    assert ("share the same GloFAS grid cell" in caplog.text) == shared
