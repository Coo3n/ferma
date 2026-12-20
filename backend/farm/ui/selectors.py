"""Подбор селектора для узла и оценка его однозначности.

Кандидаты строятся под API сценариев: `ctx.click(**selector)` из
farm/context.py. Правила подъёма к предку описаны в docs/GOTCHAS.md.
"""
from __future__ import annotations

import re

from ..recorder import codegen
from .tree import Node

MAX_LIFT_LEVELS = 4
MAX_LIFT_AREA_RATIO = 4.0
ROOT_AREA = 0.95

# Доля экрана, выше которой узел перестаёт быть кнопкой. Найдено на живом
# приложении: тап по тексту попадал в контейнер на 79% экрана с
# content-desc="Ошибка!". Селектор уникален (matches=1) и потому выглядел
# надёжным, но клик по нему бьёт в центр контейнера, а не туда, куда нажимал
# человек. Уникальность и пригодность — разные вещи.
MAX_CLICK_AREA = 0.25

PRIORITY = ("resourceId", "description", "text")


def _editable(node: Node) -> bool:
    return node.cls.endswith(("EditText", "AutoCompleteTextView"))


def _labeled(node: Node) -> bool:
    return bool(node.resource_id or node.description or node.text)


def resolve_target(nodes: list[Node], node: Node):
    """Узел, по которому строить селектор, и число пройденных вверх уровней.

    Кликабельный предок возвращается и без подписи: подпись для него потом
    ищется у потомков (`resolve_down`), а тап по центру предка — это тап по
    самой кнопке, что точнее тапа по случайному дочернему View.
    """
    # В Compose правая радиокнопка часто не имеет подписи. Нажатие на неё
    # эквивалентно нажатию на всю строку с единственным вариантом.
    if (node.modal_root is not None and node.checkable and node.parent is not None
            and node.cls == "android.widget.RadioButton" and not _labeled(node)):
        row = nodes[node.parent]
        if (row.modal_root == node.modal_root and row.clickable and row.area <= MAX_CLICK_AREA
                and len(row.children) == 2):
            label = nodes[next(i for i in row.children if i != node.id)]
            if (not label.clickable and not label.password and not _editable(label)
                    and label.text and not is_dynamic(label.text)
                    and sum(n.text == label.text for n in nodes) == 1):
                return row, 1
    if node.clickable or _editable(node):
        return node, 0
    current = node
    for level in range(1, MAX_LIFT_LEVELS + 1):
        if current.parent is None:
            break
        parent = nodes[current.parent]
        if parent.modal_root != node.modal_root:
            break
        if parent.area > node.area * MAX_LIFT_AREA_RATIO:
            break
        if parent.area >= ROOT_AREA:
            break
        current = parent
        if current.clickable or _editable(current):
            return current, level
    return node, 0


def resolve_down(nodes: list[Node], node: Node) -> Node | None:
    """Подписанный потомок для узла без подписи.

    Compose-плитки устроены как кликабельный View-контейнер без атрибутов с
    текстом или иконкой внутри. Селектор по потомку у uiautomator2 тапает
    центр потомка — он лежит внутри контейнера, и Android отдаёт касание
    кликабельному родителю (см. docs/GOTCHAS.md про el.click()).

    Порядок обхода — в ширину: подпись верхнего уровня («Одежда») лучше
    вложенного бейджа («−50%»). Среди равных берётся узел с атрибутом
    поприоритетнее: resourceId > description > text.
    """
    queue = list(node.children)
    found: list[Node] = []
    while queue:
        child = nodes[queue.pop(0)]
        # У вложенной кнопки своё действие: нельзя заимствовать его для
        # целой карточки. Введённый текст тоже не служит её подписью.
        if child.password or _editable(child) or (node.clickable and child.clickable):
            continue
        queue.extend(child.children)
        if _labeled(child):
            found.append(child)
    # Декоративная иконка с коротким id часто предшествует тексту кнопки.
    # Сначала пробуем только признаки, переживающие смену таких id.
    for key in PRIORITY:
        for child in found:
            value = _attr(child, key)
            if value and not (is_obfuscated_id(value) if key == "resourceId" else is_dynamic(value)):
                return child
    for key in PRIORITY:
        for child in found:
            if _attr(child, key):
                return child
    return None


def _attr(node: Node, key: str) -> str:
    if key == "resourceId":
        return node.resource_id
    if key == "description":
        return node.description
    return node.text


def _selector_value(node: Node, key: str) -> str:
    # Текущий запрос (или пароль) не идентифицирует само поле.
    value = _attr(node, key)
    if key != "resourceId" and value == node.text and _editable(node):
        return ""
    return value


def _literal(value: str) -> str:
    # Тот же литерал, что вставляет кодоген: подпись из нескольких строк с
    # сырым переводом строки давала .py, который не компилируется.
    return codegen.literal(value)


# Хвост из цифр, скобок и пунктуации: «Корзина (3)» → «Корзина». Селектор по
# основе текста переживает смену счётчика, точный text= — нет.
_TAIL_RE = re.compile(r"[\s\d().,:;!«»%+·-]+$")
# У короткого кода карточки «QA003» ведущий ноль и цифры — часть имени.
# Не распространяем исключение на даты, суммы, «Заказ 123» и коды входа.
_PADDED_CODE = re.compile(r"(?!(?:OTP|PIN|SMS|СМС|ПИН|КОД)0)[A-ZА-ЯЁ]{2,6}0[0-9]{2,5}")


_PUBLICATION_STAMP = re.compile(
    r"(?:0?[1-9]|[12]\d|3[01])\s+(?:января|февраля|марта|апреля|мая|июня|июля|августа|"
    r"сентября|октября|ноября|декабря)(?:\s+\d{4})?,?\s+(?:[01]?\d|2[0-3]):[0-5]\d", re.I)


def publication_stamp(value: str) -> bool:
    """Абсолютное время записи годится для уточнения карточки, но не как основной селектор."""
    return bool(_PUBLICATION_STAMP.fullmatch(value or ""))


def text_stem(value: str) -> str:
    if _PADDED_CODE.fullmatch(value.strip()):
        return value
    return _TAIL_RE.sub("", value)


# Подпись, которая на следующем прогоне почти наверняка будет другой: время,
# счётчик лайков, «5 мин назад», @ник. Селектор по ней уникален сегодня и
# мёртв завтра. Не выбрасываем (иногда ничего другого нет) — понижаем и
# помечаем `dynamic`, чтобы панель сказала об этом человеку.
_DYNAMIC_RES = (
    re.compile(r"\d{1,2}:\d{2}"),                                   # 12:45
    re.compile(r"^[@#]\w"),                                          # @ник, #тег
    re.compile(r"\d\s*(k|m|к|м|тыс|млн|млрд)\.?$", re.I),             # 15K, 1,2 тыс.
    re.compile(r"\b(назад|ago)\b", re.I),                            # 5 мин назад
    re.compile(r"^(вчера|сегодня|только что|yesterday|today|now)$", re.I),
    re.compile(r"^\d+\s*(с|сек|мин|ч|д|дн|нед|мес|г|s|m|h|d|w)\.?$", re.I),  # 2 ч
    re.compile(r"^\d{1,2}\s+[а-яa-z]{3,}\.?$", re.I),                 # 18 окт
)


def is_dynamic(value: str) -> bool:
    """Подпись меняется сама: время, дата, счётчик, ник. Чистая функция."""
    value = (value or "").strip()
    if not value:
        return False
    if any(r.search(value) for r in _DYNAMIC_RES):
        return True
    digits = sum(c.isdigit() for c in value)
    if not digits:
        return False
    # Почти одни цифры («125», «+7 912…») или счётчик хвостом («Корзина (3)»).
    letters = sum(c.isalpha() for c in value)
    return letters < 2 or text_stem(value) != value


# Короткие осмысленные имена, которые обфускатор не порождает: «ok» и «tab»
# — настоящие id, а не «a»/«b2».
_PLAIN_IDS = frozenset({"ok", "up", "tab", "fab", "bar", "nav", "img", "btn", "tv",
                        "et", "iv", "rv", "vp", "cta", "menu", "list", "back",
                        "next", "done", "skip", "close", "title", "icon", "text", "add", "buy", "pay", "map", "new",
                        "cam", "mic", "pin", "key", "qr", "go", "no", "yes"})
_OBF_ID_RE = re.compile(r"^(?:[a-z]{1,3}|[a-z]\d{1,3}|[a-z]{1,2}\d[a-z0-9]{0,2}|\d+)$")
_SDK_CLASS = ("android.", "androidx.", "com.google.android.", "java.", "kotlin.")


def is_obfuscated_id(resource_id: str) -> bool:
    """id похож на результат обфускации ресурсов (R8, AndResGuard): «a», «b2».

    Такое имя пересобирается с каждым релизом, так что селектор по нему жив
    ровно до обновления приложения. Эвристика консервативна: настоящие
    короткие имена из `_PLAIN_IDS` пропускаются. Чистая функция.
    """
    name = (resource_id or "").strip().rsplit("/", 1)[-1].lower()
    if not name or name in _PLAIN_IDS:
        return False
    return bool(_OBF_ID_RE.match(name))


def is_obfuscated_class(cls: str) -> bool:
    """Свой класс приложения с обфусцированным коротким именем: «a.b.c»."""
    cls = (cls or "").strip()
    if not cls or cls.startswith(_SDK_CLASS):
        return False
    return len(cls.rsplit(".", 1)[-1]) <= 2


def _single(nodes: list[Node], node: Node) -> list[dict]:
    out = []
    for key in PRIORITY:
        value = _selector_value(node, key)
        if not value:
            continue
        matching = [n for n in nodes if _attr(n, key) == value]
        out.append({
            "call": "click",
            "args": f"{key}={_literal(value)}",
            "matches": len(matching),
            "fragile": False,
            "dynamic": (key != "resourceId" and is_dynamic(value))
            or (key == "resourceId" and is_obfuscated_id(value)),
            "obfuscated": key == "resourceId" and is_obfuscated_id(value),
        })
        # Кнопка «Поиск» есть и в приложении, и на открытой клавиатуре.
        if node.package and len(matching) > 1 and sum(n.package == node.package for n in matching) == 1:
            out.append({**out[-1], "args": out[-1]["args"] + f", packageName={_literal(node.package)}",
                        "matches": 1})
    # Icon buttons often expose a counter only through content-desc.
    for key in ("text", "description"):
        value = _selector_value(node, key)
        stem = text_stem(value)
        if len(stem) < 2 or stem == value:
            continue
        out.append({
            "call": "click",
            "args": f"{key}Contains={_literal(stem)}",
            "matches": sum(1 for n in nodes if stem in _attr(n, key)),
            "fragile": False,
            "dynamic": is_dynamic(stem),
        })
    return out


def _nth(nodes: list[Node], node: Node) -> list[dict]:
    """«Нужен вот этот»: номер среди узлов с тем же устойчивым признаком.

    Лайки в ленте: id и подпись у всех одинаковые, `d(resourceId=…)` нажмёт
    первый. `instance` в uiautomator2 — номер среди совпавших в порядке
    обхода дерева, тот же порядок, что у дампа. Хрупко (лента сдвинется —
    номер укажет на другой пост), но точнее className+instance, где номер
    считается среди всех ImageView экрана.
    """
    out = []
    for key in PRIORITY:
        value = _selector_value(node, key)
        if not value or (key != "resourceId" and is_dynamic(value)):
            continue
        same = [n.id for n in nodes if _attr(n, key) == value]
        if len(same) < 2 or node.id not in same:
            continue
        k = same.index(node.id)
        out.append({
            "call": "click",
            "args": f"{key}={_literal(value)}, instance={k}",
            "matches": 1,
            "fragile": True,
            "dynamic": key == "resourceId" and is_obfuscated_id(value),
            "obfuscated": key == "resourceId" and is_obfuscated_id(value),
            "nth": [k + 1, len(same)],
        })
    return out


def _combined(nodes: list[Node], node: Node) -> list[dict]:
    out = _nth(nodes, node)
    for key in PRIORITY:
        value = _selector_value(node, key)
        if not value:
            continue
        matches = sum(1 for n in nodes if _attr(n, key) == value and n.cls == node.cls)
        # Тип элемента тот же у всех похожих — сочетание ничего не сужает и
        # только загромождает список выбора.
        if matches != 1:
            continue
        out.append({
            "call": "click",
            "args": f"{key}={_literal(value)}, className={_literal(node.cls)}",
            "matches": matches,
            "fragile": True,
            "dynamic": (key != "resourceId" and is_dynamic(value))
            or (key == "resourceId" and is_obfuscated_id(value))
            or is_obfuscated_class(node.cls),
            "obfuscated": (key == "resourceId" and is_obfuscated_id(value))
            or is_obfuscated_class(node.cls),
        })
    out.append(_instance(nodes, node))
    return out


def _instance(nodes: list[Node], node: Node) -> dict:
    # Поле приложения не меняет номер при появлении поля самой клавиатуры.
    field = _editable(node)
    package = node.package if field and not node.keyboard else ""
    same_class = [n.id for n in nodes if n.cls == node.cls and (not package or package == n.package)]
    args = f"className={_literal(node.cls)}"
    if package:
        args += f", packageName={_literal(package)}"
    if not field or len(same_class) > 1:
        args += f", instance={same_class.index(node.id)}"
    return {
        "call": "click",
        "args": args,
        "matches": 1,
        "fragile": True,
        "dynamic": is_obfuscated_class(node.cls),
        "obfuscated": is_obfuscated_class(node.cls),
    }


def _by_coordinates(node: Node) -> list[dict]:
    cx = round((node.bounds[0] + node.bounds[2]) / 2, 3)
    cy = round((node.bounds[1] + node.bounds[3]) / 2, 3)
    return [{"call": "tap", "args": f"{cx}, {cy}", "matches": 1, "fragile": True,
             "dynamic": False}]


def _mark_oversized(candidates: list[dict], node: Node) -> list[dict]:
    """Пометить кандидатов, чья цель размером с пол-экрана.

    Проверять надо размер ЦЕЛИ, а не того узла, у которого одолжили подпись.
    На живом приложении контейнер в 79% экрана подписи не имел, и
    resolve_down взял её у потомка в 1.6% («Ошибка!»). Селектор выглядел
    отличным — matches=1, не fragile, — но click по нему бил в центр этого
    потомка: мимо места тапа на 214 px.

    Не выбрасываем: иногда это единственное, что есть, и в инспекторе человек
    решит сам. Но наверх списка такой кандидат подниматься не должен, а
    рекордер по нему не пишет click вслепую. Координатный кандидат бьёт ровно
    в центр узла и от размера цели не страдает — его не помечаем.
    """
    # «Закрыть лист» — самостоятельная кнопка на всей области над панелью.
    # Подпись принадлежит ей самой, не заимствована у вложенного элемента.
    oversized = node.area > MAX_CLICK_AREA and not (node.modal_root is not None and node.dismiss_control)
    for c in candidates:
        c["oversized"] = bool(oversized and c["call"] != "tap")
    # Пометить мало — надо и переранжировать: to_payload зовёт эту функцию уже
    # после сортировки внутри build_selectors, и без повторного порядка
    # негодный кандидат остался бы наверху.
    # Порядок: годный размер → один такой на экране → подпись не меняется
    # сама → не хрупкий. Внутри равных — как построены: resourceId раньше
    # подписи, номер по id раньше номера по типу, координаты последними.
    candidates.sort(key=lambda c: (c["oversized"], c["matches"] != 1,
                                   c.get("dynamic", False), c["fragile"],
                                   c["call"] == "tap"))
    return candidates


def build_selectors(nodes: list[Node], node: Node) -> list[dict]:
    """Кандидаты от самого надёжного к самому хрупкому.

    `matches` — сколько узлов дампа удовлетворяют селектору при точном
    сравнении строк, как это делает uiautomator2.
    """
    if node.keyboard:
        # После закрытия клавиатуры не подменять клавишу кнопкой приложения.
        out = _candidates([n for n in nodes if n.package == node.package], node)
        for candidate in out:
            if candidate["call"] == "click":
                candidate["args"] += f", packageName={_literal(node.package)}"
        return out
    return _candidates(nodes, node)


def _candidates(nodes: list[Node], node: Node) -> list[dict]:
    out = _single(nodes, node)
    # Уникальная, но меняющаяся подпись («125») — не повод не предложить
    # устойчивый номер среди одинаковых.
    if out and not any(s["matches"] == 1 and not s["dynamic"] for s in out):
        out += _combined(nodes, node) if node.cls else _nth(nodes, node)
    if not out:
        # Узел без единой подписи: className+instance хрупок (порядок узлов
        # на другом экране другой), но всё же селектор, а не слепой тап.
        out = [_instance(nodes, node)] if node.cls else []
        return _mark_oversized(out + _by_coordinates(node), node)
    # Цель размером с экран всегда идёт ниже годных: она уникальна, но клик по
    # ней бьёт в центр контейнера, а не туда, куда нажимал человек.
    return _mark_oversized(out + _by_coordinates(node), node)


def to_payload(nodes: list[Node]) -> list[dict]:
    """Узлы в JSON-виде для фронта, с готовыми селекторами."""
    out = []
    for node in nodes:
        target, lift = resolve_target(nodes, node)
        field = _editable(node)
        sel_node = target
        if (not _editable(target) and not target.password and not target.text and not target.description
                and (not target.resource_id or is_obfuscated_id(target.resource_id))):
            sel_node = resolve_down(nodes, target) or target
        out.append({
            "id": node.id,
            "parent": node.parent,
            "bounds": list(node.bounds),
            "text": node.text,
            "resourceId": node.resource_id,
            "description": node.description,
            "class": node.cls,
            "clickable": node.clickable,
            "password": node.password,
            "focused": node.focused,
            "hint": node.hint,
            "package": node.package,
            **({"keyboard": True} if node.keyboard else {}),
            **({"modalRoot": node.modal_root} if node.modal_root is not None else {}),
            **({"inputField": True} if field else {}),
            "idObfuscated": is_obfuscated_id(node.resource_id),
            "textDynamic": field or is_dynamic(node.text),
            **({"publicationStamp": True} if not field and publication_stamp(node.text) else {}),
            "descriptionDynamic": (field and node.description == node.text) or is_dynamic(node.description),
            "target": target.id,
            **({"selectorNode": sel_node.id} if sel_node is not target else {}),
            "lift": lift,
            "selectors": _mark_oversized(build_selectors(nodes, sel_node), target),
        })
    return out
