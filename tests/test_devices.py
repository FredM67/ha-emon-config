"""Test the list of devices the panel can talk to."""
import re
from pathlib import Path
from unittest.mock import patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.components.usb.models import SerialDevice
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from custom_components.emontx_config.const import CONF_KNOWN_DEVICES, DOMAIN
from custom_components.emontx_config.devices import (
    UPDATE_ENTITY_NAME,
    Device,
    as_dict,
    async_list_devices,
)


@pytest.fixture
def ports():
    """Serial ports Home Assistant reports; tests add to the list."""
    found: list[SerialDevice] = []
    with patch(
        "custom_components.emontx_config.devices.usb.async_scan_serial_ports",
        side_effect=lambda hass: list(found),
    ):
        yield found


@pytest.fixture
def entry(hass: HomeAssistant) -> MockConfigEntry:
    """The config entry of this integration."""
    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    return entry


def _add_esphome(
    hass: HomeAssistant, device_name: str | None = "emontx6-old", title: str = "emonTx6"
) -> MockConfigEntry:
    data = {} if device_name is None else {"device_name": device_name}
    esphome = MockConfigEntry(domain="esphome", data=data, title=title)
    esphome.add_to_hass(hass)
    return esphome


def _url(entry_id: str, query: str = "port_name=emontx") -> str:
    return f"esphome-hass://esphome/{entry_id}?{query}"


def _port(device: str) -> SerialDevice:
    return SerialDevice(
        device=device, serial_number=None, manufacturer=None, description=None
    )


def _add_entity(
    hass: HomeAssistant, esphome: MockConfigEntry, domain: str, unique_id: str
) -> str:
    return (
        er.async_get(hass)
        .async_get_or_create(domain, "esphome", unique_id, config_entry=esphome)
        .entity_id
    )


async def test_ready_device(hass: HomeAssistant, entry, ports):
    """A device with the emontx port is ready, with the address of the port."""
    esphome = _add_esphome(hass)
    ports.append(_port(_url(esphome.entry_id)))

    assert await async_list_devices(hass, entry) == [
        Device(
            name="emontx6_old",
            state="ready",
            entry_id=esphome.entry_id,
            url=_url(esphome.entry_id),
            update_entity_id=None,
        )
    ]


async def test_other_port_names_are_ignored(hass: HomeAssistant, entry, ports):
    """Only ESPHome ports named exactly emontx count."""
    esphome = _add_esphome(hass)
    ports.extend(
        [
            _port(_url(esphome.entry_id, "port_name=zigbee")),
            # A port describing the USB device behind it has no port_name
            _port(_url(esphome.entry_id, "vid=1a86&pid=55d4")),
            _port("/dev/ttyUSB0"),
            _port(_url("no_such_entry")),
        ]
    )

    assert await async_list_devices(hass, entry) == []


async def test_name_from_title_without_device_name(
    hass: HomeAssistant, entry, ports
):
    """An ESPHome entry without device_name is named after its title."""
    esphome = _add_esphome(hass, device_name=None, title="emonTx6 (Garage)")
    ports.append(_port(_url(esphome.entry_id)))

    [device] = await async_list_devices(hass, entry)

    assert device.name == "emontx6__garage_"


async def test_ready_device_is_remembered(hass: HomeAssistant, entry, ports):
    """A ready device is stored, keeping the other options."""
    hass.config_entries.async_update_entry(entry, options={"channel_names": {}})
    esphome = _add_esphome(hass)
    ports.append(_port(_url(esphome.entry_id)))

    await async_list_devices(hass, entry)

    assert entry.options == {
        "channel_names": {},
        CONF_KNOWN_DEVICES: {"emontx6_old": esphome.entry_id},
    }


async def test_options_written_only_on_change(hass: HomeAssistant, entry, ports):
    """Listing the same devices again does not write the entry."""
    esphome = _add_esphome(hass)
    ports.append(_port(_url(esphome.entry_id)))
    await async_list_devices(hass, entry)

    with patch.object(hass.config_entries, "async_update_entry") as update:
        await async_list_devices(hass, entry)

    update.assert_not_called()


async def test_known_device_not_listed_is_offline(
    hass: HomeAssistant, entry, ports
):
    """A remembered device without a port is offline."""
    esphome = _add_esphome(hass)
    ports.append(_port(_url(esphome.entry_id)))
    await async_list_devices(hass, entry)
    ports.clear()

    assert await async_list_devices(hass, entry) == [
        Device("emontx6_old", "offline", esphome.entry_id, None, None)
    ]


async def test_known_device_without_entry_is_forgotten(
    hass: HomeAssistant, entry, ports
):
    """A deleted ESPHome device leaves the list and the options."""
    hass.config_entries.async_update_entry(
        entry, options={CONF_KNOWN_DEVICES: {"emontx6_old": "deleted"}}
    )

    assert await async_list_devices(hass, entry) == []
    assert entry.options[CONF_KNOWN_DEVICES] == {}


async def test_renamed_device_is_forgotten(hass: HomeAssistant, entry, ports):
    """The old name of a renamed ESPHome device does not stay offline."""
    esphome = _add_esphome(hass)
    ports.append(_port(_url(esphome.entry_id)))
    await async_list_devices(hass, entry)
    hass.config_entries.async_update_entry(esphome, data={"device_name": "emontx6"})
    ports.clear()

    assert await async_list_devices(hass, entry) == []
    assert entry.options[CONF_KNOWN_DEVICES] == {}


async def test_new_entry_id_is_remembered(hass: HomeAssistant, entry, ports):
    """A device added to ESPHome again is remembered with its new entry."""
    hass.config_entries.async_update_entry(
        entry, options={CONF_KNOWN_DEVICES: {"emontx6_old": "deleted"}}
    )
    esphome = _add_esphome(hass)
    ports.append(_port(_url(esphome.entry_id)))

    await async_list_devices(hass, entry)

    assert entry.options[CONF_KNOWN_DEVICES] == {"emontx6_old": esphome.entry_id}


async def test_bridge_device_is_old_config(
    hass: HomeAssistant, entry, ports, mock_esphome_service
):
    """A device that still has the bridge action needs the new configuration."""
    assert await async_list_devices(hass, entry) == [
        Device("emonwifi", "old_config", None, None, None)
    ]


async def test_ready_wins_over_old_config(
    hass: HomeAssistant, entry, ports, mock_esphome_service
):
    """A device with the port is ready even if the old action is still there."""
    esphome = _add_esphome(hass, device_name="emonwifi")
    ports.append(_port(_url(esphome.entry_id)))

    [device] = await async_list_devices(hass, entry)

    assert device.state == "ready"


async def test_old_config_wins_over_offline(
    hass: HomeAssistant, entry, ports, mock_esphome_service
):
    """A remembered device back on the bridge is old_config, not offline."""
    esphome = _add_esphome(hass, device_name="emonwifi")
    hass.config_entries.async_update_entry(
        entry, options={CONF_KNOWN_DEVICES: {"emonwifi": esphome.entry_id}}
    )

    [device] = await async_list_devices(hass, entry)

    assert device.state == "old_config"


async def test_devices_are_sorted_by_name(
    hass: HomeAssistant, entry, ports, mock_esphome_service
):
    """The list is sorted by name."""
    for name in ("zulu", "alpha"):
        ports.append(_port(_url(_add_esphome(hass, device_name=name).entry_id)))

    devices = await async_list_devices(hass, entry)

    assert [device.name for device in devices] == ["alpha", "emonwifi", "zulu"]


@pytest.mark.parametrize(
    "unique_id",
    [
        # Current ESPHome integration: <mac>/<sub-device>/<domain>/<name>
        "AA:BB:CC:DD:EE:FF/0/update/emonTx firmware",
        # Not migrated yet: <mac>-<domain>-<object id>
        "AA:BB:CC:DD:EE:FF-update-emontx_firmware",
    ],
)
async def test_update_entity_is_found(
    hass: HomeAssistant, entry, ports, unique_id
):
    """The firmware update entity of the package is reported."""
    esphome = _add_esphome(hass)
    ports.append(_port(_url(esphome.entry_id)))
    # Neither the update entity of the ESPHome dashboard nor another one counts
    _add_entity(hass, esphome, "update", "AA:BB:CC:DD:EE:FF")
    _add_entity(hass, esphome, "update", "AA:BB:CC:DD:EE:FF/0/update/Other")
    entity_id = _add_entity(hass, esphome, "update", unique_id)

    [device] = await async_list_devices(hass, entry)

    assert device.update_entity_id == entity_id


async def test_no_update_entity(hass: HomeAssistant, entry, ports):
    """Without the update entity of the package there is none to report."""
    esphome = _add_esphome(hass)
    ports.append(_port(_url(esphome.entry_id)))
    _add_entity(hass, esphome, "sensor", "AA:BB:CC:DD:EE:FF/0/update/emonTx firmware")

    [device] = await async_list_devices(hass, entry)

    assert device.update_entity_id is None


async def test_disabled_update_entity_is_ignored(
    hass: HomeAssistant, entry, ports
):
    """A disabled update entity has no state, so it is not reported."""
    esphome = _add_esphome(hass)
    ports.append(_port(_url(esphome.entry_id)))
    er.async_get(hass).async_get_or_create(
        "update",
        "esphome",
        "AA:BB:CC:DD:EE:FF/0/update/emonTx firmware",
        config_entry=esphome,
        disabled_by=er.RegistryEntryDisabler.USER,
    )

    [device] = await async_list_devices(hass, entry)

    assert device.update_entity_id is None


def test_package_names_the_update_entity():
    """The name the update entity is found by is the one the package gives it."""
    package = Path(__file__).parent.parent / "esphome" / "emontx.yaml"
    block = re.search(
        r"^update:\n((?:[ #].*\n|\n)+)", package.read_text(encoding="utf-8"), re.M
    )
    names = re.findall(r"^    name: (.+?)\s*$", block.group(1), re.M)

    assert names == [UPDATE_ENTITY_NAME]


def test_as_dict():
    """A device is sent to the panel with all its fields."""
    assert as_dict(Device("emontx", "offline", "abc", None, "update.emontx")) == {
        "name": "emontx",
        "state": "offline",
        "entry_id": "abc",
        "url": None,
        "update_entity_id": "update.emontx",
    }
