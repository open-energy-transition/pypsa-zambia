---
SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> and to PyPSA-Earth <https://github.com/pypsa-meets-earth/pypsa-earth>
SPDX-FileCopyrightText: Contributors to PyPSA-Zambia <https://github.com/pypsa/pypsa-zambia>
SPDX-License-Identifier: CC-BY-4.0
---

# Data Sources

PyPSA-Zambia is compiled from a variety of data sources.

## Data Versioning {#managing_data_versions}

Many of the data sources used in PyPSA-Zambia are updated regularly. To
ensure reproducibility, PyPSA-Zambia uses a versioning system for data
sources which allows users to select specific versions of the data
sources to use in their models.
<!-- Next to the versioning and if the license allows, most datasets are also mirrored to a public file storage
for the repository under `https://data.pypsa.org`. -->

**Note**

For users, selection and control over which data sources to use is
managed through the configuration file. See [data](../user-guide/configuration/#data) for details. In most cases you just wanna stick with the
latest archive version. Reproducibility is given even when using the
`latest` tag via the `versions.csv`, which is version controlled.

### Understanding `versions.csv`

The file `data/versions.csv` is the central registry for all data
sources and their versions. Each row defines a specific version of a
dataset with the following columns:

- `dataset`: The name of the dataset (e.g., `worldbank_urban_population`).
- `version`: The version identifier, typically following the original
    data source\'s versioning (e.g., `2025-08-14`).
- `source`: The source type - `primary` (original data source),
    `archive` (mirrored copy on `data.pypsa.org` or PyPSA-meets-Earth [gdrive](https://drive.google.com/drive/folders/1jJvWcDTZpOUhNmge1qr-kosiK_qJTc0K) ), `build` (generated
 from other data) or `tutorial` (shortened versions of original datasets intended to be used for testing).
- `tags`: Space-separated tags like `latest`, `supported` or
    `deprecated`.
- `region`: An optional comma-separated list of ISO two-letter code, or non-standard name for the regions represented in the dataset
- `year`: An optional integer e.g. `2023` for the year of data represented in the dataset
- `added`: The date when this entry was added to the registry.
- `note`: Optional notes about the dataset or version.
- `url`: The download URL for the data.

Entries to the `versions.csv` are never deleted and if a dataset was
removed or is not available, the entry is marked as `deprecated`.

**Note**

For `primary` sources, each combination of dataset and version should
point to a specific version of that dataset with a unique URL. If the
original data source does not provide versioned URLs (i.e., the URL
always points to the latest data), the `version` is set to `unknown`. In
this case, the corresponding `archive` entries do not mirror the same
version but represent snapshots taken at specific points in time from
that primary source.

### Adding a new *version* of a dataset

If you notice that a data source has been updated and want to add the
new version to PyPSA-Zambia:

1. Add a new row to `data/versions.csv` with the same `dataset` name,
    the new `version`, `source` set to `primary`, and the `url` pointing
    to the original data source.
2. Set appropriate tags (typically `latest supported`).
3. Update the tags of the previous version (remove `latest`, keep
    `supported` if still compatible).
4. Create a pull request with your changes.
5. Of course, any potential workflow adjustments should be considered
    and implemented as well.

**Note**

If the `primary` source has `version` set to `unknown` (i.e., the URL
always points to the latest data) and a new version is available that
has not been archived yet, please open an issue on the [PyPSA-Zambia GitHub
repository](https://github.com/pypsa/pypsa-Zambia/issues) to request an
archive update.

## Adding a new dataset

To add a completely new data source to PyPSA-Zambia:

1. Add a `primary` entry to `data/versions.csv` with a new unique
   dataset name, version, and URL pointing to the original data source.
2. Implement a `retrieve` rule for your dataset in
   `rules/retrieve.smk`. Take inspiration from existing rules in the
   file.
3. Add the new data source to:
   <!-- - `data` section in the pydantic schema
      `scripts/lib/validation/config/data.py` -->
    - `data_inventory.csv` data inventory for PyPSA-Zambia
4. Create a pull request with your changes.


**Note**
Maintainers of the repository will create the corresponding `archive`
entry after reviewing your contribution.

## Publishing datasets on Zenodo

PyPSA-Zambia uses [Zenodo](https://zenodo.org/) to store open datasets and ensure their long-term availability and reproducibility. Dataset upload can be automated through a Python script.

To run this automation for the first time, you'll need to configure Zenodo API authentication. Generate a personal access token on [Zenodo](https://zenodo.org/account/settings/applications/) (and a separate one on [Zenodo Sandbox](https://sandbox.zenodo.org/account/settings/applications/) for testing) and provide it as an environment variable, which is the only place the script reads it from:

```bash
export ZENODO_ACCESS_TOKEN="your-production-token"
export SANDBOX_ACCESS_TOKEN="your-sandbox-token"
```

To keep the tokens between terminal sessions, store the same assignments (without `export`) in a `.env` file in the repository root, which is excluded from version control, and load it before running the script with `set -a; source .env; set +a`. See the docstring of `scripts/data_upload/zenodo_upload.py` for details.

### Preparing a dataset

1. Prepare the dataset files and a corresponding YAML metadata configuration `config.upload.{dataset}.yaml`. See `scripts/data_upload/configs/config.upload.cutout-era5-tutorial.yaml` for an example. List the files under `files:`, relative to the repository root.
2. Update dataset metadata in the configuration, such as description, creators, contributors, license, and related identifiers. Metadata shared by all datasets is prefilled from `scripts/data_upload/configs/config.upload.defaults.yaml`, so a dataset configuration only needs the fields that differ, at least a `title` and its authors.
3. List the people who prepared the dataset as `creators` with `type: personal`, so that individual contributions are credited. Organisations are not listed as authors: put the employer under `affiliations` of each person, and cite the data sources (for example reports of the Energy Regulation Board) under `references`. The upload script refuses configurations without personal authors. Fields set in the dataset configuration replace the defaults, and all of them can still be edited on the Zenodo site before publishing.

The uploader supports both [Zenodo Sandbox](https://sandbox.zenodo.org/) for testing and [production Zenodo](https://zenodo.org/) for permanent archiving.

### Uploading a dataset

To create a new record and upload a dataset to Zenodo Sandbox, run:

```bash
python scripts/data_upload/zenodo_upload.py scripts/data_upload/configs/config.upload.{dataset}.yaml --upload
```

For production, additionally specify `--production`:

```bash
python scripts/data_upload/zenodo_upload.py scripts/data_upload/configs/config.upload.{dataset}.yaml --production --upload
```

The script creates a draft record, uploads the files and checks that they arrived intact. It writes the ID of the new record into the YAML configuration, so running the same command again skips that dataset instead of creating a duplicate record. **Publication must be completed manually** through the Zenodo web interface after reviewing the metadata and uploaded files.

Add `--dry-run` to any command to check the configurations and see what would be done, without changing anything on Zenodo or in the configurations.

### Uploading a new version of a dataset

To upload changed files as a new version of an existing record, update the full list of files for a record and the `version` in the YAML configuration, then run:

```bash
python scripts/data_upload/zenodo_upload.py scripts/data_upload/configs/config.upload.{dataset}.yaml --new-version
```

The new version gets its own record ID, which the script writes into the configuration in place of the old one. Add a new row for it to `data/versions.csv` rather than editing the existing one.

If the upload fails, run the same command again. When the new version draft was already created, its ID is in the configuration and the script resumes that draft, uploading only the files it is missing, so leave the ID in place. When the run failed before the draft was created, the configuration still holds the published record's ID and there is nothing to clean up. The script prints which of the two happened.

### Updating dataset metadata

Metadata can be updated independently without re-uploading the dataset. To update an existing record:

1. Specify its `sandbox_record_id` or `production_record_id` in the YAML configuration.
2. Modify the metadata as required.
3. Run the script without `--upload`.

The record keeps its publication date on Zenodo, unless `publication_date` is set in the configuration. New records and new versions get the upload date.

For example, to update metadata on production Zenodo:

```bash
python scripts/data_upload/zenodo_upload.py scripts/data_upload/configs/config.upload.cutout-era5-tutorial.yaml --production
```

The changes are saved as a draft and must be published manually.

**Note**

After publishing a new dataset, update `data/versions.csv` with the corresponding Zenodo download URL. Published dataset versions should remain accessible to ensure reproducibility of existing modelling results.

### Moving datasets from Zenodo Sandbox to Zenodo

Zenodo Sandbox does not guarantee that files are kept, so datasets used by the model should be moved to production Zenodo. With `--from-sandbox`, the upload script downloads the files of a Sandbox record and uploads them as usual, while the metadata comes from the YAML configuration:

```bash
# Find the Sandbox records still used in the repository
git grep "sandbox.zenodo.org/records"

# Copy the files of Sandbox record 573462 into a new production record
python scripts/data_upload/zenodo_upload.py scripts/data_upload/configs/config.upload.{dataset}.yaml --production --upload --from-sandbox 573462

# Once that record is published and its ID is in the configuration,
# add a later Sandbox version of the same dataset as a new version
python scripts/data_upload/zenodo_upload.py scripts/data_upload/configs/config.upload.{dataset}.yaml --production --new-version --from-sandbox 582009
```

### Uploading several datasets at once

The script can accept several configuration files which can be teransfererd with a shell wildcard. `config.upload.defaults.yaml` is ignored. Given without an ID, `--from-sandbox` takes the files from each configuration's `sandbox_record_id`, so all Sandbox datasets can be moved in one go:

```bash
# Check first: lists the files that would be copied, changes nothing
python scripts/data_upload/zenodo_upload.py scripts/data_upload/configs/config.upload.*.yaml --production --upload --from-sandbox --dry-run

python scripts/data_upload/zenodo_upload.py scripts/data_upload/configs/config.upload.*.yaml --production --upload --from-sandbox
```

Put the configurations before `--from-sandbox`, as an argument directly after it is read as a Sandbox record ID. Configurations whose record is already published are skipped. A failing configuration does not stop the others unless `--stop-on-error` is given, and a summary of all configurations is printed at the end. If a file upload fails after the draft was created, the record ID is still saved in the configuration, so running the same command again resumes that draft: files already uploaded intact are kept, and only the missing or incomplete ones are uploaded.

After publishing, replace the Sandbox URLs in `data/versions.csv`, `rules/retrieve.smk` and `configs/bundle_config.yaml` as printed by the script. Before copying data from third parties (for example the PyPSA-Earth bundles), check that the licence allows it.


## Data inventory

The following table provides an overview of the data sources used in PyPSA-Zambia.
Different licenses apply to the data sources.

{{ read_csv('data_inventory.csv') }}
