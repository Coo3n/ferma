"""«Внутри родителя» и «рядом с элементом»: выбор цели среди одинаковых.

Лайки в ленте: id и подпись у всех одинаковые. Номер среди похожих
(`instance`) ломается, как только лента сдвинется. Устойчивее сказать, ГДЕ
искать: внутри контейнера с уникальным id (`within`) или рядом с уникальной
надписью — автором поста (`near`).

Чистые функции над узлами из farm/ui/tree.py: ни adb, ни uiautomator2. На
прогоне ctx снимает дамп и зовёт `pick`; в конструкторе ту же логику повторяет
recorder.js (recScopePick), тесты сверяют обе стороны.
"""
from __future__ import annotations

import ast
import re

from .tree import Node


class ScopeError(ValueError):
    """Селектор не разобрать или ключ не проверить по дампу."""


# Что умеет сверять pick — подмножество ключей uiautomator2, которые пишет
# панель (farm/ui/selectors.py, «свой вариант» в recorder.js).
_STR = {
    "text": lambda n, v: n.text == v,
    "textContains": lambda n, v: v in n.text,
    "textStartsWith": lambda n, v: n.text.startswith(v),
    "description": lambda n, v: n.description == v,
    "descriptionContains": lambda n, v: v in n.description,
    "descriptionStartsWith": lambda n, v: n.description.startswith(v),
    "resourceId": lambda n, v: n.resource_id == v,
    "className": lambda n, v: n.cls == v,
    "packageName": lambda n, v: n.package == v,
}
# Регулярки uiautomator2 (Java String.matches) — совпадение целиком.
_RE = {"resourceIdMatches": "resource_id", "textMatches": "text",
       "descriptionMatches": "description", "classNameMatches": "cls"}
TARGET_KEYS = frozenset(_STR) | frozenset(_RE) | {"clickable", "instance"}
# Ориентир и контейнер — только точные или частичные надписи и id: регулярка
# и номер по счёту сами по себе хрупки, на них место поиска не держится.
ANCHOR_KEYS = ("text", "textContains", "textStartsWith", "description",
               "descriptionContains", "descriptionStartsWith", "resourceId",
               "className")


def parse_args(args: str) -> dict:
    """`resourceId="a", instance=1` → словарь. Только литералы, без eval."""
    try:
        call = ast.parse(f"f({args})", mode="eval").body
    except (SyntaxError, ValueError, RecursionError):
        raise ScopeError(f"не разобрать селектор: {args}")
    if not isinstance(call, ast.Call) or call.args:
        raise ScopeError(f"не разобрать селектор: {args}")
    out = {}
    for kw in call.keywords:
        if kw.arg is None or not isinstance(kw.value, ast.Constant):
            raise ScopeError(f"не разобрать селектор: {args}")
        out[kw.arg] = kw.value.value
    return out


def _match(node: Node, sel: dict) -> bool:
    for key, value in sel.items():
        if key == "instance":
            continue
        if key in _STR:
            if not _STR[key](node, str(value)):
                return False
        elif key in _RE:
            try:
                if re.fullmatch(str(value), getattr(node, _RE[key]), re.S) is None:
                    return False
            except re.error:
                raise ScopeError(f"кривая регулярка в «{key}»: {value}")
        elif key == "clickable":
            if node.clickable != bool(value):
                return False
        else:
            raise ScopeError(f"ключ «{key}» нельзя сочетать с «внутри»/«рядом с»")
    return True


def find(nodes: list[Node], sel: dict, among=None) -> list[Node]:
    """Узлы под селектор в порядке дерева; `instance` — номер среди них."""
    pool = nodes if among is None else among
    found = [n for n in pool if _match(n, sel)]
    if "instance" in sel:
        k = int(sel["instance"])
        return found[k:k + 1] if 0 <= k < len(found) else []
    return found


def chain(nodes: list[Node], node: Node) -> list[int]:
    """Предки узла от него самого до корня (id)."""
    out = [node.id]
    while nodes[out[-1]].parent is not None:
        out.append(nodes[out[-1]].parent)
    return out


def inside(nodes: list[Node], node: Node, container: Node) -> bool:
    """Строго внутри контейнера."""
    return node.id != container.id and container.id in chain(nodes, node)


def common_depth(nodes: list[Node], a: Node, b: Node) -> int:
    """Глубина наименьшего общего предка: чем больше, тем ближе по дереву."""
    ca = chain(nodes, a)[::-1]
    cb = chain(nodes, b)[::-1]
    depth = 0
    for x, y in zip(ca, cb):
        if x != y:
            break
        depth += 1
    return depth


def _center(n: Node) -> tuple[float, float]:
    return ((n.bounds[0] + n.bounds[2]) / 2, (n.bounds[1] + n.bounds[3]) / 2)


DIRS = ("right", "left", "above", "below")


def split_near(near: dict | None) -> tuple[dict | None, str]:
    """`near` без служебного "dir" и само направление ("" — не задано)."""
    if not near:
        return near, ""
    sel = {k: v for k, v in near.items() if k != "dir"}
    direction = str(near.get("dir") or "").strip().lower()
    if direction and direction not in DIRS:
        raise ScopeError(f"направление «{direction}» неизвестно: {', '.join(DIRS)}")
    return sel, direction


def on_side(node: Node, anchor: Node, direction: str) -> bool:
    """Лежит ли узел с нужной стороны от ориентира: его центр за дальним краем
    ориентира по оси направления и рамки пересекаются по перпендикулярной оси.
    «Справа от ника» — это кнопка в той же строке, а не на два ряда ниже; а
    объемлющая карточка (её центр над самим ориентиром) не «справа» ни от чего."""
    nx, ny = _center(node)
    ax1, ay1, ax2, ay2 = anchor.bounds
    nb = node.bounds
    row = nb[1] < ay2 and ay1 < nb[3]       # те же высоты: одна строка
    col = nb[0] < ax2 and ax1 < nb[2]       # те же ширины: один столбец
    if direction == "right":
        return row and nx >= ax2
    if direction == "left":
        return row and nx <= ax1
    if direction == "below":
        return col and ny >= ay2
    return col and ny <= ay1


def repeated_row(nodes: list[Node], anchor: Node, direction: str = "") -> Node | None:
    """Ближайшая карточка в вертикальном списке с однотипными соседями.

    Одного общего класса Layout недостаточно. Нужен также общий id карточек
    либо список или обёртки однотипных карточек Compose. Направление вроде «ниже» может вести в следующую строку.
    """
    if direction:
        return None
    def card(n):
        if n.cls != "android.view.View" or len(n.children) != 1:
            return False
        child = nodes[n.children[0]]
        return child.clickable and bool(child.children)

    x, y = _center(anchor)
    for i in chain(nodes, anchor)[1:]:
        row = nodes[i]
        left, top, right, bottom = row.bounds
        if not (left <= x < right and top <= y < bottom):
            continue
        parent = nodes[row.parent] if row.parent is not None else None
        anonymous = not row.resource_id and not (
            row.cls and parent and parent.cls.rsplit(".", 1)[-1] in {"ListView", "RecyclerView", "GridView"})
        if anonymous and not card(row):
            continue
        siblings = ((nodes[j] for j in parent.children) if parent else
                    (n for n in nodes if n.parent is None))
        for other in siblings:
            if (other.id == i or not other.children or not other.area or (anonymous and not card(other))
                    or other.resource_id != row.resource_id or other.cls != row.cls
                    or other.package != row.package):
                continue
            x1, y1, x2, y2 = other.bounds
            if left < x2 and x1 < right and (y2 <= top or bottom <= y1):
                return row
    return None


def closest(nodes: list[Node], candidates: list[Node], anchor: Node,
            direction: str = "") -> list[Node]:
    """Кандидаты по близости к ориентиру: сначала глубже общий предок
    (та же карточка поста), при равной глубине — ближе по экрану. С направлением
    остаются только лежащие с этой стороны, и ближайший из них — по экрану:
    глубина общего предка тут не при чём, «справа от ника» — вопрос геометрии."""
    ax, ay = _center(anchor)
    if direction:
        side = [n for n in candidates
                if n.id != anchor.id and on_side(n, anchor, direction)]
        return sorted(side, key=lambda n: (_center(n)[0] - ax) ** 2 + (_center(n)[1] - ay) ** 2)

    row = repeated_row(nodes, anchor)
    if row is not None:
        candidates = [n for n in candidates if n.id == row.id or inside(nodes, n, row)]

    def key(n):
        x, y = _center(n)
        return (-common_depth(nodes, n, anchor), (x - ax) ** 2 + (y - ay) ** 2)

    return sorted((n for n in candidates if n.id != anchor.id), key=key)


def pick(nodes: list[Node], sel: dict, within: dict | None = None,
         near: dict | None = None, *, strict=False) -> tuple[Node | None, str]:
    """Узел для нажатия и причина промаха: "" — нашли, "within" — нет
    контейнера, "near" — нет ориентира, "target" — нет самой цели."""
    among = None
    if within:
        boxes = find(nodes, within)
        if strict and len(boxes) > 1:
            return None, "ambiguous"
        if len(boxes) != 1:
            return None, "within"
        among = [n for n in nodes if inside(nodes, n, boxes[0])]
    anchor = None
    direction = ""
    if near:
        near, direction = split_near(near)
        anchors = find(nodes, near)
        if strict and len(anchors) > 1:
            return None, "ambiguous"
        if len(anchors) != 1:
            return None, "near"
        anchor = anchors[0]
    found = find(nodes, sel, among)
    if anchor is not None:
        found = closest(nodes, found, anchor, direction)
        if strict and len(found) > 1:
            ax, ay = _center(anchor)
            def rank(node):
                x, y = _center(node)
                return (0 if direction else common_depth(nodes, node, anchor),
                        round((ax - x) ** 2 + (ay - y) ** 2, 12))
            if rank(found[0]) == rank(found[1]):
                return None, "ambiguous"
    elif strict and len(found) > 1:
        return None, "ambiguous"
    if not found:
        return None, "target"
    return found[0], ""
