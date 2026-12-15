<!--
SPDX-FileCopyrightText: PyPSA-Earth and PyPSA-Eur Authors
SPDX-License-Identifier: CC-BY-4.0
-->

# Integrating ModelBlocks modules

ModelBlocks modules provide reusable data-processing workflows. PyPSA remains
responsible for constructing and optimizing the energy system. Integrate a
module using Snakemake's native module mechanism rather than copying its rules
or scripts into PyPSA.

## Integration pattern

1. Read the module's `INTERFACE.yaml`, input schemas and configuration. Identify
   the required user resources and public results. Reuse an existing PyPSA
   producer whenever its output already satisfies the interface.
2. Add an input adapter rule only where necessary. Convert existing PyPSA
   resources to the module's expected schema, preserving identifiers, units,
   spatial and temporal coverage, and the provenance of any assumptions.
3. Put the module declaration and adapter rules in a dedicated rules file,
   included only when the corresponding backend is enabled.
4. Import the module using `module` and `use rule * from ... as ..._*`.
   Redirect its inputs, public results, intermediate resources and logs using
   `pathvars`. Keep the module configuration in its native format.
5. Connect its public result files to existing downstream PyPSA rules. Add
   an output adapter only if the existing consumer cannot read these results.
   Do not reproduce the module's internal processing or depend on its internal
   rule names or intermediate file paths.

For example, the hydropower integration uses
`rules/modules/hydropower.smk` and the adapters in
`scripts/modelblocks_adapters/hydropower/`:

- `input_adapter.py` prepares the module's user resources from existing PyPSA data.
- `output_adapter.py` translates physical water resources into PyPSA components
  after electrical clustering; it does not recompute hydrology.

Use the same directory convention (`scripts/modelblocks_adapters/<module>/`)
for future modules. Only add an adapter when a conversion is actually needed.

## Module source and version

Follow the module layout proposed for
[PyPSA-Eur](https://github.com/open-energy-transition/pypsa-eur/pull/100)
and its [region module integration](https://github.com/PyPSA/pypsa-eur/pull/2252):
a top-level `modules` section selects the version and configuration file,
`configs/modules/<module>.yaml` holds the native configuration, and
`rules/modules/<module>.smk` imports the module. Use a published release
version, or an exact commit in the module repository or its fork during
development.

```yaml
modules:
  hydropower:
    config_path: configs/modules/hydropower.yaml
    version: null
    repository: open-energy-transition/module_hydropower
    commit: ca2a619aaf71ed9ee22bd5d606240cab47a55ab3
    scenario: historical
renewable:
  hydro:
    cascading:
      enable: true
      backend: modelblocks
```

Set exactly one of `version` or `commit`. The module declaration uses
`github(..., tag=version, commit=commit)` with the selected reference.
No clone is required. The selected native scenario receives the years
and CRS from the PyPSA configuration, while the hydrological settings
remain in the native module configuration file. Use the same convention
for future modules rather than introducing a generic manager prematurely.

Do not track a moving branch for production runs. The selected module version
and configuration are part of the model's reproducible inputs. Use separate
run names when comparing versions. Test unpublished changes in the module
repository before publishing a commit for integration testing.

The repository and commit overrides are temporary development settings.
Once the official hydropower module releases the cascade interface, remove
both overrides from the configuration and module declaration and pin the
official release using version only. The legacy backend remains the default.

## Updating a module

Update the pinned version in a dedicated pull request. Review the release notes,
`INTERFACE.yaml`, schemas and configuration changes. If the public interface
remains compatible, the adapters should not need changes. If the contract
changes, adapt only the affected boundary. The interface declaration documents
the contract; it does not automatically guarantee compatibility.

Validate a new integration or version with a dry run, an actual workflow run
and a comparison of the relevant output data and model results. Check that
the existing backend still works when the module is disabled. Use the
module's declared software environments for its rules (for example
`--use-conda`) without replacing the PyPSA environment.

For a new module, follow the same pattern with its own inputs and outputs.
Avoid introducing a generic module manager unless several integrations
demonstrate a concrete need for one.
