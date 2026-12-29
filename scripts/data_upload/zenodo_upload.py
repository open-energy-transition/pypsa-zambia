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

2. Provide the tokens as environment variables. The script reads them only
   from the environment, so they never have to be written into the code or
   the configs. Sandbox and production need separate tokens:

   export SANDBOX_ACCESS_TOKEN="your-sandbox-token"
   export ZENODO_ACCESS_TOKEN="your-production-token"

   To keep them between terminal sessions, put the same lines (without
   `export`) into a `.env` file in the repository root, which git ignores:

   SANDBOX_ACCESS_TOKEN=your-sandbox-token
   ZENODO_ACCESS_TOKEN=your-production-token

   and load it into the terminal before running the script:

   set -a; source .env; set +a

3. Prepare a YAML configuration file following the provided example.

Usage
-----
# Update metadata on Zenodo Sandbox (default)
python scripts/data_upload/zenodo_upload.py scripts/data_upload/configs/config.upload.cutout-era5-tutorial.yaml

# Create a new record and upload the dataset to production Zenodo
python scripts/data_upload/zenodo_upload.py scripts/data_upload/configs/config.upload.cutout-era5-tutorial.yaml --production --upload

# Upload changed files as a new version of an existing record
python scripts/data_upload/zenodo_upload.py scripts/data_upload/configs/config.upload.cutout-era5-tutorial.yaml --new-version

# Move a dataset from Zenodo Sandbox to production: the files are taken from
# Sandbox record 573462, the metadata from the config
python scripts/data_upload/zenodo_upload.py scripts/data_upload/configs/config.upload.{dataset}.yaml --production --upload --from-sandbox 573462

# Move all datasets at once, each from the `sandbox_record_id` in its config.
# Check first with --dry-run, which changes nothing on Zenodo.
python scripts/data_upload/zenodo_upload.py scripts/data_upload/configs/config.upload.*.yaml --production --upload --from-sandbox --dry-run

Notes
-----
- Sandbox and production require separate API tokens.
- Never commit `.env`; it is listed in `.gitignore`.
- Use `--upload` only when creating a new record, and `--new-version` to
  upload new files to an existing record.
- Existing records are identified by their IDs in the YAML configuration.
  `--upload` and `--new-version` write the ID of the new draft into it, so
  that running the same command again never creates a duplicate record: a
  published record is skipped, and an unpublished draft left by a failed run
  gets only the files it is missing (files already uploaded intact are kept).
  This holds for `--new-version` too: its draft is resumed, not versioned
  again. If a run fails before any draft is made, the config is unchanged.
- Several configs can be given at once, for example with a shell wildcard.
  `config.upload.defaults.yaml` is ignored. A failing config does not stop
  the others unless `--stop-on-error` is given, and a summary is printed at
  the end.
- The files listed under `files:` are relative to the repository root.
- Metadata shared by all datasets (licence, keywords, ...) comes from
  `config.upload.defaults.yaml`. A dataset config only needs the fields that
  differ, at least a `title` and its authors.
- Authors (`creators`) must be the people who prepared the dataset, with
  `type: personal`; the script refuses a config without them. Organisations
  go into `affiliations`, and data sources such as ERB into `references`.
- Without a `publication_date` in the config, an existing record keeps its
  date on Zenodo, and a new record or new version gets today's date.
- With `--from-sandbox`, the files are taken from a Sandbox record and
  `files:` is ignored. Without an ID, each config's `sandbox_record_id` is
  used. Find the Sandbox records still used in the repository with
  `git grep "sandbox.zenodo.org/records"`.
"""

import argparse
import datetime
import hashlib
import os
import re
import shutil
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

import requests
import yaml
from tqdm import tqdm

# Paths are relative to the repository root, so the script works from any folder
REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULTS_FL = REPO_ROOT / "scripts/data_upload/configs/config.upload.defaults.yaml"
SANDBOX_API = "https://sandbox.zenodo.org/api"
RDM_JSON = "application/vnd.inveniordm.v1+json"

# Value of --from-sandbox when it is given without an ID
FROM_CONFIG = "config"


class ConfigError(Exception):
    """A problem with one dataset config; the other configs still run."""


def progress_bar(total, description):
    """
    Return a progress bar for a transfer of `total` bytes.

    The bar is drawn on stderr and only in a terminal, so that piped output
    and logs stay free of progress lines.
    """
    return tqdm(
        total=total,
        desc=f"  {description}",
        unit="B",
        unit_scale=True,
        unit_divisor=1024,
        mininterval=1,
        dynamic_ncols=True,
        leave=False,
        file=sys.stderr,
        disable=not sys.stderr.isatty(),
    )


class ProgressReader:
    """
    A file wrapper that advances a progress bar as requests reads from it.

    `__len__` lets requests send a Content-Length header, as it would for the
    file itself, instead of a chunked upload.
    """

    def __init__(self, file, size, bar):
        self.file, self.size, self.bar = file, size, bar

    def __len__(self):
        return self.size

    def read(self, size=-1):
        """Read from the file and advance the bar by the bytes read."""
        chunk = self.file.read(size)
        self.bar.update(len(chunk))
        return chunk


@dataclass
class Result:
    """Outcome of processing one dataset config, for the final summary."""

    config: Path
    status: str
    record_id: str | None = None
    note: str = ""


def parse_args():
    """Parse and check the command line arguments."""
    parser = argparse.ArgumentParser(
        description="Upload datasets and update metadata on Zenodo."
    )
    parser.add_argument(
        "configs",
        type=Path,
        nargs="+",
        help="one or more config.upload.*.yaml files; shell wildcards work",
    )
    parser.add_argument("--production", action="store_true")
    parser.add_argument("--upload", action="store_true")
    parser.add_argument("--new-version", action="store_true")
    parser.add_argument(
        "--from-sandbox",
        nargs="?",
        const=FROM_CONFIG,
        metavar="SANDBOX_ID",
        help="take the files from this Zenodo Sandbox record instead of "
        "'files:'; without an ID, from each config's sandbox_record_id",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="check the configs and show what would be done, without "
        "changing anything on Zenodo",
    )
    parser.add_argument(
        "--stop-on-error",
        action="store_true",
        help="stop at the first config that fails instead of continuing",
    )
    args = parser.parse_args()

    if args.upload and args.new_version:
        parser.error("Use either --upload or --new-version, not both.")
    if args.from_sandbox and not (args.upload or args.new_version):
        parser.error("--from-sandbox needs --upload or --new-version.")
    # nargs="?" would also take a config path that follows --from-sandbox
    if args.from_sandbox not in (None, FROM_CONFIG) and not args.from_sandbox.isdigit():
        parser.error(
            f"--from-sandbox expects a record ID, got '{args.from_sandbox}'. "
            "Put the configs before --from-sandbox."
        )

    # The shared defaults are not a dataset
    args.configs = [
        config for config in args.configs if config.name != DEFAULTS_FL.name
    ]
    if not args.configs:
        parser.error("No dataset configs given.")
    if args.from_sandbox not in (None, FROM_CONFIG) and len(args.configs) > 1:
        parser.error(
            "A Sandbox record ID only works with a single config. Use "
            "--from-sandbox without an ID to take each config's sandbox_record_id."
        )
    return args


def get_token(environment, required):
    """Read the Zenodo token from the environment."""
    token_env = (
        "ZENODO_ACCESS_TOKEN" if environment == "production" else "SANDBOX_ACCESS_TOKEN"
    )
    token = os.getenv(token_env)

    if not token:
        message = (
            f"{token_env} is not set. Export it, or add it to .env in the "
            "repository root and run: set -a; source .env; set +a"
        )
        if required:
            # A plain message instead of a traceback, as this is a setup step
            raise SystemExit(f"Error: {message}")
        print(f"Warning: {message}\n")
    return token


def load_config(config_path, defaults):
    """Load a dataset config and fill in the metadata shared by all datasets."""
    with config_path.open() as f:
        config = yaml.safe_load(f) or {}

    # Fields set in the dataset config replace the defaults; all of them can
    # be edited later on the site.
    config["metadata"] = {**defaults["metadata"], **config.get("metadata", {})}
    config["access"] = config.get("access", defaults["access"])
    return config


def with_publication_date(metadata, zenodo_draft=None):
    """
    Return the metadata with a publication date.

    A date set in the config is kept. Otherwise an existing record keeps the
    date it has on Zenodo, and a new record or a new version, whose draft has
    no date yet, gets today's date.
    """
    if metadata.get("publication_date"):
        return metadata
    existing = ((zenodo_draft or {}).get("metadata") or {}).get("publication_date")
    return {**metadata, "publication_date": existing or str(datetime.date.today())}


def check_creators(metadata):
    """
    Make sure the authors are the people who prepared the dataset.

    Organisations belong in `affiliations`, and data sources such as ERB in
    `references`, so that individual contributions are credited.
    """
    creators = metadata.get("creators") or []
    if not creators:
        raise ConfigError(
            "no authors; list the people who prepared the dataset under "
            "metadata.creators"
        )
    organisations = [
        creator.get("person_or_org", {}).get("name", "?")
        for creator in creators
        if creator.get("person_or_org", {}).get("type") != "personal"
    ]
    if organisations:
        raise ConfigError(
            f"authors must be people, not {', '.join(organisations)}; credit "
            "organisations under affiliations and data sources under references"
        )


def save_record_id(config_path, environment, record_id):
    """
    Write the record ID into the config, keeping its comments and layout.

    Returns whether the config was updated.
    """
    text = config_path.read_text()
    pattern = re.compile(rf"^(\s*{environment}_record_id:).*$", re.MULTILINE)
    new_text, count = pattern.subn(rf'\g<1> "{record_id}"', text)
    if count != 1:
        print(
            f"  Could not update {config_path.name}, "
            f'add {environment}_record_id: "{record_id}" by hand'
        )
        return False
    config_path.write_text(new_text)
    print(f'  Saved {environment}_record_id: "{record_id}" in {config_path.name}')
    return True


def list_sandbox_files(sandbox_id):
    """List the files of a public Zenodo Sandbox record."""
    response = requests.get(f"{SANDBOX_API}/records/{sandbox_id}/files", timeout=60)
    response.raise_for_status()
    return response.json()["entries"]


def download_sandbox_files(entries, download_dir):
    """Download Sandbox files into a folder and return their paths."""
    file_paths = []
    for sandbox_file in entries:
        file_path = download_dir / sandbox_file["key"]
        # Download in chunks, so that large files do not fill the memory
        with requests.get(
            sandbox_file["links"]["content"], stream=True, timeout=600
        ) as download:
            download.raise_for_status()
            total = int(download.headers.get("Content-Length", 0)) or None
            with file_path.open("wb") as f, progress_bar(
                total, f"Downloading {file_path.name}"
            ) as bar:
                for chunk in download.iter_content(1024 * 1024):
                    f.write(chunk)
                    bar.update(len(chunk))
        file_paths.append(file_path)
        print(f"  Downloaded from Sandbox: {file_path.name}")
    return file_paths


def open_draft(base_url, headers, record_id):
    """Return the draft of a record, opening a published record for editing."""
    response = requests.get(
        f"{base_url}/records/{record_id}/draft", headers=headers, timeout=60
    )

    if response.status_code == 404:
        # Open a published record for editing
        response = requests.get(
            f"{base_url}/records/{record_id}", headers=headers, timeout=60
        )
        response.raise_for_status()

        response = requests.post(
            response.json()["links"]["draft"], headers=headers, timeout=60
        )

    response.raise_for_status()
    return response.json()


def upload_file(base_url, headers, record_id, file_path):
    """
    Upload one file to a draft and check that it arrived intact.

    A file the draft already holds intact is not uploaded again, and one left
    incomplete by an earlier failed run is replaced, so that an interrupted
    upload can be resumed.
    """
    # The file endpoints only serve plain JSON
    headers = {"Authorization": headers["Authorization"]}
    files_url = f"{base_url}/records/{record_id}/draft/files"
    host = base_url.removeprefix("https://").removesuffix("/api")

    md5 = hashlib.md5()
    with file_path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            md5.update(chunk)
    checksum = f"md5:{md5.hexdigest()}"

    response = requests.get(files_url, headers=headers, timeout=60)
    response.raise_for_status()
    existing = {entry["key"]: entry for entry in response.json().get("entries") or []}
    entry = existing.get(file_path.name)
    if entry:
        if entry.get("status") == "completed" and entry.get("checksum") == checksum:
            print(
                f"  Already uploaded: {host}/records/{record_id}/files/{file_path.name}"
            )
            return
        response = requests.delete(
            f"{files_url}/{file_path.name}", headers=headers, timeout=60
        )
        response.raise_for_status()
        print(f"  Removed incomplete upload of {file_path.name}")

    response = requests.post(
        files_url,
        headers=headers,
        json=[{"key": file_path.name}],
        timeout=60,
    )
    response.raise_for_status()

    # The response lists every file of the draft, not only the new one
    file_info = next(
        entry for entry in response.json()["entries"] if entry["key"] == file_path.name
    )

    size = file_path.stat().st_size
    with file_path.open("rb") as f, progress_bar(
        size, f"Uploading {file_path.name}"
    ) as bar:
        response = requests.put(
            file_info["links"]["content"],
            headers={**headers, "Content-Type": "application/octet-stream"},
            data=ProgressReader(f, size, bar),
            timeout=3600,
        )
        response.raise_for_status()

    response = requests.post(file_info["links"]["commit"], headers=headers, timeout=120)
    response.raise_for_status()

    # Compare checksums to make sure the file arrived intact
    if response.json()["checksum"] != checksum:
        raise RuntimeError(f"Checksum mismatch, upload of {file_path.name} is broken")

    # URL format used in data/versions.csv
    print(f"  Uploaded: {host}/records/{record_id}/files/{file_path.name}")


def is_unpublished_draft(base_url, headers, record_id):
    """Whether a record is a draft that has never been published.

    A published record without an open draft gives 404. Any other error, such
    as a gateway timeout, is raised, so that a draft is not mistaken for a
    published record and skipped.
    """
    response = requests.get(
        f"{base_url}/records/{record_id}/draft", headers=headers, timeout=60
    )
    if response.status_code == 404:
        return False
    response.raise_for_status()
    return not response.json().get("is_published")


def process(config_path, args, environment, base_url, headers, defaults):
    """Create or update the Zenodo record of one dataset config."""
    config = load_config(config_path, defaults)
    zenodo_ids = config.get("zenodo") or {}
    record_id = zenodo_ids.get(f"{environment}_record_id")
    host = base_url.removeprefix("https://").removesuffix("/api")

    # A published record is skipped, so that a batch can be rerun. An
    # unpublished draft left by a failed run gets its missing files instead.
    resume = False
    if args.upload and record_id:
        if not is_unpublished_draft(base_url, headers, record_id):
            return Result(
                config_path,
                "skipped",
                record_id,
                f"has {environment}_record_id already; use --new-version for new files",
            )
        resume = True
    if args.new_version and not record_id:
        raise ConfigError(f"--new-version needs {environment}_record_id in the config")
    # A failed --new-version run leaves the ID of its new version draft in the
    # config. Running it again resumes that draft instead of asking Zenodo for
    # a new version of a draft, which it refuses.
    if args.new_version and is_unpublished_draft(base_url, headers, record_id):
        resume = True
    if not record_id and not args.upload:
        raise ConfigError("no record ID in the config; use --upload to create one")

    check_creators(config["metadata"])

    # The example config contains placeholder names which must not reach production
    if args.production and "Surname" in str(config["metadata"]):
        raise ConfigError("replace the placeholder creators in the metadata first")

    # Files copied from a Zenodo Sandbox record, to move it to production,
    # or listed in the config relative to the repository root
    sandbox_id = args.from_sandbox
    if sandbox_id == FROM_CONFIG:
        sandbox_id = zenodo_ids.get("sandbox_record_id")
        if not sandbox_id:
            raise ConfigError("--from-sandbox without an ID needs sandbox_record_id")

    sandbox_entries = list_sandbox_files(sandbox_id) if sandbox_id else []
    file_paths = [REPO_ROOT / file for file in config.get("files") or []]

    if args.upload or args.new_version:
        if sandbox_id and not sandbox_entries:
            raise ConfigError(f"Sandbox record {sandbox_id} has no files")
        if not sandbox_id:
            if not file_paths:
                raise ConfigError("no files listed under 'files:'")
            missing = [str(path) for path in file_paths if not path.is_file()]
            if missing:
                raise ConfigError(f"file not found: {', '.join(missing)}")

    if args.dry_run:
        if resume:
            action = f"would upload missing files to draft {record_id}"
        elif args.upload:
            action = "would create a new record"
        elif args.new_version:
            action = f"would create a new version of {record_id}"
        else:
            action = f"would update the metadata of {record_id}"
        print(f"  {action}: {config['metadata'].get('title')}")
        if sandbox_id:
            for entry in sandbox_entries:
                size = entry["size"]
                size = f"{size / 1e6:.1f} MB" if size >= 1e6 else f"{size / 1e3:.1f} kB"
                print(
                    f"  would copy from Sandbox {sandbox_id}: {entry['key']} ({size})"
                )
        elif args.upload or args.new_version:
            for path in file_paths:
                print(f"  would upload: {path.relative_to(REPO_ROOT)}")
        return Result(config_path, "dry run", record_id, action.removeprefix("would "))

    # The draft that holds the files, once there is one; it decides the advice
    # given if the run fails
    draft_id = record_id if resume else None
    download_dir = Path(tempfile.mkdtemp()) if sandbox_id else None
    try:
        if sandbox_id:
            # Downloaded to a temporary folder and then uploaded as usual
            file_paths = download_sandbox_files(sandbox_entries, download_dir)

        # Existing and new uploads should be handled differently
        if args.new_version and not resume:
            # A new version starts as a draft with a new record ID
            response = requests.post(
                f"{base_url}/records/{record_id}/versions",
                headers=headers,
                timeout=60,
            )
            response.raise_for_status()
            zenodo_draft = response.json()
            record_id = draft_id = str(zenodo_draft["id"])
            status = "new version"
            print(f"  Created new version draft: {record_id}")
            # Saved right away, so a failed file upload is not retried as a duplicate
            save_record_id(config_path, environment, record_id)
        elif record_id:
            zenodo_draft = open_draft(base_url, headers, record_id)
            status = "resumed" if resume else "updated"

        if record_id:
            response = requests.put(
                zenodo_draft["links"]["self"],
                headers=headers,
                json={
                    # A new version is a new publication, so it gets a new date
                    "metadata": with_publication_date(
                        config["metadata"],
                        None if status == "new version" else zenodo_draft,
                    ),
                    "access": config["access"],
                    # Keep the DOI and file settings, which PUT would otherwise reset
                    "pids": zenodo_draft.get("pids", {}),
                    "files": {"enabled": zenodo_draft["files"]["enabled"]},
                },
                timeout=60,
            )
            response.raise_for_status()
            print(f"  Updated metadata: {record_id}")
        else:
            response = requests.post(
                f"{base_url}/records",
                headers=headers,
                json={
                    "metadata": with_publication_date(config["metadata"]),
                    "access": config["access"],
                    "files": {"enabled": True},
                },
                timeout=60,
            )
            response.raise_for_status()
            record_id = draft_id = str(response.json()["id"])
            status = "created"
            print(f"  Created draft: {record_id}")
            # Saved right away, so a failed file upload is not retried as a duplicate
            save_record_id(config_path, environment, record_id)

        if args.upload or args.new_version:
            for file_path in file_paths:
                upload_file(base_url, headers, record_id, file_path)
    except Exception as error:
        # Report the record and, if one was made or resumed, the draft
        # holding the files, so that the advice printed fits what happened
        error.record_id = record_id
        error.draft_id = draft_id
        raise
    finally:
        if download_dir:
            shutil.rmtree(download_dir)

    note = f"{base_url.removesuffix('/api')}/uploads/{record_id}"
    print(f"  Draft URL: {note}")
    if sandbox_id:
        print("  After publishing, replace in the repository:")
        print(f"    sandbox.zenodo.org/records/{sandbox_id}/")
        print(f"    with {host}/records/{record_id}/")
    return Result(config_path, status, record_id, note)


def describe_error(error):
    """Turn an exception into a one-line message for the summary."""
    response = getattr(error, "response", None)
    if response is not None:
        return f"HTTP {response.status_code}: {response.text[:300]}"
    return str(error) or type(error).__name__


def failure_hint(args, record_id, draft_id):
    """
    Advise what to do after a failed upload, depending on how far it got.

    A draft that exists has its ID in the config, so the same command resumes
    it. Without a draft nothing needs cleaning up, and the config still points
    to the record it pointed to before.
    """
    if not (args.upload or args.new_version):
        return None
    if draft_id:
        return (
            f"Draft {draft_id} may be missing files. Its ID is in the config, so "
            "running the same command again resumes it and uploads only the "
            "missing files."
        )
    if args.new_version:
        return (
            f"No new version was created; the config still points to {record_id}. "
            "Run the same command again once the error is fixed."
        )
    return "No draft was created. Run the same command again once the error is fixed."


def print_summary(results, environment):
    """Print one line per config and how many configs ended in each state."""
    print(f"\nSummary ({environment} Zenodo)")
    width = max(len(result.config.name) for result in results)
    for result in results:
        print(
            f"  {result.config.name:<{width}}  {result.status:<11}  "
            f"{result.record_id or '-':<9}  {result.note}"
        )
    counts = {}
    for result in results:
        counts[result.status] = counts.get(result.status, 0) + 1
    print("  " + ", ".join(f"{count} {status}" for status, count in counts.items()))


def main():
    """Process each config given on the command line and print a summary."""
    args = parse_args()
    environment = "production" if args.production else "sandbox"
    base_url = "https://zenodo.org/api" if args.production else SANDBOX_API

    token = get_token(environment, required=not args.dry_run)
    # Zenodo answers record requests in its legacy format (for example with
    # `files` as a list) unless the InvenioRDM format is asked for explicitly
    headers = {"Authorization": f"Bearer {token}", "Accept": RDM_JSON}

    with DEFAULTS_FL.open() as f:
        defaults = yaml.safe_load(f)

    if args.dry_run:
        print("Dry run: nothing is changed on Zenodo or in the configs.\n")

    results = []
    for config_path in args.configs:
        print(f"== {config_path.name}")
        try:
            result = process(
                config_path, args, environment, base_url, headers, defaults
            )
        except (
            ConfigError,
            requests.RequestException,
            yaml.YAMLError,
            RuntimeError,
            OSError,
            KeyError,
            TypeError,
            ValueError,
        ) as error:
            record_id = getattr(error, "record_id", None)
            result = Result(config_path, "FAILED", record_id, describe_error(error))
            print(f"  Error: {result.note}")
            hint = failure_hint(args, record_id, getattr(error, "draft_id", None))
            if hint:
                print(f"  {hint}")
        results.append(result)
        if result.status == "FAILED" and args.stop_on_error:
            break

    print_summary(results, environment)
    if any(result.status == "FAILED" for result in results):
        sys.exit(1)


if __name__ == "__main__":
    main()
