---
name: release
description: Ship a change of the emonPi/Tx Configuration integration as a release - version bump in three places, release notes, PR, squash-merge, tag and GitHub release. Use whenever a change is finished, or when asked to release, tag, publish or bump the version.
---

# Release

HACS reads GitHub releases: a change merged without a release never reaches users. So a finished change always goes all the way through these steps, without stopping to ask in between.

## 1. Pick the version

- `vX.Y.Z` for a stable release, `vX.Y.Z-beta.N` for a pre-release.
- Fixes and docs/CI-only changes bump the patch, new features the minor.

## 2. Bump it in three places

1. `custom_components/emontx_config/manifest.json` → `"version"`
2. `custom_components/emontx_config/frontend/panel.html` → `integrationVersion: '...'` (grep for it, the line moves)
3. `release-notes.md` → new `## What's new in vX.Y.Z` section at the top

The version also busts the browser cache: the backend opens `panel.html?v=<manifest version>` and every asset URL carries it. Check that the first two agree:

```bash
grep -h '"version"' custom_components/emontx_config/manifest.json
grep -h 'integrationVersion:' custom_components/emontx_config/frontend/panel.html
```

Also bump the ESPHome package reference `@vX.Y.Z` (with `-beta.N` for a pre-release) in `README.md`, `MIGRATION.md` and the headers of `esphome/emontx.yaml` and `esphome/emontx-legacy.yaml`, so that a copied block installs this release. This must show only the new version:

```bash
grep -hoE 'emontx(-legacy)?\.yaml@v[0-9a-z.-]*[0-9]' README.md MIGRATION.md esphome/*.yaml
```

## 3. Release notes

Written for users, not developers: `###` subsections like `### Fix: ...`, `### New: ...`, `### Documentation`, one bullet per visible change. Say when a change does not touch the integration itself. Credit outside contributors: `Thanks to @login (#PR)`.

## 4. Checks

```bash
python scripts/check_i18n.py
```

pytest does not run on Windows (the HA test harness imports `fcntl`); the `Tests` workflow runs it on the PR. Say so when reporting, don't claim a local test run.

## 5. Land it on main

`main` is protected (signed commits, linear history, PRs only): a direct push is rejected.

```bash
git checkout -b <type>/<topic>
git commit -m "<type>: <summary> (vX.Y.Z)"     # conventional commit, version at the end
git push -u origin HEAD
gh pr create --fill                            # body ends with the Claude Code attribution line
gh pr checks --watch                           # wait for CI, fix failures before merging
gh pr merge --squash --admin --delete-branch   # GitHub signs the squash commit
git checkout main && git pull
```

## 6. Tag and release

```bash
git tag -a vX.Y.Z -m "Release vX.Y.Z"
git push origin vX.Y.Z
python -c "import re;t=open('release-notes.md',encoding='utf-8').read();print(re.split(r'^## ',t,flags=re.M)[1].split('\n',1)[1].strip())" > rn-tmp.md
gh release create vX.Y.Z --title "vX.Y.Z" --notes-file rn-tmp.md   # add --prerelease for -beta.N
rm rn-tmp.md
```

Check the release page shows the notes, then report the PR, tag and release URLs.
