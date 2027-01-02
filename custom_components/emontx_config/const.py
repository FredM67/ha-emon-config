"""Constants for the emonPi/Tx Configuration integration."""

DOMAIN = "emontx_config"

# Event names
EVENT_EMONTX_RAW = "esphome.emontx_raw"

# Service names
SERVICE_SEND_COMMAND = "send_command"

# Repair issue announcing that version 2.0 needs a new ESPHome configuration
ISSUE_V2_MIGRATION = "v2_migration"
MIGRATION_URL = "https://github.com/FredM67/ha-emon-config/blob/main/MIGRATION.md"
