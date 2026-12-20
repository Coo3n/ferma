"""Многослойный резолвер цели: селекторы → текст → OCR → шаблон → координаты.

Здесь чистое сопоставление и порядок слоёв. Экран резолвер видит только через
ctx, поэтому проверяется на фейке, без устройства.
"""
from __future__ import annotations

import difflib
import hashlib
import time
from dataclasses import dataclass
from types import SimpleNamespace

from . import config
from .ui import scope, tree
from .vision import ocr as ocr_mod
from .vision import synonyms
from .vision import template as tpl_mod
from .vision.synonyms import normalize as _norm

# OCR путает кириллицу с визуально неотличимой латиницей: «Вoйти» с латинской
# «o» перестаёт совпадать с «Войти». Приводим обе стороны к одному алфавиту ДО
# сравнения (см. synonyms.normalize и общую таблицу synonyms.HOMOGLYPHS).
# Понизить вместо этого порог нечёткости нельзя: difflib даёт «войти»/«вoйти»
# (шум) и «войти»/«выйти» (ВХОД против ВЫХОДА) одинаковые 0.8 — порогом эти
# случаи не разделяются, а ценой ошибки будет выход из аккаунта. В таблице
# гомоглифов только по-настоящему неотличимые пары; «b/в», «h/н» и прочие
# похожие-но-различимые туда не входят.
FUZZY_RATIO = 0.85
LOOP_PAUSE = 0.3   # пауза между кругами поиска по дереву


def match_text(items, wanted):
    """Первый подходящий (текст, cx, cy): точное → вхождение → нечёткое."""
    variants = set()
    for w in wanted:
        variants |= synonyms.expand(w)
    # synonyms.expand() отдаёт варианты как обычные слова языка (без перевода
    # гомоглифов), поэтому нормализуем их здесь же — иначе латинская "allow"
    # не совпадёт с уже нормализованным (кириллизованным) текстом экрана.
    variants = {_norm(v) for v in variants}
    normed = [(_norm(t), (t, x, y)) for t, x, y in items if _norm(t)]
    for norm, item in normed:
        if norm in variants:
            return item

    # Вхождение: варианты короче 4 символов («ok», «да», «нет») исключаем —
    # для них вхождение в длинную фразу почти всегда ложное (например,
    # "ok" — подстрока normalize("cookie policy") через гомоглиф o→о).
    # Среди оставшихся кандидатов берём кратчайший узел, а не первый по
    # порядку дерева: длинная фраза, содержащая нужное слово мимоходом
    # (ссылка на политику cookies), не должна перебивать саму кнопку.
    entry = None
    for norm, item in normed:
        if entry is not None and len(norm) >= len(entry[0]):
            continue
        if any(len(v) >= 4 and v in norm for v in variants):
            entry = (norm, item)
    if entry:
        return entry[1]

    best = None
    for norm, item in normed:
        for v in variants:
            ratio = difflib.SequenceMatcher(None, v, norm).ratio()
            if ratio >= FUZZY_RATIO and (best is None or ratio > best[0]):
                best = (ratio, item)
    return best[1] if best else None


@dataclass(frozen=True)
class Hit:
    x: float
    y: float
    layer: str
    detail: str = ""
    # Узел — переключатель/галочка: проверка «нажатие подействовало» для него
    # повторять тап не должна (второй тап вернул бы переключатель назад).
    checkable: bool = False
    # Internal ownership/evidence for learned repair, never a business assertion.
    repair: object | None = None
    # Только для цели, восстановленной последним повторным чтением.
    observation: str | None = None
    # Position in the declared selector chain. Learned rules have no position here.
    selector_rank: int | None = None

    def __post_init__(self) -> None:
        # geometry.to_pixels() считает долями только строго 0..1: OCR
        # ("1 - (y + h/2)" на рамке у края экрана) и at= сценария не
        # проходят через клэмп ui/tree.py и промах на 0.004 даёт не ошибку,
        # а тап в (0,0) — «Назад»/«Закрыть» на большинстве экранов. Клэмп
        # здесь, в одной точке, покрывает все слои разом.
        object.__setattr__(self, "x", min(max(self.x, 0.0), 1.0))
        object.__setattr__(self, "y", min(max(self.y, 0.0), 1.0))


def ambiguous(reason="На экране несколько подходящих элементов. Уточните цель или закройте лишнее окно."):
    from .context import AmbiguousTarget
    raise AmbiguousTarget(reason)


def checked_element(el, selector=None):
    """Снимок всех совпадений u2 для одного селектора, без повторного поиска по позиции."""
    selector = selector if selector is not None else getattr(el, "selector", None)
    if isinstance(selector, dict) and "instance" in selector:
        return el
    try:
        # Один RPC вместо трёх чтений info для центра, перекрытия и checkable.
        matches = el.info_list() if hasattr(el, "info_list") else None
        if isinstance(matches, list):
            count = len(matches)
        else:
            count = getattr(el, "count", None)
    except Exception:
        ambiguous("Не удалось проверить однозначность цели. Проверьте экран телефона.")
    if isinstance(count, int) and count > 1:
        ambiguous()
    if count == 0:
        ambiguous("Цель исчезла перед нажатием. Проверьте экран телефона.")
    return SimpleNamespace(info=matches[0]) if isinstance(matches, list) else el


def require_foreground(nodes, node):
    modal = tree.modal_root(nodes)
    if modal and (node is None or (node.modal_root != modal.id and not node.keyboard
                                   and not (node.package == "com.android.systemui" and node.clickable))):
        ambiguous("Цель перекрыта окном. Проверьте экран и повторите шаг.")


def check_element_window(ctx, el):
    node, nodes = _node_of_el(ctx, el)
    require_foreground(nodes, node)
    return node, nodes


def resolve(ctx, sel=None, text=None, img=None, at=None, timeout: float = 10.0,
            within=None, near=None, at_rel=None, blind: bool = True, why=None):
    """Первый сработавший слой.

    Дерево (селекторы и текст) крутится до таймаута — экран может дорисоваться.
    Зрение пробуется по разу: оно дорогое, а повторный снимок того же экрана
    ничего не добавит.

    within/near — место поиска (farm/ui/scope.py), его соблюдает каждый слой:
    см. `_resolve_scoped`. `blind=False` — без слоя точки (листание к цели:
    после свайпа сохранённое место на экране ничего не значит). `why` — список,
    куда пишется причина промаха с местом: "within", "near" или "target".
    """
    sel = list(sel or ())
    text = list(text or ())
    if within or near:
        if not (sel or text or img or at_rel):
            raise ValueError("пустая цель: нужен хотя бы один слой")
        return _resolve_scoped(ctx, sel, text, img, at_rel, timeout, within, near,
                               blind, why)
    if not (sel or text or img or at):
        raise ValueError("пустая цель: нужен хотя бы один слой")

    # Own selectors take priority; learned repair is resolved against a fresh,
    # compatible tree and must have exactly one enabled local target.
    vlm_key = _vlm_key(ctx, sel, text, img, at)
    orig_sel = list(sel)

    deadline = time.time() + timeout
    while sel or text:   # без этих слоёв круг только жёг бы процессор
        ctx.check_cancel()
        for rank, s in enumerate(sel, start=1):
            el = ctx.find(timeout=1.0, **s)
            if el is not None:
                el = checked_element(el, s)
                center = _center(el, ctx.size)
                if center:
                    node, nodes = check_element_window(ctx, el)
                    if node is not None and config.TAPCOVER:
                        center = free_point(nodes, node, strict=True)
                    return Hit(center[0], center[1], "selector", str(s),
                               checkable=_el_checkable(el), selector_rank=rank)
        learned = _learned_hit(ctx, vlm_key)
        if learned:
            require_foreground(_read_tree(ctx)[0], None)
            _say(ctx, 'цель найдена локально проверенным селектором из памяти нейросети')
            return learned
        if text:
            nodes, observation = _read_nodes(ctx, deadline)
            if observation:
                return _recovered_hit(ctx, nodes, observation, sel, text)
            hit = _by_tree_text(nodes, text)
            if hit:
                return hit
            require_foreground(nodes, None)
        if time.time() >= deadline:
            break
        # Темп круга ничем больше не ограничен: цель без селекторов упирается
        # только в длительность самого dump_hierarchy, а это десятки полных
        # дампов за один провалившийся шаг — и так на каждом из двадцати
        # устройств. Спим не дольше, чем осталось до таймаута, иначе короткие
        # ожидания растягивались бы до длины паузы.
        time.sleep(min(LOOP_PAUSE, max(0.0, deadline - time.time())))

    if not text and (img or at or sel):
        require_foreground(_read_tree(ctx)[0], None)
    if text and ocr_mod.backend():
        hit = _by_ocr(ctx, text)
        if hit:
            return hit
    if img:
        hit = _by_template(ctx, img, at)
        if hit:
            return hit
    # Шестой слой — нейросеть. Стоит ПЕРЕД точкой: точка слепа (помнит место, но
    # не видит экран, и перед ней приходится спрашивать человека), а нейросеть
    # смотрит на кадр. Выключена по умолчанию; без blind (листание) и с местом
    # поиска не зовётся: там каждый круг был бы платным вызовом.
    if blind and (sel or text):
        hit = _by_vlm(ctx, orig_sel, text, vlm_key)
        if hit:
            return hit
    if at and blind:
        return Hit(float(at[0]), float(at[1]), "point")
    return None


def _say(ctx, msg):
    try:
        ctx.log(msg)
    except Exception:  # noqa: BLE001
        pass


def _vlm_key(ctx, sel, text, img, at):
    try:
        from .vlm import learn
        return learn.key(ctx, sel, text, img, at)
    except Exception:  # noqa: BLE001 — память нейросети не должна ломать поиск
        return ""


def _learned_hit(ctx, key):
    from .vlm import learn
    return learn.replay(ctx, key)


def _learned_denied(ctx, el) -> bool:
    """Узел, найденный выученным селектором, оказался необратимым действием?
    Тогда это промах слоя + отклонение vlm_denied. Не смогли прочесть узел —
    тоже отказ: осторожность по умолчанию."""
    try:
        from .vlm import locate as vlm_locate, safety
        info = el.info if hasattr(el, "info") else {}
        texts = [info.get("text"), info.get("contentDescription")]
        bad = safety.irreversible(*[t for t in texts if t])
        if bad:
            vlm_locate._refuse(ctx, [t for t in texts if t], bad, "выученный селектор")
        return bool(bad)
    except Exception:  # noqa: BLE001
        return True


def _by_vlm(ctx, sel, text, key):
    from .context import Cancelled
    try:
        from .vlm import locate as vlm_locate
        what = {"text": text, "sel": sel, "key": key,
                "label": getattr(ctx, "step_label", "")}
        return vlm_locate.locate(ctx, what)
    except Cancelled:
        raise
    except Exception:  # noqa: BLE001
        return None


# ------------------------------------------------ место поиска у запасных слоёв

def _box_center(b):
    return ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)


def place_of(nodes, within=None, near=None, *, strict=False):
    """Где искать по этому дампу: ("within", рамка контейнера, узел) или
    ("near", центр ориентира, узел); None — их на экране нет. Неоднозначный ориентир
    блокирует также запасные способы поиска."""
    if within:
        found = scope.find(nodes, dict(within))
        if strict and len(found) > 1:
            ambiguous()
        return ("within", tuple(found[0].bounds), found[0]) if len(found) == 1 else None
    sel, direction = scope.split_near(near)
    found = scope.find(nodes, dict(sel))
    if strict and len(found) > 1:
        ambiguous()
    return (("near", _box_center(found[0].bounds), found[0], direction)
            if len(found) == 1 else None)


def point_from(place, rel):
    """Точка шага от места: внутри — доли рамки контейнера, рядом с —
    смещение от центра ориентира в долях экрана. Чистая функция."""
    kind, where = place[0], place[1]
    if kind == "within":
        x1, y1, x2, y2 = where
        return (x1 + float(rel[0]) * (x2 - x1), y1 + float(rel[1]) * (y2 - y1))
    return (where[0] + float(rel[0]), where[1] + float(rel[1]))


def _in_box(x, y, b) -> bool:
    # В Android правая и нижняя границы уже относятся к соседнему элементу.
    return b[0] <= x < b[2] and b[1] <= y < b[3]


def _nearest(items, point):
    """(текст, x, y), ближайший к точке."""
    return min(items, key=lambda it: (it[1] - point[0]) ** 2 + (it[2] - point[1]) ** 2)


def match_tier(items, wanted):
    """Все (текст, x, y) лучшей ступени совпадения match_text: точные, иначе
    вхождения, иначе нечёткие. Нужна, чтобы среди равных выбрать по месту."""
    variants = set()
    for w in wanted:
        variants |= synonyms.expand(w)
    variants = {_norm(v) for v in variants}
    normed = [(_norm(t), (t, x, y)) for t, x, y in items if _norm(t)]
    exact = [item for norm, item in normed if norm in variants]
    if exact:
        return exact
    entry = [item for norm, item in normed if any(len(v) >= 4 and v in norm for v in variants)]
    if entry:
        return entry
    return [item for norm, item in normed
            if any(difflib.SequenceMatcher(None, v, norm).ratio() >= FUZZY_RATIO
                   for v in variants)]


def _tree_text_scoped(nodes, wanted, place):
    """Слой текста по дереву с местом: только внутри контейнера / из всех
    подходящих надписей — ближайшая к ориентиру (как scope.closest)."""
    kind, box = place[0], place[2]
    direction = place[3] if len(place) > 3 else ""
    if kind == "within":
        pool = [n for n in nodes if scope.inside(nodes, n, box)]
    else:
        pool = [n for n in nodes if n.id != box.id]
    items, by_item = [], {}
    for node in pool:
        label = (node.text or node.description or "").strip()
        if label:
            c = _box_center(node.bounds)
            item = (label, c[0], c[1], node.id)
            items.append(item)
    tier = match_tier([it[:3] for it in items], wanted)
    if not tier:
        return None
    if kind == "within" and len(tier) > 1:
        ambiguous()
    # match_tier отдаёт тройки; узел нужен для близости по дереву
    for it in items:
        by_item.setdefault(it[:3], nodes[it[3]])
    if kind == "near":
        ranked = scope.closest(nodes, [by_item[it] for it in tier], box, direction)
        if not ranked:
            return None      # подходящие надписи есть, но не с той стороны
        node = ranked[0]
        require_foreground(nodes, node)
        c = free_point(nodes, node, strict=True)
        return Hit(c[0], c[1], "tree-text", (node.text or node.description).strip(),
                   checkable=node.checkable)
    found = match_text(tier, wanted)
    require_foreground(nodes, by_item[found])
    return Hit(found[1], found[2], "tree-text", found[0])


def _read_tree(ctx):
    from .context import Cancelled, StepFailed
    ctx.check_cancel()
    try:
        size = ctx.size
        xml = ctx.dump_hierarchy()
        return tree.parse(xml, *size), xml, size
    except (Cancelled, StepFailed):
        raise
    except Exception:  # noqa: BLE001 — сервис вернул ошибку или обрывок XML
        return [], None, None


def _stamp(xml, size):
    data = xml.encode() if isinstance(xml, str) else xml
    return hashlib.sha256(f"{size[0]}x{size[1]}:".encode() + data).hexdigest()


def _read_nodes(ctx, deadline):
    # Пока идёт обычное ожидание, следующий круг сам получит свежий XML.
    # Не удваиваем медленные таймауты транспорта и не повторяем валидный промах.
    start = time.monotonic()
    nodes, _, _ = _read_tree(ctx)
    if nodes or time.time() < deadline or time.monotonic() - start > LOOP_PAUSE:
        return nodes, None
    nodes, xml, size = _read_tree(ctx)
    ctx.check_cancel()
    return nodes, _stamp(xml, size) if nodes else None


def observation_valid(ctx, stamp):
    nodes, xml, size = _read_tree(ctx)
    return bool(nodes) and _stamp(xml, size) == stamp


def _recovered_hit(ctx, nodes, stamp, selectors, text, within=None, near=None):
    """После сбоя допускать лишь одну явную цель. Не угадывать по сходству."""
    pool = nodes
    if within and near:
        return None
    allowed = {"text", "resourceId", "description", "className", "packageName", "clickable"}
    if within or near:
        anchor, direction = (within, "") if within else scope.split_near(near)
        if not anchor or not allowed.issuperset(anchor):
            return None
        anchors = scope.find(nodes, anchor)
        if len(anchors) != 1:
            return None
        require_foreground(nodes, anchors[0])
        if within:
            pool = [n for n in nodes if scope.inside(nodes, n, anchors[0])]
        else:
            pool = scope.closest(nodes, nodes, anchors[0], direction)
    if selectors:
        # Не переносим не поддерживаемые XML-деревом условия u2 на другие узлы.
        sel = selectors[0]
        if not allowed.issuperset(sel) or not any(sel.get(k) for k in ("text", "resourceId", "description")):
            return None
        matches = scope.find(nodes, sel, among=pool)
        layer, detail = "selector", str(sel)
    else:
        matches = [n for n in pool if (n.text or n.description) and (n.text or n.description) in text]
        layer, detail = "tree-text", ""
    if len(matches) != 1:
        return None
    node = matches[0]
    require_foreground(nodes, node)
    if text and (node.text or node.description) not in text:
        return None
    if not node.enabled or node.password or not node.area:
        return None
    point = tree.tap_point(node, tree.coverers(nodes, node))
    if not point:
        return None
    _say(ctx, "После сбоя чтения экрана найдена одна точная цель. Перед нажатием сверю экран.")
    return Hit(*point, layer, detail or node.text or node.description,
               checkable=node.checkable, observation=stamp,
               selector_rank=1 if selectors else None)


def _resolve_scoped(ctx, sel, text, img, at_rel, timeout, within, near, blind, why):
    """Все слои с местом поиска. Нет контейнера/ориентира — промах всех слоёв,
    и точка тоже не нажимается: тап «туда, где было» без места — это не
    «рядом с», а любой пост ленты. Абсолютная точка шага здесь не берётся
    вовсе — только смещение от места (`at_rel`)."""
    deadline = time.time() + timeout
    place = None
    while True:
        nodes, observation = _read_nodes(ctx, deadline) if sel or text else (_read_tree(ctx)[0], None)
        try:
            if observation:
                return _recovered_hit(ctx, nodes, observation, sel, text, within, near)
            place = place_of(nodes, within, near, strict=True) if nodes else None
            require_foreground(nodes, place[2] if place else None)
            if place is not None:
                for rank, s in enumerate(sel, start=1):
                    node, reason = scope.pick(nodes, dict(s), within, near, strict=True)
                    if reason == "ambiguous":
                        ambiguous()
                    if node is not None:
                        require_foreground(nodes, node)
                        c = free_point(nodes, node, strict=True)
                        return Hit(c[0], c[1], "selector", str(s),
                                   checkable=node.checkable, selector_rank=rank)
                if text:
                    hit = _tree_text_scoped(nodes, text, place)
                    if hit:
                        return hit
        except scope.ScopeError as e:
            ctx.fail(str(e))
        if time.time() >= deadline:
            break
        time.sleep(min(LOOP_PAUSE, max(0.0, deadline - time.time())))
    if place is None:
        if why is not None:
            why.append("within" if within else "near")
        return None
    require_foreground(nodes, None)
    if why is not None:
        why.append("target")
    kind, where = place[0], place[1]
    # Если у ориентира есть своя карточка, соседние исключены и для зрения.
    row = scope.repeated_row(nodes, place[2], place[3]) if kind == "near" else None
    region = row.bounds if row else None
    expect = point_from(place, at_rel) if at_rel else None
    if text and ocr_mod.backend():
        hit = (_by_ocr(ctx, text, box=where, point=expect) if kind == "within"
               else _by_ocr(ctx, text, box=region, point=expect or where))
        if hit and (region is None or _in_box(hit.x, hit.y, region)):
            return hit
    if img:
        if kind == "within":
            hit = _by_template(ctx, img, expect, region=where)
        else:
            hit = _by_template(ctx, img, expect or where, region=region)
        if hit and (region is None or _in_box(hit.x, hit.y, region)):
            return hit
    if at_rel and blind:
        x, y = expect
        if row is not None:
            # Даже внутри строки не жмём вслепую, если сама цель осталась
            # только в соседних карточках. Локальные слои уже попробованы.
            if not _in_box(x, y, region) or any(scope.find(nodes, s) for s in sel):
                return None
            if text and any((n.text or n.description).strip() in text
                            and not scope.inside(nodes, n, row) for n in nodes):
                return None
        return Hit(x, y, "point", "от места поиска")
    return None


def free_point(nodes, node, *, strict=False):
    """Центр узла или, если его перекрыл кликабельный брат, свободная точка рамки.

    Перекрытие доказывается только порядком детей одного родителя
    (tree.coverers); иначе это ровно центр, как раньше."""
    try:
        point = tree.tap_point(node, tree.coverers(nodes, node))
    except Exception:  # noqa: BLE001 — геометрия не должна ронять поиск цели
        point = None
    if strict and point is None:
        ambiguous("Цель перекрыта. Закройте лишнее окно и повторите шаг.")
    return point or _box_center(node.bounds)


def _node_of_el(ctx, el):
    """Узел дампа, соответствующий элементу uiautomator2 (по рамке), и все
    узлы; (None, []) — не нашли или дамп не снялся."""
    try:
        b = el.info["bounds"]
        w, h = ctx.size
        nodes = tree.parse(ctx.dump_hierarchy(), w, h)
        want = (b["left"] / w, b["top"] / h, b["right"] / w, b["bottom"] / h)
        for n in nodes:
            if all(abs(n.bounds[i] - want[i]) < 1.5 / max(w, h) for i in range(4)):
                return n, nodes
        return None, nodes
    except Exception:  # noqa: BLE001 — перекрытие необязательно, тап пойдёт в центр
        pass
    return None, []


def _el_checkable(el) -> bool:
    try:
        return bool(el.info.get("checkable"))
    except Exception:  # noqa: BLE001
        return False


def _center(el, size):
    try:
        b = el.info["bounds"]
        w, h = size
        return ((b["left"] + b["right"]) / 2 / w, (b["top"] + b["bottom"]) / 2 / h)
    except Exception:  # noqa: BLE001 — элемент испарился, слой считается промахом
        return None


def _by_tree_text(nodes, wanted):
    items, owners = [], {}
    for node in nodes:
        label = (node.text or node.description or "").strip()
        if label:
            item = (label,
                    (node.bounds[0] + node.bounds[2]) / 2,
                    (node.bounds[1] + node.bounds[3]) / 2)
            items.append(item)
            owners.setdefault(item, node)
    found = match_text(items, wanted)
    if not found:
        return None
    if sum(_norm(item[0]) == _norm(found[0]) for item in items) > 1:
        ambiguous()
    node = owners.get(found)
    require_foreground(nodes, node)
    if node is not None and config.TAPCOVER:
        x, y = free_point(nodes, node, strict=True)
        return Hit(x, y, "tree-text", found[0], checkable=node.checkable)
    return Hit(found[1], found[2], "tree-text", found[0])


def screen_secure(ctx) -> bool:
    """Экран защищён от снимков (FLAG_SECURE): кадр чёрный, OCR и шаблону
    нечего искать. Контексты-заглушки без serial считаются обычными."""
    serial = getattr(ctx, "serial", None)
    if not isinstance(serial, str):
        return False
    from .control import capture
    return capture.is_secure(serial)


def _by_ocr(ctx, wanted, box=None, point=None):
    if screen_secure(ctx):
        return None
    try:
        boxes = ocr_mod.ocr(ctx.screen_bytes())
    except Exception:  # noqa: BLE001 — OCR не должен ронять шаг
        return None
    items = [(b.text, b.cx, b.cy) for b in boxes]
    if box is not None or point is not None:
        # Место поиска: только надписи в рамке контейнера; среди равных —
        # ближайшая к ожидаемой точке (ориентир со смещением шага).
        if box is not None:
            items = [it for it in items if _in_box(it[1], it[2], box)]
        tier = match_tier(items, wanted)
        if not tier:
            return None
        found = _nearest(tier, point) if point is not None else match_text(tier, wanted)
        return Hit(found[1], found[2], "ocr", found[0])
    found = match_text(items, wanted)
    if found and sum(_norm(item[0]) == _norm(found[0]) for item in items) > 1:
        ambiguous()
    return Hit(found[1], found[2], "ocr", found[0]) if found else None


def _by_template(ctx, img, at=None, region=None):
    if not tpl_mod.available() or screen_secure(ctx):
        return None
    try:
        data, base_scale = ctx.asset(img)
        if not data:
            return None
        # Место записи решает, какую из одинаковых иконок нажать; рамка
        # контейнера («внутри») — где их вообще искать.
        extra = {"region": tuple(region)} if region else {}
        if at:
            found = tpl_mod.find(ctx.screen_bytes(), data, base_scale=base_scale,
                                 near=(float(at[0]), float(at[1])), with_count=True, **extra)
        else:
            found = tpl_mod.find(ctx.screen_bytes(), data, base_scale=base_scale, **extra)
    except Exception:  # noqa: BLE001 — зрение не должно ронять шаг, как _by_ocr/_by_tree_text
        return None
    if found:
        detail = f"{img} score={found[2]:.2f}"
        if len(found) > 3 and found[3] > 1:
            detail += f", похожих: {found[3]} — взято ближайшее к месту записи" if at \
                else f", похожих: {found[3]}"
        return Hit(found[0], found[1], "template", detail)
    return None
