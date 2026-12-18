<!--
SPDX-FileCopyrightText:  PyPSA-Earth and PyPSA-Eur Authors

SPDX-License-Identifier: CC-BY-4.0
-->

## Ecosystem
1. PyPSA-Zambia model
2. Google drive for local storage
3. Zenodo data repository
4. PyPSA-Zambia-Status validation workflow
5. Zambia-Data repository keeping data parsers

## Merging upstream

PyPSA-Zambia project is maintained as a soft-fork which means that it's kept in sync with PyPSA-Earth upstream while tailoring development according to the regional needs.

### Best practices

<!-- - [best practices](https://github.com/open-energy-transition/pypsa-zambia/pull/107#issuecomment-4080460981) from Open-TYNDP (many thanks @tgilon for sharing a list!) -->

- The project is a soft-fork of your upstream.
- Feature PRs are always squash-merged into main.
- Upstream is always merged using a merge commit. This is necessary to preserve the blame information from upstream.
- Merge upstream regularly to minimise divergence and simplify conflict resolution.
- Keep your project code separate from upstream code if possible (new files or functions). It helps with merging upstream.
- Document non-trivial conflict resolution decisions adding in-line comments to facilitate review.

#### Git hints

```
### setup remotes
$ git remote add upstream https://github.com/pypsa-meets-earth/pypsa-earth.git
$ git remote add origin https://github.com/open-energy-transition/pypsa-zambia.git
```

```
$ git remote -v
origin  git@github.com:open-energy-transition/pypsa-zambia.git (fetch)
origin  git@github.com:open-energy-transition/pypsa-zambia.git (push)
upstream        git@github.com:pypsa-meets-earth/pypsa-earth.git (fetch)
upstream        git@github.com:pypsa-meets-earth/pypsa-earth.git (push)

```

#### Merging procedure

Based on our successful [experience](https://github.com/open-energy-transition/pypsa-zambia/pull/109) and the OET soft-fork guide. A detailed original OET soft-fork maintenance methodology is available in [this document](https://docs.google.com/document/d/1q5Ro2yVpK5lBG2JTIuVAWm5UjnC1-6Tb_SOEVAyruVI/edit?usp=sharing). To use it in this project, we have added a few modifications which are highlighted below.

!!! note
The original line in the guide (`git push --set-upstream origin upstream`) is a bit risky as it implies `upstream` as a name of a branch and can easily lead to pushing into the upstream repo. The proposed workflow revises that.

First, the latest changes from the project main must be fetched and pulled:

```
$ git fetch --all
$ git checkout main
$ git pull main
```

After that, the upstream changes must be fetched and placed into a dedicated local branch `upstream_local_branch`. In contrast to the original soft-fork methodology, a name of this branch allows for a clear distinction between `upstream` as a remote name and a name of a local branch which is synchronized with the upstream.

```
$ git fetch upstream --filter=blob:none # fetch latest changes
$ git checkout upstream/main            # DETACHED HEAD STATE

$ git branch -d upstream_local_branch   # remove an old merge branch if needed (assuming the old branch is upstream_local_branch)

$ git checkout -b upstream_local_branch # create & checkout a branch from upstream main
```

Now, you are ready to merge upstream changes into the project `main`. Best to do it locally using some helper tool to deal with merge conflicts:

```
$ git merge origin/main  # merge the branch project main into upstream_local_branch
# Resolve conflicts....
```

Zambia-specific configuration and data changes should be preserved and reviewed individually when resolving conflicts, rather than automatically accepting either ours or theirs.

!!! note
To facilitate maintenance, code-quality issues inherited from PyPSA-Earth upstream should ideally be addressed directly there, rather than introducing project-specific fixes. That helps to avoid unnecessary divergence and recurring conflicts in subsequent merges.

Once conflicts resolved and changes committed, everything is now ready to be pushed. To be on a safe side, check first where the origin repo is located with `git remote show origin`. Once confident, push the changes.

```
$ git push --set-upstream origin upstream_local_branch # push the branch to PyPSA-Zambia remote and open PR
```

Once changes are pushed, open a PR in the project repo, review and merge.

The following strategy can be recommended if you experience failing CI checks after the merge:
- identify whether failing checks originate from upstream or from Zambia-specific changes
- address upstream issues at their source whenever possible
- keep local fixes limited to Zambia-specific problems or temporary workarounds when necessary.

!!! note
Upstream merges are to be always done with the merge commit, not by squash merge. That is crucial to keep history from the upstream.

## Linter
Use the following command to apply pre-commit changes locally:
```
run pre-commit --all
```

## Backward compatibility
We are following the PyPSA-Earth methodology to verify the effect of the changes introduced into the model. The core idea of this methodology is based on using the objective value for test cases. The objective is sensitive to any changes in the model including both modelling and data-related changes, and keeping its value constant provides a good indication of the modelling workflow remains unchanged.

Technically, tracking the objective function is implemented using reference values of the objective function collected in `utils/obj_ref.csv` for all the test cases. Before merging any contribution, a check must be performed to ensure that the objective values have not undergone any unintended changes.

### Updating objective references
The objective function can change in an expected way in some cases. That includes, for example, updating input datasets or enhancement to the modelling methods. If that is the case, the reference objective values must be updated in `test/utils/obj_ref.csv`. This updating work can be done by following the steps below.

1. Complete the implementation of the changes and run the continius integration (CI) workflow. Currently, we are using GitHub Actions infrastructure for that.
2. In the output of CI, locate the `Summary` tab, scroll down to the `Artifacts` section and download `ref_objectives-ubuntu`.
3. Unzip the downloaded `ref_objectives-ubuntu.zip` file and copy and paste the objective values from it into `test/utils/obj_ref.csv`.
4. Create a feature branch, commit the changes, push to the remote repo and open a PR.
