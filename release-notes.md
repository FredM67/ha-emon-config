## What's new in v2.0.0-beta.1

### Breaking change: your ESPHome device needs a new configuration

- The panel no longer works with the `emontx_ha_bridge` and `emontx_updater` ESPHome components. **Reflash the ESPHome device connected to your emonPi/Tx before you update**: follow [Moving to version 2.0](https://github.com/FredM67/ha-emon-config/blob/main/MIGRATION.md), which also tells how to stay on 1.x
- It needs Home Assistant 2026.12.0 or newer and, for now, the ESPHome development version (2027.1.0-dev or later)
- Automations that use the `esphome.<device>_send_command` action or the `esphome.emontx_raw` / `esphome.emontx_json` events must be changed; use `emontx_config.send_command` to send a command
- The flash action `esphome.<device>_flash_emontx6` is now `esphome.<device>_flash_emontx`: change the automations that call it

### New: a serial port instead of the bridge

- The panel talks to your emonPi/Tx through a serial port that ESPHome gives Home Assistant. Your YAML only needs one `packages:` line: `emontx.yaml` for the emonTx6 and emonPi3, `emontx-legacy.yaml` for the emonTx4, emonTx5 and emonPi2
- Home Assistant no longer receives an event for every line of the emonPi/Tx
- The panel finds your devices by itself, and says when one is offline or still has the old configuration

### Firmware update

- Flashing from the Firmware tab works as before (except for the report of its result, see the known limits), and Home Assistant also shows an "emonTx firmware" update for the device

### Known limits

- **The result of a flash is not reported yet**, until a coming ESPHome change: the Firmware tab ends every flash with "The flash has ended, but this ESPHome version does not report its result. Check the firmware version shown above, or the ESPHome log." This does not mean that it failed: once the emonPi/Tx has restarted, the panel reads its configuration again, and the firmware version shown tells whether the new one is installed (press **Reload Config** if it does not update)
- The Flash Firmware button is disabled if the panel cannot use Home Assistant's own connection
- A panel opened while a flash is running does not show it
- Any Home Assistant user, not only administrators, can call the `esphome.<device>_flash_emontx` action
- `emontx_config.send_command` can only confirm a command (such as `z` then `y`) right after sending it

## What's new in v1.10.1

### The notice about version 2.0 names the two components more visibly

- In the panel and in Settings > System > Repairs, `emontx_ha_bridge` and `emontx_updater` now stand out from the rest of the text
- Nothing else changes: version 2.0 will need a new ESPHome configuration, see [Moving to version 2.0](https://github.com/FredM67/ha-emon-config/blob/main/MIGRATION.md)

## What's new in v1.10.0

### Important: version 2.0 will need a new ESPHome configuration

- Version 2.0 of the panel will no longer work with the `emontx_ha_bridge` and `emontx_updater` ESPHome components. Before you update to 2.0, the ESPHome device connected to your emonPi/Tx will have to be reflashed with a new configuration, which uses standard ESPHome only
- **Nothing to do today.** This version works as v1.9.1 does, and 2.0 is not released yet
- The steps, and how to stay on 1.x, are in [Moving to version 2.0](https://github.com/FredM67/ha-emon-config/blob/main/MIGRATION.md)

### New: a notice about it, in the panel and in Home Assistant

- The panel shows the notice under its title, on every tab
- Home Assistant shows it in Settings > System > Repairs, so it is seen without opening the panel. It can be ignored there
- Nothing else changes in this version

## What's new in v1.9.1

### Fix: the result of a firmware flash stays visible

- When a flash ends, the Firmware tab now keeps showing whether it succeeded or failed, under the Flash firmware button, until the next flash starts. Before, the result disappeared the moment it arrived and only the panel log had it
- A failed flash also shows its reason, for example "Firmware download failed" when the device cannot reach the firmware URL
- While a flash runs, the current step (downloading, writing pages, resetting) is shown under the progress bar
- To get the failure reported at all when the firmware URL cannot be reached, update the `emontx-ha-bridge` ESPHome components: before, the ESP32 restarted (watchdog) before it could report it

## What's new in v1.9.0

### Vue 3

- The panel now runs on Vue 3.5.47, the maintained version of the framework it is built with. Vue 2 reached its end of life at the end of 2023 and no longer receives fixes, security ones included
- Nothing changes in use: the panel looks and works as in v1.8.9, on the emonPi3/emonTx6 and on the emonTx4, emonTx5 and emonPi2. Please report anything that looks or behaves differently
- Vue still ships with the integration, so the panel keeps working without internet access

## What's new in v1.8.9

### Commands are sent one at a time

- The panel now waits for the device to answer a command before sending the next one, everywhere. The device reads one command at a time and merged two commands sent too close together, so neither ran; this was behind #27, and could also hit loading the configuration, scanning sensors, rebooting and zeroing accumulators
- Fixed waits are replaced by the device's own answers, so these actions are also faster
- On the emonTx4, emonTx5 and emonPi2, loading and saving the configuration no longer wait 10 seconds for temperature sensor commands that their firmware does not have
- Zeroing all accumulators works on both firmwares: the emonPi3/emonTx6 asks for confirmation, the older firmware zeroes at once

## What's new in v1.8.8

### Fix: emonTx4, emonTx5 and emonPi2 (avrdb firmware)

- Saving works again: since v1.8.7 the panel waited for the emonPi3 firmware's answer, reported "Configuration not saved" after 10 seconds although the device had saved, and kept the changes marked as unsaved
- The voltage calibration (vCal) and pulse input settings are back, and this time they are really sent to the device when you click Apply (before v1.8.7 they were shown but never applied)
- Automatic calibration is only offered on the emonPi3/emonTx6: on the older firmware the command it uses sets the RF node ID instead
- The 433 MHz variant option is only offered on the emonPi3/emonTx6, the only firmware that supports it

### The panel works without internet access

- Vue.js now ships with the integration instead of being loaded from a CDN, so the panel also opens on Home Assistant installations without internet access, or where the CDN is blocked
- Vue.js updated from 2.7.14 to 2.7.16, the final Vue 2 release

### Long-running panel

- The serial terminal keeps the last 2000 lines, so a panel left open for days no longer slows down the browser

### More robust serial parsing

- Every line from the device now reaches the parser; previously only lines on a fixed list did, and each line missing from that list broke a feature (sensor lists, calibration results, the upgrade notice)

### For contributors

- New frontend tests run the panel's parser and command logic against the firmware's exact output, in CI
- `scripts/update_vue.py <version>` replaces the bundled Vue.js with a release checked against the npm registry

## What's new in v1.8.7

### Fix: automatic calibration reports its result

- Automatic calibration always ended with "failed" after a minute, for voltages and CTs, even though the device had applied the new calibration. The panel now reads the result the firmware prints and shows it straight away
- A failed calibration ("Measured input too low") is now reported at once instead of after the timeout

### Fix: temperature sensors

- Listing sensors and clearing one or all slots no longer waits 5 seconds and reports a timeout when the device has answered
- Dragging an unassigned sensor onto a filled slot no longer creates a change that fails on Apply; the displaced sensor becomes unassigned
- The generated ESPHome YAML no longer gives unassigned sensors a `T` tag that can clash with an assigned one

### Fix: saving to flash

- Saving no longer sends the next command while the device is still writing its memory. The firmware merged the two, so it skipped the save, the temperature sensors showed as "not found", and a page refresh was needed (#27)
- "Configuration saved!" now appears only when the device confirms the save; otherwise the panel shows why it was not saved

### Fix: settings

- On first use, the panel now connects to the device it finds, instead of staying on "Device emontx6 not found"
- A blank or non-numeric field is refused on Apply instead of being sent as `NaN` or `0`, and putting back the original value no longer leaves the field marked as changed
- Channel names with quotes or backslashes no longer produce invalid YAML
- Saving channel names can no longer erase the names stored for other devices
- Devices on the old emonTx4/5 firmware now get the "firmware update required" notice, and the old vCal and pulse settings, which were never sent to the device, are gone

### Security

- The panel's stored settings (channel names, firmware source) can only be read and changed by administrators, and are checked before they are stored
- The `emontx_config.send_command` service is for administrators only and checks its fields
- Removed an unused page that loaded scripts from an external website
- Reloading the integration no longer registers its web files a second time

## What's new in v1.8.6

### Fix: temperature sensor dialogs translated

- The confirmation dialogs for clearing one or all temperature sensor slots were shown in English in French, German and Italian; they are now translated

### For contributors

- A new `Tests` workflow runs the test suite and checks that every language file has the same keys as the English one (`scripts/check_i18n.py`), so a missing translation is caught before release
- `AGENTS.md` brought up to date, and the release procedure is written down as a Claude Code skill (`.claude/skills/release`)

## What's new in v1.8.5

### Repository security, no change to the integration

- `main` is now protected: no deletion, no force-push, and changes land through pull requests with signed commits, as in the other FredM67 projects
- The CI workflows run with a read-only token, and their third-party actions are pinned to commits; Dependabot keeps the actions up to date, and pull requests get a dependency review
- A security policy (`SECURITY.md`): report vulnerabilities privately through the repository's *Security* tab

### Documentation

- README: links to the emonWiFi project and the OpenEnergyMonitor shop. Thanks to @reedy (#30)

## What's new in v1.8.4

### New: integration icon on Home Assistant 2026.3+

- The integration now ships its own brand icons (`brand/icon.png`, `brand/icon@2x.png`), so Home Assistant 2026.3 and newer shows its icon in Settings → Devices & services. Thanks to @frenck (#29)

## What's new in v1.8.3

### Fix: the panel always runs the installed version's code

- After an update, the browser could keep running cached scripts from the previous version inside the panel, even though the header already showed the new version number. This is why the v1.8.2 firmware beta fix did not take effect for everyone
- Every panel file now carries the integration version in its URL, so each release loads fresh files. Restart Home Assistant after updating, as HACS asks

## What's new in v1.8.2

### Fix: firmware update detected when running a beta

- A device running a firmware pre-release (e.g. `1.2.0b` or `1.2.0-beta`) is now offered the matching stable release (`1.2.0`) as an update; previously the panel reported it as up to date

## What's new in v1.8.1

### Fix: the panel refreshes itself after a firmware flash

- After a successful flash, the panel waits for the device to restart and reloads its configuration, so the new firmware version shows without clicking **Load config**
- The update badge is checked against GitHub again, so it is also correct after flashing an older version
- Not done after switching back to the USB bootloader, since the device no longer runs the normal firmware then

## What's new in v1.8.0

This release rolls up everything shipped in the v1.8.0-beta.1 through beta.25 pre-releases below. Highlights:

### Feature: command lock (emonlock / emonunlock)

- The panel now tracks and surfaces the device's command lock: a status-bar chip, a warning ribbon with a one-click **Unlock** button on every tab that can send a command the firmware would reject (Config, Accumulators, Terminal), and disabled Apply/Save/Restore/Reset/Reboot buttons while locked
- Locking asks for confirmation first; unlocking is a single click, including from the Terminal quick commands
- Apply Changes now stops immediately on a lock rejection instead of failing every remaining change one by one, and the raw firmware error is replaced by a translated message
- Firmware flashing is unaffected — it goes through the ESPHome service, not the serial link

### Feature: automatic voltage and CT calibration

- Calibrate individual or multiple voltage phases and CT channels directly from the panel, entering a reference voltage or known load current, with live progress and results per channel
- A new **Invert** checkbox replaces negative calibration values for CTs installed the wrong way around

### Feature: accumulator management

- **Zero** and **Set** buttons for individual energy/pulse accumulators (emonPi3), alongside the existing Zero All, renamed the tab to "Accumulators"
- Inactive channels and the unused Pulse card are hidden automatically

### Feature: serial output verbosity toggle (c0 / c1 / c2)

- Switch the serial output between Off, Normal, and Verbose from *Other Settings*; Verbose mode unlocks current, power factor, and apparent power readings in Live Data

### UI: Live Data improvements

- Toggle between grouping by measurement or by channel, with the message counter, voltages, and new frequency reading shown on a single line above the rest
- Inactive channels are hidden instead of highlighted; Pulse now appears above Temperature

As always, translations were added/updated for English, French, German, Spanish, and Italian.

## What's new in v1.8.0-beta.25

### UI: no locked ribbon on the Live Data tab

- The Live Data tab is a read-only view, so the "device is locked" ribbon is no longer shown there
- Its only writable control — the Save button in the unsaved-changes banner — stays disabled while the device is locked, with the reason in its tooltip
- The ribbon remains on Config, Accumulators and Terminal

## What's new in v1.8.0-beta.24

### UI: the "device is locked" ribbon is now shown on every tab that can be rejected

- The locked warning banner was only on the Config tab; it now also appears on **Accumulators**, **Live Data** and **Terminal** — every tab from which a command the firmware refuses while locked can be sent
- Extracted into a single reusable `lock-banner` component, so the message and its one-click **Unlock** button are identical everywhere
- The Zero All / per-channel Zero / per-channel Set buttons in the Accumulators tab are now disabled while locked, as are the Save buttons in the unsaved-changes banners of every tab
- The Firmware tab is unaffected: flashing goes through the ESPHome service and is not subject to the command lock

## What's new in v1.8.0-beta.23

### Feature: command lock state (emonlock / emonunlock)

- The panel now tracks the device's command lock, read from the `Locked.`/`Unlocked.` footer of the `l` dump and from the `emonlock`/`emonunlock` acknowledgements
- A chip next to the voltage in the status bar shows 🔒 **Locked** (amber) or 🔓 **Unlocked** (grey); clicking it toggles the lock. No chip is shown on firmware that does not support the feature
- Unlocking is a single click; locking asks for confirmation first
- The Config tab shows a warning banner with a one-click **Unlock** button while the device is locked, and Apply Changes / Save / Restore Saved / Reset Defaults / Reboot are disabled
- If a configuration command is rejected because the device is locked, Apply Changes now stops immediately (remaining changes stay pending for retry) instead of failing every change one by one
- The raw firmware text `Locked (unlock with: emonunlock)` is replaced by a proper translated message
- `emonunlock` / `emonlock` are also available as quick commands in the Terminal tab
- Added translations for English, French, German, Spanish, and Italian

## What's new in v1.8.0-beta.22

### Feature: invert a CT reading instead of typing a negative calibration value

- The CT calibration value can no longer be entered as negative — it is now restricted to positive values
- A new **Invert** checkbox is available for each CT channel, for when the clamp is installed the wrong way around the conductor
- Checking it negates the calibration value sent to the firmware, without the user having to type a negative number
- If the device reports a negative calibration value, the UI automatically shows the positive magnitude with the Invert checkbox checked
- Added translations for English, French, German, Spanish, and Italian

## What's new in v1.8.0-beta.21

### UI: show Pulse before Temperature in Live Data

- Pulse channels now appear above Temperature in both the measurement view and the channel view's non-CT section

## What's new in v1.8.0-beta.20

### UI: hide inactive channels in Accumulators tab

- Energy rows for inactive/disabled CT channels are now hidden entirely (same behaviour as Live Data)
- The Status column has been removed — it is no longer needed since inactive rows are not shown
- The entire Pulse card is hidden when no pulse data is present in the live stream
- Pulse rows are filtered to only show channels that appear in live data

## What's new in v1.8.0-beta.19

### UI: Accumulators tab polish

- Renamed the tab from "Zero Accumulators" to "Accumulators" (all languages) — it now manages both reset and set operations
- Updated the explanation banner to reflect both reset and set capabilities
- Zero and Set buttons no longer repeat the channel number — the row already shows it, so all buttons are now the same width

## What's new in v1.8.0-beta.18

### Feature: set accumulator to a specific value

- New **Set** button next to each Zero button in the Accumulators tab
- Clicking Set opens a dialog to enter a value (in Wh for energy, counts for pulse)
- Sends `ye<n> <m>` (energy) or `yp<n> <m>` (pulse) to the firmware, then reloads accumulators
- Available for emonPi3 only, alongside the existing individual Zero buttons
- Added translations for English, French, German, Spanish, and Italian

## What's new in v1.8.0-beta.17

### UI: center-align measurement headers in channel view

- Measurement column headers are now centered while values remain right-aligned

## What's new in v1.8.0-beta.16

### UI: right-align measurement values in channel view

- Measurement columns (headers and values) in the per-channel table are now right-aligned for easier reading

## What's new in v1.8.0-beta.15

### UI: channel view table fits content

- The per-channel table in Live Data now sizes columns to their content instead of stretching across the full window width

## What's new in v1.8.0-beta.14

### Feature: frequency field in Live Data

- New frequency field (tag `F`) displayed on the device-wide line alongside Message and Voltage
- Formatted as `xx.xx Hz` with translated group labels in all five languages

### Change: hide disabled channels in Live Data

- Inactive/disabled channels are now completely hidden instead of appearing with a red background

### UI: view-mode toggle spacing

- The "By measurement" / "By channel" toggle buttons now have a small gap between them instead of being glued together

## What's new in v1.8.0-beta.13

### Fix: consistent row height with and without field-changed highlight

- All form rows now have the same vertical padding whether highlighted or not — no layout shift when a field is changed

## What's new in v1.8.0-beta.12

### Fix: field-changed highlight collapses row spacing

- The yellow background on a modified field no longer removes the gap between rows — only the left/right margins are negated to bleed the background, not the vertical ones

## What's new in v1.8.0-beta.11

### Fix: serial output toggle layout and translation corrections

- The description line now appears correctly below the segmented control instead of beside it
- French, Italian and Spanish labels use the correct feminine forms to agree with the noun (*Sortie*, *Uscita*, *Salida*)

## What's new in v1.8.0-beta.10

### Feature: serial output verbosity toggle (c0 / c1 / c2)

- New segmented control in *Other Settings* to switch the serial output between Off, Normal, and Verbose mode
- Verbose mode (`c2`) enables current, power factor, and apparent power readings in the Live Data view
- When Off is selected, the Datalog Interval and JSON Serial Format fields are disabled — they have no effect without serial output
- The current mode is read from the device configuration dump and pre-selected automatically
- Added translations for English, French, German, Spanish, and Italian

## What's new in v1.8.0-beta.9

### Fix: restore the friendly names on the voltage readings

- The voltage channels show their configured name again, in both Live Data views
- Disabled voltage channels are highlighted again

## What's new in v1.8.0-beta.8

### Improvement: consistent global readings in both Live Data views

- The message counter and the voltages are now shown the same way in both views: on a single line at the top, above the view-specific content
- Both keep their group heading

## What's new in v1.8.0-beta.7

### Improvement: global readings on top of the per-channel view

- The message counter and the voltages are now shown above the channel table, on a single line
- Temperatures and pulse counts keep the grouped layout below the table

## What's new in v1.8.0-beta.6

### Feature: switch the Live Data layout between measurement and channel views

- New toggle in the Live Data tab header to group readings either by type of measurement or by channel
- The per-channel view shows one row per CT channel with all its measurements (power, energy, current, power factor, apparent power) side by side
- Non-channel readings (message counter, voltages, temperatures, pulse) keep the grouped layout below the table
- Disabled channels stay highlighted in both views
- The selected view is remembered between sessions
- Added translations for English, French, German, Spanish, and Italian

## What's new in v1.8.0-beta.5

### Feature: support the verbose serial output (`c2`) of firmware 1.1.2

- Display current (`I`), power factor (`PF`) and apparent power (`AP`) as their own groups with proper labels and units
- Show disabled channels for these groups as well, highlighted like the existing power and energy channels
- Apply the configured friendly channel names to the new groups
- Accept the lowercase temperature keys (`t1`–`t8`) used by the verbose output
- Added translations for English, French, German, Spanish, and Italian

## What's new in v1.8.0-beta.4

### Fix: parse complete automatic calibration results

- Parse the complete calibration result block after `Finished calibration`
- Support both current (`IRMS`) and voltage (`VRMS`) result values
- Display measured, actual, and new calibration values with labels and units

## What's new in v1.8.0-beta.3

### Fix: avoid duplicate friendly channel names

- Show the channel identifier and friendly name in separate columns during automatic calibration
- Prevent friendly names from being displayed twice

## What's new in v1.8.0-beta.2

### Fix: show friendly channel names during automatic calibration

- Show the configured friendly name for each selected CT or voltage channel
- Leave the name column empty when no friendly name has been configured
- Hide the internal firmware input number from the channel selection list

## What's new in v1.8.0-beta.1

### Feature: automatic voltage and CT calibration

- Calibrate individual or multiple voltage phases and CT channels from the configuration panel
- Enter a reference voltage from an official meter or MID device, or a known load current
- Show calibration progress and firmware results for each selected channel
- Reload the device configuration after calibration because the firmware saves the new value automatically
- Added translations for English, French, German, Spanish, and Italian

## What's new in v1.7.3

### Fix: correct integrationVersion displayed in panel

`panel.html` was still reporting version `1.7.1` after the v1.7.2 release.

## What's new in v1.7.2

### Fix: allow OTA flash when bootloader status is unknown

Older emonTx6/emonPi3 firmware does not report the bootloader type (no `l` or `v` command output). Previously this caused the Flash Firmware button to be permanently disabled with a misleading warning.

- Unknown bootloader now shows a neutral grey notice explaining the situation
- The Flash Firmware button is enabled — the flash will fail safely if the UART bootloader is not installed, without touching the device
- The amber warning and disabled button are kept only when the bootloader is **positively identified** as non-UART

## What's new in v1.7.1

### Fix: clear error when emontx_updater is not configured

When the `emontx_updater` ESPHome component is not loaded on the device, the flash service is absent and HA would throw an obscure "action not found" error on click.

- A yellow warning notice is now shown in the Firmware Update tab when the service is not detected, explaining what is missing and how to fix it
- The Flash Firmware button is disabled until the service becomes available
