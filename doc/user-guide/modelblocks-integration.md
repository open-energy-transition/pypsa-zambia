<!--
SPDX-FileCopyrightText: PyPSA-Earth and PyPSA-Eur Authors
SPDX-License-Identifier: CC-BY-4.0
-->

# Integrating ModelBlocks modules

[ModelBlocks](https://www.modelblocks.org/) modules provide reusable data-processing workflows. PyPSA remains responsible for constructing and optimizing the energy system. The objective is to use the same domain-specific workflow across PyPSA models by importing it through Snakemake, rather than copying and maintaining its implementation in each repository.

## Common architecture

The proposed architecture builds on the [PyPSA-Eur region module integration](https://github.com/PyPSA/pypsa-eur/pull/2252) and the [hydropower integration](https://github.com/open-energy-transition/pypsa-eur/pull/100). It follows their top-level `modules` configuration, separate module configuration files and rules, `module_config(module)` helper, named `pathvars`, and release-pinned GitHub imports. The directory name `configs` follows the Earth and Zambia convention, whereas Eur uses `config`. Harmonizing the names used at the interface, as proposed in [PyPSA-Earth #2231](https://github.com/pypsa-meets-earth/pypsa-earth/pull/2231) for hydropower, further reduces the need for model-specific conversions.

Each integration follows the same directory structure:

| Location | Responsibility |
| --- | --- |
| `config.default.yaml`, `config.tutorial.yaml` | Select the module release and its native configuration file. |
| `configs/modules/<module>.yaml` | Configure the module using its own schema. |
| `rules/modules/<module>.smk` | Import the workflow, connect its input and output paths, and declare adapter rules. |
| `scripts/modelblocks_adapters/<module>/input_adapter.py` | Prepare module inputs from existing PyPSA resources when their formats differ. |
| `scripts/modelblocks_adapters/<module>/output_adapter.py` | Translate public module outputs into the format required by PyPSA when necessary. |

Adapters are not a second implementation of a module. They translate data and model-specific representations at the integration boundary. If an existing PyPSA rule already produces or consumes data compatible with the module interface, no adapter is needed. Domain-specific processing should remain in the module repository.

## Configuration and versioning

The top-level `modules` section makes the selected external workflow and its version reproducible as part of the PyPSA model configuration. It does not duplicate the module's settings. For example, the proposed hydropower integration in PyPSA-Eur #100 contains:

```yaml
modules:
  hydropower:
    config_path: config/modules/hydropower.yaml
    version: v0.2.2
```

This is the module release used in that proposal, not a recommendation to use that release for every integration. In Earth and Zambia, the corresponding configuration file belongs under `configs/modules/`. The `config_path` is read by the common `module_config()` helper defined in `rules/modules/common.smk`. All native module parameters remain in that separate YAML file, in the format expected by the module. Shared settings such as weather years and CRS should be derived from the PyPSA configuration instead of maintained independently in two files.

Registering a module in `modules` does not activate it. The model's existing modelling options determine whether the module's rule file is included. This keeps workflow selection separate from version selection and avoids downloading unused modules. Without an integrated module, `modules` is an empty mapping and the existing model workflow is unchanged.

## Procedure for adding a module

1. Read the module's `INTERFACE.yaml`, input/output schemas and native configuration. The interface describes its public user resources and results, including the path variables, formats and units. It is a documented contract, not an automatic compatibility check.
2. Identify existing PyPSA rules that produce the required inputs or consume the published results. Reuse compatible files directly and write adapters only for conversions that are actually required. Preserve identifiers, units, spatial coverage, temporal coverage and data provenance.
3. Add the module configuration entry, native YAML file and dedicated rule file. Use `module_config()` to load the native settings; derive any shared inputs in a small module-specific config function.
4. Import the released module with Snakemake's `github()` and `module` mechanisms. Bind its declared `pathvars` to the corresponding PyPSA resources and public results. Namespace run-specific resources, results and logs by module name.
5. Import the rules with a module-specific prefix and exclude the module's standalone `all` target. PyPSA's downstream rules should request public result files rather than relying on internal module rule names or intermediate output paths. Include the module rule file only when the corresponding model option is selected.
6. Verify compatibility and document the legacy responsibilities that the module replaces, any retained fallback behaviour and the model-specific functionality that remains in PyPSA.

### Minimal implementation example

The following example illustrates the configuration and rule declarations for a hypothetical module. File names and path variables must be taken from the actual module interface.

```yaml
modules:
  example:
    config_path: configs/modules/example.yaml
    version: v1.0.0
```

In `rules/modules/example.smk`:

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

Add the module's specific input and output path variables and connect them to the host workflow. The import above uses native Snakemake functionality; no module manager, local repository clone or copied Snakefile is required.

## Updating a module

Use a published release for reproducible model runs; do not track `main`. During development, it may be necessary to test a feature that is not yet released. In that case, temporarily pin an exact published commit and remove the development override when the official release becomes available. Do not retain local Snakefile overrides in the model configuration.

When a new version is released:

1. Review the release notes, `INTERFACE.yaml`, schemas and native configuration for changes affecting the integration.
2. Update the version in a dedicated pull request. If the public interface remains compatible, the adapters should not need changes. If the contract changes, adapt only the affected boundary.
3. Use separate run names when comparing versions, so that results from different releases or configurations are not inadvertently reused.

## Validation

Verify both the imported workflow and the model that consumes it:

- Check that the existing workflow behaves as before when the module is disabled.
- Run a Snakemake dry run to verify the dependencies and an actual workflow run to validate the module's public outputs and the adapter conversions.
- Compare relevant output data, installed capacities, energy or other physical balances, and optimization results against the previous backend or an independent reference, as appropriate.
- Test the temporal and spatial configurations used by the target model and document any unsupported features explicitly.

The workflow requires Snakemake 9.19 or newer, consistent with PyPSA-Eur. Use each module's declared rule environments (e.g. `--use-conda`) without replacing the PyPSA environment. Additional requirements related to the physical model belong in the corresponding module integration.
