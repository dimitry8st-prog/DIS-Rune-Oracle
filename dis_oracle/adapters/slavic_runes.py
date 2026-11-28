"""A supplied symbol from the modern Platov–Taranov author catalogue."""

from ..contracts import ContractError, shape, text


MODE = "manual_rune"
PROFILE = "platov-taranov-slavic-runes-v1"
EVENT_PROFILE = "platov-taranov-slavic-runes-event-v1"
SOURCE = "https://ftp.spadok.org.ua/ukraine/history/platov-runy-slavyan.pdf"

# Short readings for reflection, based on the names and themes in the book.
# The catalogue order is bibliographic and has no numerical meaning in the engine.
THEMES = {
    "Мир": "Внутренняя опора, порядок и покровительство.",
    "Чернобог": "Встреча с собственной тенью и выход из прежних ограничений.",
    "Алатырь": "Возвращение к центру и поиску опоры.",
    "Радуга": "Движение по пути и преодоление преград.",
    "Нужда": "Столкновение с ограничениями.",
    "Крада": "Прояснение и осуществление намерения.",
    "Треба": "Осознанный отказ от чего-то ради цели.",
    "Сила": "Целостность и способность действовать.",
    "Ветер": "Вдохновение и творческий поиск.",
    "Берегиня": "Защита, забота и поддержка.",
    "Уд": "Жизненный порыв и созидательная энергия.",
    "Леля": "Интуиция и обновление.",
    "Рок": "Обстоятельства, которые выходят за пределы личного выбора.",
    "Опора": "Устойчивость и опора, к которой можно вернуться.",
    "Даждьбог": "Дар, достаток и плодотворность.",
    "Перун": "Мощь и защита порядка.",
    "Есть": "Жизненное движение и рост.",
    "Исток": "Пауза и скрытый потенциал.",
}


def validate_config(config):
    shape(config, ("mode", "profile", "rune", "received_at", "evidence_ref"))
    if config["mode"] != MODE or config["profile"] not in (PROFILE, EVENT_PROFILE):
        raise ContractError("use the explicit Platov–Taranov Slavic rune profile")
    text(config["rune"], "rune")
    if config["rune"] not in THEMES:
        raise ContractError("rune is absent from the declared Slavic catalogue")
    text(config["evidence_ref"], "evidence_ref")
