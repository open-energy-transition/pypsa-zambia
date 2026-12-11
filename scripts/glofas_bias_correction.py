# SPDX-FileCopyrightText: PyPSA-Earth and PyPSA-Eur Authors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Optional discharge bias correction using external calibration factors."""

import logging

import numpy as np
import pandas as pd
from hydro_cascade import _parse_qualified_project_ids

logger = logging.getLogger(__name__)


def load_correction_factors(path):
    """Load country-independent annual and monthly correction factors."""
    factors = pd.read_csv(path, dtype=str, keep_default_na=False)

    keys = ["country", "target_id", "discharge_type", "month"]
    required = set(keys + ["factor"])

    missing = required.difference(factors.columns)
    if missing:
        raise ValueError(f"Missing correction factor columns: {sorted(missing)}")

    for column in ["country", "target_id", "discharge_type"]:
        factors[column] = factors[column].str.strip()

    factors["country"] = factors.country.str.upper()
    factors["month"] = pd.to_numeric(factors.month, errors="raise")
    factors["factor"] = pd.to_numeric(factors.factor, errors="raise")

    if not factors.country.str.fullmatch(r"[A-Z]{2}").all():
        raise ValueError("Correction factors require ISO2 country codes.")

    if factors.target_id.eq("").any():
        raise ValueError("Empty correction target identifier.")

    if not factors.discharge_type.isin(["routed", "local"]).all():
        raise ValueError("Discharge type must be routed or local.")

    if not factors.month.isin(range(13)).all():
        raise ValueError("Correction month must be between 0 and 12.")

    if not np.isfinite(factors.factor).all() or (factors.factor <= 0).any():
        raise ValueError("Correction factors must be positive and finite.")

    if factors.duplicated(keys).any():
        raise ValueError("Duplicate discharge correction factors.")

    return factors


def apply_discharge_bias_correction(
    discharge,
    powerplants,
    config=None,
    discharge_type="routed",
):
    """Apply annual or monthly factors without modifying the input data."""
    config = config or {}
    method = config.get("method", "none")

    if method == "none":
        return discharge

    if method not in {"annual_scaling", "monthly_scaling"}:
        raise ValueError(f"Unknown bias correction method: {method}")

    on_missing = config.get("on_missing", "uncorrected")

    if on_missing not in {"uncorrected", "raise", "fallback"}:
        raise ValueError(f"Unknown missing-factor policy: {on_missing}")

    fallback_factor = config.get("fallback_factor", 1.0)

    if on_missing == "fallback":
        fallback_factor = float(fallback_factor)
        if not np.isfinite(fallback_factor) or fallback_factor <= 0:
            raise ValueError("Fallback factor must be positive and finite.")

    if discharge_type not in {"routed", "local"}:
        raise ValueError(f"Unknown discharge type: {discharge_type}")

    if not config.get("factors_file"):
        raise ValueError("Bias correction requires a factors_file.")

    if not isinstance(discharge.index, pd.DatetimeIndex):
        raise ValueError("Bias correction requires datetime-indexed discharge.")

    factors = load_correction_factors(config["factors_file"])
    months = [0] if method == "annual_scaling" else list(range(1, 13))

    factors = factors.loc[
        factors.discharge_type.eq(discharge_type) & factors.month.isin(months)
    ]

    groups = {
        key: group.set_index("month").factor
        for key, group in factors.groupby(["country", "target_id"])
    }

    corrected = discharge.astype(float).copy()
    used_targets = set()
    missing_targets = []

    for plant in discharge.columns:
        row = powerplants.loc[plant]
        country = str(row["country"]).strip().upper()

        identifiers = _parse_qualified_project_ids(row.get("projectid"))

        explicit_id = row.get("plant_id")
        if pd.notna(explicit_id) and str(explicit_id).strip():
            identifiers.add(str(explicit_id).strip())

        resource_id = row.get("hydraulic_resource_id")
        resource_key = None

        if pd.notna(resource_id) and str(resource_id).strip():
            resource_key = f"resource:{str(resource_id).strip()}"
            identifiers.add(resource_key)

        targets = {
            (country, identifier)
            for identifier in identifiers
            if (country, identifier) in groups
        }

        if not targets:
            missing_targets.append(plant)
            if on_missing == "fallback":
                corrected[plant] *= fallback_factor
            continue

        if len(targets) != 1:
            raise ValueError(f"Multiple correction targets for plant {plant}.")

        target = targets.pop()

        if resource_key and target[1] != resource_key:
            raise ValueError(
                f"Shared hydraulic resource {resource_key} requires "
                "resource-level correction factors."
            )

        if target in used_targets and not resource_key:
            raise ValueError(f"Ambiguous correction target: {target}")

        used_targets.add(target)

        values = groups[target]

        if set(values.index) != set(months):
            raise ValueError(f"Incomplete correction factors for {target}.")

        if method == "annual_scaling":
            corrected[plant] *= values.loc[0]
        else:
            corrected[plant] *= discharge.index.month.map(values).to_numpy()

    if missing_targets:
        message = (
            f"No {discharge_type} correction factors for plants: " f"{missing_targets}"
        )

        if on_missing == "raise":
            raise ValueError(message)

        logger.info(message)

    logger.info(
        "Applied %s to %d distinct %s correction targets.",
        method,
        len(used_targets),
        discharge_type,
    )

    return corrected


def validate_bias_correction_multiplier(config, multiplier):
    """Prevent simultaneous statistical and uniform discharge calibration."""
    if (config or {}).get("method", "none") != "none" and multiplier != 1.0:
        raise ValueError("GloFAS bias correction requires hydro.multiplier = 1.0.")
