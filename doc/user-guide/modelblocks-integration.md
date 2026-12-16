<!--
SPDX-FileCopyrightText: PyPSA-Earth and PyPSA-Eur Authors
SPDX-License-Identifier: CC-BY-4.0
-->

# Integrating ModelBlocks modules

[ModelBlocks](https://www.modelblocks.org/) modules provide reusable
data-processing workflows. PyPSA remains responsible for constructing and
optimizing the energy system. Use Snakemake's native module mechanism instead
of copying a module's rules or scripts into PyPSA.

## Architecture shared with PyPSA-Eur and PyPSA-Earth

This convention follows the proposed
[PyPSA-Eur region module integration](https://github.com/PyPSA/pypsa-eur/pull/2252)
and [hydropower integration](https://github.com/open-energy-transition/pypsa-eur/pull/100).
It retains their top-level `modules` configuration, separate module
configuration and rules, named `pathvars`, and release-pinned GitHub imports.
The module-config loader follows the same `module_config(module)` convention.
PyPSA-Earth uses the directory name `configs` rather than Eur's `config`.
The carrier harmonization proposed in
[PyPSA-Earth #2231](https://github.com/pypsa-meets-earth/pypsa-earth/pull/2231)
provides a common vocabulary for the hydropower interface.

Use the following layout when an integration is added:

```text
configs/modules/<module>.yaml
rules/modules/<module>.smk
scripts/modelblocks_adapters/<module>/input_adapter.py
scripts/modelblocks_adapters/<module>/output_adapter.py
```

The adapters are an explicit integration boundary, not a second implementation
of the module. Only create a file when a format or model-specific conversion
is actually needed. For example, an existing PyPSA rule can supply a module
input directly when its output satisfies the published schema.

## Integration pattern

1. Read the module's `INTERFACE.yaml`, input schemas and configuration.
   Identify the required user resources and public results. The interface
   documents the contract, including path variable names, file formats and
   units; it is not an automatic guarantee of compatibility.
2. Add the module settings under `modules` in the default and tutorial
   configurations. Keep its native settings in a separate configuration file.
   Derive shared years, CRS and other relevant model settings from PyPSA
   instead of defining them twice.
3. Add a dedicated rule file under `rules/modules/`, including it only when
   the corresponding modelling option is selected. Use `module_config()`
   to load the native configuration and Snakemake's `module` declaration to
   import the workflow. No local clone or moving branch is required.
4. Use the published `pathvars` to connect user resources and public
   results. Namespace run-specific resources, results and logs under the
   module name. Import rules with a module-specific prefix and exclude the
   module's standalone `all` rule.
5. Connect public output files to the existing downstream PyPSA rules. Add
   an output adapter only when needed. Do not reproduce internal processing
   or depend on a module's internal rule names or intermediate file paths.

## Minimal example

A hypothetical module would have a configuration entry such as:

```yaml
modules:
  example:
    config_path: configs/modules/example.yaml
    version: v1.0.0
```

In `rules/modules/example.smk`, the import would look like:

```text
MODULE_NAME = "example"
MODULE_DIR = f"resources/{RDIR}modules/{MODULE_NAME}"

module example:
    snakefile:
        github(
            "owner/module_example",
            path="workflow/Snakefile",
            tag=config["modules"][MODULE_NAME]["version"],
        )
    config:
        module_config(MODULE_NAME)
    pathvars:
        resources=f"{MODULE_DIR}/resources",
        results=f"{MODULE_DIR}/results",
        logs=f"logs/{RDIR}modules/{MODULE_NAME}",

use rule * from example exclude all as example_*
```

Replace the example repository, release and path variables with those declared
by the actual module. Add further path variables for its public inputs and
outputs, and derive any shared settings in a small module-specific config
function. A module is enabled by its modelling option, not by defining a
version alone. No generic module manager is needed.

## Updating and validating a module

Use a published release for reproducible model runs; do not track `main`.
During development, an exact published commit may be pinned temporarily to
test a feature that is not yet released. Remove the development override when
the official release becomes available. Do not maintain a local Snakefile
override in the model configuration.

When updating a module:

1. Review its release notes, `INTERFACE.yaml`, schemas and native
   configuration changes.
2. Update the version in a dedicated pull request. If the interface is
   compatible, the adapters should not require changes; otherwise adapt only
   the affected boundary.
3. Verify that the existing workflow is unchanged with the module disabled.
   Run a dry run and an actual workflow with the module enabled and compare
   relevant output data and model results against a reference.
4. Use separate run names when comparing versions. Test unpublished changes
   in the module repository before publishing a revision for integration tests.

The workflow requires Snakemake 9.19 or newer, consistent with PyPSA-Eur.
Use the module's declared rule environments (e.g. `--use-conda`) without
replacing the PyPSA environment. Additional requirements related to the
physical model belong in the corresponding module integration.
