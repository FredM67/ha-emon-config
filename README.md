# emonPi/Tx Configuration for Home Assistant

[![hacs_badge](https://img.shields.io/badge/HACS-Custom-41BDF5.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=FredM67&repository=ha-emon-config&category=integration)
[![GitHub Release](https://img.shields.io/github/v/release/FredM67/ha-emon-config)](https://github.com/FredM67/ha-emon-config/releases)
[![Home Assistant](https://img.shields.io/badge/Home%20Assistant-2026.12+-blue)](https://www.home-assistant.io/)
[![OpenEnergyMonitor](https://img.shields.io/badge/OpenEnergyMonitor-emonPi%2FTx-green)](https://openenergymonitor.org/)
[![Maintenance](https://img.shields.io/maintenance/yes/2027)](https://github.com/FredM67/ha-emon-config)
[![Sponsor](https://img.shields.io/badge/Sponsor-PayPal-blue?logo=paypal)](https://www.paypal.com/donate/?business=CHGDDS5VQUJFN&no_recurring=0&item_name=Support+emonPi%2FTx+Configuration+for+Home+Assistant&currency_code=EUR)

[![Validate HACS](https://github.com/FredM67/ha-emon-config/actions/workflows/validate-hacs.yml/badge.svg)](https://github.com/FredM67/ha-emon-config/actions/workflows/validate-hacs.yml)
[![Validate hassfest](https://github.com/FredM67/ha-emon-config/actions/workflows/validate-hassfest.yml/badge.svg)](https://github.com/FredM67/ha-emon-config/actions/workflows/validate-hassfest.yml)
[![Stars](https://img.shields.io/github/stars/FredM67/ha-emon-config)](https://github.com/FredM67/ha-emon-config/stargazers)
[![Last Commit](https://img.shields.io/github/last-commit/FredM67/ha-emon-config)](https://github.com/FredM67/ha-emon-config/commits)
[![Open Issues](https://img.shields.io/github/issues/FredM67/ha-emon-config)](https://github.com/FredM67/ha-emon-config/issues)

A Home Assistant integration that provides a web-based configuration interface for OpenEnergyMonitor emonPi/Tx devices connected to an ESP32 running ESPHome.

**Coming from version 1.x?** Version 2.0 needs a new ESPHome configuration on your device: follow [Moving to version 2.0](MIGRATION.md).

## Features

- **Device Configuration**: Full configuration interface for CT calibration, voltage calibration, radio settings, and more
- **Friendly Channel Names**: Add custom names to CT, Voltage, OPA, and Temperature channels for easier identification
  - Names are stored per-device in Home Assistant
  - Export/Import names as JSON for backup or migration
- **Multi-device Support**: Switch between multiple emonPi/Tx devices from a dropdown selector
- **Batch Configuration**: Edit multiple settings and apply them all at once with the floating Apply/Discard bar
- **Serial Terminal**: Send commands and receive responses from your emonTx device
  - Autoscroll toggle, copy to clipboard, download log, clear terminal
  - Resizable terminal window
  - Quick command buttons for common operations
- **Live Data Display**: View real-time power and energy readings from all channels
  - Data grouped by type (Voltage, Power, Energy, Temperature, Pulse)
  - Inactive channels shown with strikethrough indicator
- **Accumulators Tab**: View and reset individual energy and pulse counters
- **Zero Energy**: Reset energy counters with confirmation countdown (matching firmware behavior)
- **Unsaved Changes Warning**: Banner alerts you when device has unsaved changes
- **YAML Generator**: Generate ESPHome sensor configuration for active channels
  - Uses friendly names when configured
  - Supports OPA pulse channels and temperature sensors
- **Multi-phase Support**: Full support for emonPi3 with 3-phase voltage monitoring
- **Firmware Update & OTA Flash**: Checks for emon32-fw firmware updates from GitHub and flashes them wirelessly
  - Configurable check frequency (Never, Daily, Weekly, Monthly)
  - Settings stored on the HA side (shared across all browsers)
  - Blinking badge when update is available
  - One-click OTA flash via emonWifi (emonTx6 / emonPi3 only, requires UART SAM-BA bootloader)
  - Bootloader auto-detection: contextual notice shows setup steps or a green "ready" indicator based on the active bootloader
  - **Switch back to USB/UF2 bootloader**: when the UART bootloader is active, a dedicated Bootloader card lets you revert to the UF2 bootloader from the UI (with inline confirmation), without needing a USB cable
- **No-response Detection**: Shows a warning if the device doesn't respond within 10 seconds, with guidance for emonTx4/5 users (serial jumper must be removed)
- **RF Power Warning**: Safety warning when setting RF power to high levels (7 dBm+)
- **Multi-language**: Supports English, French, German, Italian, and Spanish

## Requirements

- Home Assistant 2026.12.0 or newer
- **ESPHome Integration** installed in Home Assistant (Settings > Devices & Services > Add Integration > ESPHome)
- ESPHome **development version** (2027.1.0-dev or later), until the ESPHome release that can share the emonTx serial port
- An [**emonWifi**](https://github.com/openenergymonitor/emonWiFi) (ESP32-C3 Mini) added to the ESPHome integration and showing as "Online". Can be purchased from the [OpenEnergyMonitor shop](https://shop.openenergymonitor.com/emonwifi/)
- The [ESPHome package](#esphome-setup) of this integration in the configuration of the emonWifi
- An emonTx/emonPi device connected to the emonWifi via UART

> **Note**: If using a different ESP32 board, some settings (board type, GPIO pins) may need to be adjusted.

## Installation

### With HACS (Recommended)

1. Install the integration through HACS using the button below or by adding `https://github.com/FredM67/ha-emon-config` to HACS as a custom repository.

   [![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=FredM67&repository=ha-emon-config&category=integration)

2. Restart Home Assistant
3. Go to Settings > Devices & Services > Add Integration > Search for "emonPi/Tx Configuration"

### Manual Installation

1. Download this repository
2. Copy the `custom_components/emontx_config` folder to your Home Assistant `config/custom_components/` directory
3. Restart Home Assistant

## Configuration

### ESPHome Setup

The panel talks to your emonPi/Tx through a serial port that ESPHome gives Home Assistant. This repository provides the configuration for it as an [ESPHome package](https://esphome.io/components/packages/): you add one of these two files to your device, according to the board it is connected to.

| Your board | Package | What you get |
|---|---|---|
| emonTx6, emonPi3 | [`esphome/emontx.yaml`](esphome/emontx.yaml) | the panel and firmware updates |
| emonTx4, emonTx5, emonPi2 | [`esphome/emontx-legacy.yaml`](esphome/emontx-legacy.yaml) | the panel (no firmware updates) |

For an emonTx6 or emonPi3:

```yaml
packages:
  emontx: github://FredM67/ha-emon-config/esphome/emontx.yaml@v2.0.0-beta.1
```

For an emonTx4, emonTx5 or emonPi2:

```yaml
packages:
  emontx: github://FredM67/ha-emon-config/esphome/emontx-legacy.yaml@v2.0.0-beta.1
```

The part after `@` is the version of this integration the file is taken from: your configuration changes only when you edit it. Your configuration keeps the `uart:` of the emonTx, with both pins, and your sensors.

> **Temporary**: the ESPHome feature the packages rely on is not released yet. Until it is merged, each package loads the `emontx` component from the `emontx-shared-uart` branch of [`FredM67/esphome`](https://github.com/FredM67/esphome/tree/emontx-shared-uart) (you have nothing to add for that), and needs the ESPHome development version.

#### New to ESPHome? Start Here

If you haven't used ESPHome before, follow these steps:

1. **Install the ESPHome Add-on** (if using Home Assistant OS):
   - Go to Settings > Add-ons > Add-on Store
   - Search for "ESPHome" and install it
   - Start the add-on and click "Open Web UI"

2. **Create a New Device**:
   - In the ESPHome dashboard, click "+ New Device"
   - Click "Continue" on the welcome screen
   - Enter a name for your device (e.g., `emonwifi`)
   - Select "ESP32-C3" as the device type
   - Click "Skip" when asked to install (we'll edit the config first)

3. **Edit the Configuration**:
   - Click "Edit" on your newly created device
   - Replace or modify the generated YAML with the configuration below
   - Adjust the GPIO pins for your specific board
   - Click "Save" then "Install"

4. **Install the Firmware**:
   - For first-time installation, use "Plug into this computer" or "Manual download"
   - For subsequent updates, use "Wirelessly" (OTA)

5. **Add to Home Assistant**:
   - Go to Settings > Devices & Services
   - ESPHome devices are usually auto-discovered
   - If not, click "Add Integration" > "ESPHome" and enter the device IP

#### Complete Example Configuration

Here's a complete ESPHome configuration file for the emonWifi with an emonTx6 or emonPi3 (for an emonTx4, emonTx5 or emonPi2, use the other package file):

```yaml
esphome:
  name: emonwifi
  friendly_name: emonWifi

esp32:
  board: esp32-c3-devkitm-1
  framework:
    type: esp-idf

# Enable logging
logger:

# Enable Home Assistant API with encryption
api:
  encryption:
    key: "your-32-byte-base64-key-here"  # See note below

# Enable Over-The-Air updates
ota:
  platform: esphome

wifi:
  ssid: !secret wifi_ssid
  password: !secret wifi_password

# UART connection to emonTx/emonPi
uart:
  id: emontx_uart
  rx_pin: GPIO20  # Adjust for your board
  tx_pin: GPIO21  # Adjust for your board
  baud_rate: 115200
  rx_buffer_size: 2048

# The serial port for the panel, and the firmware update
packages:
  emontx: github://FredM67/ha-emon-config/esphome/emontx.yaml@v2.0.0-beta.1
```

#### API Encryption Key

The `api.encryption.key` is required for secure communication between ESPHome and Home Assistant. You have two options:

1. **Generate a new key**: When you create a new ESPHome device through the Home Assistant ESPHome add-on, it automatically generates an encryption key for you. You can find it in your device's YAML configuration.

2. **Use secrets**: Store the key in your `secrets.yaml` file and reference it with `!secret api_encryption_key`:
   ```yaml
   api:
     encryption:
       key: !secret api_encryption_key
   ```

To generate a new key manually, you can use: `openssl rand -base64 32`

#### Minimal Addition to Existing Config

If you already have an ESPHome device configured for your emonPi/Tx, you only need the `packages:` line of the table above, next to your `uart:`:

```yaml
uart:
  id: emontx_uart
  rx_pin: GPIO20
  tx_pin: GPIO21
  baud_rate: 115200
  rx_buffer_size: 2048

packages:
  emontx: github://FredM67/ha-emon-config/esphome/emontx.yaml@v2.0.0-beta.1
```

If your UART has another ID, tell the package:

```yaml
substitutions:
  emontx_uart_id: my_uart
```

Sensors of the `emontx` platform work as before. The package declares the `emontx:` hub, so do not give an `emontx:` block of your own another `id`.

> **Security**: the package gives whoever can use the API of the device a serial line to the emonTx and, with `emontx.yaml`, the means to flash it. Keep the API encrypted (`api: encryption:`).

### Home Assistant Setup

**Prerequisites:** Ensure the ESPHome integration is installed and your ESP32 device is added and showing as "Online" in Settings > Devices & Services > ESPHome.

1. Go to Settings > Devices & Services
2. Click "Add Integration"
3. Search for "emonPi/Tx Configuration"

There is no device to pick here: the panel finds the ESPHome devices that have the emonPi/Tx serial port by itself.

## Usage

After installation, a new panel called "emonPi/Tx Config" will appear in the Home Assistant sidebar.

### Device Config Tab

The main configuration interface with three sub-tabs:

#### Energy Sensors
- **CT Channels**: Configure calibration (CT Type), phase lead, and friendly name for each current channel
- **Voltage Channels**: Enable/disable, calibrate, and name voltage inputs (for 3-phase systems)
- **Bulk Configuration**: Apply the same CT type and settings to multiple channels at once

#### Other Sensors
- **OPA Channels**: Configure OneWire or Pulse input modes with optional pull-up and debounce period
- **Temperature Sensors**: DS18B20 sensor management with 8-slot grid layout
  - Scan for connected sensors on the OneWire bus
  - Drag-and-drop sensors between slots to reassign
  - Dropdown selector for slot reassignment
  - Status indicators: matched (✓), pending (⏳), modified (✎), new (★), missing (⚠)
  - Selectable/copyable sensor addresses
  - Clear individual slots or all slots at once
  - Restore saved sensor mappings from device memory
  - Save mappings to device memory (with warning if pending changes exist)
  - Slot changes use the "Apply/Discard" workflow
  - Reliable list parsing using firmware `[end]` markers
- **Channel Names Backup**: Export/Import friendly names as JSON for backup or migration

#### Other Settings
- **Radio Settings**: Configure RF module (node ID, group, band, power, format)
  - Warning displayed when setting RF power to high levels (7 dBm+)
- **Datalog Interval**: Set the reporting interval
- **JSON Output**: Enable/disable JSON serial format

**Buttons:**
- **Apply**: Send pending configuration changes to the device
- **Discard**: Revert to the last applied configuration
- **Save to Flash**: Save configuration to EEPROM (sends `s` command)
- **Zero Energy**: Reset all energy counters
- **Reset Defaults**: Restore factory settings
- **Reload Config**: Read current configuration from the device
- **Generate YAML**: Generate ESPHome sensor configuration using friendly names

**Pending Changes Bar:**
When you modify settings, a floating bar appears at the bottom showing the number of pending changes. Click "Apply" to send them to the device or "Discard" to revert.

**Other features:**
- **Device selector**: Switch between multiple emonPi/Tx devices (dropdown in status bar). It also lists the devices that are offline, or still have the 1.x configuration
- **Unsaved changes warning**: Banner appears when configuration changes haven't been saved to flash

### Serial Terminal Tab

A full serial terminal for direct communication:

- **Terminal Output**: Shows all received data from the emonPi/Tx (resizable window)
- **Command Input**: Type commands to send to the emonPi/Tx
- **Quick Commands**: Buttons for common commands (l, v, s, ?)
- **Toolbar**: Autoscroll toggle, copy to clipboard, download log, clear terminal

### Firmware Update Tab

For the emonTx6 and emonPi3 with the `emontx.yaml` package. Manage emon32-fw firmware directly from the UI:

- **Check frequency**: Configure automatic update checks (Never / Daily / Weekly / Monthly)
- **Check Now**: Fetches the latest stable release from GitHub immediately
- A blinking badge appears in the tab bar when a newer version is available
- **Bootloader detection** (emonTx6 / emonPi3): the `l` command response is parsed to identify the active bootloader
  - `uart` (SAM-BA): a green notice confirms the device is ready for OTA flashing
  - `usb` (UF2) or unknown: a yellow notice explains the one-time USB setup needed to switch to the UART bootloader
- **Flash Firmware**: Sends the `.bin` to the device over the air via emonWifi (~2 min, do not power off)
  - A progress bar tracks the flash; the device reboots automatically on completion
- Home Assistant also shows the "emonTx firmware" update of the device, which installs the latest emon32-fw release

#### Advanced Mode

Enable the **Advanced Mode** checkbox to access additional flashing options:

- **Custom GitHub repository**: override the default `openenergymonitor/emon32-fw` source to fetch releases from a fork or alternative repo; a **Check Now** button re-fetches the release list from the new repo
- **Version selector**: pick any specific release (newest first) instead of always flashing the latest; the latest version is labelled for convenience
- **Direct `.bin` URL**: paste any URL to a firmware binary to bypass the release list entirely — useful for testing pre-release or custom builds; when set, it takes precedence over the version selector and an orange warning is shown

#### Bootloader card

When the UART SAM-BA bootloader is active, a separate **Bootloader** section appears below the Firmware Update card:

- **Switch back to USB bootloader**: reverts the device to the UF2/USB bootloader without a USB cable
  - An inline confirmation panel (red-tinted, no browser dialog) explains the consequences before proceeding
  - After flashing, OTA firmware updates will no longer work until the UART bootloader is re-applied via USB
  - The device reboots automatically and the green "ready" badge disappears

### Live Data Tab

Real-time display of all sensor values received from the emonPi/Tx, grouped by type:
- **Voltage** (V1-V3, depending on single/three phase)
- **Power** (P1-P12, depending on device)
- **Energy** (E1-E12, depending on device)
- **Other sensors**: temperature, pulse, message counter (MSG)

Inactive channels are displayed with a strikethrough indicator.

### Accumulators Tab

View and manage energy and pulse accumulators stored on the device:
- **Energy Accumulators**: View current Wh values for each CT channel
- **Pulse Accumulators**: View pulse counts for OPA channels configured as pulse inputs
- **Individual Reset**: Zero individual accumulators with confirmation
- **Zero All**: Reset all accumulators at once

## Known Limits

- **The result of a flash is not reported yet** (temporary, until a coming ESPHome change). The Firmware tab ends every flash with "The flash has ended, but this ESPHome version does not report its result. Check the firmware version shown above, or the ESPHome log." This does not mean that the flash failed: once the emonPi/Tx has restarted, the panel reads its configuration again, and the firmware version shown tells whether the new one is installed (press **Reload Config** if it does not update). After a switch back to the USB bootloader, check the ESPHome log instead.
- **Flashing needs the panel inside Home Assistant.** When the panel cannot use Home Assistant's own connection and falls back to a direct WebSocket, the Flash Firmware button is disabled.
- **A flash already running is not shown** by a panel opened during it: the Firmware tab appears once the device has answered, which it does not do while it is being flashed.
- **Any Home Assistant user can flash.** The action `esphome.<device>_flash_emontx` of the package is not restricted to administrators, and it takes any firmware address. The panel and the `emontx_config.send_command` service are for administrators only.
- **Confirmations through the service.** With `emontx_config.send_command`, a command that asks for confirmation, such as `z` (zero the counters) followed by `y`, works only if both come through the service, and quickly: the emonTx waits 30 seconds at most, and unless a panel is open, the port closes 10 seconds after a call, which cancels the question when it opens again. A `y` is also refused within 30 seconds of a command sent by someone else.

## Documentation

For detailed information about emonTx/emonPi devices, firmware configuration, and hardware specifications:

- **[emonPi/Tx Documentation](https://docs.openenergymonitor.org/)** - Complete hardware and firmware guide
- **[OpenEnergyMonitor Community](https://community.openenergymonitor.org/)** - Community forum for support

## Common emonPi/Tx Commands

| Command | Description |
|---------|-------------|
| `l` | List all configuration parameters |
| `v` | Show firmware version |
| `s` | Save configuration to EEPROM |
| `?` | Show help with available commands |
| `d` | Reset to default values |
| `z` | Zero energy counters (requires `y` confirmation) |
| `k<n> <ical> <ilead>` | Set CT channel calibration |
| `ol` | List found OneWire temperature sensors on bus |
| `on` | List saved temperature sensor addresses in NVM |
| `oh` | Save (hold) current temperature sensor slot mapping to NVM |

Refer to the [emonTx documentation](https://docs.openenergymonitor.org/) for a complete list of commands.

## Troubleshooting

### No device found

- **First**, ensure the ESPHome integration is installed in Home Assistant
- Verify your ESP32 device is added to the ESPHome integration and shows as "Online"
- Check that the API encryption key matches between ESPHome firmware and Home Assistant
- Verify that your ESPHome configuration includes one of the two [packages](#esphome-setup), and that this configuration is the one installed on the device
- Keep the name of the serial port (`emontx`): the panel finds the emonTx by it

### "Old configuration" notice

The device still runs the 1.x configuration. Follow [Moving to version 2.0](MIGRATION.md).

### No data received

- Check the UART connections between ESP32 and emonTx
- Verify the baud rate is correct (115200 by default)
- Look at the Serial Terminal tab: `ESPHome: the port is paused, commands are dropped` means ESPHome has paused the port (`emontx.pause`, or a firmware update)
- If you recently renamed your ESPHome device, hard refresh the browser (Ctrl+Shift+R) to reload the frontend
- Look at the ESPHome logs for any errors

### Config not loading / Commands not working

- Verify the TX pin is connected and configured in ESPHome
- Monitor the serial output with an FTDI adapter to verify commands are being sent
- **emonTx4/5 users**: The serial jumper must be removed (unsoldered or broken) for the emonWifi to communicate with the board. Without this, the device will not respond to commands. A red warning will appear on the Config tab after 10 seconds if no response is received

### The Firmware Update tab is missing

The tab is shown for an emonTx6 or emonPi3 whose device has the "emonTx firmware" update entity, once the device has answered. Check that you use `emontx.yaml` (not `emontx-legacy.yaml`), that the entity is not disabled, and that its name was not changed. After enabling the update entity or changing the package, reload the panel page.

### "OTA flash service not available" warning

The `esphome.<device>_flash_emontx` action is not registered in Home Assistant. Install a configuration with the `emontx.yaml` package on the device, and check that the ESPHome integration shows it as connected.

### OTA firmware flash fails or Flash button is missing

- The **Flash Firmware** button is only enabled after a firmware check finds a `.bin` asset in the latest GitHub release
- A failed flash shows its reason under the button (not yet: see [Known Limits](#known-limits))
- OTA flashing requires the **UART SAM-BA bootloader** (not the default UF2 bootloader shipped on new devices)
- If the yellow "One-time USB setup required" notice is shown, you need to switch the bootloader once via USB:
  1. Connect the device via USB
  2. Copy `change-bootloader-uart.uf2` from the [emon32-fw release](https://github.com/openenergymonitor/emon32-fw/releases) onto the `EMONBOOT` drive
  3. Eject the drive — the device reboots with the UART bootloader active
  4. Reload the Config tab; the notice should turn green
- After switching, the bootloader change is permanent — the USB step does not need to be repeated

### Switching back to the USB/UF2 bootloader

If you want to revert to the UF2 bootloader (e.g. to use drag-and-drop USB firmware updates again):

- When the UART bootloader is active, use the **Bootloader** card in the Firmware Update tab — no USB cable needed
- After confirming, the device flashes `change-bootloader-usb.bin`
- Once reverted, OTA firmware updates will not work until you re-apply the UART bootloader via USB

### Phase values showing incorrect numbers

- Make sure your ESPHome component is up to date (clean build and reinstall)
- Hard refresh the browser (Ctrl+Shift+R) to clear cached panel files

## Support

- [GitHub Issues](https://github.com/FredM67/ha-emon-config/issues)
- [OpenEnergyMonitor Community](https://community.openenergymonitor.org/)

## License

GPL-3.0 License - See LICENSE file for details.

## Credits

- [OpenEnergyMonitor](https://openenergymonitor.org/) for the emonTx hardware and firmware
- [ESPHome](https://esphome.io/) for the amazing IoT framework
