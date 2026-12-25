import asyncio
import logging
from aiohttp import web
from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
import config, db, payments, runner
import admin, user

logging.basicConfig(level=logging.INFO)


async def health(_):
    return web.Response(text="ok")


async def webhook(r: web.Request):
    data = dict(r.query)
    try:
        data.update(await r.json())
    except Exception:
        try:
            data.update(dict(await r.post()))
        except Exception:
            pass
    gw_id = str(data.get("order_id", ""))
    o = await db.order_by_gw(gw_id) if gw_id else None
    if o:  # payload never trusted: re-verified with the gateway
        asyncio.create_task(payments.verify_and_complete(r.app["bot"], o["id"]))
    return web.Response(text="ok")


async def main():
    await db.init()
    runner.init_storage()
    bot = Bot(config.BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    runner.tg = bot
    dp = Dispatcher()
    dp.include_router(admin.router)
    dp.include_router(user.router)

    app = web.Application()
    app["bot"] = bot
    app.router.add_get("/", health)
    app.router.add_route("*", "/webhook/gateway", webhook)
    ar = web.AppRunner(app)
    await ar.setup()
    await web.TCPSite(ar, "0.0.0.0", config.PORT).start()

    await runner.restore()  # bring user bots back after redeploy
    asyncio.create_task(runner.supervisor())
    asyncio.create_task(payments.poller(bot))
    await bot.delete_webhook(drop_pending_updates=True)
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
