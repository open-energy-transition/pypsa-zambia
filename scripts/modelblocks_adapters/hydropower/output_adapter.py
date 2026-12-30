# SPDX-FileCopyrightText: PyPSA-Earth and PyPSA-Eur Authors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Select and materialize ModelBlocks cascades in the electricity workflow."""

import logging

import networkx as nx
import numpy as np
import pandas as pd
from hydro_cascade import (
    add_hydraulic_store,
    add_hydraulic_turbine,
    add_terminal_hydraulic_spill,
    connect_hydraulic_resources,
    pop_cascade_storage_units,
)

# Scale water volume to keep optimization coefficients well conditioned.
VOLUME_UNIT_M3 = 1000.0


logger = logging.getLogger(__name__)


def select_modelblocks_plants(resources, turbines, transfers, case, carriers):
    """Select complete connected components, never isolated fragments of a cascade."""
    graph = nx.Graph()
    graph.add_nodes_from(resources.drainage_node_id.dropna())
    edges = transfers.loc[transfers.case.eq(case)]
    if case not in set(transfers.case) and not transfers.empty:
        raise ValueError(f"Unknown ModelBlocks routing case: {case}")
    graph.add_edges_from(
        edges[["upstream_node_id", "downstream_node_id"]].itertuples(
            index=False, name=None
        )
    )
    selected = []
    allowed = turbines.technology.isin(carriers)
    for nodes in nx.connected_components(graph):
        group = resources.loc[resources.drainage_node_id.isin(nodes)]
        members = turbines.loc[turbines.resource_id.isin(group.resource_id)]
        connections = edges.loc[
            edges.upstream_node_id.isin(nodes) | edges.downstream_node_id.isin(nodes)
        ]
        if connections.empty and not group.member_count.gt(1).any():
            continue
        complete = (
            len(group) > 0
            and group.parameter_complete.all()
            and members.parameter_status.eq("complete").all()
            and allowed.loc[members.index].all()
            and connections.status.eq("resolved").all()
        )
        if complete:
            selected.extend(members.powerplant_id.astype(str))
        else:
            logger.warning(
                "Keeping incomplete ModelBlocks cascade in standard hydro: %s",
                group.resource_id.tolist(),
            )
    return pd.Index(selected, dtype=str)


def modelblocks_plant_mapping(plant_ids):
    """Namespace model-inventory identifiers for the preserved network components."""
    ids = pd.Index(plant_ids, dtype=str)
    return pd.Series("modelblocks:" + ids, index=ids, dtype=str)


def select_cascade(resources, turbines, transfers, plant_ids, case):
    """Select a complete, hydraulically closed subgraph of the module output."""
    turbines = turbines.set_index("powerplant_id")
    selected = turbines.loc[list(plant_ids)]
    resources = resources.set_index("resource_id").loc[selected.resource_id.unique()]
    members = turbines.loc[turbines.resource_id.isin(resources.index)]
    if set(members.index) != set(selected.index):
        raise ValueError("A shared hydraulic resource must include all its turbines")
    if (
        not resources.parameter_complete.all()
        or not selected.parameter_status.eq("complete").all()
    ):
        raise ValueError("Incomplete hydraulic resources or turbines")
    nodes = set(resources.drainage_node_id)
    edges = transfers.loc[
        transfers.case.eq(case)
        & (
            transfers.upstream_node_id.isin(nodes)
            | transfers.downstream_node_id.isin(nodes)
        )
    ]
    if (
        not edges.status.eq("resolved").all()
        or not edges.upstream_resource_id.isin(resources.index).all()
        or not edges.downstream_resource_id.isin(resources.index).all()
    ):
        raise ValueError("Selected hydraulic resources must form a closed subgraph")
    return resources, selected, edges


def align_water_inputs(n, inflow, case, columns):
    """Map native interval volumes to rates on a regular chronological grid."""
    seconds = inflow.attrs["timestep_seconds"]
    interval = pd.Timedelta(seconds=seconds)
    hours = seconds / 3600
    snapshots = n.snapshots
    step = pd.Timedelta(hours=float(n.snapshot_weightings.stores.iloc[0]))
    if (
        not (snapshots[1:] - snapshots[:-1] == step).all()
        or interval % step != pd.Timedelta(0)
        or not snapshots.floor(step).equals(snapshots)
        or not np.allclose(
            n.snapshot_weightings[["stores", "generators"]], step.total_seconds() / 3600
        )
    ):
        raise ValueError(
            "Prototype requires regular chronological snapshots dividing the native inflow interval"
        )
    selected = inflow.loc[case, :, :].loc[:, columns]
    local = selected.xs("local_inflow_m3", level="quantity")
    delivery = selected.xs("delivery_fraction", level="quantity")
    index = snapshots.floor(interval)
    local = local.reindex(index) / (hours * VOLUME_UNIT_M3)
    delivery = delivery.reindex(index)
    local.index = delivery.index = snapshots
    if local.isna().any().any() or delivery.isna().any().any():
        missing = local.isna().any(axis=1) | delivery.isna().any(axis=1)
        raise ValueError(
            f"Missing ModelBlocks inflow or delivery fractions for {case} "
            f"at {missing.index[missing][0]}. Select a complete hydrological "
            "period or provide the required preceding discharge data."
        )
    return local, delivery


def materialize_modelblocks_cascade(
    n,
    resources,
    turbines,
    transfers,
    inflow,
    plant_mapping,
    case,
    multiplier=1.0,
    cyclic_delay=False,
):
    """Replace preserved StorageUnits with one water store per resource.

    Supports fixed existing capacities on chronological snapshots.
    It inherits reservoir cyclicity from the existing StorageUnits, while
    transfer cyclicity is an explicit choice. Noncyclic transfers start with
    no water in transit; observed pre-horizon releases are not yet supported.
    No missing inputs are imputed.
    """
    topology_ids = {
        frame.attrs.get("topology_id")
        for frame in (resources, turbines, transfers, inflow)
    }
    if len(topology_ids - {None}) > 1:
        raise ValueError("Cascade tables come from different hydrological topologies")
    storage = n.storage_units
    marked = storage.plant_id.fillna("").astype(str).ne("")
    static = storage.loc[marked].set_index("plant_id", drop=False)
    mapping = pd.Series(plant_mapping, dtype=str)
    mapping.index = mapping.index.astype(str)
    if not mapping.is_unique or set(mapping) != set(static.index):
        raise ValueError(
            "Module plant mapping must match the preserved cascade StorageUnits"
        )
    resources, turbines, edges = select_cascade(
        resources, turbines, transfers, mapping.index, case
    )
    local, delivery = align_water_inputs(
        n, inflow, case, resources.local_inflow_column.tolist()
    )
    plants = static.loc[mapping.loc[turbines.index]].copy()
    plants.index = turbines.index
    if not np.allclose(plants.p_nom, turbines.output_capacity_mw):
        raise ValueError("Module and network turbine capacities differ")
    if plants.get("spill_cost", pd.Series(0, index=plants.index)).fillna(0).ne(0).any():
        raise ValueError(
            "Nonzero spill costs require explicit conversion to water-volume units"
        )
    if plants.p_nom_extendable.any():
        raise ValueError("Prototype requires fixed turbine capacities")
    if any(
        group.cyclic_state_of_charge.nunique() != 1
        for _, group in plants.groupby(turbines.resource_id)
    ):
        raise ValueError(
            "Shared resources must have consistent storage boundary conditions"
        )

    initial = plants.state_of_charge_initial.where(~plants.cyclic_state_of_charge, 0.0)
    if (initial.ne(0) & turbines.resource_id.map(resources.member_count).gt(1)).any():
        raise ValueError("Shared resources require an explicit common initial volume")
    # Existing single-reservoir StorageUnits hold hydraulic energy (MWh).
    # Divide by gross hydraulic energy per scaled volume, not electrical output.
    initial_volume = (
        (
            initial
            * turbines.turbine_efficiency
            / (turbines.electric_mwh_per_m3 * VOLUME_UNIT_M3)
        )
        .groupby(turbines.resource_id)
        .sum()
        .reindex(resources.index)
    )
    if (initial_volume > resources.usable_volume_m3 / VOLUME_UNIT_M3).any():
        raise ValueError("Initial storage exceeds the usable hydraulic volume")
    if multiplier != 1 and inflow.attrs.get("bias_correction", "none") != "none":
        raise ValueError(
            "Do not apply a second correction to already corrected module inflows"
        )

    pop_cascade_storage_units(n)
    names = {}
    for resource_id, group in turbines.groupby("resource_id"):
        members = plants.loc[group.index]
        # Storage asset availability spans the existing member lifetimes.
        build_year = int(members.build_year.min())
        lifetime = float((members.build_year + members.lifetime).max() - build_year)
        resource = resources.loc[resource_id]
        water_bus, store = add_hydraulic_store(
            n,
            resource_id,
            resource.usable_volume_m3 / VOLUME_UNIT_M3,
            bool(members.cyclic_state_of_charge.iloc[0]),
            build_year,
            lifetime,
        )
        n.buses.at[water_bus, "unit"] = "1000 m3/h"
        n.stores.at[store, "e_initial"] = initial_volume.loc[resource_id]
        rate = local[str(resource.local_inflow_column)] * multiplier
        p_nom = max(float(rate.max()), 1.0)
        n.add(
            "Generator",
            f"{resource_id} inflow",
            bus=water_bus,
            carrier="water",
            p_nom=p_nom,
            p_min_pu=rate / p_nom,
            p_max_pu=rate / p_nom,
            build_year=build_year,
            lifetime=lifetime,
        )
        turbine_names = []
        for pid, row in group.iterrows():
            plant = members.loc[pid]
            turbine_names.append(
                add_hydraulic_turbine(
                    n,
                    plant.plant_id,
                    water_bus,
                    plant.bus,
                    plant.p_nom,
                    row.electric_mwh_per_m3 * VOLUME_UNIT_M3,
                    plant.capital_cost,
                    plant.marginal_cost,
                    int(plant.build_year),
                    float(plant.lifetime),
                    carrier=plant.carrier,
                )
            )
        names[resource_id] = turbine_names
        if resource_id not in set(edges.upstream_resource_id):
            add_terminal_hydraulic_spill(
                n, resource_id, build_year=build_year, lifetime=lifetime
            )

    for edge in edges.itertuples():
        connect_hydraulic_resources(
            n,
            edge.upstream_resource_id,
            edge.downstream_resource_id,
            names[edge.upstream_resource_id],
            edge.lag_hours,
            cyclic_delay=cyclic_delay,
            delivery_fraction=delivery[str(edge.delivery_fraction_column)],
        )
    return names
