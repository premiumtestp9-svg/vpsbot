import os

BOT_TOKEN = os.environ["BOT_TOKEN"]
DATABASE_URL = os.environ["DATABASE_URL"]
ADMIN_IDS = {int(x) for x in os.getenv("ADMIN_IDS", "").replace(" ", "").split(",") if x}
BRAND = os.getenv("BRAND_NAME", "NovaBotHost")
SUPPORT = os.getenv("SUPPORT_USERNAME", "@support").lstrip("@")
PORT = int(os.getenv("PORT", "8080"))
DATA_DIR = os.getenv("DATA_DIR", "/data")

_dom = os.getenv("RAILWAY_PUBLIC_DOMAIN", "")
PUBLIC_URL = (os.getenv("PUBLIC_URL") or (f"https://{_dom}" if _dom else "")).rstrip("/")

GATEWAY_URL = os.getenv("GATEWAY_URL", "").rstrip("/")
GATEWAY_KEY = os.getenv("GATEWAY_KEY", "")
ORDER_TTL_MIN = int(os.getenv("ORDER_TTL_MIN", "15"))
POLL_SECONDS = int(os.getenv("POLL_SECONDS", "12"))
GRANT_BOTS = int(os.getenv("GRANT_BOTS", "1"))
GRANT_RAM = int(os.getenv("GRANT_RAM", "256"))
MAX_UPLOAD_MB = 20
MAX_UNZIP_MB = 60
