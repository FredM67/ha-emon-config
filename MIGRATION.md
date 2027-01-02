# Moving to version 2.0

Version 2.0 of the emonPi/Tx Configuration panel changes how the panel talks to your emonPi/Tx. **It needs a new ESPHome configuration on the device**, and it no longer works with the two external ESPHome components that versions 1.x use.

## In short

- **Reflash the ESPHome device first, then update the panel.** In the other order, the panel does not work with that device until it is reflashed.
- **It needs Home Assistant 2026.12.0 or newer, and for now the ESPHome development version** (2027.1.0-dev or later).
- **Version 2.0 is in beta** (`v2.0.0-beta.1`).
- **You can stay on 1.x.** Nothing forces the update, and HACS lets you go back to a 1.x version.

## What changes

| | Versions 1.x | Version 2.0 |
|---|---|---|
| Lines and commands | `emontx_ha_bridge` external component, one Home Assistant event per line | the serial port of the emonPi/Tx, offered by ESPHome (`shared_uart` of the `emontx` component, with `serial_proxy`) |
| Firmware update | `emontx_updater` external component | the `emontx` update platform |
| Your YAML | `external_components`, components and `api:` options | one `packages:` line |

The panel keeps its tabs and its functions, including flashing a chosen release or your own build.

Until ESPHome releases the feature, the package itself loads the `emontx` component from the `emontx-shared-uart` branch of [`FredM67/esphome`](https://github.com/FredM67/esphome/tree/emontx-shared-uart). This is temporary: you have nothing to add for it, and it goes away once the ESPHome pull request is merged.

## Why

- No external component of your own to keep in step with ESPHome.
- A shorter YAML.
- Home Assistant no longer receives an event for every line of the emonPi/Tx.

## Steps

### 1. Update Home Assistant and ESPHome

Home Assistant 2026.12.0 or newer, and ESPHome 2027.1.0-dev or newer (the development version of the ESPHome add-on, "ESPHome Device Builder").

### 2. Change the ESPHome configuration

In the YAML of the ESPHome device connected to your emonPi/Tx, **remove**:

- `emontx_ha_bridge:`
- `emontx_updater:`
- the `external_components` entry that fetches them (the `emontx-ha-bridge` branch)
- `homeassistant_services: true` and `custom_services: true` under `api:`, unless something else in your configuration needs them
- `http_request:`, unless something else in your configuration needs it: `emontx.yaml` has its own, and `emontx-legacy.yaml` needs none
- `emontx:`, if it is empty. If yours has settings (`on_data`, `on_json`...), keep them, but without an `id:`

Then **add** one of these, according to your board.

emonTx6 or emonPi3 (with firmware updates):

```yaml
packages:
  emontx: github://FredM67/ha-emon-config/esphome/emontx.yaml@v2.0.0-beta.1
```

emonTx4, emonTx5 or emonPi2:

```yaml
packages:
  emontx: github://FredM67/ha-emon-config/esphome/emontx-legacy.yaml@v2.0.0-beta.1
```

The part after `@` is the version of this integration the file is taken from.

Your `uart:` (with both pins), your sensors and everything else stay as they are. The package expects the UART to have the ID `emontx_uart`; if yours has another one, add:

```yaml
substitutions:
  emontx_uart_id: my_uart
```

Keep the API encrypted (`api: encryption:`): the package gives whoever can use the API of the device a serial line to the emonTx, and with `emontx.yaml` the means to flash it.

### 3. Install the configuration on the device

Wirelessly is fine. Wait until the device shows as "Online" in the ESPHome integration.

### 4. Update the panel

In HACS, update the integration to 2.0 (a beta is offered through "Redownload", where you pick the version), then restart Home Assistant. The integration needs no new setup, and your channel names are kept.

### 5. Check your automations and dashboards

These no longer exist once the device has the new configuration:

| 1.x | 2.0 |
|---|---|
| `esphome.<device>_send_command` action | `emontx_config.send_command` action, with `device` and `command` (63 characters at most, administrators only) |
| `esphome.emontx_raw` and `esphome.emontx_json` events | none: use the sensors of the `emontx` platform |
| `esphome.<device>_flash_emontx6` action | `esphome.<device>_flash_emontx`, with `url` and `firmware_sha256` (may be empty) |

Also read the [known limits](README.md#known-limits).

## Staying on 1.x

- In HACS, do not install 2.0, or use "Redownload" on the integration and pick a 1.x version to go back.
- Keep your 1.x ESPHome configuration (or install it again): 1.x needs the `emontx_ha_bridge` and `emontx_updater` components.
- Versions 1.x will not receive new features once 2.0 is out.

## Questions

Open an [issue](https://github.com/FredM67/ha-emon-config/issues) if something here is unclear or does not fit your setup.
