"""UPI gateway adapter.

Leave GATEWAY_URL empty -> MOCK mode (test payments via /mockpay/<id>).
For a real gateway, edit ONLY create_payment() and check_payment() below
to match your provider's API. The webhook never trusts the payload: it
just triggers check_payment(), so spoofed callbacks can't mark orders paid.
"""
import aiohttp
import config

MOCK = not config.GATEWAY_URL
MOCK_PAID: set[int] = set()
PAID_WORDS = {"success", "paid", "completed", "complete", "captured"}


async def create_payment(order_id: int, amount: float, user_id: int) -> str:
    if MOCK:
        return f"{config.PUBLIC_URL}/mockpay/{order_id}"
    payload = {
        "api_key": config.GATEWAY_KEY,
        "order_id": f"ORD{order_id}",
        "amount": amount,
        "customer_id": str(user_id),
        "callback_url": f"{config.PUBLIC_URL}/webhook/gateway",
    }
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15)) as s:
        async with s.post(f"{config.GATEWAY_URL}/create", json=payload) as r:
            j = await r.json(content_type=None)
    url = j.get("payment_url") or (j.get("data") or {}).get("payment_url")
    if not url:
        raise RuntimeError(f"gateway create failed: {j}")
    return url


async def check_payment(order_id: int) -> bool:
    if MOCK:
        return order_id in MOCK_PAID
    payload = {"api_key": config.GATEWAY_KEY, "order_id": f"ORD{order_id}"}
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15)) as s:
        async with s.post(f"{config.GATEWAY_URL}/status", json=payload) as r:
            j = await r.json(content_type=None)
    st = j.get("status") or (j.get("data") or {}).get("status") or ""
    return str(st).lower() in PAID_WORDS
