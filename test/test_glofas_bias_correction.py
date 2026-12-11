# SPDX-FileCopyrightText: PyPSA-Earth and PyPSA-Eur Authors
# SPDX-License-Identifier: AGPL-3.0-or-later

import pandas as pd
import pytest
from glofas_bias_correction import apply_discharge_bias_correction


@pytest.fixture
def discharge():
    return pd.DataFrame(
        {"a": [10.0, 20.0], "b": [10.0, 20.0]},
        index=pd.to_datetime(["2023-01-01", "2023-02-01"]),
    )


@pytest.fixture
def plants():
    return pd.DataFrame(
        {
            "country": ["ZM", "KE"],
            "projectid": ["{'GHPT': {'G1'}}", "{'GHPT': {'G1'}}"],
        },
        index=["a", "b"],
    )


@pytest.fixture
def factors_file(tmp_path):
    path = tmp_path / "factors.csv"

    rows = [
        ["ZM", "GHPT:G1", "routed", 0, 0.5],
        ["KE", "GHPT:G1", "routed", 0, 2.0],
    ]

    rows += [["ZM", "GHPT:G1", "routed", month, month / 10] for month in range(1, 13)]

    pd.DataFrame(
        rows,
        columns=["country", "target_id", "discharge_type", "month", "factor"],
    ).to_csv(path, index=False)

    return path


def test_disabled(discharge, plants):
    result = apply_discharge_bias_correction(discharge, plants)
    pd.testing.assert_frame_equal(result, discharge)


def test_annual_country_selection(discharge, plants, factors_file):
    result = apply_discharge_bias_correction(
        discharge,
        plants,
        {"method": "annual_scaling", "factors_file": factors_file},
    )

    assert result.a.tolist() == [5.0, 10.0]
    assert result.b.tolist() == [20.0, 40.0]


def test_monthly_selection(discharge, plants, factors_file):
    result = apply_discharge_bias_correction(
        discharge,
        plants,
        {"method": "monthly_scaling", "factors_file": factors_file},
    )

    assert result.a.tolist() == pytest.approx([1.0, 4.0])
    assert result.b.tolist() == [10.0, 20.0]


def test_discharge_type_selection(discharge, plants, factors_file):
    result = apply_discharge_bias_correction(
        discharge,
        plants,
        {"method": "annual_scaling", "factors_file": factors_file},
        discharge_type="local",
    )

    pd.testing.assert_frame_equal(result, discharge)


def test_missing_strict(discharge, plants, factors_file):
    with pytest.raises(ValueError, match="No local correction"):
        apply_discharge_bias_correction(
            discharge,
            plants,
            {
                "method": "annual_scaling",
                "factors_file": factors_file,
                "on_missing": "raise",
            },
            discharge_type="local",
        )


def test_shared_resource(discharge, plants, factors_file):
    plants["country"] = "ZM"
    plants["hydraulic_resource_id"] = "shared"

    pd.DataFrame(
        [["ZM", "resource:shared", "routed", 0, 0.5]],
        columns=["country", "target_id", "discharge_type", "month", "factor"],
    ).to_csv(factors_file, index=False)

    result = apply_discharge_bias_correction(
        discharge,
        plants,
        {"method": "annual_scaling", "factors_file": factors_file},
    )

    pd.testing.assert_frame_equal(result, discharge * 0.5)


def test_ambiguous_project_id(discharge, plants, factors_file):
    plants["country"] = "ZM"

    with pytest.raises(ValueError, match="Ambiguous correction target"):
        apply_discharge_bias_correction(
            discharge,
            plants,
            {"method": "annual_scaling", "factors_file": factors_file},
        )


def test_cascade_local_correction(tmp_path):
    import xarray as xr
    from build_hydro_cascade_profiles import (
        build_glofas_cascade_hydraulic_inflow,
    )

    topology = tmp_path / "topology.csv"

    pd.DataFrame(
        {
            "upstream": ["GHPT:G1"],
            "downstream": ["GHPT:G2"],
            "travel_time_hours": [24.0],
        }
    ).to_csv(topology, index=False)

    plants = pd.DataFrame(
        {
            "country": ["ZM", "ZM"],
            "projectid": ["{'GHPT': {'G1'}}", "{'GHPT': {'G2'}}"],
            "lat": [-15.0, -15.0],
            "lon": [26.0, 27.0],
            "damheight_m": [100.0, 100.0],
        }
    )

    glofas = xr.Dataset(
        {
            "dis24": (
                ("time", "latitude", "longitude"),
                [
                    [[10.0, 35.0]],
                    [[20.0, 18.0]],
                    [[30.0, 28.0]],
                ],
            )
        },
        coords={
            "time": pd.date_range("2023-02-01", periods=3),
            "latitude": [-15.0],
            "longitude": [26.0, 27.0],
        },
    )

    factors = tmp_path / "factors.csv"

    pd.DataFrame(
        [
            ["ZM", "GHPT:G1", "local", 0, 0.5],
            ["ZM", "GHPT:G2", "local", 0, 2.0],
            ["ZM", "GHPT:G2", "routed", 0, 5.0],
        ],
        columns=[
            "country",
            "target_id",
            "discharge_type",
            "month",
            "factor",
        ],
    ).to_csv(factors, index=False)

    raw, raw_routing = build_glofas_cascade_hydraulic_inflow(glofas, plants, topology)

    corrected, corrected_routing = build_glofas_cascade_hydraulic_inflow(
        glofas,
        plants,
        topology,
        bias_correction={
            "method": "annual_scaling",
            "factors_file": factors,
        },
    )

    # Upstream discharge is routed with a cyclic 24-hour delay.
    assert raw["GHPT:G1"].tolist() == pytest.approx([10, 20, 30])
    assert raw["GHPT:G2"].tolist() == pytest.approx([5, 8, 8])

    # Correct local contributions, not cumulative downstream discharge.
    assert corrected["GHPT:G1"].tolist() == pytest.approx([5, 10, 15])
    assert corrected["GHPT:G2"].tolist() == pytest.approx([10, 16, 16])

    pd.testing.assert_series_equal(raw_routing, corrected_routing)


@pytest.mark.parametrize("multiplier", [0.175, 0.5, 2.0])
def test_prevent_double_calibration(multiplier):
    from glofas_bias_correction import validate_bias_correction_multiplier

    with pytest.raises(ValueError, match="hydro.multiplier"):
        validate_bias_correction_multiplier({"method": "monthly_scaling"}, multiplier)


def test_legacy_multiplier_preserved():
    from glofas_bias_correction import validate_bias_correction_multiplier

    validate_bias_correction_multiplier({"method": "none"}, 0.175)
    validate_bias_correction_multiplier({"method": "monthly_scaling"}, 1.0)


def test_missing_factor_fallback(discharge, plants, factors_file):
    result = apply_discharge_bias_correction(
        discharge,
        plants,
        {
            "method": "monthly_scaling",
            "factors_file": factors_file,
            "on_missing": "fallback",
            "fallback_factor": 0.175,
        },
    )

    assert result.a.tolist() == pytest.approx([1.0, 4.0])
    assert result.b.tolist() == pytest.approx([1.75, 3.5])


@pytest.mark.parametrize("factor", [0, -1, float("nan"), float("inf")])
def test_invalid_fallback(discharge, plants, factors_file, factor):
    with pytest.raises(ValueError, match="Fallback factor"):
        apply_discharge_bias_correction(
            discharge,
            plants,
            {
                "method": "monthly_scaling",
                "factors_file": factors_file,
                "on_missing": "fallback",
                "fallback_factor": factor,
            },
        )
