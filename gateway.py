"""FamGateway (famgateway.in) UPI adapter. The API key is set from the Telegram admin panel.

A payment counts only if checkout-status says success AND the key-authenticated
verify-order call confirms the same order and amount. Webhooks are never trusted.
"""
import logging
import aiohttp
import config, db

BASE = "https://famgateway.in"
KEY_NAME = "fam_api_key"
log = logging.getLogger("gateway")


async def api_key():
    return await db.get_setting(KEY_NAME)


def _session():
    return aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15))


async def _call(method, path, **kw):
    """-> (http_status, json dict). Never log the URL: it may carry the API key."""
    async with _session() as s:
        async with s.request(method, f"{BASE}{path}", allow_redirects=False, **kw) as r:
            j = await r.json(content_type=None)
            return r.status, j if isinstance(j, dict) else {}


async def test_key(key: str):
    """True = accepted, False = rejected, None = could not check."""
    try:
        code, j = await _call("GET", "/api/get-transactions.php",
                              params={"limit": "1"}, headers={"X-Api-Key": key})
    except Exception as e:
        log.warning("key test failed: %s", type(e).__name__)
        return None
    if code in (401, 403):
        return False
    return True if code == 200 and j.get("status") != "error" else None


async def create_payment(order_id: int, amount: float, user_id: int) -> dict:
    key = await api_key()
    if not key:
        raise RuntimeError("gateway not configured")
    body = {"amount": amount, "customer_name": f"TG{user_id}"}
    if config.PUBLIC_URL:
        body["webhook_url"] = f"{config.PUBLIC_URL}/webhook/gateway"
    code, j = await _call("POST", "/api/create-order", json=body, headers={"X-Api-Key": key})
    d = j.get("data") or {}
    url = str(d.get("checkout_url", ""))
    if code != 200 or j.get("status") != "success" or not d.get("order_id") or not url.startswith(BASE + "/"):
        raise RuntimeError(f"create-order failed: HTTP {code} {j.get('message', '')}")
    return {"gw_id": str(d["order_id"]), "url": url,
            "amount": d.get("payable_amount") or amount, "expires": d.get("expires_at_ist")}


async def check_payment(gw_id: str, amount: float) -> bool:
    key = await api_key()
    if not key or not gw_id:
        return False
    try:
        code, st = await _call("GET", "/api/checkout-status.php", params={"order_id": gw_id})
        if code != 200 or st.get("status") != "success":
            return False
        code, j = await _call("GET", "/api/verify-order.php",
                              params={"order_id": gw_id, "api_key": key}, headers={"X-Api-Key": key})
        d = j.get("data") or j  # the two published docs disagree on the shape
        paid = float(d.get("amount") or st.get("amount") or 0)
        ok = (code == 200 and j.get("status") == "success" and d.get("status", "success") == "success"
              and str(d.get("order_id")) == gw_id and paid > amount - 1)
        if not ok:
            log.warning("order %s: paid at checkout but verify failed: HTTP %s %s", gw_id, code, j)
        return ok
    except Exception as e:
        log.warning("check %s failed: %s", gw_id, type(e).__name__)
        return False
