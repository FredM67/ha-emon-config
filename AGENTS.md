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

1. Bump the version in **three places together** (plus the package reference, below): `manifest.json` → `"version"`, `frontend/panel.html` → `integrationVersion: '...'` (grep for it), and a new `## What's new in vX.Y.Z` section at the top of `release-notes.md` (user-facing; credit contributors as `Thanks to @login (#PR)`). Bump the package reference `@vX.Y.Z` with the version in `README.md`, `MIGRATION.md` and the headers of `esphome/emontx.yaml` and `esphome/emontx-legacy.yaml`.
2. `main` is protected (signed commits, linear history, PRs only): commit on a topic branch with a conventional-commit subject ending in the version, e.g. `fix: ... (v1.8.6)`, open a PR, wait for CI, squash-merge it.
3. Tag `vX.Y.Z` on the merged `main`, push the tag, and `gh release create` with the release-notes section as notes (`--prerelease` for `-beta.N`).

## Architecture

### Backend (`custom_components/emontx_config/`)

- **`__init__.py`**: Registers the iframe panel, serves static files at `/emontx_config_static/`, registers the `emontx_config.send_command` service (admin only, through the port session), removes the repair issue 1.x created, and exposes the WebSocket commands `emontx_config/get_channel_names` / `save_channel_names` and `emontx_config/get_firmware_settings` / `save_firmware_settings`.
- **`port.py`**: `PortManager` / `PortSession`, one session per port, shared by the panels and the service. The port is open only while someone is subscribed; it closes 10 s after the last one leaves, and a lost port is reopened every 5 s. A command is 1 to 63 printable ASCII characters, not only spaces. The confirmation guard refuses a command starting with `y` (spaces ignored) from another subscriber than the one that sent the last command, for 30 s. All service calls are one subscriber. `PortError.code` is `not_open`, `invalid_command` or `confirmation_refused`.
- **`devices.py`**: `async_list_devices`: the ESPHome devices that have a serial port named `emontx` (`usb.async_scan_serial_ports`), with state `ready`, `offline` (seen before, remembered in the entry's `known_devices` option) or `old_config` (still has the 1.x `_send_command` action). The update entity is found by its name, `emonTx firmware`.
- **`websocket.py`**: The admin-only commands `emontx_config/list_devices`, `emontx_config/subscribe_port` (port status and lines, and the state of the update entity as `update` messages) and `emontx_config/send_command` (needs a subscription of the same connection).
- **`config_flow.py`**: Creates the single config entry; there is no device to pick.
- **`const.py`**: `DOMAIN`, `SERVICE_SEND_COMMAND`, `PORT_NAME`, `CONF_KNOWN_DEVICES`.

Do not depend on private parts of Home Assistant's ESPHome integration (`runtime_data`, `aioesphomeapi` calls).

Channel names and firmware-check settings are persisted in the config entry's `options` dict (`channel_names`, keyed by device name, `firmware_settings` and `known_devices`).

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
- `connection.js` — connection to HA (its `hass` object, or a raw WebSocket as fallback), subscription to the port of the selected device and its messages
- `devices.js` — the device list (`emontx_config/list_devices`), the selected device and its notice, polled while the device is not ready
- `data-parser.js` — parses raw serial lines (`l` config dump, `v` version, live CSV data, `k+`/`k?` acks)
- `config-commands.js` — sends configuration commands to the device via `emontx_config/send_command`. **Every command goes through one queue** (`sendCommand`, also reached through `writeToStream`): both firmwares have a single command buffer and merge a command that arrives before the previous one is handled (#27). Give a command the answer it should wait for (`expect`: text, RegExp, function or `'list-end'`); never sequence commands with `setTimeout`, and never call `transmit` directly
- `firmware-update.js` — fetches GitHub releases, manages the OTA flash flow (see below)
- `yaml-generator.js` — generates ESPHome YAML from current device state
- `channel-names.js` — loads/saves channel names via the custom WebSocket commands

**Components** are the tab UIs: `config-tab.js`, `live-data-tab.js`, `accumulators-tab.js`, `firmware-tab.js`, `terminal-tab.js`, `modals.js`, plus `temp-sensors-section.js` (DS18B20 slot assignment, drag and drop) `lock-banner.js` (warning shown while the device is locked) and `device-notice.js` (shown in place of the tabs while the selected device is not ready: old 1.x configuration, offline, or none found).

**i18n**: `frontend/i18n/*.json` (en, fr, de, es, it) — UI strings. `translations/*.json` is for the HA config flow only. When adding a new i18n key, add it to **all five** language files; untranslated languages can copy the English string. `scripts/check_i18n.py` (also run in CI) fails when a file has missing or extra keys.

### ESPHome packages (`esphome/`)

`emontx.yaml` (emonTx6, emonPi3) gives the serial port and the firmware update; `emontx-legacy.yaml` (emonTx4, emonTx5, emonPi2) is the same without the update. Keep their common part identical. The serial port name `emontx` and the update entity name `emonTx firmware` are how the integration finds them. Both load `emontx` from the `emontx-shared-uart` branch of `FredM67/esphome`: **temporary**, until the ESPHome pull request is merged and released. Until then they need ESPHome 2027.1.0-dev or later. Validate a change with `esphome config` on a configuration that includes the package.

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
Frontend (Vue) → HA WebSocket → emontx_config port session → ESPHome serial proxy (serialx, esphome-hass:// URL) → emontx hub shared_uart → UART → emonPi/Tx
emonPi/Tx → UART → emontx hub shared_uart → ESPHome serial proxy → emontx_config port session → HA WebSocket → Frontend
```

Nothing goes through Home Assistant events. Three lines on the port come from ESPHome, not from the emonPi/Tx: `ESPHome: the port is paused, commands are dropped`, `ESPHome: firmware update done` and `ESPHome: firmware update failed: <reason>`.

### OTA firmware flash

`mixins/firmware-update.js` calls the `esphome.<device>_flash_emontx` action of `emontx.yaml` with `{url, firmware_sha256: ''}`. Progress is the state of the update entity of the `emontx` update platform, relayed by the port subscription; the result is the `ESPHome: firmware update …` line on the port. With no result line the tab says the result is unknown. The firmware tab shows only for a device that has the update entity and reports hardware `emonPi3`. The bootloader field on `device` can be:
- `'uart'` — confirmed, flash allowed
- `''` (empty) — unknown (old firmware), flash allowed with a grey notice
- anything else — non-UART bootloader, flash blocked with amber warning

### Known limits

- Temporary: the result of a flash is not reported until a coming ESPHome change adds the `ESPHome: firmware update …` lines, so every flash ends with `flashUnknown`.
- The Flash button is disabled on the raw WebSocket fallback (`flashServiceAvailable` needs `hass`).
- A panel opened during a flash cannot show it: the port is silent, the hardware unknown, the tab hidden.
- Any Home Assistant user, not only administrators, can call `esphome.<device>_flash_emontx`.
- The service cannot answer a confirmation in a second call made more than 30 s later (the firmware times out), and in practice `z` then `y` needs both calls within 10 s unless a panel holds the port open: opening it again cancels the question. Inside the 30 s guard window, the `y` can only come from the same panel connection or, for a `z` sent by the service, from any service call.

The 1.x migration banner is gone; a device that still has the 1.x configuration gets the `old_config` notice.
