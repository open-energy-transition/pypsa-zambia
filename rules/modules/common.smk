# SPDX-FileCopyrightText: PyPSA-Earth and PyPSA-Eur Authors
# SPDX-License-Identifier: AGPL-3.0-or-later

from pathlib import Path

import yaml


def module_config(module: str) -> dict:
    """Load the selected module's native configuration file."""
    return yaml.safe_load(Path(config["modules"][module]["config_path"]).read_text())
