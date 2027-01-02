"""The ESPHome devices the panel can talk to, and the state they are in."""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from typing import Any

from yarl import URL

from homeassistant.components import usb
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er

from .const import CONF_KNOWN_DEVICES, PORT_NAME

_ESPHOME_DOMAIN = "esphome"
_URL_PREFIX = "esphome-hass://"
# The action of the bridge configuration that version 2.0 replaces
_OLD_ACTION_SUFFIX = "_send_command"
# The name of the update entity in esphome/emontx.yaml
UPDATE_ENTITY_NAME = "emonTx firmware"
# ESPHome builds the unique id of an entity from its name. The second form is the one
# of registry entries it has not migrated yet.
_UPDATE_UNIQUE_ID_SUFFIXES = (
    f"/update/{UPDATE_ENTITY_NAME}",
    "-update-emontx_firmware",
)


@dataclass(frozen=True)
class Device:
    """A device of the panel."""

    name: str  # as in ESPHome action names: "emontx6_old"
    state: str  # "ready" | "offline" | "old_config"
    entry_id: str | None  # ESPHome config entry; None for old_config
    url: str | None  # port address; only when ready
    update_entity_id: str | None


def as_dict(device: Device) -> dict[str, Any]:
    """Return a device as it is sent to the panel."""
    return asdict(device)


async def async_list_devices(hass: HomeAssistant, entry: ConfigEntry) -> list[Device]:
    """Return the devices sorted by name, and remember those that have the port."""
    ports = await usb.async_scan_serial_ports(hass)
    ready: dict[str, tuple[str, str]] = {}  # name: (ESPHome entry id, url)
    for port in ports:
        if not port.device.startswith(_URL_PREFIX):
            continue
        url = URL(port.device)
        if url.query.get("port_name") != PORT_NAME:
            continue
        entry_id = url.path.lstrip("/")
        if name := _device_name(hass, entry_id):
            ready[name] = (entry_id, port.device)

    known = _update_known_devices(
        hass, entry, {name: entry_id for name, (entry_id, _) in ready.items()}
    )
    old_config = {
        service.removesuffix(_OLD_ACTION_SUFFIX)
        for service in hass.services.async_services_for_domain(_ESPHOME_DOMAIN)
        if service.endswith(_OLD_ACTION_SUFFIX)
    }

    devices = []
    for name in sorted(ready.keys() | old_config | known.keys()):
        url = None
        if name in ready:
            state = "ready"
            entry_id, url = ready[name]
        elif name in old_config:
            state = "old_config"
            entry_id = None
        else:
            state = "offline"
            entry_id = known[name]
        update_entity_id = _update_entity_id(hass, entry_id) if entry_id else None
        devices.append(Device(name, state, entry_id, url, update_entity_id))
    return devices


@callback
def _device_name(hass: HomeAssistant, entry_id: str) -> str | None:
    """Return the name of an ESPHome config entry, None if there is no such entry."""
    esphome = hass.config_entries.async_get_entry(entry_id)
    if esphome is None or esphome.domain != _ESPHOME_DOMAIN:
        return None
    name = esphome.data.get("device_name") or re.sub(
        r"[^a-z0-9]", "_", esphome.title.lower()
    )
    return name.replace("-", "_")


@callback
def _update_known_devices(
    hass: HomeAssistant, entry: ConfigEntry, ready: dict[str, str]
) -> dict[str, str]:
    """Add the ready devices, forget those deleted or renamed, and return the rest."""
    stored = entry.options.get(CONF_KNOWN_DEVICES, {})
    known = {
        name: entry_id
        for name, entry_id in (stored | ready).items()
        if _device_name(hass, entry_id) == name
    }
    if known != stored:
        hass.config_entries.async_update_entry(
            entry, options={**entry.options, CONF_KNOWN_DEVICES: known}
        )
    return known


@callback
def _update_entity_id(hass: HomeAssistant, entry_id: str) -> str | None:
    """Return the firmware update entity of an ESPHome config entry."""
    for entity in er.async_entries_for_config_entry(er.async_get(hass), entry_id):
        if (
            entity.domain == "update"
            and not entity.disabled
            and entity.unique_id.endswith(_UPDATE_UNIQUE_ID_SUFFIXES)
        ):
            return entity.entity_id
    return None
