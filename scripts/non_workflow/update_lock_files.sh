#!/usr/bin/env bash
# SPDX-FileCopyrightText: PyPSA-Earth and PyPSA-Eur Authors
#
# SPDX-License-Identifier: AGPL-3.0-or-later

set -euo pipefail

cd "$(dirname "$0")/../.."

{
    printf '# SPDX-FileCopyrightText: PyPSA-Earth and PyPSA-Eur Authors\n#\n# SPDX-License-Identifier: AGPL-3.0-or-later\n\n'
    printf '# Generated from pixi.toml by `pixi run -e lock update-lock-files`. Do not edit.\n\n'
    printf "%s\n" "$(pixi workspace export conda-environment -e default -n pypsa-earth)"
} > envs/environment.yaml

conda-lock -f envs/environment.yaml \
    -p linux-64 -p osx-64 -p win-64 -p osx-arm64 \
    -k env --filename-template "envs/{platform}.lock"

for file in envs/*.lock.yml; do
    yaml="${file%.yml}.yaml"
    {
        printf '# SPDX-FileCopyrightText: PyPSA-Earth and PyPSA-Eur Authors\n#\n# SPDX-License-Identifier: CC0-1.0\n\n'
        cat "$file"
    } | awk '{ sub(/ --hash=sha256:[0-9a-f]+$/, "") } NR == 7 { print; print "name: pypsa-earth"; next } 1' > "$yaml"
    rm "$file"
    grep -q '^name: pypsa-earth$' "$yaml"
done
