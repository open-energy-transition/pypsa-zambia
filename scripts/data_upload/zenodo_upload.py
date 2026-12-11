# -*- coding: utf-8 -*-
# SPDX-FileCopyrightText:  PyPSA-Earth and PyPSA-Eur Authors
#
# SPDX-License-Identifier: AGPL-3.0-or-later
"""
Upload datasets and update metadata on Zenodo.

Supports both Zenodo Sandbox (default) and production. Dataset uploads
must be explicitly requested, while metadata will be updated by default.
Records are to be published manually through the Zenodo web interface.

Setup
-----
1. Generate an API token under My Account > Applications with the required
   permissions. See https://developers.zenodo.org/#authentication.

2. Store the tokens in `scripts/data_upload/.zenodo.ini`:

   [sandbox]
   access_token = your-sandbox-token

   [production]
   access_token = your-production-token

   Alternatively, export the corresponding environment variable:

   export SANDBOX_ACCESS_TOKEN="your-sandbox-token"
   export ZENODO_ACCESS_TOKEN="your-production-token"

3. Prepare a YAML configuration file following the provided example.

Usage
-----
# Update metadata on Zenodo Sandbox (default)
python scripts/data_upload/zenodo_upload.py scripts/data_upload/config.upload.cutout-era5-tutorial.yaml

# Create a new record and upload the dataset to production Zenodo
python scripts/data_upload/zenodo_upload.py scripts/data_upload/config.upload.cutout-era5-tutorial.yaml --production --upload

# Upload changed files as a new version of an existing record
python scripts/data_upload/zenodo_upload.py scripts/data_upload/config.upload.cutout-era5-tutorial.yaml --new-version

# Move a dataset from Zenodo Sandbox to production: the files are taken from
# Sandbox record 573462, the metadata from the config
python scripts/data_upload/zenodo_upload.py scripts/data_upload/config.upload.{dataset}.yaml --production --upload --from-sandbox 573462

Notes
-----
- Sandbox and production require separate API tokens.
- Do not add quotes around token values in `.zenodo.ini`.
- Keep `.zenodo.ini` excluded from version control.
- Use `--upload` only when creating a new record, and `--new-version` to
  upload new files to an existing record.
- Existing records are identified by their IDs in the YAML configuration.
  After `--upload` or `--new-version`, copy the printed record ID into it.
- The files listed under `files:` are relative to the repository root.
- Metadata shared by all datasets (creators, licence, keywords, ...) comes
  from `config.upload.defaults.yaml`. A dataset config only needs the fields
  that differ, at least a `title`.
- With `--from-sandbox`, the files are taken from the given Sandbox record
  and `files:` is ignored. Find the Sandbox records still used in the
  repository with `git grep "sandbox.zenodo.org/records"`.
"""

import argparse
import configparser
import datetime
import hashlib
import os
import shutil
import tempfile
from pathlib import Path

import requests
import yaml

# Paths are relative to the repository root, so the script works from any folder
REPO_ROOT = Path(__file__).resolve().parents[2]
TOKEN_FL = REPO_ROOT / "scripts/data_upload/.zenodo.ini"
DEFAULTS_FL = REPO_ROOT / "scripts/data_upload/config.upload.defaults.yaml"

# It is convenient to pass parameters through the command line
parser = argparse.ArgumentParser()
parser.add_argument("config", type=Path)
parser.add_argument("--production", action="store_true")
parser.add_argument("--upload", action="store_true")
parser.add_argument("--new-version", action="store_true")
parser.add_argument(
    "--from-sandbox",
    metavar="SANDBOX_ID",
    help="take the files from this Zenodo Sandbox record instead of 'files:'",
)

args = parser.parse_args()

environment = "production" if args.production else "sandbox"
token_env = "ZENODO_ACCESS_TOKEN" if args.production else "SANDBOX_ACCESS_TOKEN"

# Zenodo token can be put into a configuration file
# or defined in the terminal as an environment variable
credentials = configparser.ConfigParser()
credentials.read(TOKEN_FL)

token = credentials.get(environment, "access_token", fallback=None)
token = token or os.getenv(token_env)

if not token:
    raise RuntimeError(
        f"Zenodo {environment} access token is not configured. "
        f"Provide it in {TOKEN_FL} or export {token_env}."
    )

base_url = (
    "https://zenodo.org/api" if args.production else "https://sandbox.zenodo.org/api"
)

headers = {"Authorization": f"Bearer {token}"}

with args.config.open() as f:
    config = yaml.safe_load(f)

# Fill in the metadata shared by all datasets. Fields set in the dataset
# config replace the defaults; all of them can be edited later on the site.
with DEFAULTS_FL.open() as f:
    defaults = yaml.safe_load(f)

config["metadata"] = {**defaults["metadata"], **config.get("metadata", {})}
config["metadata"].setdefault("publication_date", str(datetime.date.today()))
config["access"] = config.get("access", defaults["access"])

record_id = config.get("zenodo", {}).get(f"{environment}_record_id")

if not record_id and not args.upload:
    parser.error("No record ID provided. Use --upload to create a new record.")
if record_id and args.upload:
    parser.error(
        "--upload is only supported for new records. "
        "Use --new-version to upload new files to an existing record."
    )
if args.new_version and not record_id:
    parser.error("--new-version needs the ID of an existing record in the config.")

# The example config contains placeholder names which must not reach production
if args.production and "Surname" in str(config["metadata"]):
    parser.error("Replace the placeholder creators in the metadata first.")

if args.from_sandbox and not (args.upload or args.new_version):
    parser.error("--from-sandbox needs --upload or --new-version.")

# Files to upload, listed relative to the repository root
file_paths = [REPO_ROOT / file for file in config.get("files", [])]

# Or files copied from a Zenodo Sandbox record, to move it to production.
# They are downloaded to a temporary folder and then uploaded as usual.
if args.from_sandbox:
    sandbox_url = f"https://sandbox.zenodo.org/api/records/{args.from_sandbox}"
    response = requests.get(f"{sandbox_url}/files", timeout=60)
    response.raise_for_status()

    download_dir = Path(tempfile.mkdtemp())
    file_paths = []
    for sandbox_file in response.json()["entries"]:
        file_path = download_dir / sandbox_file["key"]
        # Download in chunks, so that large files do not fill the memory
        with requests.get(
            sandbox_file["links"]["content"], stream=True, timeout=600
        ) as response:
            response.raise_for_status()
            with file_path.open("wb") as f:
                for chunk in response.iter_content(1024 * 1024):
                    f.write(chunk)
        file_paths.append(file_path)
        print(f"Downloaded from Sandbox: {file_path.name}")

if args.upload or args.new_version:
    if not file_paths:
        parser.error("No files listed under 'files:' in the config.")
    for file_path in file_paths:
        assert file_path.is_file(), f"File not found: {file_path}"


# Existing and new uploads should be handled differently
# A record has been still published
if record_id and args.new_version:
    # A new version starts as a draft with a new record ID
    response = requests.post(
        f"{base_url}/records/{record_id}/versions",
        headers=headers,
        timeout=60,
    )
    response.raise_for_status()
    zenodo_draft = response.json()
    record_id = zenodo_draft["id"]

    print(f"Created new version draft: {record_id}")
    print(f'Update the config with: {environment}_record_id: "{record_id}"')

elif record_id:
    response = requests.get(
        f"{base_url}/records/{record_id}/draft",
        headers=headers,
        timeout=60,
    )

    if response.status_code == 404:
        # Open a published record for editing
        response = requests.get(
            f"{base_url}/records/{record_id}",
            headers=headers,
            timeout=60,
        )
        response.raise_for_status()

        response = requests.post(
            response.json()["links"]["draft"],
            headers=headers,
            timeout=60,
        )

    response.raise_for_status()
    zenodo_draft = response.json()

if record_id:
    response = requests.put(
        zenodo_draft["links"]["self"],
        headers=headers,
        json={
            "metadata": config["metadata"],
            "access": config["access"],
            # Keep the DOI and file settings, which PUT would otherwise reset
            "pids": zenodo_draft.get("pids", {}),
            "files": {"enabled": zenodo_draft["files"]["enabled"]},
        },
        timeout=60,
    )
    response.raise_for_status()

    print(f"Updated metadata: {record_id}")

else:
    response = requests.post(
        f"{base_url}/records",
        headers=headers,
        json={
            "metadata": config["metadata"],
            "access": config["access"],
            "files": {"enabled": True},
        },
        timeout=60,
    )

    response.raise_for_status()

    record_id = response.json()["id"]

    print(f"Created draft: {record_id}")
    print(f'Add to the config: {environment}_record_id: "{record_id}"')

if args.upload or args.new_version:
    for file_path in file_paths:
        response = requests.post(
            f"{base_url}/records/{record_id}/draft/files",
            headers=headers,
            json=[{"key": file_path.name}],
            timeout=60,
        )
        response.raise_for_status()

        file_info = response.json()["entries"][0]

        with file_path.open("rb") as f:
            response = requests.put(
                file_info["links"]["content"],
                headers={
                    **headers,
                    "Content-Type": "application/octet-stream",
                },
                data=f,
                timeout=3600,
            )
            response.raise_for_status()

        response = requests.post(
            file_info["links"]["commit"],
            headers=headers,
            timeout=120,
        )
        response.raise_for_status()

        # Compare checksums to make sure the file arrived intact
        md5 = hashlib.md5()
        with file_path.open("rb") as f:
            for chunk in iter(lambda: f.read(1024 * 1024), b""):
                md5.update(chunk)
        if response.json()["checksum"] != f"md5:{md5.hexdigest()}":
            raise RuntimeError(f"Checksum mismatch, upload of {file_path} is broken")

        # URL format used in data/versions.csv
        host = base_url.removeprefix("https://").removesuffix("/api")
        print(f"Uploaded: {host}/records/{record_id}/files/{file_path.name}")

print(f"Draft URL: {base_url.removesuffix('/api')}/uploads/{record_id}")

if args.from_sandbox:
    shutil.rmtree(download_dir)
    host = base_url.removeprefix("https://").removesuffix("/api")
    print("After publishing, replace in the repository:")
    print(f"  sandbox.zenodo.org/records/{args.from_sandbox}/")
    print(f"  with {host}/records/{record_id}/")


# # # Technically, it is possible to publish a record automatically
# # if args.publish:
# #     response = requests.post(
# #         f"{base_url}/records/{record_id}/draft/actions/publish",
# #         headers=headers,
# #         timeout=120,
# #     )
# #     response.raise_for_status()

# #     print(f"Published: {response.json()['links']['self_html']}")
# # else:
# #     print("Draft saved. Publication skipped.")
