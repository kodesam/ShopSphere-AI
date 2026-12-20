import os

# Tests use a throwaway in-memory database and never start the background monitor.
os.environ["SHOPSPHERE_DB"] = ":memory:"
os.environ["PRICE_MONITOR_ENABLED"] = "0"
os.environ.pop("NOTIFY_WEBHOOK_URL", None)
