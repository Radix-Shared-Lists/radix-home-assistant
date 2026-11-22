"""Constants for the Radix integration (Plan 3, spec §6.2)."""
from datetime import timedelta

DOMAIN = "radix"
CONF_URL = "url"
CONF_TOKEN = "token"
CONF_IMPORTS = "imports"  # options: [{"source": "<todo entity id>", "list_id": "<radix list id>"}]

DEFAULT_URL = "https://radix.ruggles.us"
SCAN_INTERVAL = timedelta(seconds=30)
IMPORT_INTERVAL = timedelta(seconds=60)

SOURCE_HA = "ha"
SOURCE_HA_IMPORT = "ha_import"
MAX_TEXT = 200   # Radix refuses longer item text
MAX_BATCH = 50   # and more than 50 items in one add
