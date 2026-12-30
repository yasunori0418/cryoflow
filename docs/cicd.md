# CI/CD Documentation

## Overview

The cryoflow project uses GitHub Actions to configure its CI/CD pipeline.
Python library and GitHub Actions updates are automatically managed by Renovate Bot. The Update tack pins workflow updates Nix dependencies weekly and opens a PR.

All workflows use Nix to standardize the build environment, installing Nix and configuring Cachix through a shared composite action (`setup-nix`).

---

## Architecture Overview

```
[Pull Request opened / updated | Push to main branch]
        |
        v
    [Test] ← Runs when packages/**/*.py, examples/**, flake.nix,
            dev/flake-module.nix, .tack/**, pyproject.toml, uv.lock
            or **/*.md changes
            (lint and pytest jobs run in parallel)

[Push to main branch]
        |
        v
    [Release] ← Runs automatically when packages/** changes
        |
        v (auto-triggered after Release succeeds)
    [Publish to PyPI]

[Tag push (*.*.*)]
        |
        v
    [Cachix Push] ← Builds and pushes multi-platform Nix packages

[Every Monday 04:17 JST | Manual execution]
        |
        v
    [Update tack pins] ← Opens or updates a PR that updates Nix dependencies

[Manual execution only]
    [Bump Version] ← Updates version across all packages, commits and pushes
```

---

## Workflow Details

### 1. Test (`test.yml`)

| Item | Content |
|------|---------|
| Trigger | PR, push to `main` branch, manual execution |
| Target paths | `packages/**/*.py`, `examples/**`, `flake.nix`, `dev/flake-module.nix`, `.tack/**`, `pyproject.toml`, `uv.lock`, `**/*.md` |
| Runner | `ubuntu-latest` |
| Jobs | `lint`, `pytest` (run in parallel) |

#### Overview

Runs static analysis and tests when any of the target paths change on pull request
creation or update, or on push to the `main` branch. Running on pushes to `main`
prevents the merged state from going unverified even when each pull request was
green on its own. Markdown is included because `ruff format` also formats the
Python code blocks embedded in the documentation.

#### Steps

**`lint` job**

1. Checkout repository
2. Setup Nix environment (`setup-nix` composite action)
3. Run the following three steps in the CI-dedicated Nix dev environment (`.#ci`)
   - `ruff check .` — detects lint rule violations
   - `ruff format --check .` — detects formatting drift (including code blocks in Markdown)
   - `pyright` — static type analysis (default mode)

**`pytest` job**

1. Checkout repository
2. Setup Nix environment (`setup-nix` composite action)
3. Run pytest in the CI-dedicated Nix dev environment (`.#ci`)

#### Environment Variables

| Variable | Value | Purpose |
|----------|-------|---------|
| `TERM` | `"dumb"` | Avoids terminal emulation issues when running pytest and lint |

---

### 2. Release (`release.yml`)

| Item | Content |
|------|---------|
| Trigger | Push to `main` branch, manual execution |
| Target paths | `packages/**` |
| Runner | `ubuntu-latest` |
| Required permissions | `contents: write` |

#### Overview

Automatically creates a GitHub Release when changes under `packages/` are merged to the `main` branch, using the current version as the release tag.
Release creation is skipped when a tag for the same version already exists, so a push that changes `packages/` without bumping the version does not recreate the release.

#### Steps

1. Checkout repository (full history: `fetch-depth: 0`)
2. Setup Nix environment
3. Get project version via `uv version`
4. Check whether a tag for that version exists via `git tag -l "$VERSION"`
5. Create GitHub Release with `softprops/action-gh-release` only when the tag is absent (release notes auto-generated)

#### Version Resolution

```bash
VERSION=$(nix shell 'nixpkgs#uv' -c uv version | awk '{print $2}')
```

The version from the root `pyproject.toml` is used as both the tag name and release name.

---

### 3. Publish to PyPI (`publish.yml`)

| Item | Content |
|------|---------|
| Trigger | After Release workflow completes, manual execution |
| Runner | `ubuntu-latest` |
| Required permissions | `contents: read` |

#### Overview

Automatically triggered after the Release workflow succeeds, publishing all packages to PyPI.
Even for a manual run, the published version is the one in the checked-out `pyproject.toml`; the `tag_name` input does not select the version to publish.
When the same version is already on PyPI, the build and publish steps are skipped and the workflow succeeds, so a rerun of the Release workflow does not fail this one (a manual run on an already published version publishes nothing and succeeds).

#### Trigger Conditions

- Via `workflow_run`: Runs only when the Release workflow completes with `success`
- Via `workflow_dispatch`: `tag_name` input parameter is required

#### Steps

1. Checkout repository
   - Via `workflow_run`: Uses the HEAD commit of the Release workflow
   - Via `workflow_dispatch`: Uses the current SHA
2. Setup Nix environment
3. Get project version via `uv version`
4. Check whether the version is already published via the HTTP status of `https://pypi.org/pypi/cryoflow/$VERSION/json` (`200` means published)
5. Build all packages only when it is unpublished: `uv build --all-packages`
6. Publish to PyPI only when it is unpublished: `uv publish`

`uv publish --check-url` only skips files with an identical hash, which does not hold for a rebuilt wheel, so the published check uses the PyPI JSON API instead.

#### Required Secrets

| Secret name | Purpose |
|------------|---------|
| `PYPI_TOKEN` | Authentication token for PyPI |

---

### 4. Bump Version (`bump-version.yml`)

| Item | Content |
|------|---------|
| Trigger | Manual execution only (`workflow_dispatch`) |
| Executable branches | Non-main branches only |
| Runner | `ubuntu-latest` |
| Required permissions | `contents: write` |

#### Overview

Updates the version across all packages at once, then commits and pushes the changes.
Intended to be run on a `feature` or `release` branch before merging to main.

#### Input Parameters

| Parameter | Description | Required | Example |
|-----------|-------------|----------|---------|
| `version` | New version number | Required | `1.0.0` |

#### Steps

1. Checkout repository
2. Setup Nix environment
3. Update version for all packages:
   - Root package (`cryoflow`)
   - `cryoflow-core`
   - `cryoflow-plugin-collections`
4. Commit and push changes
   - Committer: `github-actions[bot]`
   - Commit message: `chore: bump version to {version}`

#### Modified Files

- `pyproject.toml` (root)
- `packages/cryoflow-core/pyproject.toml`
- `packages/cryoflow-plugin-collections/pyproject.toml`

---

### 5. Cachix Push (`cachix-push.yml`)

| Item | Content |
|------|---------|
| Trigger | Version tag push (`*.*.*`), manual execution |
| Runner | Matrix (multiple platforms) |

#### Overview

When a version tag is pushed, builds Nix packages for multiple platforms and pushes them to Cachix.

#### Build Matrix

| OS | System |
|----|--------|
| `ubuntu-latest` | `x86_64-linux` |
| `ubuntu-24.04-arm` | `aarch64-linux` |
| `macos-latest` | `aarch64-darwin` |

#### Steps

For each platform:

1. Checkout repository
2. Setup Nix environment (with Cachix write access)
3. Build Nix packages:
   - `nix build .#default` - Production package
   - `nix build .#test` - Test environment package

Built artifacts are automatically pushed to the `yasunori0418` Cachix cache.

---

### 6. Update tack pins (`update-tack-pins.yml`)

| Item | Content |
|------|---------|
| Trigger | Every Monday 04:17 JST, manual execution |
| Runner | `ubuntu-latest` |
| Required permissions | `contents: read` (a GitHub App token is used for pushing and creating the PR) |

#### Overview

Updates the Nix dependencies (`.tack/pins.toml`) with `tack update` and opens a PR from the `update/tack-pins` branch to `main`.
If an unmerged PR exists, that PR is updated. If nothing changed, no PR is created.

#### Steps

1. Checkout the `main` branch
2. Setup Nix environment
3. Run `tack update` with `tack` from nixpkgs
4. Issue a GitHub App token
5. Commit the changes in `.tack` and create or update a PR with the update log in its body

A GitHub App token is used because a PR created with `GITHUB_TOKEN` does not trigger the Test workflow.

The resolver (`.tack/default.nix`) is not updated, because it would be downgraded whenever `tack` in nixpkgs is older than the one that generated the committed resolver. To update it, run `tack init --resolver` locally.

#### Required Variables and Secrets

The GitHub App must be installed on this repository with write access to Contents and Pull requests.

| Name | Type | Purpose |
|------|------|---------|
| `TACK_UPDATE_APP_CLIENT_ID` | Variable | Client ID of the GitHub App |
| `TACK_UPDATE_APP_PRIVATE_KEY` | Secret | Private key of the GitHub App |

---

## Shared Infrastructure

### Setup Nix Action (`.github/actions/setup-nix`)

A composite action used by all workflows.

#### Steps

1. Install Nix with `cachix/install-nix-action`
2. Configure the `yasunori0418` Cachix cache with `cachix/cachix-action`

#### Input Parameters

| Parameter | Description | Required |
|-----------|-------------|----------|
| `cachix-auth-token` | Cachix authentication token | Optional |

#### Required Secrets

| Secret name | Purpose |
|------------|---------|
| `CACHIX_AUTH_TOKEN` | Authentication/write token for Cachix |

### Pinned Actions (`.github/workflows/actions.lock`)

External actions are pinned to commit SHAs in `actions.lock`, which is generated by [`gh actions-lock`](https://github.com/github/gh-actions-lock). This includes actions used inside composite actions.

- Write the full version tag in `uses:`, not a SHA (e.g. `actions/checkout@v7.0.1`)
- Refer to composite actions in this repository as `$/.github/actions/<name>`. With `./`, the actions used inside them are not covered by the lock file
- After changing `uses:`, update `actions.lock` with `gh actions-lock`, check it with `gh actions-lock --verify`, and include it in the same commit. Do not edit `actions.lock` by hand

Install `gh actions-lock` with `gh extension install github/gh-actions-lock`.

---

## Dependency Auto-Updates (Renovate)

Renovate Bot automatically updates the following dependencies.

### Managed Dependencies

| Manager | Target |
|---------|--------|
| `pep621` | Python libraries (`pyproject.toml`) |
| `github-actions` | GitHub Actions versions (`uses:` and `actions.lock`) |

### Update Rules

| Rule | Content |
|------|---------|
| Python libraries | Individual PR per library |
| Lock file maintenance | Runs every Monday before 5am |

### Not Managed

Renovate does not manage the Nix dependencies (`.tack/pins.toml`); the Update tack pins workflow updates them. To update immediately, run the workflow manually, or run `tack update` locally and commit `.tack/pins.lock.json`.

---

## Release Flow

The typical release process is as follows:

```
1. Develop on a feature branch and open a PR to run tests (Test workflow)
2. Run Bump Version workflow (manual) to update the version
3. Merge PR to main branch
4. Release workflow runs automatically → GitHub Release created
5. Publish workflow runs automatically → Published to PyPI
6. Cachix Push workflow reacts to tag → Nix packages built and cached
```
