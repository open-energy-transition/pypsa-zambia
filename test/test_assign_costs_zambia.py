# SPDX-FileCopyrightText: Open Energy Transition gGmbH
# SPDX-License-Identifier: AGPL-3.0-or-later

import pandas as pd
import pypsa
import pytest
from assign_costs import update_electricity_costs


def test_cascade_cost_assignment():
    n = pypsa.Network()

    n.add("Carrier", ["AC", "water", "hydro"])
    n.add("Bus", "grid", carrier="AC")
    n.add("Bus", ["upstream", "downstream"], carrier="water")

    n.add(
        "Store",
        "reservoir",
        bus="upstream",
        carrier="hydro",
        e_nom=1000,
        marginal_cost=0,
    )

    n.add(
        "Link",
        "turbine",
        bus0="upstream",
        bus1="grid",
        carrier="hydro",
        p_nom=100,
        efficiency=0.8,
        marginal_cost=1,
    )

    n.add(
        "Link",
        "spill",
        bus0="upstream",
        bus1="downstream",
        carrier="hydro",
        p_nom=100,
        efficiency=0.6,
        marginal_cost=0.1,
    )

    costs = pd.DataFrame(
        {
            "capital_cost": 1000.0,
            "marginal_cost": 5.0,
            "efficiency": 0.9,
            "lifetime": 40.0,
        },
        index=["hydro", "PHS", "HVAC overhead"],
    )

    update_electricity_costs(n, costs, renewable_carriers={"hydro"})

    assert n.stores.at["reservoir", "marginal_cost"] == 0
    assert n.links.at["turbine", "marginal_cost"] == pytest.approx(4.0)
    assert n.links.at["turbine", "efficiency"] == pytest.approx(0.8)
    assert n.links.at["spill", "marginal_cost"] == pytest.approx(0.1)
    assert n.links.at["spill", "efficiency"] == pytest.approx(0.6)
