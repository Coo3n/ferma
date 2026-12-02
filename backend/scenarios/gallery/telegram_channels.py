"""Telegram: читает каналы из списка — открывает, листает посты, оставляет последний открытым.

Ничего не публикует. Поиск канала по названию через значок лупы; названия и
подписи значков зависят от языка телефона. Не проверено.
"""
from farm import story

NAME = "Telegram: чтение каналов (по списку)"
DESCRIPTION = "Открывает каналы по списку названий, проверяет открытие и листает посты; последний канал остаётся открытым. Ничего не пишет."
PACKAGE = "org.telegram.messenger"
STEPS = [
    "Открыть Telegram",
    "Взять первый канал из вашего списка",
    "Открыть поиск и ввести название канала",
    "Проверить, что открылся нужный канал",
    "Пролистать посты к старым, с паузой на каждом экране",
    "Оставить последний канал открытым",
    "Перейти к следующему каналу; после последнего начать новый круг",
]
GALLERY = {"platform": "Telegram", "verified": False, "package": PACKAGE}
PARAMS = {
    "channels": {"label": "Каналы (по строке)", "type": "textarea", "default": "",
                 "help": "Название или @имя канала"},
    "scrolls": {"label": "Сколько раз пролистать каждый", "type": "number", "default": 8, "min": 1, "max": 100},
    "rounds": {"label": "Сколько кругов по списку", "type": "number", "default": 1, "min": 1, "max": 20},
}


def run(ctx):
    channels = story.parse_lines(ctx.params["channels"], 100)
    if not channels:
        ctx.fail("список каналов пуст")
    ctx.watch_popups()
    ctx.humanize()
    ctx.unlock()
    ctx.launch_app(PACKAGE)
    if not ctx.wait_app(PACKAGE, timeout=20):
        ctx.fail("Telegram не открылся")
    scrolls = int(ctx.params["scrolls"])
    for _ in ctx.loop(times=int(ctx.params["rounds"]), watch=True):
        for name in channels:
            ctx.log(f"канал: {name}")
            ctx.open_telegram_channel(name)
            for _ in range(scrolls):
                ctx.swipe(0.5, 0.35, 0.5, 0.75, 0.4)    # вниз по экрану = к старым постам
                ctx.pause(1.5, 4)
