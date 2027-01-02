"""Constants for the emonPi/Tx Configuration integration."""

DOMAIN = "emontx_config"

# Service names
SERVICE_SEND_COMMAND = "send_command"

# Name of the serial port ESPHome gives the emonPi/Tx
PORT_NAME = "emontx"

# Option holding the devices once seen with that port: {device name: ESPHome entry id}
CONF_KNOWN_DEVICES = "known_devices"
