# SPDX-FileCopyrightText: Contributors to PyPSA-Earth
# SPDX-License-Identifier: AGPL-3.0-or-later

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pypsa
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from utility_custom_features import add_interconnectors, load_trade_overrides


@pytest.fixture(params=["ZM", "KE"])
def country(request):
    return request.param


@pytest.fixture
def network(country):
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2023-01-01", periods=2920, freq="3h"))
    n.snapshot_weightings.loc[:, :] = 3
    n.add("Bus", f"{country}0", x=28, y=-16, country=country)
    return n


@pytest.fixture
def countries():
    return pd.DataFrame(
        [
            ("ZW", -17, 30, 10, 40, 20),
            ("NA", -18, 24, 10, 40, 20),
            ("ZA", -26, 28, 10, 40, 20),
        ],
        columns=[
            "country",
            "lat",
            "lon",
            "generation_gwh",
            "demand_gwh",
            "marginal_cost",
        ],
    )


@pytest.fixture
def links(country):
    return pd.DataFrame(
        [
            (country, "ZW", "Link A", 100),
            ("NA", country, "Link B", 50),
            ("ZW", "ZA", "Regional", 100),
        ],
        columns=["from_country", "to_country", "name", "capacity_mw"],
    )


@pytest.fixture
def substations():
    return pd.DataFrame(
        [("Link A", -16, 28), ("Link B", -17, 25)],
        columns=["name", "lat", "lon"],
    )


@pytest.fixture
def monthly_profile():
    return {
        "imports": list(range(1, 13)),
        "exports": list(range(12, 0, -1)),
    }


@pytest.mark.parametrize(
    "direct,seasonal",
    [(False, False), (True, False), (True, True)],
)
def test_trade_representation(
    network,
    countries,
    links,
    substations,
    monthly_profile,
    direct,
    seasonal,
):
    n = add_interconnectors(
        network,
        countries,
        links,
        substations,
        distance_crs="EPSG:6933",
        direct_only=direct,
        capacity_overrides_mw={"Link B": 40} if direct else None,
        monthly_trade_profile=monthly_profile if seasonal else None,
    )

    assert len(n.links) == (2 if direct else 3)
    assert ("ZA" in n.buses.index) == (not direct)
    assert n.links.at["Link B", "p_nom"] == (40 if direct else 50)

    imports = (
        n.get_switchable_as_dense("Generator", "p_max_pu")
        .mul(n.generators.p_nom, axis=1)
        .sum(axis=1)
    )
    exports = n.get_switchable_as_dense("Load", "p_set").sum(axis=1)

    monthly = (
        pd.DataFrame({"imports": imports, "exports": exports})
        .mul(n.snapshot_weightings.generators, axis=0)
        .resample("MS")
        .sum()
        / 1000
    )

    assert monthly.imports.sum() == pytest.approx(30)
    assert monthly.exports.sum() == pytest.approx(120)

    if seasonal:
        for direction in monthly_profile:
            expected = np.asarray(monthly_profile[direction], dtype=float)
            expected /= expected.sum()

            np.testing.assert_allclose(
                monthly[direction] / monthly[direction].sum(),
                expected,
            )


def test_load_trade_overrides(tmp_path, country, monthly_profile):
    annual = tmp_path / "annual.csv"
    monthly = tmp_path / "monthly.csv"
    capacities = tmp_path / "capacities.csv"

    pd.DataFrame(
        {
            "country": [country, country, "FR"],
            "year": [2023, 2022, 2023],
            "imports_gwh": [100, 999, 999],
            "exports_gwh": [200, 999, 999],
        }
    ).to_csv(annual, index=False)

    pd.DataFrame(
        {
            "country": country,
            "year": 2023,
            "month": range(1, 13),
            "imports_gwh": monthly_profile["imports"],
            "exports_gwh": monthly_profile["exports"],
        }
    ).sample(frac=1, random_state=0).to_csv(monthly, index=False)

    pd.DataFrame(
        {
            "country": [country],
            "year": [2023],
            "name": ["Link A"],
            "capacity_mw": [150],
        }
    ).to_csv(capacities, index=False)

    result = load_trade_overrides(country, 2023, annual, monthly, capacities)

    assert result == (
        {"imports": 100, "exports": 200},
        monthly_profile,
        {"Link A": 150},
    )

    # Reject incomplete monthly profiles.
    pd.read_csv(monthly).iloc[:-1].to_csv(monthly, index=False)

    with pytest.raises(ValueError, match="twelve"):
        load_trade_overrides(country, 2023, monthly_file=monthly)
