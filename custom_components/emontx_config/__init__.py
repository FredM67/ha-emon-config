"""emonPi/Tx Configuration integration for Home Assistant.

This integration provides a web-based configuration interface for OpenEnergyMonitor
emonTx devices connected via an ESP32 serial bridge running ESPHome.
"""
from __future__ import annotations

import logging
import os
from typing import Any

from homeassistant.components import frontend, websocket_api
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.helpers import config_validation as cv, issue_registry as ir
from homeassistant.helpers.service import async_register_admin_service
from homeassistant.helpers.typing import ConfigType
from homeassistant.loader import async_get_integration
import voluptuous as vol

from .const import DOMAIN, EVENT_EMONTX_RAW, ISSUE_V2_MIGRATION, MIGRATION_URL

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

# Keys for storing data in config entry options
CONF_CHANNEL_NAMES = "channel_names"
CONF_FIRMWARE_SETTINGS = "firmware_settings"

# Flags to track if commands/services have been registered
WEBSOCKET_REGISTERED = "websocket_registered"
SERVICE_REGISTERED = "service_registered"
STATIC_REGISTERED = "static_registered"
FLAGS = (WEBSOCKET_REGISTERED, SERVICE_REGISTERED, STATIC_REGISTERED)

MAX_NAME_LENGTH = 100
MAX_URL_LENGTH = 500

_name = vol.All(str, vol.Length(max=MAX_NAME_LENGTH))
_opt_str = vol.Any(None, vol.All(str, vol.Length(max=MAX_URL_LENGTH)))

# { device: { "ct" | "voltage" | "opa" | "temp" | ...: { channel key: name } } }
CHANNEL_NAMES_SCHEMA = vol.Schema({_name: {_name: {_name: _name}}})

FIRMWARE_SETTINGS_SCHEMA = vol.Schema(
    {
        vol.Optional("check_frequency"): _opt_str,
        vol.Optional("last_check"): vol.Any(None, vol.Coerce(float)),
        vol.Optional("latest_version"): _opt_str,
        vol.Optional("latest_bin_url"): _opt_str,
        vol.Optional("update_available"): vol.Any(None, bool),
        vol.Optional("firmware_repo"): _opt_str,
        vol.Optional("firmware_direct_url"): _opt_str,
    },
    extra=vol.REMOVE_EXTRA,
)

SEND_COMMAND_SCHEMA = vol.Schema(
    {
        # ESPHome device name as used in its service names (esphome.<device>_send_command)
        vol.Required("device"): vol.All(cv.string, vol.Match(r"^[a-z0-9_]+$")),
        vol.Required("command"): vol.All(cv.string, vol.Length(min=1, max=200)),
    }
)

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = []


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Set up the emonPi/Tx Configuration component."""
    # Clear domain data on (re)load to ensure fresh registration of services/websocket
    hass.data[DOMAIN] = {}
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up emonPi/Tx Configuration from a config entry."""
    hass.data.setdefault(DOMAIN, {})

    # Register WebSocket commands once (on first config entry setup)
    if not hass.data[DOMAIN].get(WEBSOCKET_REGISTERED):
        websocket_api.async_register_command(hass, websocket_get_channel_names)
        websocket_api.async_register_command(hass, websocket_save_channel_names)
        websocket_api.async_register_command(hass, websocket_get_firmware_settings)
        websocket_api.async_register_command(hass, websocket_save_firmware_settings)
        hass.data[DOMAIN][WEBSOCKET_REGISTERED] = True

    # Store entry data
    hass.data[DOMAIN][entry.entry_id] = {
        "last_data": None,
    }

    # Register the frontend panel
    await _async_register_panel(hass, entry)

    # Version 2.0 drops the emontx_ha_bridge and emontx_updater components: tell the
    # user in Settings > System > Repairs too, where it is seen without opening the panel
    ir.async_create_issue(
        hass,
        DOMAIN,
        ISSUE_V2_MIGRATION,
        is_fixable=False,
        severity=ir.IssueSeverity.WARNING,
        translation_key=ISSUE_V2_MIGRATION,
        learn_more_url=MIGRATION_URL,
    )

    # Set up event listener for emonTx data
    @callback
    def handle_emontx_data(event):
        """Handle emonTx data events from ESPHome."""
        hass.data[DOMAIN][entry.entry_id]["last_data"] = event.data
        _LOGGER.debug("Received emonTx data: %s", event.data)

    # Listen for ESPHome events
    entry.async_on_unload(
        hass.bus.async_listen(EVENT_EMONTX_RAW, handle_emontx_data)
    )

    # Register service to send commands (only once)
    if not hass.data[DOMAIN].get(SERVICE_REGISTERED):
        async def send_command(call: ServiceCall) -> None:
            """Send a command to the emonTx via ESPHome."""
            command = call.data["command"]
            device = call.data["device"]

            # Call the ESPHome service
            await hass.services.async_call(
                "esphome",
                f"{device}_send_command",
                {"command": command},
                blocking=True,
            )
            _LOGGER.debug("Sent command to %s: %s", device, command)

        # Admin only: it can send any serial command (reset, unlock...) to the device
        async_register_admin_service(
            hass, DOMAIN, "send_command", send_command, schema=SEND_COMMAND_SCHEMA
        )
        hass.data[DOMAIN][SERVICE_REGISTERED] = True

    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    # Remove the frontend panel
    frontend.async_remove_panel(hass, "emontx-config")

    ir.async_delete_issue(hass, DOMAIN, ISSUE_V2_MIGRATION)

    # Remove stored data for this entry
    hass.data[DOMAIN].pop(entry.entry_id, None)

    # Check if this was the last entry
    remaining_entries = [
        eid for eid in hass.data[DOMAIN]
        if eid not in FLAGS
    ]
    if not remaining_entries:
        # Unregister service when last entry is removed
        hass.services.async_remove(DOMAIN, "send_command")
        hass.data[DOMAIN][SERVICE_REGISTERED] = False

    return True


async def _async_register_panel(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Register the frontend panel."""
    from homeassistant.components.http import StaticPathConfig

    # Get the path to the frontend files
    frontend_path = os.path.join(os.path.dirname(__file__), "frontend")

    # Register static path for frontend files, once: the route cannot be removed,
    # so registering it again when the entry is reloaded would add a duplicate
    if not hass.data[DOMAIN].get(STATIC_REGISTERED):
        await hass.http.async_register_static_paths(
            [StaticPathConfig("/emontx_config_static", frontend_path, cache_headers=False)]
        )
        hass.data[DOMAIN][STATIC_REGISTERED] = True

    # The version in the URL busts the browser cache: panel.html passes it on to
    # every script and asset, so a new release never runs stale cached files.
    integration = await async_get_integration(hass, DOMAIN)

    # Register the panel
    frontend.async_register_built_in_panel(
        hass,
        component_name="iframe",
        sidebar_title="emonPi/Tx Config",
        sidebar_icon="mdi:lightning-bolt",
        frontend_url_path="emontx-config",
        config={"url": f"/emontx_config_static/panel.html?v={integration.version}"},
        require_admin=True,
    )

    _LOGGER.info("emonPi/Tx Configuration panel registered")


@websocket_api.websocket_command(
    {
        vol.Required("type"): "emontx_config/get_channel_names",
    }
)
@websocket_api.require_admin
@callback
def websocket_get_channel_names(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Get channel names from config entry options."""
    # Find the config entry
    entries = hass.config_entries.async_entries(DOMAIN)
    if not entries:
        connection.send_error(msg["id"], "not_found", "No config entry found")
        return

    entry = entries[0]
    channel_names = entry.options.get(CONF_CHANNEL_NAMES, {})

    connection.send_result(msg["id"], {"channel_names": channel_names})


@websocket_api.websocket_command(
    {
        vol.Required("type"): "emontx_config/save_channel_names",
        vol.Required("channel_names"): CHANNEL_NAMES_SCHEMA,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def websocket_save_channel_names(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Save channel names to config entry options."""
    # Find the config entry
    entries = hass.config_entries.async_entries(DOMAIN)
    if not entries:
        connection.send_error(msg["id"], "not_found", "No config entry found")
        return

    entry = entries[0]
    channel_names = msg["channel_names"]

    # Merge per device: a client that only knows some devices' names (e.g. its
    # initial load failed) must not erase the names of the others
    merged = dict(entry.options.get(CONF_CHANNEL_NAMES, {}))
    merged.update(channel_names)

    new_options = dict(entry.options)
    new_options[CONF_CHANNEL_NAMES] = merged

    # Update the config entry options
    hass.config_entries.async_update_entry(entry, options=new_options)

    _LOGGER.debug("Saved channel names: %s", channel_names)
    connection.send_result(msg["id"], {"success": True})


@websocket_api.websocket_command(
    {
        vol.Required("type"): "emontx_config/get_firmware_settings",
    }
)
@websocket_api.require_admin
@callback
def websocket_get_firmware_settings(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Get firmware check settings from config entry options."""
    entries = hass.config_entries.async_entries(DOMAIN)
    if not entries:
        connection.send_error(msg["id"], "not_found", "No config entry found")
        return

    entry = entries[0]
    firmware_settings = entry.options.get(CONF_FIRMWARE_SETTINGS, {})

    connection.send_result(msg["id"], {"firmware_settings": firmware_settings})


@websocket_api.websocket_command(
    {
        vol.Required("type"): "emontx_config/save_firmware_settings",
        vol.Required("firmware_settings"): FIRMWARE_SETTINGS_SCHEMA,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def websocket_save_firmware_settings(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Save firmware check settings to config entry options."""
    entries = hass.config_entries.async_entries(DOMAIN)
    if not entries:
        connection.send_error(msg["id"], "not_found", "No config entry found")
        return

    entry = entries[0]
    firmware_settings = msg["firmware_settings"]

    new_options = dict(entry.options)
    new_options[CONF_FIRMWARE_SETTINGS] = firmware_settings

    hass.config_entries.async_update_entry(entry, options=new_options)

    _LOGGER.debug("Saved firmware settings: %s", firmware_settings)
    connection.send_result(msg["id"], {"success": True})
