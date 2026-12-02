# SPDX-FileCopyrightText: Contributors to PyPSA-Earth
# SPDX-License-Identifier: AGPL-3.0-or-later

import sys
import unittest
from pathlib import Path

import numpy as np
import pandas as pd
import pypsa

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from utility_custom_features import add_interconnectors


class TestInterconnectors(unittest.TestCase):
    def test_trade_representation(self):
        countries = pd.DataFrame(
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

        links = pd.DataFrame(
            [
                ("ZM", "ZW", "Kariba", 100),
                ("ZM", "NA", "Sesheke", 50),
                ("ZW", "ZA", "Regional", 100),
            ],
            columns=["from_country", "to_country", "name", "capacity_mw"],
        )

        substations = pd.DataFrame(
            [("Kariba", -16, 28), ("Sesheke", -17, 25)],
            columns=["name", "lat", "lon"],
        )

        profile = {
            "imports": list(range(1, 13)),
            "exports": list(range(12, 0, -1)),
        }

        for direct, seasonal in [(False, False), (True, False), (True, True)]:
            with self.subTest(direct=direct, seasonal=seasonal):
                n = pypsa.Network()
                n.set_snapshots(pd.date_range("2023-01-01", periods=2920, freq="3h"))
                n.snapshot_weightings.loc[:, :] = 3
                n.add("Bus", "ZM0", x=28, y=-16, country="ZM")

                add_interconnectors(
                    n,
                    countries,
                    links,
                    substations,
                    distance_crs="EPSG:20935",
                    direct_only=direct,
                    capacity_overrides_mw={"Sesheke": 40} if direct else None,
                    monthly_trade_profile=profile if seasonal else None,
                )

                self.assertEqual(len(n.links), 2 if direct else 3)
                self.assertEqual("ZA" in n.buses.index, not direct)
                self.assertEqual(n.links.at["Sesheke", "p_nom"], 40 if direct else 50)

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

                self.assertAlmostEqual(monthly.imports.sum(), 30)
                self.assertAlmostEqual(monthly.exports.sum(), 120)

                if seasonal:
                    for direction in profile:
                        expected = np.asarray(profile[direction], dtype=float)
                        expected /= expected.sum()
                        np.testing.assert_allclose(
                            monthly[direction] / monthly[direction].sum(),
                            expected,
                        )


if __name__ == "__main__":
    unittest.main()
