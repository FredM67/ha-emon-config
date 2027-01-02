# emonPi/Tx Configuration for Home Assistant Collaboration Guide

This file provides guidance to AI models when working with code in this repository.

## Checks and Tests

```bash
python scripts/check_i18n.py          # every language file has exactly the keys of en.json
pip install -r requirements_test.txt
pytest                                 # Linux/macOS only
```

Tests use `pytest-homeassistant-custom-component` and are fully async (`asyncio_mode = auto`). They do **not** run on Windows: the HA test harness imports `fcntl`. On Windows, check Python changes with `python -m py_compile` and rely on the `Tests` workflow, which runs both commands above on every push and PR. Frontend logic is tested in `tests/test_frontend.py`: it loads the real mixins into V8 (`mini-racer`) and feeds them the emon32 firmware's exact serial output (harness in `tests/frontend_harness.js`). When the parser or a command flow changes, add a scenario there with the firmware's lines copied from `emon32-fw`. Anything visual still needs trying in Home Assistant.

CI (`.github/workflows/`): `Tests`, `Validate HACS`, `Validate hassfest`, and `Dependency Review` on PRs. Third-party actions are pinned to a commit SHA; Dependabot updates them.

## Development Workflow

No build step — the frontend is vanilla Vue.js 3 (the global build, `dist/vue.global.prod.js`, which includes the template compiler), shipped in `frontend/vendor/` (no CDN, so the panel works offline; the file is marked `-text` in `.gitattributes` to stay byte-identical to the npm release). To change it, run `python scripts/update_vue.py <3.x.y>`: it checks the npm tarball against the registry's sha512 and updates `panel.html`. To iterate:

1. Copy `custom_components/emontx_config/` to your HA `config/custom_components/`
2. Restart Home Assistant once (panel registration)
3. Edit files, then hard-refresh browser (Ctrl+Shift+R) — no restart needed for frontend changes

Frontend files are served with `cache_headers=False`. The backend opens `panel.html?v=<manifest version>`, and `panel.html` adds the same `?v=` to every script, stylesheet and i18n file it loads, so each release loads fresh files.

## Releases

Every finished change ships as a GitHub release, since HACS installs from releases. The full procedure is in `.claude/skills/release/SKILL.md`; in short:

1. Bump the version in **three places together**: `manifest.json` → `"version"`, `frontend/panel.html` → `integrationVersion: '...'` (grep for it), and a new `## What's new in vX.Y.Z` section at the top of `release-notes.md` (user-facing; credit contributors as `Thanks to @login (#PR)`).
2. `main` is protected (signed commits, linear history, PRs only): commit on a topic branch with a conventional-commit subject ending in the version, e.g. `fix: ... (v1.8.6)`, open a PR, wait for CI, squash-merge it.
3. Tag `vX.Y.Z` on the merged `main`, push the tag, and `gh release create` with the release-notes section as notes (`--prerelease` for `-beta.N`).

## Architecture

### Backend (`custom_components/emontx_config/`)

- **`__init__.py`**: Registers the iframe panel, serves static files at `/emontx_config_static/`, registers the `emontx_config.send_command` service, listens for `esphome.emontx_raw` events, and exposes four WebSocket commands: `emontx_config/get_channel_names` / `save_channel_names` and `emontx_config/get_firmware_settings` / `save_firmware_settings`.
- **`config_flow.py`**: Setup wizard — discovers ESPHome devices that expose a `_send_command` service, lets the user pick one.
- **`const.py`**: `DOMAIN`, `EVENT_EMONTX_RAW`, `SERVICE_SEND_COMMAND`.

Channel names and firmware-check settings are persisted in the config entry's `options` dict (`channel_names`, keyed by device name, and `firmware_settings`).

### Frontend (`frontend/`)

Single-page Vue.js 3 app loaded in an iframe, written in the Options API with string templates. Entry point is `panel.html`, which loads all components and mixins, then creates the app with `Vue.createApp` and mounts it.

Vue 3 rules for this code base:
- Components register with `EmonVue.component(name, definition)` (a small registry in `panel.html`); the app adds them all before mounting. `Vue.component` no longer exists.
- Never put `v-if` and `v-for` on the same element (in Vue 3 `v-if` runs first and cannot see the loop variable): loop on a `<template v-for … :key>` and put the `v-if` on the element inside.
- A watcher on an array or object changed in place needs `deep: true`.
- Keep Home Assistant's `hass` object out of Vue's reactivity (`Vue.markRaw`).
- `this.$set`/`this.$delete` are kept as plain-assignment shims for the existing code; new code assigns directly.
- Templates compile with `whitespace: 'preserve'`, as in Vue 2 (the space between an input and its unit).

**Mixins** hold the shared logic:
- `connection.js` — WebSocket to HA, event subscription, device online/offline detection
- `devices.js` — the device list (`emontx_config/list_devices`), the selected device and its notice, polled while the device is not ready
- `data-parser.js` — parses raw serial lines (`l` config dump, `v` version, live CSV data, `k+`/`k?` acks)
- `config-commands.js` — sends configuration commands to the device via `esphome.<device>_send_command`. **Every command goes through one queue** (`sendCommand`, also reached through `writeToStream`): both firmwares have a single command buffer and merge a command that arrives before the previous one is handled (#27). Give a command the answer it should wait for (`expect`: text, RegExp, function or `'list-end'`); never sequence commands with `setTimeout`, and never call `transmit` directly
- `firmware-update.js` — fetches GitHub releases, manages the OTA flash flow (calls the `esphome.<device>_flash_emontx6` service)
- `yaml-generator.js` — generates ESPHome YAML from current device state
- `channel-names.js` — loads/saves channel names via the custom WebSocket commands

**Components** are the tab UIs: `config-tab.js`, `live-data-tab.js`, `accumulators-tab.js`, `firmware-tab.js`, `terminal-tab.js`, `modals.js`, plus `temp-sensors-section.js` (DS18B20 slot assignment, drag and drop) `lock-banner.js` (warning shown while the device is locked) and `device-notice.js` (shown in place of the tabs while the selected device is not ready: old 1.x configuration, offline, or none found).

**i18n**: `frontend/i18n/*.json` (en, fr, de, es, it) — UI strings. `translations/*.json` is for the HA config flow only. When adding a new i18n key, add it to **all five** language files; untranslated languages can copy the English string. `scripts/check_i18n.py` (also run in CI) fails when a file has missing or extra keys.

### Supported firmware: two families

The panel must work with both. Check every parser or command change against both sources (`emon32-fw` and `avrdb_firmware`, cloned next to this repo):

| | emon32 (emonPi3, emonTx6) | avrdb (emonTx4, emonTx5, emonPi2) |
|---|---|---|
| `hardware =` | always `emonPi3`, also on an emonTx6 | `emonTx4`, `emonTx5`, `emonPi2` |
| `firmware =` | not printed (`version =` only) | `emon_DB_6CT`, `emon_DB_12CT`, `emon_CM_6CT` |
| Voltage cal. | `k1`–`k3` per voltage, `vCal1 =` | `k0 <vCal>` for all inputs, `vCal =` |
| CT cal. | `k4+` (CT1 = `k4`) with active and V channels | `k<n> <ical> <lead>` (CT1 = `k1`) |
| `m` | OPA configuration | pulse input: `m<0\|1> <period>`, `pulse =` |
| `i` | auto-calibration (`i<n> a <ref>`) | **alias of `n`: sets the RF node ID** |
| `x` | 433 MHz variant | exit |
| `o…` | 1-Wire sensors (`ol`, `on`, `o<n>`, `oc`) | not supported |
| Save `s` | `> Saving configuration to NVM... Done!` / `> No changes to save.` | `Saving...` then `Done. New config saved to EEPROM` |
| Errors | `> Error: …` | no error lines |

The UI tells them apart with `device.hardware === 'emonPi3'`. emon32-only features (auto-calibration, OPA, temperature slots, the 433 MHz toggle) must stay behind that check; avrdb-only ones (single vCal, pulse) behind `device.hardware && device.hardware !== 'emonPi3'`. `tests/test_frontend.py` has scenarios for both families.

### Communication chain

```
Frontend (Vue) → HA WebSocket → ESPHome service → emontx_ha_bridge → UART → emonPi/Tx
emonPi/Tx → UART → emontx_ha_bridge → esphome.emontx_raw event → Frontend
```

The `emontx_ha_bridge` ESPHome component (external, from the `emontx-ha-bridge` branch of `FredM67/esphome`) bridges serial data to HA events and registers the `send_command` service. It requires `homeassistant_services: true` and `custom_services: true` in the ESPHome `api:` config.

### OTA firmware flash

`firmware-tab.js` / `mixins/firmware-update.js` call the `esphome.<device>_flash_emontx6` service (registered by the `emontx_updater` ESPHome component). The bootloader field on `device` can be:
- `'uart'` — confirmed, flash allowed
- `''` (empty) — unknown (old firmware), flash allowed with a grey notice
- anything else — non-UART bootloader, flash blocked with amber warning
