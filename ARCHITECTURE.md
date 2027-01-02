# Architecture Documentation

This document describes the technical architecture of the emonPi/Tx Configuration integration for Home Assistant.

## Overview

The integration consists of two main parts:
1. **Backend (Python)**: Home Assistant integration that registers the panel, opens the serial port of the device, and manages configuration storage
2. **Frontend (Vue.js)**: Single-page application displayed in an iframe that provides the user interface

## Communication Flow

```mermaid
flowchart TB
    A[Frontend - Vue.js] <--> B[Home Assistant - WebSocket]
    B <--> C[emontx_config - port session]
    C <-->|serialx, esphome-hass:// URL| D[ESPHome - serial proxy]
    D <--> E[ESPHome - emontx hub, shared_uart]
    E <-->|UART| F[emonPi/Tx]
```

Commands flow down, responses flow back up.

1. The panel subscribes to the port of the selected device
2. The backend opens the port while at least one panel (or a service call) needs it
3. A command is written to the port and reaches the emonPi/Tx through ESPHome
4. Every line of the emonPi/Tx is sent to each subscribed panel

## Project Structure

```
ha-emon-config/
├── custom_components/
│   └── emontx_config/
│       ├── __init__.py          # Integration setup, service, settings commands
│       ├── port.py              # Shared serial port sessions
│       ├── devices.py           # Device discovery and state
│       ├── websocket.py         # Device list, port subscription, send command
│       ├── config_flow.py       # Configuration flow for setup wizard
│       ├── const.py             # Constants (domain, port name)
│       ├── manifest.json        # Integration metadata
│       ├── services.yaml        # Service definitions
│       ├── strings.json         # Config flow strings (reference)
│       ├── icon.png             # Integration icon
│       ├── icon@2x.png          # Integration icon (retina)
│       ├── translations/        # Config flow translations
│       │   ├── en.json
│       │   ├── fr.json
│       │   ├── de.json
│       │   ├── it.json
│       │   └── es.json
│       └── frontend/            # Vue.js frontend application
│           ├── panel.html       # Main entry point
│           ├── panel.css        # Global styles
│           ├── components/      # Vue components
│           │   ├── config-tab.js
│           │   ├── terminal-tab.js
│           │   ├── live-data-tab.js
│           │   ├── accumulators-tab.js
│           │   ├── firmware-tab.js
│           │   ├── temp-sensors-section.js
│           │   ├── modals.js
│           │   ├── lock-banner.js
│           │   └── device-notice.js
│           ├── mixins/          # Vue mixins (shared logic)
│           │   ├── connection.js
│           │   ├── devices.js
│           │   ├── data-parser.js
│           │   ├── config-commands.js
│           │   ├── yaml-generator.js
│           │   ├── channel-names.js
│           │   └── firmware-update.js
│           └── i18n/            # UI translations
│               ├── en.json
│               ├── fr.json
│               ├── de.json
│               ├── it.json
│               └── es.json
├── esphome/                     # ESPHome packages
│   ├── emontx.yaml              # emonTx6 / emonPi3
│   └── emontx-legacy.yaml       # emonTx4 / emonTx5 / emonPi2
├── hacs.json                    # HACS configuration
├── ARCHITECTURE.md              # This document
└── README.md                    # User documentation
```

## Backend Architecture

### `__init__.py`

- **Panel Registration**: Registers an iframe panel in Home Assistant's sidebar
- **Static File Serving**: Serves frontend files from `/emontx_config_static/`
- **WebSocket Commands**: `emontx_config/get_channel_names` / `save_channel_names` and `get_firmware_settings` / `save_firmware_settings`, stored in the config entry
- **Service Registration**: The admin service `emontx_config.send_command`, which goes through the port session

### `port.py`

`PortManager` keeps one `PortSession` per port. A session opens the port (115200 baud) when the first subscriber arrives, closes it 10 seconds after the last one leaves, reopens a lost port every 5 seconds, cuts the stream into lines and checks commands (63 printable ASCII characters at most, and the guard on `y` confirmations).

### `devices.py`

Lists the ESPHome devices with a serial port named `emontx`, plus those seen before (`offline`) and those with the 1.x action (`old_config`), and finds their firmware update entity.

### `websocket.py`

Admin-only commands:

| Command | Description |
|---|---|
| `emontx_config/list_devices` | The devices and their state |
| `emontx_config/subscribe_port` | `status` and `line` messages of a device's port, and `update` messages from its update entity |
| `emontx_config/send_command` | Writes a command to a port the connection is subscribed to |

### `config_flow.py`

Creates the single config entry. The panel finds the devices itself.

### `const.py`

`DOMAIN`, `SERVICE_SEND_COMMAND`, `PORT_NAME`, `CONF_KNOWN_DEVICES`.

## Frontend Architecture

The frontend is a Vue.js 3 application loaded in an iframe. It communicates with Home Assistant via the WebSocket API.

### Entry Point: `panel.html`

- Loads Vue.js from `frontend/vendor/` (no CDN)
- Loads all components, mixins, and styles
- Initializes the main Vue instance with:
  - Data properties for device state, UI state, translations
  - Computed properties for derived state
  - Lifecycle hooks for initialization

### Components (`components/`)

| File | Description |
|------|-------------|
| `config-tab.js` | Main configuration interface with sub-tabs for energy sensors, other sensors, and settings |
| `terminal-tab.js` | Serial terminal for direct command input/output |
| `live-data-tab.js` | Real-time display of sensor values |
| `accumulators-tab.js` | Energy and pulse accumulator management |
| `firmware-tab.js` | Firmware update UI (version check, OTA flash) |
| `temp-sensors-section.js` | DS18B20 slot assignment |
| `lock-banner.js` | Warning while the device is locked |
| `device-notice.js` | Shown instead of the tabs while the device cannot be used (old configuration, offline, none found) |
| `modals.js` | Modal dialogs (zero confirmation, RF power warning, bulk CT settings, YAML generator) |

### Mixins (`mixins/`)

Mixins extract reusable logic from the main Vue instance:

| File | Description |
|------|-------------|
| `connection.js` | Connection to Home Assistant and port subscription |
| `devices.js` | Device list, selected device and its notice |
| `data-parser.js` | Parsing device responses (config data, live data) |
| `config-commands.js` | Methods for sending configuration commands to device |
| `yaml-generator.js` | ESPHome YAML configuration generation |
| `channel-names.js` | Channel name management (load, save, export, import) |
| `firmware-update.js` | Release check on GitHub and the OTA flash |

### Internationalization (`i18n/`)

UI translations in JSON format:
- `en.json` - English (default)
- `fr.json` - French
- `de.json` - German
- `it.json` - Italian
- `es.json` - Spanish

Language is auto-detected from Home Assistant settings.

## Data Flow Details

### Sending Commands to Device

```javascript
// Frontend (Vue.js), through the command queue
this.sendCommand('l', { expect: 'list-end' });

// which ends in
this.hass.callWS({ type: 'emontx_config/send_command', device: 'emonwifi', command: 'l' });

// The port session writes the command followed by LF
```

### Receiving Data from Device

```javascript
this.hass.connection.subscribeMessage(callback,
    { type: 'emontx_config/subscribe_port', device: 'emonwifi' }, { resubscribe: false });

// Messages:
{ type: 'status', connected: true, reason: null }   // or 'unavailable', 'lost', 'closed'
{ type: 'line', line: 'MSG:1,V1:240.5,...' }
{ type: 'update', in_progress: false, percentage: null, installed_version: '...' }
```

`data-parser.js` parses the lines: live data, the multi-line answer to `l`, the version, and acknowledgments.

### Firmware Flash

The panel calls `esphome.<device>_flash_emontx` with `{url, firmware_sha256: ''}`. The `emontx` update platform downloads and flashes the file; its update entity gives the progress, and a line on the port the result (`ESPHome: firmware update done` or `ESPHome: firmware update failed: <reason>`).

### Channel Names Storage

Channel names are stored in the config entry's `options`:

```python
# Backend stores in config entry
entry.options = {
    "channel_names": {
        "device_name": {
            "ct": {"1": "Kitchen", "2": "Living Room"},
            "voltage": {"1": "Main Supply"},
            "opa": {},
            "temp": {"28-abc123": "Outside"}
        }
    }
}
```

## Styling

`panel.css` provides:
- Responsive layout (mobile-friendly)
- Card-based UI components
- Terminal styling (dark theme)
- Tab navigation
- Form elements and buttons
- Modal overlays
- Status indicators
- Floating action bar for pending changes

## Adding New Features

### Adding a New Tab

1. Create component in `components/new-tab.js`
2. Register component in `panel.html`
3. Add tab button and content area
4. Add translations in all `i18n/*.json` files

### Adding a New Configuration Option

1. Add parsing logic in `mixins/data-parser.js`
2. Add UI controls in appropriate component
3. Add command sending in `mixins/config-commands.js`
4. Update translations

### Adding a New Language

1. Copy `i18n/en.json` to `i18n/xx.json`
2. Translate all strings
3. Add language code to detection in `panel.html` (`detectLanguage` method)
4. Copy `translations/en.json` to `translations/xx.json` for config flow

## Dependencies

- **Home Assistant**: 2026.12.0+, with the `esphome`, `http` and `usb` integrations
- **ESPHome**: 2027.1.0-dev or later, with one of the packages in `esphome/`
- **Vue.js**: 3, shipped in `frontend/vendor/`

## Build & Development

No build step required. To develop:

1. Clone the repository
2. Copy `custom_components/emontx_config` to your HA `config/custom_components/`
3. Restart Home Assistant
4. Edit files and hard-refresh browser (Ctrl+Shift+R) to see changes

Frontend files are served with `cache_headers=False` for easier development. Tests: `pytest` and `python scripts/check_i18n.py`.

## ESPHome Side

Both packages configure the `emontx` hub with `shared_uart`, and a `serial_proxy` named `emontx` on it. The hub stays the only user of the real UART, so sensors keep updating while the port is open. `emontx.yaml` adds `http_request`, the `emontx` update platform and the `flash_emontx` action.

The `emontx` component with `shared_uart` is not in ESPHome yet: the packages load it from the `emontx-shared-uart` branch of `FredM67/esphome` until the pull request is merged (temporary).

## State Management

The Vue.js frontend manages device state through several key data structures.

### Device State

```javascript
device: {
  // Device info
  firmware: '',
  hardware: '',        // 'emonTx5', 'emonPi3', etc.
  firmware_version: '',

  // Voltage channels (up to 3 for 3-phase)
  vchannels: [
    { vcal: 100, vphase: 0, active: true, voltage: '' }
  ],

  // Current channels (up to 12)
  ichannels: [
    { ical: 100, ilead: 0, vchan1: 1, vchan2: 1, active: true }
  ],

  // OPA channels (OneWire/Pulse)
  opa: [
    { active: true, func: 'o', pullUp: true, period: 100 }
  ],

  // Temperature sensors
  tempSensors: [
    { addr: '28-abc123', temp: 21.5 }
  ],

  // Radio settings
  RF: false,
  rfNode: '',
  rfGroup: '',
  // ... more settings
}
```

### Pending Changes Detection

The integration tracks changes by comparing current state to original:

```javascript
// Stored when config is first received
originalDevice: { /* deep copy of device */ }

// Computed property detects differences
hasPendingChanges() {
  return this.pendingChangesList.length > 0;
}

pendingChangesList() {
  // Compares device vs originalDevice
  // Returns array of { type: 'ichannel', index: 0 }, etc.
}
```

### Channel Names

Channel names are stored per-device in Home Assistant's config entry:

```javascript
// In-memory structure
channelNames: {
  ct: { "1": "Kitchen", "2": "Living Room" },
  voltage: { "1": "Main Supply" },
  opa: { "1": "Gas Meter" },
  temp: { "28-abc123": "Outside" }
}

// Persisted via WebSocket
allChannelNames: {
  "emontx6": { ct: {}, voltage: {}, opa: {}, temp: {} },
  "emontx_garage": { ct: {}, voltage: {}, opa: {}, temp: {} }
}
```

## Troubleshooting for Developers

### Browser Console

Open browser developer tools (F12) to see:
- WebSocket messages to/from Home Assistant
- JavaScript errors
- Console logs from the frontend

### Home Assistant Logs

Enable debug logging for the integration:

```yaml
# configuration.yaml
logger:
  default: info
  logs:
    custom_components.emontx_config: debug
```

View logs in Settings → System → Logs, or via:
```bash
tail -f config/home-assistant.log | grep emontx
```

### ESPHome Logs

Monitor ESPHome device logs to see commands dropped by the hub and firmware update messages:

```bash
esphome logs <device>.yaml
```

### Common Issues

| Issue | Solution |
|-------|----------|
| UI changes not appearing | Hard refresh browser (Ctrl+Shift+R) |
| WebSocket not connecting | Check Home Assistant is running, check browser console for errors |
| Device not listed | Check that a package of `esphome/` is installed on the device and that it is connected to Home Assistant |
| Commands not reaching device | Check the Serial Terminal and the ESPHome logs |
| Panel not showing in sidebar | Restart Home Assistant after installation |

### Debugging Tips

1. **Test commands manually**: Use Home Assistant Developer Tools → Actions to call `emontx_config.send_command`

2. **Watch the lines**: The Serial Terminal tab shows everything received on the port

3. **Check the flash action**: Developer Tools → Actions, search for `flash_emontx`

4. **Vue DevTools**: Install Vue.js DevTools browser extension to inspect component state
