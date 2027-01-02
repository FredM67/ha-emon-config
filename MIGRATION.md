# Moving to version 2.0

Version 2.0 of the emonPi/Tx Configuration panel changes how the panel talks to your emonPi/Tx. **It needs a new ESPHome configuration on the device**, and it no longer works with the two external ESPHome components that versions 1.x use.

This page is kept up to date until 2.0 is released.

## In short

- **Today: nothing to do.** Versions 1.x keep working as they are.
- **Version 2.0 is not released yet.** It can only be released once the ESPHome feature it relies on is part of an ESPHome release.
- **When 2.0 is released: reflash the ESPHome device first, then update the panel.** In the other order, the panel stops working with that device until it is reflashed.
- **You can stay on 1.x.** Nothing forces the update, and HACS lets you go back to a 1.x version.

## What changes

| | Versions 1.x | Version 2.0 |
|---|---|---|
| Lines and commands | `emontx_ha_bridge` external component, one Home Assistant event per line | the serial port of the emonPi/Tx, offered by standard ESPHome (`shared_uart` of the `emontx` component, with `serial_proxy`) |
| Firmware update | `emontx_updater` external component | the `emontx` update platform of standard ESPHome |
| `external_components` in your YAML | required | not needed |

The panel keeps its tabs and its functions, including flashing a chosen release or your own build.

## Why

- No external component to keep in step with ESPHome: the configuration uses what ESPHome ships.
- A shorter YAML.
- Home Assistant no longer receives an event for every line of the emonPi/Tx.

## What you will have to do

These steps are for the day 2.0 is released. They may still change in detail; this page will have the final ones.

1. Update ESPHome to the version named in the 2.0 release notes.
2. In the YAML of the ESPHome device connected to your emonPi/Tx, remove the `emontx_ha_bridge` and `emontx_updater` parts and their `external_components` entry, and add the new configuration. The plan is a single line that fetches it from this repository:

   ```yaml
   packages:
     emontx: github://FredM67/ha-emon-config/esphome/emontx.yaml@<version>
   ```

   Your UART pins, sensors and everything else stay as they are.
3. Install the new configuration on the device.
4. Update the panel to 2.0 in HACS.

## Staying on 1.x

- In HACS, do not install 2.0, or use "Redownload" on the integration and pick a 1.x version to go back.
- Keep your current ESPHome configuration: 1.x needs the `emontx_ha_bridge` and `emontx_updater` components.
- Versions 1.x will not receive new features once 2.0 is out.

## Questions

Open an [issue](https://github.com/FredM67/ha-emon-config/issues) if something here is unclear or does not fit your setup.
