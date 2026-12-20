"""Контекст сценария — то, что получает каждый сценарий в аргументе `ctx`.

Всё, что нужно для написания сценария, доступно здесь: действия над устройством,
ожидания, логирование, скриншоты, и `ctx.d` — сырой клиент uiautomator2 для
случаев, когда обёрток не хватает.
"""
from __future__ import annotations

import contextlib
import inspect
import json
import logging
import math
import random
import time
from pathlib import Path
from typing import Any, Callable

from . import (accounts, adb, apklib, budget as budget_store, config, control,
               deviations as dv, guards, netproxy, obstacle, phrases, resolve)
from .adb import AdbError
from .control import facts as phone_facts
from .control.path import validate_swipe
from .devices import pool as u2pool
from .operations import OperationsMixin
from .text_methods import AccountValue, check_method
from . import fingerprint as fprint
from .ui import scope, tree
from .vision import diff as vdiff

log = logging.getLogger("farm.ctx")

# Глубже пяти блоков сценарий перестаёт читаться, а стек вызовов в
# сообщении об ошибке — помещаться на экран.
MAX_BLOCK_DEPTH = 5

# Общий выход с незнакомого экрана. Порядок неслучаен: back дешевле всего и
# работает чаще прочего, крестик — последним, он чаще всего неоднозначен.
# None означает клавишу «Назад», остальное — селекторы кнопок.
ESCAPE_STEPS = (
    None,
    {"textMatches": "(?i)(закрыть|close|не сейчас|not now)"},
    {"textMatches": "(?i)(пропустить|skip|позже|later|отмена|cancel)"},
    {"descriptionMatches": "(?i)(закрыть|close|dismiss)"},
)
# Два круга, а не три: третий повторял бы то же самое. Второй нужен ради
# наложенных друг на друга диалогов. Таймауты короткие — выход это последняя
# попытка перед падением прогона, и стоить он должен секунды, а не десятки:
# на промахе якоря он срабатывает на каждом из двадцати устройств.
# Шаг ожидания элемента. Ждём кусками, а не одним `wait(timeout)`: внутри
# ожидания uiautomator2 отмену не спросить, и задача висела бы до конца
# таймаута после нажатия «отменить».
FIND_SLICE = 1.0
LOOP_PAUSE_SCOPED = 0.5   # пауза между дампами при поиске «внутри»/«рядом с»
# «Листать, пока не найдётся» (поле scroll шага click): не больше SCROLL_MAX
# листаний, после каждого цель ищется не дольше SCROLL_LOOK секунд — экран
# после свайпа уже дорисован (_settle), ждать полный таймаут шага незачем.
SCROLL_MAX = 10
SCROLL_LOOK = 2.0
SCROLL_WORD = {"down": "вниз", "up": "вверх"}

ESCAPE_ROUNDS = 2
ESCAPE_PROBE = 0.4      # сек на поиск кнопки выхода
ESCAPE_RECHECK = 0.3    # сек на пересверку, выбрались ли

# Решения, которые человек принимает над остановленной задачей. Живут здесь, а
# не в runner: их обязаны знать все три стороны — шаг, который спрашивает,
# очередь, которая ждёт ответа, и API, которое ответ принимает.
HOLD_HANDLED = "situation_handled"  # private teaching receipt; never a public decision
HOLD_RETRY = "retry"    # экран поправлен руками, попробуй шаг ещё раз
HOLD_SKIP = "skip"      # шаг не критичный, иди дальше без него
HOLD_DROP = "drop"      # роняй задачу, как было бы без остановки
HOLD_GO = "go"          # только для «вслепую»: продолжить как есть
HOLD_DECISIONS = (HOLD_RETRY, HOLD_SKIP, HOLD_DROP, HOLD_GO)

HOLD_WORDS = {HOLD_HANDLED: "показанная ветка выполнена", HOLD_RETRY: "повторить шаг", HOLD_SKIP: "пропустить шаг",
              HOLD_DROP: "уронить задачу", HOLD_GO: "продолжить как есть"}


# Признаки экрана из системного интерфейса (шторка, статус-бар) есть на любом
# экране: якорь только на них проверяет не экран, а наличие статус-бара.
SYSTEM_UI_PREFIXES = ("com.android.systemui", "android:id/")


def is_weak_anchor(features) -> bool:
    """Все признаки — системный интерфейс, экран приложения ими не опознать."""
    def system(f):
        text = " ".join(str(v) for v in (f or {}).values())
        return any(p in text for p in SYSTEM_UI_PREFIXES)
    return bool(features) and all(system(f) for f in features)


class Cancelled(Exception):
    """Задача отменена пользователем."""


class Finished(Exception):
    """Сценарий закончен досрочно шагом «закончить сценарий» — это успех."""


class BudgetReached(Finished):
    """Потолок за сутки исчерпан — заканчивается весь прогон, а не блок.

    Отдельный вид нужен из-за ctx.run: там Finished означает «блок кончился»
    и гасится, чтобы вызывающий сценарий шёл дальше. Для потолка это было бы
    дыркой — действие ограничено, а сценарий продолжает его делать, — поэтому
    ctx.run пробрасывает его наружу, как отмену.
    """


class StepFailed(AssertionError):
    """Шаг сценария не выполнился — сценарий останавливается с артефактами.

    `miss` — JSON цели, которую искал промахнувшийся click_target; у любого
    другого падения пуст. Живёт на самом исключении, а не на контексте: так
    цель прошлого клика не припишется чужому падению.
    """
    miss: str = ""


class TapUncertain(StepFailed):
    """Тап мог дойти до устройства. Не пропускать и не отправлять повторно."""


class AmbiguousTarget(StepFailed):
    """Нажатия не было. Только человек может выбрать цель или повторить шаг."""
    failure_kind = "ambiguous_target"


class LaunchNotConfirmed(StepFailed):
    """Запуск уже отправлен. Следующий жест может попасть в чужое приложение."""


class AccountScreenCheckFailed(StepFailed):
    """Terminal gate: never retry/skip or collect account-screen artifacts."""
    failure_kind = "account_screen_check"
    private_screen = True


# Neither optional steps nor guard/solution handlers can absorb these outcomes.
TERMINAL_STEP_ERRORS = (Cancelled, AccountScreenCheckFailed, TapUncertain, AmbiguousTarget, LaunchNotConfirmed)


def _takes_miss(fn) -> bool:
    return _takes(fn, "miss")


def _takes(fn, name: str) -> bool:
    try:
        ps = inspect.signature(fn).parameters.values()
    except (TypeError, ValueError):
        return False
    return any(p.name == name or p.kind == p.VAR_KEYWORD for p in ps)


def scroll_spec(raw):
    """scroll_until= → ("down"|"up", N) или None. Принимает пару из кода и
    словарь {dir, max} из рецепта. Кривое значение — ValueError сразу, а не
    тихое «не листать»."""
    if raw is None:
        return None
    if isinstance(raw, dict):
        d, n = raw.get("dir"), raw.get("max")
    elif isinstance(raw, (list, tuple)) and len(raw) == 2:
        d, n = raw
    else:
        raise ValueError('scroll_until — пара (направление, сколько раз), например ("down", 5)')
    if d not in SCROLL_WORD:
        raise ValueError("scroll_until: направление down или up")
    if isinstance(n, bool) or not isinstance(n, int) or not 1 <= n <= SCROLL_MAX:
        raise ValueError(f"scroll_until: сколько раз — целое от 1 до {SCROLL_MAX}")
    return d, n


def раз(n: int) -> str:
    """1 раз, 2 раза, 5 раз, 12 раз."""
    if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14):
        return f"{n} раза"
    return f"{n} раз"


def sel_name(sel) -> str:
    """Как назвать цель в журнале: надпись или короткое имя id, а не словарь."""
    for key, value in dict(sel or {}).items():
        if key == "instance" or not isinstance(value, str) or not value:
            continue
        if key.startswith("resourceId"):
            return value.split("/")[-1].rstrip("$").replace("_", " ")
        return value
    return "цель"


def seek_what(name: str, within=None, near=None) -> str:
    """«Нравится» рядом с «Иван Петров» — для строки журнала о листании."""
    out = f"«{name}»"
    if within:
        out += f" внутри «{sel_name(within)}»"
    if near:
        out += f" рядом с «{sel_name(near)}»"
    return out


def _scrolled(scroll) -> str:
    """Хвост сообщения о промахе: сколько листали."""
    if not scroll:
        return ""
    return f" — пролистал {SCROLL_WORD[scroll[0]]} {раз(scroll[1])}, не нашлось"


def _miss_json(sel, text, img, at) -> str:
    """Цель промахнувшегося click_target — нормализованный JSON-безопасный вид."""
    def lst(v):
        if v is None:
            return []
        return list(v) if isinstance(v, (list, tuple)) else [v]
    try:
        return json.dumps({
            "sel": [d for d in lst(sel) if isinstance(d, dict)],
            "text": [str(t) for t in lst(text)],
            "img": Path(str(img)).name if img else "",
            "at": [float(c) for c in at] if at else [],
        }, ensure_ascii=False, default=str)
    except Exception:  # noqa: BLE001 — цель для показа не должна ломать падение
        return ""


# Ключи селектора, которые можно прислать в sel, и тип значения. Список =
# пересечение того, что панель умеет писать (farm/ui/selectors.py: resourceId,
# description, text, textContains, className, instance; farm/obstacle.py:
# resourceId, textContains, descriptionContains), и того, что принимает
# uiautomator2.Selector. Ключи библиотеки, которых панель не пишет, лишние.
# Неизвестный ключ иначе упал бы уже внутри задачи, после «повторить».
SEL_KEY_TYPES: dict = {
    **dict.fromkeys((
        "text", "textContains", "textStartsWith",
        "className", "description", "descriptionContains",
        "descriptionStartsWith", "packageName", "resourceId"), str),
    **dict.fromkeys(("index", "instance"), int),
    "clickable": bool,
}
# Только то, что генерирует панель, и точные родственники. `*Matches` не
# пускаем: это регулярка от клиента, исполняемая на устройстве (ReDoS); прочие
# bool-флаги нигде в сценариях/панели не встречаются (YAGNI).
MAX_SEL_ENTRIES = 8
# Значения берутся из выбранного в пикере узла: длинный text/description
# реален, 500 символов отвергали бы честный селектор.
MAX_SEL_VALUE_LEN = 2000
MAX_TEXT_ENTRIES = 20
_TYPE_WORD = {str: "строкой", int: "целым числом", bool: "true/false"}


def _check_sel(v) -> list:
    if not isinstance(v, list) or not all(isinstance(d, dict) for d in v):
        raise ValueError("sel — список словарей")
    if len(v) > MAX_SEL_ENTRIES:
        raise ValueError(f"sel: не больше {MAX_SEL_ENTRIES} селекторов")
    for d in v:
        if not d:
            raise ValueError("sel: селектор не может быть пустым")
        for k, val in d.items():
            want = SEL_KEY_TYPES.get(k)
            if want is None:
                raise ValueError(f"sel: неизвестный ключ селектора «{k}»")
            # bool — подкласс int: instance=True не должен проходить как 1
            ok = (isinstance(val, int) and not isinstance(val, bool)
                  if want is int else isinstance(val, want))
            if not ok:
                raise ValueError(f"sel: «{k}» должно быть {_TYPE_WORD[want]}")
            if want is str and len(val) > MAX_SEL_VALUE_LEN:
                raise ValueError(
                    f"sel: значение «{k}» длиннее {MAX_SEL_VALUE_LEN} символов")
    return v


def normalize_target(raw) -> dict:
    """Проверить исправленную человеком цель click_target. ValueError — не годится.

    Пропускает только ключи sel/text/img/at нужной формы; img — голое имя файла
    (путь пришёл бы от клиента, а читать по нему шаблон нельзя); at — доли
    экрана в [0, 1]. Пустое или None — «патча нет».
    """
    if not raw:
        return {}
    if not isinstance(raw, dict):
        raise ValueError("цель должна быть объектом")
    лишние = set(raw) - {"sel", "text", "img", "at", "within", "near", "at_rel"}
    if лишние:
        raise ValueError(f"неизвестные поля цели: {', '.join(sorted(map(str, лишние)))}")
    out: dict = {}
    if "sel" in raw:
        v = raw["sel"]
        out["sel"] = _check_sel(v)
    if "text" in raw:
        v = raw["text"]
        if not isinstance(v, list) or not all(isinstance(t, str) for t in v):
            raise ValueError("text — список строк")
        if len(v) > MAX_TEXT_ENTRIES:
            raise ValueError(f"text: не больше {MAX_TEXT_ENTRIES} строк")
        if any(len(t) > MAX_SEL_VALUE_LEN for t in v):
            raise ValueError(f"text: строка длиннее {MAX_SEL_VALUE_LEN} символов")
        out["text"] = v
    if "img" in raw:
        v = raw["img"]
        if v is not None and (not isinstance(v, str) or not v or v == ".." or "/" in v
                or "\\" in v or ".." in v or "\x00" in v or ":" in v
                or len(v) > 255):
            raise ValueError("img — имя файла без пути (до 255 символов, без «:»)")
        out["img"] = v
    if "at" in raw:
        v = raw["at"]
        ok = (isinstance(v, (list, tuple)) and len(v) == 2 and all(
            isinstance(c, (int, float)) and not isinstance(c, bool)
            and 0 <= c <= 1 for c in v))   # NaN не проходит сравнение
        if not ok:
            raise ValueError("at — две доли экрана от 0 до 1")
        out["at"] = [float(c) for c in v]
    # Смещение точки от места поиска: None — снять (новое место без смещения).
    if "at_rel" in raw:
        v = raw["at_rel"]
        if v is not None:
            ok = (isinstance(v, (list, tuple)) and len(v) == 2
                  and all(isinstance(c, (int, float)) and not isinstance(c, bool)
                          and -1 <= c <= 1 for c in v))
            if not ok:
                raise ValueError("at_rel — два числа от -1 до 1")
            v = [float(c) for c in v]
        out["at_rel"] = v
    # Место поиска: словарь — заменить, None — снять (у нового шага его нет).
    for поле in ("within", "near"):
        if поле in raw:
            v = raw[поле]
            if v is not None:
                if not isinstance(v, dict):
                    raise ValueError(f"{поле} — словарь селектора или null")
                _check_sel([v])
                чужие = set(v) - set(scope.ANCHOR_KEYS)
                if чужие:
                    raise ValueError(f"{поле}: признак «{sorted(чужие)[0]}» не подходит")
            out[поле] = v
    # цель из одних пустых частей resolve не разберёт (сырой ValueError в задаче)
    if not (out.get("sel") or out.get("text") or out.get("img") or out.get("at")):
        raise ValueError("цель пуста: нужен sel, text, img или at")
    return out


class DeviceContext(OperationsMixin):
    # Сколько необязательных шагов сейчас выполняется (см. attempt). Атрибут
    # класса, чтобы не трогать __init__: ноль — обычный шаг.
    _optional_depth = 0

    def __init__(
            self,
            serial: str,
            params: dict[str, Any] | None = None,
            logger: Callable[[str], None] | None = None,
            cancel_check: Callable[[], bool] | None = None,
            artifacts_dir: Path | None = None,
            device_name: str = "",
            scenario_assets: Path | None = None,
            job_id: str = "",
            scenario_key: str = "",
            scenario_name: str = "",
            hold: Callable[[str], str] | None = None,
            take_target_patch: Callable[[], dict | None] | None = None,
            account_bindings: list[dict] | None = None,
            account_platforms: list[str] | None = None,
    ) -> None:
        self.serial = serial
        self._popup_watcher = None
        self._popup_texts: set[str] = set()
        # None preserves ad-hoc contexts; runner always supplies an accepted snapshot.
        self._account_bindings = ([dict(a) for a in account_bindings]
                                  if account_bindings is not None else None)
        self._account_generation = None
        self._account_platforms = list(account_platforms) if account_platforms is not None else None
        self.device_name = device_name or serial
        # Чем подписывать отклонения: без задачи и сценария запись сообщает
        # о беде, но не говорит, где её искать.
        self.job_id = job_id
        self.scenario_key = scenario_key
        self.scenario_name = scenario_name or scenario_key
        self.params = params or {}
        self._logger = logger or (lambda m: log.info("[%s] %s", serial, m))
        self._cancel_check = cancel_check or (lambda: False)
        self.artifacts_dir = artifacts_dir
        self.last_tap: tuple[float, float] | None = None   # куда в последний раз нажимали (доли экрана)
        self.scenario_assets = scenario_assets
        # Как спросить человека, что делать с промахнувшимся шагом. Подставляет
        # очередь: только она может остановить задачу, не отпустив устройство.
        # None означает «спрашивать некому» — шаг падает, как раньше.
        self._hold = hold
        # Исправленная цель от человека: отдаёт и забывает (один раз на ответ).
        self._take_target_patch = take_target_patch
        self.started_at = time.time()
        self._shot_n = 0
        self._escape_n = 0
        self._lost_n = 0
        self._holds = 0
        # Сторож долгих циклов (on_track): когда смотрели, что видели, сколько раз подряд.
        self._watch_at = 0.0
        self._watch_sig = ""
        self._watch_same = 0
        self._layer_shots: set[str] = set()   # подписи LAYER, уже снятые
        self.human = False
        # Замедление прогона для отладки: 1 — как есть, 0.5 — вдвое медленнее.
        # Растягивает паузы и добавляет «подумать» перед каждым жестом.
        self.speed = 1.0
        # Колбэк отметки статуса текущего шага («retried», «skipped»): даёт runner.
        self.step_mark: Callable[[str], None] | None = None
        # Runtime-only observations; no payload/error text or resume semantics.
        self.retry_note: Callable[[str, object, dict], None] | None = None
        self._retry_stack: list[dict] = []
        # Каким слоем резолвера найдена цель текущего шага (для отчёта о запуске).
        self.layer_note: Callable[[Any], None] | None = None
        self.settle = True
        # Учёт времени по причинам (settle/wait_target/sleep/resolve) и признак
        # «только что листали»: после свайпа ждём рамку цели, а не весь экран.
        self.time_by_reason: dict[str, float] = {}
        self._spend_stack: list[list] = []
        self.recent_scroll = False
        self._watch_frame = None
        self._stack: list[str] = []   # цепочка вызванных блоков, см. run()
        self._guards = guards.GuardEngine()
        # Draft acceptance may freeze the source scenario's guard toggle.
        # None keeps ordinary scenarios' existing live policy lookup.
        self._guards_enabled_override: bool | None = None

    # ------------------------------------------------------------------ базовое
    def log(self, message: str) -> None:
        """Внутри блока строки идут с отступом — иначе в журнале каша:
        непонятно, чей это шаг, вызывающего сценария или вызванного."""
        self._logger("  " * len(self._stack) + str(message))

    def check_cancel(self) -> None:
        if self._cancel_check():
            raise Cancelled("отменено пользователем")
        if (self._account_bindings is not None
                and self._account_generation != accounts.binding_generation()):
            try:
                self._account_generation = accounts.validate_binding(self.serial, self._account_bindings,
                                                                      self._account_platforms)
            except accounts.BindingChanged as e:
                raise StepFailed(str(e)) from None

    def sleep(self, seconds: float) -> None:
        """Пауза с проверкой отмены каждые 0.2 с."""
        if self.speed and self.speed < 1:
            seconds = seconds / self.speed
        end = time.time() + seconds
        with self.spend("sleep"):
            while time.time() < end:
                self.check_cancel()
                time.sleep(min(0.2, end - time.time()))

    def sleep_between(self, lo: float, hi: float) -> None:
        """Случайная пауза от lo до hi секунд (равномерно). Ровная пауза на
        сорока телефонах — «ботовой» почерк; отмена и speed — как у sleep."""
        lo, hi = float(lo), float(hi)
        if hi < lo:
            lo, hi = hi, lo
        seconds = random.uniform(lo, hi)
        self.log(f"пауза {seconds:.1f} с (от {lo:g} до {hi:g})")
        self.sleep(seconds)

    @contextlib.contextmanager
    def spend(self, reason: str):
        """Записать время блока на причину. Вложенное время вычитается из
        внешней причины, иначе sleep внутри resolve считался бы дважды."""
        frame = [time.monotonic(), 0.0]
        self._spend_stack.append(frame)
        try:
            yield
        finally:
            self._spend_stack.pop()
            total = time.monotonic() - frame[0]
            own = max(0.0, total - frame[1])
            self.time_by_reason[reason] = self.time_by_reason.get(reason, 0.0) + own
            if self._spend_stack:
                self._spend_stack[-1][1] += total

    def fail(self, message: str, miss: str = "", *, failure_kind: str = "") -> None:
        e = StepFailed(message)
        e.miss = miss
        e.failure_kind = failure_kind
        raise e

    def _stuck(self, что: str, miss: str = "", kind: str = "", obstacle: str = "",
               refusal: str = HOLD_DROP) -> str:
        """Шаг промахнулся — спросить человека, что делать. Вернуть решение.

        Останавливаться имеет смысл только пока экран на телефоне ещё тот
        самый: отпущенное устройство тут же забирает следующая задача, и
        показывать человеку становится нечего. Поэтому останавливает не
        интерфейс «потом», а сам шаг — здесь и сейчас.

        Ответ DROP означает «веди себя как раньше»: без включённой остановки
        (`FARM_HOLD=0`), без очереди (сценарий гоняют из теста или из кода) и
        после исчерпания потолка остановок шаг падает ровно как до появления
        этого механизма.
        """
        # refusal — ответ, когда человек не отвечал вовсе (спросить некого,
        # потолок, сорванный вопрос): DROP для промаха шага, «идти дальше» для
        # сторожа долгого цикла — он и раньше листал до конца.
        if self._hold is None or not config.HOLD:
            return refusal
        if self._optional_depth:
            # Необязательный шаг: человек заранее сказал «не нашёл — не страшно».
            # Останавливать из-за него задачу и держать устройство — значит
            # нарушить это обещание, поэтому отвечаем за человека.
            return refusal
        if self._holds >= config.HOLD_MAX_PER_JOB:
            self.log(f"остановок в этой задаче уже {self._holds}, "
                     f"потолок исчерпан — дальше без вопросов")
            return refusal
        self.check_cancel()
        self._holds += 1
        try:
            # miss/kind/obstacle отдаём только тем колбэкам, что их принимают:
            # одноаргументный hold (тесты, чужой код) работает как раньше.
            доп = {k: v for k, v in (("miss", miss), ("kind", kind), ("obstacle", obstacle))
                   if v and _takes(self._hold, k)}
            решение = self._hold(что, **доп)
        except Cancelled:
            raise      # отмена задачи — не «решение человека»
        except Exception as e:  # noqa: BLE001 — сорванный вопрос не меняет исход
            self.log(f"спросить человека не удалось: {e}")
            return refusal
        # Отмена будит остановленную задачу тем же событием, что и решение, —
        # иначе она проспала бы отмену до конца ожидания. Поэтому здесь
        # проверяем заново: «разбудили» и «ответили» это не одно и то же.
        self.check_cancel()
        if решение not in HOLD_DECISIONS and not (kind == "branch_unknown" and решение == HOLD_HANDLED):
            self.log(f"непонятное решение «{решение}» — роняю задачу")
            return HOLD_DROP
        self.log(f"решение человека: {HOLD_WORDS[решение]}")
        return решение

    def _secure_cause(self, беда: str) -> str:
        """Промах на защищённом экране: назвать настоящую причину и записать
        отклонение. «Не найдена цель» человеку ничего не скажет — зрение тут
        слепо, и чинится это селектором, а не картинкой."""
        причина = "экран защищён от снимков — зрение здесь не работает"
        self.log(причина)
        try:
            dv.deviations.record(
                kind=dv.SECURE, title=причина,
                detail="Приложение закрыло экран от снимков (FLAG_SECURE): текст и "
                       "картинка на нём не видны, работают только селекторы.",
                device_name=self.device_name, job_id=self.job_id,
                scenario_key=self.scenario_key, scenario_name=self.scenario_name,
                signature=self.scenario_key or причина)
        except Exception:  # noqa: BLE001 — отчёт не должен ломать разбор промаха
            pass
        return f"{причина}. {беда}"

    def _ask_blind(self, что: str) -> str:
        """Шаг собирается пройти вслепую — спросить человека, что делать.

        Метка «blind» уже стоит на шаге: по ней очередь понимает, что это не
        промах, и предлагает «продолжить как есть». Не спрашиваем (и идём как
        раньше) без очереди, при `FARM_HOLD=0` или `FARM_HOLD_BLIND=0`; сорванный
        вопрос и непонятный ответ тоже не роняют задачу — падает только тот,
        кто сам сказал «уронить». Потолок остановок на задачу не тратим:
        сценарий с десятком слабых якорей не должен исчерпать его на них.
        """
        if self._hold is None or not config.HOLD or not config.HOLD_BLIND:
            return HOLD_GO
        if self._optional_depth:
            # Вслепую по необязательному шагу не тапаем: честный пропуск лучше
            # тапа по координатам, которых уже может не быть.
            return HOLD_DROP
        self.check_cancel()
        try:
            решение = self._hold(что)
        except Cancelled:
            raise
        except Exception as e:  # noqa: BLE001
            self.log(f"спросить человека не удалось: {e} — иду дальше вслепую")
            return HOLD_GO
        self.check_cancel()
        if решение not in HOLD_DECISIONS:
            self.log(f"непонятное решение «{решение}» — иду дальше вслепую")
            return HOLD_GO
        self.log(f"решение человека: {HOLD_WORDS[решение]}")
        return решение

    def humanize(self) -> None:
        """Человечный режим: разброс точек тапа, кривые свайпы, посимвольная
        печать и микропаузы перед действиями. Включается на весь сценарий."""
        self.human = True

    def pause(self, lo: float = 0.4, hi: float = 1.5) -> None:
        """Случайная пауза «подумал и нажал»."""
        self.sleep(control.humanize.pause_time(lo, hi))

    def _pre_action(self) -> None:
        """Микропауза перед жестом в человечном режиме."""
        if self.human:
            self.sleep(control.humanize.pause_time(0.15, 0.7))
        if self.speed and self.speed < 1:
            # sleep() растягивает на 1/speed: при 0.5 это секунда «на подумать».
            self.sleep((1 - self.speed))

    def _settle(self, target: dict | None = None) -> None:
        """Дождаться, пока экран дорисуется, прежде чем искать цель.

        После свайпа весь экран (лента) может дорисовываться вечно, поэтому
        ждём только рамку цели, а без цели — укороченный таймаут.
        """
        if not (self.settle and config.SETTLE):
            return
        if self.recent_scroll and target:
            with self.spend("wait_target"):
                control.wait_target_stable(
                    self.serial, lambda xml: control.stability.find_bounds(xml, **target))
        elif self.recent_scroll:
            with self.spend("settle"):
                control.wait_stable(self.serial, timeout=min(
                    config.SETTLE_TIMEOUT, config.SCROLL_SETTLE_TIMEOUT))
        else:
            with self.spend("settle"):
                control.wait_stable(self.serial)

    @property
    def d(self):
        """Сырой клиент uiautomator2. None, если подключиться не удалось."""
        return u2pool.get(self.serial)

    def require_u2(self):
        d = self.d
        if d is None:
            raise StepFailed("uiautomator2 недоступен на этом устройстве")
        return d

    @property
    def size(self) -> tuple[int, int]:
        return control.size(self.serial)

    # ------------------------------------------------------------------ ввод
    def tap(self, x: float, y: float) -> None:
        self.check_cancel()
        self._pre_action()
        self.recent_scroll = False
        self.last_tap = (x, y)
        if self.human:
            self._dispatch_click(control.humanize.tap, self.serial, x, y)
        else:
            self._dispatch_click(control.tap, self.serial, x, y)

    def double_tap(self, x: float, y: float) -> None:
        """Двойной тап (лайк по двойному касанию). В человечном режиме точка
        слегка разбросана: два касания в один и тот же пиксель — машинный
        почерк."""
        self.check_cancel()
        self._pre_action()
        self.recent_scroll = False
        if self.human:
            x = min(1.0, max(0.0, x + random.uniform(-0.008, 0.008)))
            y = min(1.0, max(0.0, y + random.uniform(-0.008, 0.008)))
        self.last_tap = (x, y)
        self._dispatch_click(control.double_tap, self.serial, x, y)

    def long_tap(self, x: float, y: float, duration: float = 0.8) -> None:
        self.check_cancel()
        self._pre_action()
        self.recent_scroll = False
        self._dispatch_click(control.long_tap, self.serial, x, y, duration)

    def swipe(self, x1: float, y1: float, x2: float, y2: float, duration: float = 0.25,
              path: list[list[float]] | None = None) -> None:
        self.check_cancel()
        if path is not None:
            validate_swipe(x1, y1, x2, y2, duration, path)
        self._pre_action()
        self.recent_scroll = True
        if path is not None:
            # Записанную кривую не меняем. После потери ответа жест не повторяем.
            self._dispatch_click(lambda: control.swipe(self.serial, x1, y1, x2, y2, duration, path=path))
        elif self.human:
            control.humanize.swipe(self.serial, x1, y1, x2, y2, duration)
        else:
            control.swipe(self.serial, x1, y1, x2, y2, duration)

    def scroll_down(self, times: int = 1) -> None:
        for _ in range(times):
            self.swipe(0.5, 0.75, 0.5, 0.3, 0.25)
            self.sleep(0.3)

    def scroll_up(self, times: int = 1) -> None:
        for _ in range(times):
            self.swipe(0.5, 0.3, 0.5, 0.75, 0.25)
            self.sleep(0.3)

    def type(self, value: str, clear: bool = False, method: str = "auto") -> None:
        check_method(method, account=isinstance(value, AccountValue))
        self.check_cancel()
        self._settle()
        self._pre_action()
        if method != "auto":
            control.text(self.serial, value, clear=clear, method=method)
        elif self.human:
            control.humanize.send_text(self.serial, value, clear=clear)
        else:
            control.text(self.serial, value, clear=clear)

    def phrase(self, text: str) -> str:
        """Один из вариантов текста: «{привет|здравствуй}» → «привет».

        Вариант выбирается на каждом телефоне свой, поэтому сорок телефонов
        не отправляют один и тот же текст. Вариантов нет — текст как есть.
        """
        out = phrases.pick(text)
        if out != text:
            self.log(f"вариант текста: «{out}»")
        return out

    def key(self, name: str) -> None:
        self.check_cancel()
        control.key(self.serial, name)

    def back(self) -> None:
        self.key("back")

    def home(self) -> None:
        self.key("home")

    def unlock(self, pin: str | None = None) -> None:
        self.check_cancel()
        control.unlock(self.serial, pin)

    # ------------------------------------------------------------------ поиск элементов
    def find(self, timeout: float = 10, **selector):
        """Найти элемент по селектору uiautomator2: text=, resourceId=, description=, ...

        Возвращает объект элемента или None.
        """
        d = self.require_u2()
        el = d(**selector)
        # Ожидание нарезано на куски: `el.wait(10)` не прерывается изнутри, и
        # отмена ждала бы конца таймаута, хотя человек уже нажал «отменить».
        end = time.time() + timeout
        while True:
            self.check_cancel()
            кусок = min(FIND_SLICE, max(0.0, end - time.time()))
            if el.wait(timeout=кусок):
                return el
            if time.time() >= end:
                return None

    def click(self, timeout: float = 10, scroll: bool = True,
              within: dict | None = None, near: dict | None = None,
              scroll_until=None, **selector) -> None:
        """Найти и нажать. Не нашлось на экране — проскроллить к элементу.

        Падает с понятным сообщением, если элемента нет и после прокрутки.
        Или не падает, а ждёт человека — см. `_stuck`.
        within/near — где искать среди одинаковых (см. `_click_scoped`).
        scroll_until=("down", 5) — не видно на экране: листать и искать снова
        (см. `_seek`); тогда u2 сам к элементу не прокручивает.
        """
        scroll_until = scroll_spec(scroll_until)
        if within or near:
            return self._click_scoped((selector,), within, near, timeout, scroll_until)
        if scroll_until:
            return self._click_scrolling((selector,), timeout, scroll_until)
        беда = f"не найден элемент {selector} за {timeout} с"
        while True:
            self.check_cancel()
            self._settle(selector)
            el = self.find(timeout=timeout, **selector)
            if el is None and scroll:
                el = self._scroll_to(**selector)
            for _situation_attempt in range(10):
                if el is not None or not self._rescue():
                    break
                el = self.find(timeout=5, **selector)
                if el is None and scroll:
                    el = self._scroll_to(**selector)
            if el is not None:
                self._click_el(el)
                return
            решение = self._stuck(беда)
            if решение == HOLD_RETRY:
                continue
            if решение == HOLD_SKIP:
                return
            self.fail(беда)

    def click_any(self, *selectors: dict, timeout: float = 10,
                  within: dict | None = None, near: dict | None = None,
                  scroll_until=None) -> None:
        """Цепочка селекторов из конструктора: нажимается первый найденный.

        Запасные селекторы спасают на другой прошивке или локали, где
        основной не совпал. Общий timeout делится на быстрые круги по всем
        кандидатам, затем последняя попытка — прокрутка к каждому.
        within/near применяются к каждому варианту цепочки, scroll_until — как
        у `click`.
        """
        scroll_until = scroll_spec(scroll_until)
        if within or near:
            return self._click_scoped(selectors, within, near, timeout, scroll_until)
        if scroll_until:
            return self._click_scrolling(selectors, timeout, scroll_until)
        беда = f"не найден ни один из селекторов {list(selectors)} за {timeout} с"
        while True:
            self.check_cancel()
            self._settle()
            if self._click_first(selectors, timeout):
                return
            решение = self._stuck(беда)
            if решение == HOLD_RETRY:
                continue
            if решение == HOLD_SKIP:
                return
            self.fail(беда)

    def _click_first(self, selectors: tuple, timeout: float) -> bool:
        """Один круг поиска цепочки: быстрые попытки, прокрутка, стражи."""
        end = time.time() + timeout
        while True:
            for sel in selectors:
                el = self.find(timeout=1.5, **sel)
                if el is not None:
                    self._click_el(el)
                    return True
            if time.time() >= end:
                break
        for sel in selectors:
            el = self._scroll_to(**sel)
            if el is not None:
                self._click_el(el)
                return True
        for _situation_attempt in range(10):
            if not self._rescue():
                break
            for sel in selectors:
                el = self.find(timeout=1.5, **sel)
                if el is not None:
                    self._click_el(el)
                    return True
        return False

    # ------------------------------------------------ «внутри» и «рядом с»
    def find_scoped(self, selectors, within: dict | None = None,
                    near: dict | None = None, timeout: float = 10):
        """Узел первого из селекторов, найденный внутри контейнера / ближайший
        к ориентиру, и причина промаха ("within", "near", "target").

        Ищется по дампу (farm/ui/scope.py): u2 не умеет «ближайший к», а одна
        логика на оба случая проще проверяется. Хотя бы один дамп снимается и
        при timeout=0.
        """
        end = time.time() + timeout
        причина = "target"
        while True:
            self.check_cancel()
            try:
                w, h = self.size
                nodes = tree.parse(self.dump_hierarchy(), w, h)
            except StepFailed:
                raise
            except Exception:  # noqa: BLE001 — дамп не снялся, следующий круг
                nodes = []
            if nodes and tree.modal_root(nodes) is not None:
                place = resolve.place_of(nodes, within, near, strict=True)
                resolve.require_foreground(nodes, place[2] if place else None)
            for sel in selectors:
                try:
                    node, why = scope.pick(nodes, dict(sel), within, near, strict=True)
                    if why == "ambiguous":
                        resolve.ambiguous()
                except scope.ScopeError as e:
                    self.fail(str(e))
                if node is not None:
                    resolve.require_foreground(nodes, node)
                    return node, ""
                if why != "target":
                    причина = why
            resolve.require_foreground(nodes, None)
            if time.time() >= end:
                return None, причина
            time.sleep(min(LOOP_PAUSE_SCOPED, max(0.0, end - time.time())))

    def _scope_miss(self, selectors, within, near, timeout, причина: str) -> str:
        что = list(selectors) if len(selectors) > 1 else dict(selectors[0])
        if причина == "within":
            return (f"не найдено место поиска {within} за {timeout} с — "
                    f"внутри него искать {что}")
        if причина == "near":
            return f"не найден ориентир {near} за {timeout} с — рядом с ним искать {что}"
        где = f"внутри {within}" if within else f"рядом с {near}"
        return f"не найден элемент {что} {где} за {timeout} с"

    def _click_scoped(self, selectors, within, near, timeout: float, scroll=None) -> None:
        что = seek_what(sel_name(selectors[0]), within, near)
        while True:
            self.check_cancel()
            self._settle()
            why = ["target"]

            def look(first):
                # «Рядом с» требует ориентир И цель на одном экране: pick без
                # ориентира цель не отдаёт — одна видимость ничего не даст.
                node, why[0] = self.find_scoped(
                    selectors, within, near, timeout if first else min(timeout, SCROLL_LOOK))
                return node

            node = self._seek(look, scroll, что)
            for _situation_attempt in range(10):
                if node is not None or not self._rescue():
                    break
                node, why[0] = self.find_scoped(selectors, within, near, 5)
            if node is not None:
                self._tap_node(node)
                return
            беда = self._scope_miss(selectors, within, near, timeout, why[0]) + _scrolled(scroll)
            решение = self._stuck(беда)
            if решение == HOLD_RETRY:
                continue
            if решение == HOLD_SKIP:
                return
            self.fail(беда)

    # ------------------------------------------------ «листать, пока не найдётся»
    def _seek(self, look, scroll, что: str):
        """Найти цель, а не видно — листать и искать снова, до N раз.

        look(first) → находка или None; first — первый взгляд, с полным
        таймаутом шага. Листание только по выбору (поле scroll шага), каждое
        пишется в журнал словами: человек не должен гадать, отчего ферма
        вдруг листает.
        """
        found = look(True)
        if found is not None or not scroll:
            return found
        d, n = scroll
        for i in range(1, n + 1):
            self.check_cancel()
            self.log(f"листаю {SCROLL_WORD[d]} ({i} из {n}): ищу {что}")
            if d == "down":
                self.scroll_down()
            else:
                self.scroll_up()
            self._settle()
            found = look(False)
            if found is not None:
                return found
        return None

    def _click_scrolling(self, selectors, timeout: float, scroll) -> None:
        """click/click_any с листанием, без места поиска (поиск через u2)."""
        if len(selectors) == 1:
            беда = f"не найден элемент {dict(selectors[0])} за {timeout} с"
        else:
            беда = f"не найден ни один из селекторов {list(selectors)} за {timeout} с"
        беда += _scrolled(scroll)
        что = seek_what(sel_name(selectors[0]))

        def look(first):
            t = timeout if first else min(timeout, SCROLL_LOOK)
            end = time.time() + t
            while True:
                for sel in selectors:
                    кусок = t if len(selectors) == 1 else max(0.0, min(1.5, end - time.time()))
                    el = self.find(timeout=кусок, **sel)
                    if el is not None:
                        return el
                if time.time() >= end:
                    return None

        while True:
            self.check_cancel()
            self._settle()
            el = self._seek(look, scroll, что)
            for _situation_attempt in range(10):
                if el is not None or not self._rescue():
                    break
                el = look(False)
            if el is not None:
                self._click_el(el)
                return
            решение = self._stuck(беда)
            if решение == HOLD_RETRY:
                continue
            if решение == HOLD_SKIP:
                return
            self.fail(беда)

    def _tap_node(self, node) -> None:
        """Нажать узел дампа: в центр, в человечном режиме — в случайную точку."""
        x1, y1, x2, y2 = node.bounds
        if self.human:
            self.check_cancel()
            self._pre_action()
            x, y = control.humanize.point_in(x1, y1, x2, y2)
            self.last_tap = (x, y)
            self._dispatch_click(control.humanize.tap, self.serial, x, y)
            return
        self.tap((x1 + x2) / 2, (y1 + y2) / 2)

    def _scroll_to(self, **selector):
        """Прокрутить список к элементу — экран мог оказаться меньше макета."""
        d = self.d
        if d is None:
            return None
        try:
            d(scrollable=True).scroll.to(**selector)
        except Exception:  # noqa: BLE001 — нет прокручиваемого контейнера
            return None
        return self.find(timeout=2, **selector)

    def _click_el(self, el) -> None:
        """Нажать найденный элемент. В человечном режиме — не в центр."""
        self._pre_action()
        snapshot = resolve.checked_element(el)
        resolve.check_element_window(self, snapshot)
        if self.human:
            try:
                b = snapshot.info["bounds"]
                w, h = self.size
                x, y = control.humanize.point_in(
                    b["left"] / w, b["top"] / h, b["right"] / w, b["bottom"] / h)
            except (Cancelled, StepFailed):
                raise
            except Exception:  # noqa: BLE001 — info недоступен, ввод ещё не начинался
                pass
            else:
                self.last_tap = (x, y)
                self._dispatch_click(control.humanize.tap, self.serial, x, y)
                return
        self._dispatch_click(el.click)

    def _dispatch_click(self, send, *args):
        self.check_cancel()
        try:
            send(*args)
        except TERMINAL_STEP_ERRORS:
            raise
        except Exception as exc:
            raise TapUncertain("Нет подтверждения нажатия. Проверьте экран телефона перед повтором.") from exc

    def _tap_recovered(self, hit):
        self._pre_action()
        x, y = control.to_pixels(self.serial, hit.x, hit.y)
        if not resolve.observation_valid(self, hit.observation):
            raise StepFailed("Экран изменился или недоступен после восстановления цели. Нажатие отменено.")
        self.recent_scroll = False
        self.last_tap = (hit.x, hit.y)
        # Одно касание без автоматического переключения транспорта после ошибки.
        self._dispatch_click(self.shell, ["input", "tap", str(x), str(y)])

    def click_if_exists(self, timeout: float = 2, **selector) -> bool:
        el = self.find(timeout=timeout, **selector)
        if el is None:
            return False
        resolve.check_element_window(self, resolve.checked_element(el, selector))
        self._dispatch_click(el.click)
        return True

    def exists(self, timeout: float = 2, **selector) -> bool:
        return self.find(timeout=timeout, **selector) is not None

    def wait_gone(self, timeout: float = 10, **selector) -> bool:
        d = self.require_u2()
        return d(**selector).wait_gone(timeout=timeout)

    def set_text(self, value: str, timeout: float = 10, **selector) -> None:
        беда = f"не найдено поле ввода {selector}"
        while True:
            self.check_cancel()
            self._settle()
            el = self.find(timeout=timeout, **selector)
            for _situation_attempt in range(10):
                if el is not None or not self._rescue():
                    break
                el = self.find(timeout=5, **selector)
            if el is not None:
                break
            решение = self._stuck(беда)
            if решение == HOLD_RETRY:
                continue
            if решение == HOLD_SKIP:
                return
            self.fail(беда)
        self._dispatch_click(el.click)
        self.sleep(0.3)
        self.check_cancel()
        el.set_text(value)

    def text_on_screen(self, needle: str) -> bool:
        return needle in self.dump_hierarchy()

    # ------------------------------------------------------------------ многослойные цели
    def screen_bytes(self) -> bytes:
        """Свежий JPEG экрана для слоёв зрения."""
        return control.screenshot(self.serial, quality=85)

    def asset(self, name: str) -> tuple[bytes | None, float]:
        """Байты ассета записи и базовый масштаб (ширина сейчас ÷ при записи)."""
        if not self.scenario_assets:
            return None, 1.0
        path = Path(self.scenario_assets) / name
        if not path.is_file():
            return None, 1.0
        base = 1.0
        try:
            meta = json.loads(
                (Path(self.scenario_assets) / "meta.json").read_text("utf-8"))
            width = float(meta.get("screen_width") or 0)
            if width > 0:
                base = self.size[0] / width
        except (OSError, ValueError):
            pass
        return path.read_bytes(), base

    def click_target(self, *a, **kw) -> None:
        # Остаток времени (за вычетом settle/sleep внутри) — это поиск цели.
        with self.spend("resolve"):
            return self._click_target(*a, **kw)

    def _click_target(self, sel=None, text=None, img=None, at=None,
                     timeout: float = 10, within: dict | None = None,
                     near: dict | None = None, at_rel=None, scroll_until=None) -> None:
        """Клик по многослойной цели: селекторы → текст → OCR → шаблон → точка.

        После «повторить» человек мог приложить исправленную цель: заменяются
        ровно присланные ключи, и дальше все попытки ЭТОГО вызова идут с ней
        (даже если следующая остановка пройдёт без нового патча). Патч живёт в
        локальных переменных — следующий click_target получит свои аргументы.

        within/near соблюдают все слои (resolve._resolve_scoped); точка с местом —
        только смещение `at_rel` от контейнера/ориентира, абсолютная `at` тогда
        для тапа не берётся.

        scroll_until — листать, пока не найдётся (`_seek`). С листанием слой
        точки не нажимается вовсе: после свайпа «место, где было» — уже другой
        пост, а тап вслепую там хуже честного промаха.
        """
        scroll_until = scroll_spec(scroll_until)

        def _беда(причина=""):
            if причина == "within":
                return (f"не найдено место поиска {within} — внутри него искать цель "
                        f"sel={sel}{_scrolled(scroll_until)}")
            if причина == "near":
                return (f"не найден ориентир {near} — рядом с ним искать цель "
                        f"sel={sel}{_scrolled(scroll_until)}")
            где = (f" внутри {within}" if within else "") + (f" рядом с {near}" if near else "")
            return (f"цель не найдена ни одним слоем: "
                    f"sel={sel} text={text} img={img} at={at}{где}{_scrolled(scroll_until)}")
        беда = _беда()
        while True:
            self.check_cancel()
            self._settle()
            место = {k: v for k, v in (("within", within), ("near", near)) if v}
            if место:
                место["at_rel"] = at_rel
            why: list = []
            вслепую = not scroll_until

            def look(first, место=место, sel=sel, text=text, img=img, at=at):
                return resolve.resolve(
                    self, sel=sel, text=text, img=img, at=at, blind=вслепую, why=why,
                    timeout=timeout if first else min(timeout, SCROLL_LOOK), **место)

            имя = (text[0] if text else sel_name((sel or [{}])[0])) if (text or sel) else "цель"
            blocked = None
            try:
                hit = self._seek(look, scroll_until,
                                 seek_what(str(имя), место.get("within"), место.get("near")))
                for _situation_attempt in range(10):
                    if hit is not None or not self._rescue():
                        break
                    why.clear()
                    hit = resolve.resolve(self, sel=sel, text=text, img=img, at=at,
                                          timeout=5, why=why, blind=вслепую, **место)
            except AmbiguousTarget as exc:
                # Это не промах. Не листаем, не применяем правила окон или точку.
                self._stop_popup_watcher()
                blocked, hit, беда = exc, None, str(exc)
            if not blocked and hit is None and why:
                беда = _беда(why[-1])
            if hit is not None and hit.layer == "point":
                # Ни один слой, кроме сохранённых координат, цель не нашёл:
                # тап уйдёт «в то место, где она была». Спрашиваем ДО тапа —
                # пока на телефоне тот экран, на котором это выяснилось.
                if self.step_mark:
                    self.step_mark("blind")
                вопрос = ("цель не найдена ни селектором, ни текстом, ни картинкой — "
                          "тап вслепую по сохранённым координатам. Продолжить?")
                self.log(вопрос)
                решение = self._ask_blind(вопрос)
                if решение == HOLD_RETRY:
                    continue
                if решение == HOLD_SKIP:
                    return
                if решение == HOLD_DROP:
                    self.fail(беда, _miss_json(sel, text, img, at))
                break
            if hit is not None:
                break
            miss = _miss_json(sel, text, img, at)
            if not blocked and resolve.screen_secure(self):
                беда = self._secure_cause(беда)
            решение = self._stuck(беда, miss)
            if решение == HOLD_RETRY:
                беда = _беда()
                патч = self._take_target_patch() if self._take_target_patch else None
                if патч:
                    sel = патч.get("sel", sel)
                    text = патч.get("text", text)
                    img = патч.get("img", img)
                    at = патч.get("at", at)
                    within = патч.get("within", within)
                    near = патч.get("near", near)
                    # Новое место — старое смещение от него не годится.
                    if "within" in патч or "near" in патч or "at_rel" in патч:
                        at_rel = патч.get("at_rel")
                    беда = _беда()
                    self.log(f"цель заменена человеком: {', '.join(патч)}")
                continue
            if решение == HOLD_SKIP:
                return
            if blocked:
                blocked.miss = miss
                raise blocked
            self.fail(беда, miss)
        if self.layer_note:
            try:
                self.layer_note(hit)
            except Exception:  # noqa: BLE001 — отчёт не должен ронять клик
                pass
        if hit.layer == "point":
            self.log("тап вслепую по координатам: результат не проверен")
        if hit.layer != "selector" and getattr(hit, "observation", None) is None:
            self.log(f"цель найдена слоем «{hit.layer}» ({hit.detail}) — "
                     f"селекторы не совпали, пора обновить сценарий")
            # Тихая поломка: сценарий не упал, и без записи об этом узнают
            # только когда отвалится и последний слой — то есть в самый
            # неудобный момент.
            # Кадр — только при первом попадании подписи на этом устройстве:
            # отклонения сливаются по подписи, а цикл с устаревшим селектором
            # иначе писал бы по картинке на каждый клик.
            подпись = f"{hit.layer}|{sel}"
            shot = ""
            if подпись not in self._layer_shots:
                self._layer_shots.add(подпись)
                shot = self._deviation_shot("layer")
            try:
                dv.deviations.record(
                    kind=dv.LAYER,
                    title=f"селектор устарел, спас слой «{hit.layer}»",
                    detail=f"Цель нашлась не селектором, а слоем «{hit.layer}» "
                           f"({hit.detail}). Сценарий доехал, но запас прочности "
                           f"израсходован — поправьте селектор шага.",
                    device_name=self.device_name,
                    job_id=self.job_id,
                    scenario_key=self.scenario_key,
                    scenario_name=self.scenario_name,
                    shot=shot,
                    signature=подпись,
                )
            except Exception as e:  # noqa: BLE001 — запись не роняет прогон
                self.log(f"отклонение об устаревшем селекторе не записалось: {e}")
        self._tap_checked(hit, sel, text)

    # ------------------------------------------------------------------ эффект тапа
    def _probe(self, with_frame: bool = True):
        """Что на экране сейчас: (отпечаток дампа, кадр или None). None — дамп
        не снялся и проверять нечем. Кадр снимаем только если его есть чем
        сравнивать (cv2/numpy): иначе лишний скриншот на каждый клик впустую."""
        try:
            fp = control.stability._fingerprint(self.dump_hierarchy())
        except (Cancelled, StepFailed):
            raise
        except Exception:  # noqa: BLE001 — проверка не должна мешать шагу
            return None
        frame = None
        if with_frame and vdiff.available():
            try:
                frame = self.screen_bytes()
            except Exception:  # noqa: BLE001
                frame = None
        return fp, frame

    def _tap_changed(self, before) -> bool | None:
        """Подействовал ли тап: True/False; None — сравнить не удалось."""
        self.sleep(config.TAPCHECK_DELAY)
        self._settle()
        # Дамп один до и один после; кадр после — только если дампы равны
        # (иначе экран и так изменился и скриншот лишний).
        after = self._probe(with_frame=False)
        if after is None:
            return None
        if after[0] != before[0]:
            return True
        if before[1] and vdiff.available():
            try:
                after = (after[0], self.screen_bytes())
            except Exception:  # noqa: BLE001
                pass
        # Дамп тот же: экран мог поменяться без изменений в дереве (картинка,
        # канвас, видео) — сверяем кадры. Нет кадров — полагаемся на дамп.
        differ = vdiff.frames_differ(before[1], after[1]) if before[1] and after[1] else None
        return bool(differ)

    def _tap_repeatable(self, hit, sel, text) -> bool:
        """Повтор тапа безопасен только для обычной кнопки по селектору: повтор
        «Отправить»/«Купить»/лайка продублировал бы необратимое. Слои vlm и point
        и переключатели не повторяем."""
        if (getattr(hit, "layer", "") != "selector" or hit.checkable
                or getattr(hit, "observation", None) is not None
                or getattr(hit, 'repair', None) is not None):
            return False
        from .vlm import safety
        names = [str(t) for t in (text or ())]
        for s in sel or ():
            names += [str(v) for v in (s.values() if isinstance(s, dict) else ())]
        return not safety.irreversible(*names)

    def _tap_checked(self, hit, sel=None, text=None) -> None:
        """Тап и проверка «эффект есть». Ничего не изменилось — один повтор;
        снова пусто — отклонение `noeffect` и строка в журнал, шаг идёт дальше.

        Не роняем и не останавливаем: кнопка может по природе ничего не менять.
        Переключатель/галочка (checkable) не повторяем: второй тап вернул бы
        его в исходное состояние, поэтому для них только отклонение.
        """
        from .vlm import learn
        repair = getattr(hit, 'repair', None)
        changed = None
        try:
            before = self._probe() if config.TAPCHECK else None
            if repair is not None and not learn.valid(self, repair):
                raise StepFailed('экран изменился после поиска нейросетью: цель нужно найти заново')
            if getattr(hit, "observation", None) is not None:
                self._tap_recovered(hit)
            else:
                self.tap(hit.x, hit.y)
            if before is None:
                return
            try:
                changed = self._tap_changed(before)
                if changed is None or changed:
                    return
                if self._tap_repeatable(hit, sel, text):
                    self.log("нажатие без последствий — экран не изменился, повторяю тап")
                    before = self._probe()
                    self.tap(hit.x, hit.y)
                    if before is None:
                        return
                    changed = self._tap_changed(before)
                    if changed is None or changed:
                        return
                self._report_noeffect(hit, sel, text)
            except (StepFailed, Cancelled):
                raise
            except Exception as e:  # noqa: BLE001 — проверка вторична, шаг уже сделан
                self.log(f"проверка нажатия не удалась: {e}")
        finally:
            learn.finish(repair, changed)

    def _report_noeffect(self, hit, sel, text) -> None:
        what = (text[0] if text else sel_name((sel or [{}])[0])) if (text or sel) else "цель"
        повторяли = self._tap_repeatable(hit, sel, text)
        self.log(f"нажатие по «{what}» ничего не изменило"
                 f"{' даже после повтора' if повторяли else ' (без повтора)'}")
        подпись = f"noeffect|{sel}|{text}"
        shot = ""
        if подпись not in self._layer_shots:
            self._layer_shots.add(подпись)
            shot = self._deviation_shot("noeffect")
        try:
            dv.deviations.record(
                kind=dv.NOEFFECT,
                title=f"нажатие по «{what}» без последствий",
                detail=f"Тап по «{what}» не изменил ни дерево экрана, ни кадр"
                       f"{' — и повторный тоже' if повторяли else ''}. "
                       f"Кнопка могла не сработать или оказаться под другим элементом.",
                device_name=self.device_name,
                job_id=self.job_id,
                scenario_key=self.scenario_key,
                scenario_name=self.scenario_name,
                shot=shot,
                signature=подпись,
            )
        except Exception as e:  # noqa: BLE001 — запись не роняет прогон
            self.log(f"отклонение «без последствий» не записалось: {e}")

    def expect_screen(self, name: str, any: list | None = None,
                      timeout: float = 10) -> None:
        """Якорь: убедиться, что мы на экране «name», прежде чем действовать.

        Чужой экран ловится здесь — до клика, а не через три шага тапов
        в пустоту.
        """
        features = list(any or [])
        if not features:
            raise ValueError(f"expect_screen({name!r}) без признаков экрана")
        if is_weak_anchor(features):
            # Совпадёт на любом экране, в том числе на заставке: честно
            # говорим, что экран не проверен, и хотя бы ждём, пока он устаканится.
            беда = (f"якорь «{name}» опирается только на системную панель — экран "
                    f"приложения не проверен. Посмотрите на телефон: это нужный экран?")
            self.log(беда)
            if self.step_mark:
                self.step_mark("blind")
            self._settle()
            решение = self._ask_blind(беда)
            while решение == HOLD_RETRY:      # «подождать»: экран ещё грузится
                self._settle()
                решение = self._ask_blind(беда)
            if решение == HOLD_SKIP:
                return
            if решение == HOLD_DROP:
                self.fail(f"человек остановил сценарий на слабом якоре «{name}»")
        while True:
            self.check_cancel()
            if self._wait_features(features, timeout):
                return
            for _situation_attempt in range(10):
                if not self._rescue():
                    break
                if self._wait_features(features, 5):
                    return
            # Стражи знают только объявленные преграды. Незаявленную пробуем
            # закрыть вслепую — это дешевле, чем падение всего прогона.
            if self.escape(lambda: self._wait_features(features, ESCAPE_RECHECK)):
                return
            try:
                app = self.current_app()
            except Exception:  # noqa: BLE001
                app = "?"
            texts = ", ".join(self._screen_texts())
            беда = f"ожидал экран «{name}», вижу {app}: [{texts}]" + self._likeness([name])
            # Спрашиваем до артефактов: на «повторить» они не понадобятся, а
            # эталон с актуальным кадром стоит секунды на каждом устройстве.
            решение = self._stuck(беда)
            if решение == HOLD_RETRY:
                continue
            if решение == HOLD_SKIP:
                return
            self._expect_artifacts(name)
            self.fail(беда)

    def _flow_entry(self):
        # A called scenario must not change its caller's branch result.
        trace = getattr(self, "_flow_trace", None)
        if trace and getattr(self, "_situation_leaf", None) is trace[0]:
            return trace[1]
        return None

    def _matched_screen(self, name):
        entry = self._flow_entry()
        if entry is not None:
            entry["matched_screen"] = name
        self.log(f"развилка: ветка «{name}»")
        return name

    def which_screen(self, варианты: dict, timeout: float = 10,
                     default: str = "", report: bool = True, on_unknown: str | None = None,
                     strict: bool = False) -> str:
        """Куда мы попали: имя первой совпавшей ветки или `default`.

        Развилка, а не проверка. `expect_screen` отвечает на «я обязан быть
        тут» и падает, если нет; `which_screen` — на «где я?» и не падает
        никогда: на живой ферме один и тот же шаг встречает то онбординг, то
        пейволл, то сразу каталог, и это норма, а не сбой.

        Порядок вариантов значим: побеждает первый совпавший, поэтому узкие
        ветки объявляют раньше широких. Внутри ветки признаки — «любой из»,
        как в `expect_screen(any=...)`.

        `report=True` означает «я перечислил всё, что бывает», и несовпадение
        ни с чем записывается отклонением: появилась ветка, которой ферма не
        знает. Если же «никакая» — это штатный случай (необязательный пейволл,
        которого обычно нет), передают `report=False`, иначе каждый нормальный
        прогон писал бы отклонение.
        """
        if not варианты:
            raise ValueError("which_screen без вариантов")
        end = time.time() + timeout
        while True:
            # timeout=0 — один быстрый круг по признакам ветки: ждать здесь
            # должен внешний цикл, иначе первая ветка съела бы весь таймаут и
            # до остальных дело дошло бы только после него.
            found = []
            for имя, features in варианты.items():
                self.check_cancel()
                if self._wait_features(list(features or []), 0):
                    found.append(имя)
                    if not strict:
                        return self._matched_screen(имя)
            if len(found) == 1:
                return self._matched_screen(found[0])
            if len(found) > 1:
                message = "Развилке подходят несколько экранов. Требуется выбрать решение."
                decision = self._stuck(message, kind="branch_unknown")
                if decision == HOLD_HANDLED:
                    return default
                if decision == HOLD_RETRY:
                    continue
                self.fail(message, failure_kind="situation_blocked")
            if time.time() >= end:
                break
        # A learned unknown branch already executes its child. Do not dispatch it twice.
        from .situation_runtime import SituationRetry
        try:
            if self._situation_probe("branch_unknown"):
                return default
        except SituationRetry:
            return self.which_screen(варианты, timeout, default, report, on_unknown, strict)
        # Preserve legacy guards only when no new rule matched.
        previous_event = getattr(self, "_situation_rescue_event", "step_missing")
        self._situation_rescue_event = "screen_obstacle"
        try:
            rescued = self._rescue()
        finally:
            self._situation_rescue_event = previous_event
        if rescued:
            found = []
            for имя, features in варианты.items():
                if self._wait_features(list(features or []), 0):
                    found.append(имя)
                    if not strict:
                        self.log(f"развилка: ветка «{имя}» (после стражей)")
                        return имя
            if len(found) == 1:
                return found[0]
            if len(found) > 1:
                message = "Развилке подходят несколько экранов после обхода. Требуется выбрать решение."
                decision = self._stuck(message, kind="branch_unknown")
                if decision == HOLD_HANDLED:
                    return default
                if decision == HOLD_RETRY:
                    return self.which_screen(варианты, timeout, default, report, on_unknown, strict)
                self.fail(message, failure_kind="situation_blocked")
        if on_unknown not in (None, "ask", "continue", "fail"):
            raise ValueError("неизвестное действие развилки")
        if on_unknown == "fail":
            self.fail("Развилка не узнала экран.", failure_kind="situation_blocked")
        if on_unknown == "ask":
            decision = self._stuck("Развилка не узнала экран. Покажите, что делать.", kind="branch_unknown")
            if decision == HOLD_HANDLED:
                return default
            if decision == HOLD_RETRY:
                return self.which_screen(варианты, timeout, default, report, on_unknown, strict)
            self.fail("Развилка не узнала экран.", failure_kind="situation_blocked")
        self.log(f"развилка: ни одна из ветвей не совпала "
                 f"({', '.join(варианты)}) — иду дальше как «{default}»")
        if report:
            self._report_branch(варианты, default)
        return default

    def _deviation_shot(self, имя: str) -> str:
        """Снимок для отклонения: имя файла или "" — шаг из-за фото не ломаем.

        Без папки артефактов задачи снимать некуда: общий корень маршрут
        артефактов задачи не отдаёт, а вернуть можно лишь голое имя.
        """
        if not self.artifacts_dir:
            return ""
        try:
            return Path(self.screenshot(имя)).name
        except Exception as e:  # noqa: BLE001
            self.log(f"фото отклонения не снялось: {e}")
            return ""

    def _report_branch(self, варианты: dict, default: str) -> None:
        """Развилка не узнала экран — значит, у сюжета появилась ветка, которой
        никто не описал. Сам прогон это не роняет, поэтому по журналу задач
        такого не видно вовсе: узнать можно только отсюда."""
        texts = ", ".join(self._screen_texts())
        try:
            app = self.current_app()
        except Exception:  # noqa: BLE001
            app = "?"
        shot = self._deviation_shot("branch")
        try:
            dv.deviations.record(
                kind=dv.BRANCH,
                title=f"незнакомая ветка: вижу {app}: [{texts}]",
                detail="Ни одна из описанных ветвей не совпала: "
                       f"{', '.join(варианты)}. Сценарий пошёл дальше как "
                       f"«{default}». Допишите ветку для этого экрана — или "
                       "снимите у шага галку «жаловаться», если «никакая» тут "
                       "штатный случай." + self._likeness(list(варианты)),
                device_name=self.device_name,
                job_id=self.job_id,
                scenario_key=self.scenario_key,
                scenario_name=self.scenario_name,
                # Подпись — набор объявленных ветвей плюс то, что видим:
                # одна и та же непокрытая развилка на двадцати устройствах
                # должна быть одной строкой, а разные развилки — разными.
                shot=shot,
                signature=f"branch|{sorted(варианты)}|{texts}",
            )
        except Exception as e:  # noqa: BLE001 — запись не роняет прогон
            self.log(f"отклонение о незнакомой ветке не записалось: {e}")

    def _likeness(self, names: list) -> str:
        """« Ближе всего к эталону «имя»: 87%» — насколько экран похож на эталон.

        Голое «не нашёл» не отличает «экран чуть сдвинулся» от «попали
        совсем не туда»; процент отличает. Эталонный отпечаток лежит в
        meta.json папки ассетов (`screens[имя]`); пока конструктор его не
        записывает, а старые сценарии его не имеют, — молчим, как и при любой
        другой неудаче чтения: подсказка не должна мешать сообщению о промахе.
        """
        try:
            if not self.scenario_assets:
                return ""
            meta = json.loads((Path(self.scenario_assets) / "meta.json").read_text("utf-8"))
            эталоны = {n: meta["screens"][n] for n in names
                       if isinstance((meta.get("screens") or {}).get(n), dict)}
            if not эталоны:
                return ""
            w, h = self.size
            сейчас = fprint.from_xml(self.dump_hierarchy(), w, h, self.current_app())
            имя, счёт = max(((n, fprint.similarity(сейчас, e)) for n, e in эталоны.items()),
                            key=lambda p: p[1])
            return f" (похож на эталон «{имя}» на {fprint.percent(счёт)})"
        except Exception:  # noqa: BLE001 — подсказка не должна ронять разбор промаха
            return ""

    def _wait_features(self, features: list, timeout: float) -> bool:
        end = time.time() + timeout
        while True:
            for feature in features:
                self.check_cancel()
                if self.exists(timeout=0.5, **feature):
                    return True
            if time.time() >= end:
                return False

    def _screen_texts(self, limit: int = 5) -> list:
        """Верхние тексты экрана — чтобы сообщение об ошибке было читаемым."""
        try:
            w, h = self.size
            nodes = tree.parse(self.dump_hierarchy(), w, h)
        except Exception:  # noqa: BLE001
            return []
        out = []
        for node in nodes:
            label = (node.text or node.description or "").strip()
            if label and label not in out:
                out.append(label)
            if len(out) >= limit:
                break
        return out

    def _expect_artifacts(self, name: str) -> None:
        """Пара expected/actual в артефакты — расхождение видно глазами."""
        try:
            self.screenshot(f"actual_{name}")
        except Exception:  # noqa: BLE001
            pass
        data, _ = self.asset(f"expect_{name}.png")
        if data and self.artifacts_dir:
            try:
                (Path(self.artifacts_dir) / f"expected_{name}.png").write_bytes(data)
                self.log(f"эталон экрана «{name}» приложен к артефактам")
            except OSError:
                pass

    # ------------------------------------------------------------------ приложения
    def launch_app(self, package: str, activity: str | None = None, stop_first: bool = False,
                   wait: float = 15.0) -> None:
        """Запустить приложение и дождаться, пока оно выйдет на экран.

        `wait` — потолок ожидания появления пакета, а не слепая пауза:
        быстрый телефон продолжит через секунду, медленный получит время.
        В конструкторе требуем подтверждения пакета до следующего жеста.
        Ручные сценарии могут сами ждать нужный экран, а явный запуск
        activity может перенаправить в другое приложение.
        """
        self.check_cancel()
        observer = getattr(self, "_compatibility_package", None)
        if observer is not None:
            observer(package)
        self._situation_app = package
        self.log(f"запуск {package}")
        control.launch_app(self.serial, package, activity, stop_first=stop_first)
        if wait:
            require_app = not activity and getattr(getattr(self, "_situation_leaf", None), "recorded", False)
            try:
                opened = self.wait_app(package, timeout=wait)
            except (OSError, RuntimeError) as exc:
                if not require_app:
                    raise
                raise LaunchNotConfirmed(
                    "Телефон не подтвердил открытие приложения. Проверьте подключение и экран."
                ) from exc
            if require_app:
                self.check_cancel()
                if not opened:
                    raise LaunchNotConfirmed(
                        f"Приложение {package} не появилось на экране. Проверьте, что открыто на телефоне."
                    )
            self.sleep(1.0)  # приложение на экране, дать дорисоваться

    def stop_app(self, package: str) -> None:
        self.check_cancel()
        control.stop_app(self.serial, package)

    def current_app(self) -> str:
        return control.current_app(self.serial)

    def wait_app(self, package: str, timeout: float = 20) -> bool:
        end = time.time() + timeout
        while time.time() < end:
            self.check_cancel()
            if self.current_app() == package:
                return True
            time.sleep(0.5)
        return False

    def open_telegram_channel(self, channel: str) -> None:
        """Открыть только точно найденный и подтверждённый Telegram-канал."""
        from .telegram_navigation import open_channel
        open_channel(self, channel)

    def open_url(self, url: str) -> None:
        self.check_cancel()
        control.open_url(self.serial, url)

    def install(self, apk_path: str) -> str:
        self.check_cancel()
        self.log(f"установка {apk_path}")
        return control.install(self.serial, apk_path)

    def uninstall(self, package: str) -> str:
        self.check_cancel()
        return control.uninstall(self.serial, package)

    def grant(self, package: str, permission: str) -> None:
        self.check_cancel()
        control.grant(self.serial, package, permission)

    def packages(self, third_party_only: bool = True) -> list[str]:
        return adb.list_packages(self.serial, third_party_only)

    # ------------------------------------------------------------------ аккаунты
    def account(self, platform: str | None = None) -> dict:
        """Аккаунт, привязанный к этому телефону в разделе «Аккаунты».

        ``ctx.account("vk")["login"]`` вместо логина, зашитого в сценарий.
        """
        acc = self._bound_account(platform)
        if acc is None:
            where = f" для «{platform}»" if platform else ""
            raise StepFailed(f"к телефону не привязан аккаунт{where} — привяжите в разделе «Аккаунты»")
        return {key: AccountValue(value) if key in ("login", "phone", "password") and isinstance(value, str)
                else value for key, value in acc.items()}

    def check_account_screen(self, platform: str, *, package: str, resource_id: str,
                             timeout: float = 10, step_id: str = "") -> dict:
        """Literal UI observation of the accepted account; not server-session proof."""
        from . import account_screen
        started = time.monotonic()
        accepted = next((a for a in (self._account_bindings or [])
                         if a.get("platform") == platform), {})
        def finish(result, reason):
            record = {"result": result, "reason": reason, "platform": platform,
                      "account_id": accepted.get("id", ""),
                      "identity_revision": accepted.get("identity_revision", ""),
                      "package": package, "at": time.time(),
                      "elapsed": round(time.monotonic() - started, 3),
                      "step_id": str(step_id), "scenario": self._stack[-1] if self._stack else self.scenario_key}
            if callable(getattr(self, "account_check_note", None)):
                self.account_check_note(record)
            self.log(account_screen.REASONS[reason])
            self.log("ACCOUNT_CHECK " + json.dumps(record, ensure_ascii=False))
            if result != "match":
                raise AccountScreenCheckFailed(account_screen.REASONS[reason])
            return record
        try:
            account_screen.validate_target(platform, package, resource_id, timeout)
        except ValueError:
            return finish("unknown", "invalid_target")
        if self._account_bindings is None or sum(a.get("platform") == platform for a in self._account_bindings) != 1:
            return finish("unknown", "no_binding")
        deadline = started + timeout
        while True:
            try:
                self.check_cancel()
                acc = self.account(platform)
            except StepFailed:
                return finish("unknown", "binding_changed")
            expected = acc.get("login")
            if not isinstance(expected, str) or not expected.strip():
                return finish("unknown", "no_login")
            try:
                if self.current_app() != package:
                    reason, actual = "wrong_package", None
                else:
                    reason, actual = account_screen.observe(self.dump_hierarchy(), package, resource_id)
                    if self.current_app() != package:
                        reason, actual = "wrong_package", None
            except Cancelled:
                raise
            except Exception:
                reason, actual = "unreadable", None
            # Re-read accepted ID/revision after every potentially blocking read.
            try:
                after = self.account(platform)
                self.check_cancel()
            except StepFailed:
                return finish("unknown", "binding_changed")
            if after.get("login") != expected:
                return finish("unknown", "binding_changed")
            if not reason:
                return finish("match" if actual == expected else "mismatch",
                              "match" if actual == expected else "mismatch")
            if reason != "absent" or time.monotonic() >= deadline:
                return finish("unknown", reason)
            try:
                self.sleep(min(0.2, max(0, deadline - time.monotonic())))
            except StepFailed:
                return finish("unknown", "binding_changed")

    def _bound_account(self, platform: str | None = None) -> dict | None:
        if self._account_bindings is None:
            return accounts.for_device(self.serial, platform)
        try:
            account = accounts.bound_account(self.serial, self._account_bindings, platform)
            if (account is not None and self._account_platforms is not None
                    and account['platform'] not in self._account_platforms):
                # Dynamic reads extend the status guard for subsequent actions.
                self._account_platforms.append(account['platform'])
                self._account_generation = None
            return account
        except accounts.BindingChanged as e:
            raise StepFailed(str(e)) from None

    def budget(self, name: str, limit: int, platform: str | None = None) -> None:
        """Потолок действий за сутки. Исчерпан — сценарий заканчивается.

        Шаг ставят перед действием, которое надо ограничить:
        ``ctx.budget("подписки", 50)`` — пятьдесят первая подписка за сутки
        уже не случится, а прогон завершится как успех, а не упадёт
        ошибкой: потолок — это не поломка, это и была цель.

        Считается на аккаунт телефона (банят личность). Аккаунт не привязан
        — считаем на телефон, о чём и говорим в журнале.
        """
        limit = int(limit)
        ключ, чей = self._budget_key(platform)
        можно, сколько = budget_store.take(ключ, name, limit)
        if not можно:
            self.log(f"потолок за сутки: {name} — {сколько} из {limit} у {чей}, останавливаюсь")
            raise BudgetReached(f"потолок за сутки исчерпан: {name} — {limit}")
        self.log(f"{name}: {сколько} из {limit} за сутки ({чей})")

    def _budget_key(self, platform: str | None):
        """Чей это счётчик: (ключ для файла, как назвать человеку)."""
        acc = self._bound_account(platform)
        if acc and acc.get("id"):
            кто = acc.get("login") or acc.get("id")
            return f"account:{acc['id']}", f"аккаунта {кто}"
        return f"phone:{self.serial}", f"телефона {self.device_name} (аккаунт не привязан)"

    # ------------------------------------------------------------------ shell
    def shell(self, cmd: str | list[str], timeout: float = 30) -> str:
        self.check_cancel()
        return adb.shell(self.serial, cmd, timeout=timeout)

    # ------------------------------------------------------------------ артефакты
    def screenshot(self, name: str = "") -> str:
        """Сохранить скриншот в артефакты задачи, вернуть путь."""
        self._shot_n += 1
        base = self.artifacts_dir or config.ARTIFACTS_DIR
        base.mkdir(parents=True, exist_ok=True)
        safe = "".join(c for c in (name or f"shot{self._shot_n}") if c.isalnum() or c in "-_")
        path = base / f"{self._shot_n:02d}_{safe}.jpg"
        control.save_screenshot(self.serial, path)
        self.log(f"скриншот → {path.name}")
        return str(path)

    def dump_hierarchy(self) -> str:
        control.bind_log(self.serial, self.log)   # перезапуск uiautomator — строкой в журнал задачи
        control.bind_cancel(self.serial, self.check_cancel)   # паузы лестницы повторов отменяемы
        return control.dump_hierarchy(self.serial)

    def save_hierarchy(self, name: str = "hierarchy") -> str:
        base = self.artifacts_dir or config.ARTIFACTS_DIR
        base.mkdir(parents=True, exist_ok=True)
        path = base / f"{name}.xml"
        path.write_text(self.dump_hierarchy(), "utf-8")
        return str(path)

    def save_logcat(self, lines: int = 400, name: str = "logcat") -> str:
        base = self.artifacts_dir or config.ARTIFACTS_DIR
        base.mkdir(parents=True, exist_ok=True)
        path = base / f"{name}.txt"
        path.write_text(control.logcat_tail(self.serial, lines), "utf-8")
        return str(path)

    # ------------------------------------------------------------------ устойчивость
    def watch_popups(self, *texts: str) -> None:
        """Закрывать диалоги до конца этого запуска, включая вложенные блоки."""
        watcher = self._popup_watcher
        if watcher is None:
            d = self.d
            if d is None:
                return
            # Клиент живёт в пуле дольше задачи. Его d.watcher может принадлежать
            # другому коду, поэтому не запускаем и не сбрасываем общий список.
            from uiautomator2.watcher import Watcher
            watcher = self._popup_watcher = Watcher(d)

        def click(selector, source=None):
            if self._popup_watcher is not watcher or self._cancel_check():
                return
            # Используем тот же снимок, на котором сработало правило.
            if hasattr(selector, "all"):
                matches = selector.all(source)
                if len(matches) != 1:
                    return
                button = matches[0]
            else:
                button = selector.get_last_match()
            if not texts:
                # Подпись сама по себе не доказывает системный запрос разрешений.
                from .situation_runtime import SYSTEM_WINDOW_PACKAGES
                attrs = getattr(button, "attrib", {})
                package = attrs.get("package")
                if package not in SYSTEM_WINDOW_PACKAGES or package == "android":
                    return
                if attrs.get("resource-id") not in {
                    f"{package}:id/permission_allow_button",
                    f"{package}:id/permission_allow_foreground_only_button",
                    f"{package}:id/permission_allow_one_time_button",
                }:
                    return
            if self._popup_watcher is watcher and not self._cancel_check():
                button.click()

        defaults = ("ALLOW", "Allow", "Разрешить", "While using the app")
        for t in (texts or defaults):
            if t in self._popup_texts:
                continue
            try:
                watcher.when(t).call(click)
                self._popup_texts.add(t)
            except Exception:  # noqa: BLE001
                log.debug("Не удалось добавить правило диалога", exc_info=True)
        if self._popup_texts and not watcher.running():
            try:
                watcher.start()
            except Exception:  # noqa: BLE001
                log.warning("Не удалось включить обработку диалогов на %s", self.serial)

    def _stop_popup_watcher(self) -> None:
        watcher, self._popup_watcher = self._popup_watcher, None
        if watcher is None:
            return
        self._popup_texts.clear()
        try:
            watcher.reset()
        except Exception:  # noqa: BLE001 — сохраняем исходный результат сценария
            log.warning("Не удалось остановить обработку диалогов на %s", self.serial)

    def escape(self, ok: Callable[[], bool]) -> bool:
        """Выбраться с незнакомого экрана, не зная, что это за экран.

        Объявить каждую преграду заранее нельзя — их подсовывает чужое
        приложение. Но почти любая закрывается одним из четырёх действий,
        поэтому перебираем их, пока `ok()` не скажет, что мы выбрались.
        Перебор ограничен: страж с лимитом уже есть, а здесь потолок нужен,
        чтобы не тыкать «Назад» до конца таймаута и не выйти из приложения.
        """
        if not config.ESCAPE:
            return False
        # Слепок снимается ДО первого нажатия: после него на экране уже другое,
        # и опознавать преграду будет нечем. Пишем на диск только при удаче —
        # если выбраться не вышло, тот же экран снимет падение задачи, и два
        # слепка одного экрана только раздували бы карту отводов.
        слепок = self._obstacle_snapshot()
        for _ in range(ESCAPE_ROUNDS):
            for шаг in ESCAPE_STEPS:
                self.check_cancel()
                if шаг is None:
                    self.key("back")
                else:
                    self.click_if_exists(timeout=ESCAPE_PROBE, **шаг)
                if ok():
                    self.log("выбрались с незнакомого экрана")
                    self._report_escape(слепок)
                    return True
        return False

    def _obstacle_snapshot(self) -> dict:
        """Слепок текущего экрана: чем его опознать и что на нём написано."""
        try:
            return obstacle.capture(self.dump_hierarchy(), *self.size,
                                    package=self.current_app())
        except Exception as e:  # noqa: BLE001 — слепок не обязан получиться
            self.log(f"слепок незнакомого экрана не снялся: {e}")
            return {}

    def _report_escape(self, слепок: dict) -> None:
        """Записать преграду, которую обошли вслепую, и позвать человека.

        Иначе удачный выход ничего не оставляет после себя: прогон доехал, а
        экран, из-за которого пришлось тыкать «Назад», нигде не записан — и
        будет тыкаться вслепую на каждом прогоне. Ферма должна учиться на том,
        что сейчас проглатывает молча.
        """
        файл = self._save_obstacle(слепок) if слепок else ""
        тексты = ", ".join((слепок.get("texts") or [])[:3])
        кандидаты = слепок.get("candidates") or []
        try:
            dv.deviations.record(
                kind=dv.ESCAPE,
                title=f"незнакомый экран обошли вслепую: {тексты or слепок.get('package') or '?'}",
                detail="Сценарий доехал, но выход подобран перебором «назад / закрыть / "
                       "пропустить». Что это был за экран, ферма не знает — "
                       "покажите выход, и он станет отводом.",
                device_name=self.device_name,
                job_id=self.job_id,
                scenario_key=self.scenario_key,
                scenario_name=self.scenario_name,
                obstacle_file=файл,
                # Подпись — чем преграду опознали, а не тексты: на другом
                # устройстве тексты те же, а порядок в списке может разъехаться.
                signature=str(sorted(кандидаты[0]["selector"].items())) if кандидаты else "",
            )
        except Exception as e:  # noqa: BLE001 — запись не должна ронять прогон
            self.log(f"отклонение о незнакомом экране не записалось: {e}")

    def _save_obstacle(self, слепок: dict) -> str:
        """Слепок обойдённой преграды в артефакты задачи. Имя — с номером:
        за один прогон незнакомых экранов бывает несколько, а `obstacle.json`
        занят слепком падения."""
        if not self.artifacts_dir:
            return ""
        try:
            base = Path(self.artifacts_dir)
            base.mkdir(parents=True, exist_ok=True)
            self._escape_n += 1
            имя = f"obstacle_escaped_{self._escape_n:02d}.json"
            слепок = dict(слепок, escaped=True)
            (base / имя).write_text(
                json.dumps(слепок, ensure_ascii=False, indent=1), "utf-8")
            # Снимок этого экрана рядом — чтобы в «Окнах-помехах» было видно,
            # что встретилось, а не только список надписей.
            try:
                (base / имя.replace(".json", ".jpg")).write_bytes(
                    control.screenshot(self.serial, max_width=360, quality=60))
            except Exception as e:  # noqa: BLE001 — без снимка слепок всё равно полезен
                self.log(f"снимок незнакомого экрана не снят: {e}")
            return имя
        except OSError as e:
            self.log(f"слепок обойдённой преграды не сохранился: {e}")
            return ""

    # ------------------------------------------------------------------ повтор
    LOOP_LOG_EVERY = 10   # в журнал — первый круг и каждый десятый, а не тысяча строк

    def loop(self, times: int | None = None, minutes: float | None = None,
             pause: tuple | None = None, watch: bool = False):
        """Повтор по кругу: `for _ in ctx.loop(minutes=10, pause=(1, 3)):`.

        Ровно одно из `times` (сколько раз) и `minutes` (сколько минут). Между
        кругами — случайная пауза из `pause` (секунды «от», «до»). `watch` —
        сторож: приложение, что было впереди на старте повтора, должно там и
        оставаться, а экран — меняться (ctx.on_track). Отмена запуска
        прерывает повтор на ближайшем круге.
        """
        if (times is None) == (minutes is None):
            raise ValueError("ctx.loop: укажите либо times, либо minutes")
        start = time.monotonic()
        package = ""
        if watch:
            try:
                package = self.current_app()
            except Exception:  # noqa: BLE001 — без пакета сторож молчит
                package = ""
        i = 0
        entry = self._flow_entry()
        if entry is not None:
            entry.setdefault("iterations", 0)
        while True:
            self.check_cancel()
            if times is not None and i >= times:
                break
            if minutes is not None and time.monotonic() - start >= minutes * 60:
                break
            if i:
                if pause:
                    self.sleep(random.uniform(float(pause[0]), float(pause[1])))
                    if minutes is not None and time.monotonic() - start >= minutes * 60:
                        break
                if package:
                    self.on_track(package)
            if i == 0 or (i + 1) % self.LOOP_LOG_EVERY == 0:
                self.log(f"повтор: круг {i + 1}" + (f" из {times}" if times else ""))
            if entry is not None:
                entry["iterations"] += 1
            yield i
            i += 1
        self.log(f"повтор закончен: кругов {i}")

    def chance(self, percent: float) -> bool:
        """«С шансом»: `if ctx.chance(15):` — True примерно в 15 случаях из 100."""
        вышло = random.random() * 100 < float(percent)
        if вышло:
            self.log(f"с шансом {percent:g}%: выпало — выполняю")
        return вышло

    def seen(self, features: list, timeout: float = 3) -> bool:
        """«Если на экране»: `if ctx.seen([dict(text="Подписаться")]):`.
        Ждёт любой из признаков до `timeout` секунд."""
        features = list(features or [])
        if not features:
            raise ValueError("ctx.seen: не задано, что искать")
        есть = self._wait_features(features, float(timeout))
        что = ", ".join(str(next(iter(f.values()), "?")) for f in features)
        self.log(f"на экране {'есть' if есть else 'нет'} «{что}»")
        return есть

    # ------------------------------------------------------------ телефон
    def _phone_fact(self, what: str, read):
        """Факт о телефоне с одним повтором. Ложное «нет» вызвало бы лишнюю
        установку, поэтому не угадываем: второй сбой — понятная ошибка."""
        for attempt in range(2):
            self.check_cancel()
            try:
                return read()
            except (AdbError, phone_facts.FactUnknown):
                if attempt:
                    raise StepFailed(f"не удалось узнать {what} — телефон не ответил") from None
                self.sleep(1)

    def _older(self, have: dict | None, want: str | None) -> bool:
        if not want:
            return False
        if have is None:
            return True
        try:
            return phone_facts.version_lt(have["name"], want)
        except ValueError as e:
            raise StepFailed(str(e)) from None

    def phone_is(self, check: str, *, package: str | None = None, version: str | None = None,
                 percent: float | None = None, gb: float | None = None,
                 platform: str | None = None) -> bool:
        """«Если на телефоне»: `if ctx.phone_is("battery_below", percent=20):`."""
        if check in ("app_installed", "app_older"):
            name = apklib.name_of(package)
            have = self._phone_fact(f"версию {name}",
                                    lambda: phone_facts.app_version(self.serial, package))
            seen = f"{name} есть, {have['name']}" if have else f"{name} не установлено"
            result = have is not None if check == "app_installed" else self._older(have, version)
        elif check == "battery_below":
            level = self._phone_fact("заряд", lambda: phone_facts.battery_level(self.serial))
            seen, result = f"заряд {level}%", level < float(percent)
        elif check == "offline":
            up = self._phone_fact("есть ли интернет", lambda: phone_facts.online(self.serial))
            seen, result = ("интернет есть" if up else "интернета нет"), not up
        elif check == "space_below":
            free = self._phone_fact("свободное место", lambda: phone_facts.free_gb(self.serial))
            seen, result = f"свободно {free:.1f} ГБ", free < float(gb)
        elif check == "no_account":
            acc = self._bound_account(platform)
            seen = f"аккаунт {platform} {'привязан' if acc else 'не привязан'}"
            result = acc is None
        else:
            raise ValueError(f"ctx.phone_is: неизвестная проверка {check!r}")
        self.log(f"на телефоне: {seen} → {'да' if result else 'нет'}")
        return result

    def ensure_app(self, package: str, min_version: str | None = None,
                   install: bool = True) -> None:
        """«Приложение готово»: установлено и не старее min_version; нет —
        поставить из библиотеки APK фермы и проверить ещё раз."""
        name = apklib.name_of(package)
        read = lambda: phone_facts.app_version(self.serial, package)  # noqa: E731
        have = self._phone_fact(f"версию {name}", read)
        if have is not None and not self._older(have, min_version):
            self.log(f"{name} готов: {have['name']}")
            return
        why = (f"{name} не установлен" if have is None
               else f"{name} {have['name']}, а нужно не ниже {min_version}")
        if not install:
            raise StepFailed(why)
        lib = apklib.get(package)
        if lib is None:
            raise StepFailed(f"{name} нет в библиотеке — добавьте APK в Сценарии → Приложения")
        if min_version and self._older({"name": lib["version_name"]}, min_version):
            raise StepFailed(f"в библиотеке {name} {lib['version_name']}, "
                             f"а нужно не ниже {min_version}")
        self.log(f"{why} — ставлю {lib['version_name']} из библиотеки")
        try:
            apklib.install(self.serial, package, check_cancel=self.check_cancel)
        except apklib.InstallFailed as e:
            raise StepFailed(f"{name}: {e}") from None
        have = self._phone_fact(f"версию {name}", read)
        if have is None or self._older(have, min_version):
            raise StepFailed(f"{name} после установки всё ещё не готов")
        self.log(f"{name} установлен: {have['name']}")

    def finish(self, reason: str = "") -> None:
        """Закончить сценарий успехом раньше конца (шаг «закончить сценарий»)."""
        raise Finished(reason or "закончено шагом сценария")

    def _wait_target(self, features: list, timeout: float, on_fail: str, gone: bool) -> None:
        """Общее для «ждать, пока появится / исчезнет»: без нажатия."""
        features = list(features or [])
        if not features:
            raise ValueError("ctx.wait_for: не задано, чего ждать")
        что = ", ".join(str(next(iter(f.values()), "?")) for f in features)
        глагол = "исчезнет" if gone else "появится"
        end = time.time() + float(timeout)
        while True:
            self.log(f"жду, пока {глагол} «{что}»: до {timeout:g} с")
            while True:
                self.check_cancel()
                есть = self._wait_features(features, 0.5)
                if есть != gone:
                    return
                if time.time() >= end:
                    break
            беда = f"не дождался: «{что}» не {глагол} за {timeout:g} с"
            for _situation_attempt in range(10):
                if not self._situation_probe("step_missing") and not self._situation_probe("screen_obstacle"):
                    break
                if self._wait_features(features, 0.5) != gone:
                    return
            if on_fail == "skip":
                self.log(f"{беда} — иду дальше")
                return
            if on_fail == "ask":
                решение = self._stuck(беда)
                if решение == HOLD_RETRY:
                    end = time.time() + float(timeout)
                    continue
                if решение in (HOLD_SKIP, HOLD_GO):
                    return
            self.fail(беда)

    def wait_for(self, features: list, timeout: float = 20, on_fail: str = "fail") -> None:
        """«Ждать, пока появится»: `ctx.wait_for([dict(text="Лента")], timeout=20)`."""
        self._wait_target(features, timeout, on_fail, gone=False)

    def wait_for_gone(self, features: list, timeout: float = 20, on_fail: str = "fail") -> None:
        """«Ждать, пока исчезнет» — все признаки пропали с экрана."""
        self._wait_target(features, timeout, on_fail, gone=True)

    def use_proxy(self, platform: str) -> None:
        """Системный прокси телефона из аккаунта платформы (`host:port`).

        Прокси с логином системный прокси Android не умеет — падаем с
        понятной причиной. Исходную строку не логируем: в ней пароль.
        """
        acc = self.account(platform)
        try:
            hp = netproxy.system_proxy(acc.get("proxy"))
        except netproxy.ProxyError as e:
            raise StepFailed(f"аккаунт {platform}: {e}") from None
        self._set_system_proxy(hp)
        self.log("Системная настройка прокси подтверждена; маршрут приложения не проверен.")

    def proxy_off(self) -> None:
        """Снять системный прокси телефона."""
        self._set_system_proxy(":0")
        self.log("Снятие системного прокси подтверждено чтением настройки; маршрут приложения не проверен.")

    def _set_system_proxy(self, expected: str) -> None:
        """Подтвердить только системную настройку, без проверки сетевого пути."""
        try:
            self.shell(f"settings put global http_proxy {expected}")
        except (AdbError, OSError):
            self.check_cancel()
            raise StepFailed("Не удалось подтвердить запись системной настройки прокси. Проверьте подключение и разрешения телефона.") from None
        try:
            observed = self.shell("settings get global http_proxy", timeout=5)
        except (AdbError, OSError):
            self.check_cancel()
            raise StepFailed("Изменение не подтверждено: не удалось прочитать системную настройку прокси.") from None
        # Отмена во время блокирующего чтения не должна превратиться в успех.
        self.check_cancel()
        if not isinstance(observed, str) or observed.strip() != expected:
            raise StepFailed("Системная настройка прокси не совпала с заданной. Изменение не подтверждено.")

    def until_found(self, features: list, tries: int = 20, on_fail: str = "skip"):
        """«Пока не найдёшь»: `for _ in ctx.until_found([dict(text="Подписаться")]):`.

        Перед каждым кругом смотрит, есть ли цель на экране (любой из
        признаков `features`): есть — выходит, нет — выполняет тело (свайп,
        «назад»…). Не нашёл за `tries` кругов — по `on_fail`: skip — идти
        дальше, fail — остановить сценарий, ask — спросить человека (он
        может поправить экран и дать ещё круг).
        """
        features = list(features or [])
        if not features:
            raise ValueError("ctx.until_found: не задано, что искать")
        что = ", ".join(str(next(iter(f.values()), "?")) for f in features)
        entry = self._flow_entry()
        if entry is not None:
            entry.setdefault("iterations", 0)
        while True:
            for i in range(int(tries)):
                self.check_cancel()
                if self._wait_features(features, 1):
                    if i:
                        self.log(f"нашёл «{что}» за {i} кругов")
                    return
                if i == 0:
                    self.log(f"ищу «{что}»: до {tries} кругов")
                if entry is not None:
                    entry["iterations"] += 1
                yield i
            if self._wait_features(features, 1):
                return
            беда = f"не нашёл «{что}» за {tries} кругов"
            for _situation_attempt in range(10):
                if not self._situation_probe("step_missing") and not self._situation_probe("screen_obstacle"):
                    break
                if self._wait_features(features, 0.5):
                    return
            if on_fail == "skip":
                self.log(f"{беда} — иду дальше")
                return
            if on_fail == "fail":
                self.fail(беда)
            решение = self._stuck(беда)
            if решение == HOLD_RETRY:
                continue
            if решение in (HOLD_SKIP, HOLD_GO):
                return
            self.fail(беда)

    # ------------------------------------------------------------------ сторож
    def on_track(self, package: str, moved: bool = True) -> bool:
        """Сторож долгих циклов: мы ещё в своём приложении и экран живой?

        Листание ленты не промахивается никогда — поэтому без сторожа вылезшее
        окно («оцените приложение», «подозрительный вход») или выкинутое
        приложение ферма листала бы до конца сеанса. Зовут из цикла после
        каждого действия (`moved` — было ли листание с прошлого раза), а смотрит
        сторож не чаще WATCH_EVERY: дамп экрана на сорока телефонах не бесплатный.

        Сбились — сначала стражи и отводы (известные окна закрываются сами),
        потом вопрос человеку с кнопкой «показать, как быть». True — снова на
        своём экране; False — идём дальше как есть (человек велел не обращать
        внимания, или спросить некого).
        """
        if not config.WATCH:
            return True
        now = time.monotonic()
        if now - self._watch_at < config.WATCH_EVERY:
            return True
        self._watch_at = now
        беда = self._off_track(package, moved)
        if not беда:
            return True
        return self._lost(беда, lambda: not self._off_track(package, moved=False, again=True))

    def _off_track(self, package: str, moved: bool, again: bool = False) -> str:
        """Что не так с экраном, или "" — всё в порядке."""
        try:
            app = self.current_app()
        except Exception:  # noqa: BLE001 — не знаем, что впереди, — не повод тревожить
            return ""
        if package and app and app != package:
            return f"ушли из приложения: впереди {app}"
        # Много подписей, а не верхние: сверху в ленте — неподвижные вкладки и
        # меню, меняются подписи постов ниже.
        тексты = self._screen_texts(limit=60)
        подпись = "|".join(тексты)
        if again:
            # Пересверка после ответа человека: тот же экран, что был при
            # тревоге, — значит, ничего не поправили.
            return "экран не изменился" if подпись and подпись == self._watch_sig \
                and self._watch_same >= config.WATCH_SAME else ""
        # Второе мнение по пикселям: часы в строке состояния меняют дамп каждую
        # минуту, а картинка та же — такой экран «не изменился».
        кадр = self._watch_shot()
        похож = (кадр is not None and self._watch_frame is not None
                 and not control.stability.frames_differ(self._watch_frame, кадр))
        if кадр is not None:
            self._watch_frame = кадр
        # Пустой экран (видео, игра, веб) ничего не говорит: не считаем.
        if moved and подпись and (подпись == self._watch_sig or (
                похож and self._watch_sig)):
            self._watch_same += 1
        else:
            self._watch_same = 1 if подпись else 0
        self._watch_sig = подпись
        if self._watch_same >= config.WATCH_SAME:
            return f"экран не меняется, хотя листаю: [{', '.join(тексты[:4])}]"
        return ""

    def _watch_shot(self):
        """Мелкий кадр для сравнения пикселей; None — снять не удалось."""
        try:
            return control.screenshot(self.serial, max_width=160)
        except Exception:  # noqa: BLE001 — второе мнение не обязательно
            return None

    def _lost(self, беда: str, fixed: Callable[[], bool]) -> bool:
        """Сбились с пути: стражи → вопрос человеку. True — снова на своём экране."""
        self.log(f"сбился: {беда}")
        if self._rescue() and fixed():
            self.log("окно закрыто стражем — продолжаю")
            self._watch_same = 0
            return True
        слепок = self._obstacle_snapshot()
        файл = self._save_lost(слепок) if слепок else ""
        if self._hold is None or not config.HOLD:
            # Спросить некого — ведём себя как раньше (идём дальше), но экран
            # не проглатываем молча: из отклонения его можно научить обходить.
            self._report_lost(беда, слепок, файл)
            self._watch_same = 0
            return False
        while True:
            решение = self._stuck(беда, kind="lost", obstacle=файл, refusal=HOLD_SKIP)
            if решение == HOLD_RETRY:
                if fixed():
                    self.log("снова на своём экране — продолжаю")
                    self._watch_same = 0
                    return True
                беда = f"всё ещё не тот экран: {беда}"
                continue
            if решение in (HOLD_SKIP, HOLD_GO):
                self._watch_same = 0
                return False
            self.fail(f"сбился с пути: {беда}")

    def _save_lost(self, слепок: dict) -> str:
        """Слепок экрана, на котором сбились: из него «показать, как быть»
        делает отвод. Номер в имени — за сеанс сбиться можно не раз."""
        if not self.artifacts_dir:
            return ""
        try:
            base = Path(self.artifacts_dir)
            base.mkdir(parents=True, exist_ok=True)
            self._lost_n += 1
            имя = f"obstacle_lost_{self._lost_n:02d}.json"
            (base / имя).write_text(
                json.dumps(dict(слепок, lost=True), ensure_ascii=False, indent=1), "utf-8")
            return имя
        except OSError as e:
            self.log(f"слепок экрана не сохранился: {e}")
            return ""

    def _report_lost(self, беда: str, слепок: dict, файл: str) -> None:
        тексты = ", ".join((слепок.get("texts") or [])[:3])
        кандидаты = слепок.get("candidates") or []
        try:
            dv.deviations.record(
                kind=dv.LOST,
                title=f"сбился с пути: {тексты or слепок.get('package') or беда}",
                detail=f"{беда}. Спросить было некого — сценарий пошёл дальше как есть. "
                       f"Покажите, как быть на этом экране, — дальше ферма справится сама.",
                device_name=self.device_name,
                job_id=self.job_id,
                scenario_key=self.scenario_key,
                scenario_name=self.scenario_name,
                obstacle_file=файл,
                signature=str(sorted(кандидаты[0]["selector"].items())) if кандидаты else беда,
            )
        except Exception as e:  # noqa: BLE001 — запись не должна ронять прогон
            self.log(f"отклонение «сбился» не записалось: {e}")

    # ------------------------------------------------------------------ блоки
    def run(self, key: str, **params) -> None:
        """Выполнить другой сценарий как блок.

        Пролог «разблокировать → запустить → войти» пишется один раз и
        вызывается отовсюду. Состояние прогона — человечный режим, стражи и
        их счётчики — общее: блок не начинает жизнь заново.
        """
        from . import scenarios  # внутри: scenarios импортирует context

        if key in self._stack:
            self.fail(f"блок «{key}» вызывает сам себя: {' → '.join(self._stack + [key])}")
        if len(self._stack) >= MAX_BLOCK_DEPTH:
            self.fail(f"вложенность блоков глубже {MAX_BLOCK_DEPTH}: "
                      f"{' → '.join(self._stack + [key])}")

        bundle = getattr(self, "_execution_scenarios", None)
        sc = bundle.get(key) if bundle is not None else scenarios.get(key)
        if sc is None:
            self.fail(f"блок «{key}» не найден в папке сценариев")
        if sc.error or sc.module is None:
            self.fail(f"блок «{key}» не загружается: "
                      f"{(sc.error or '').splitlines()[-1] if sc.error else 'нет модуля'}")

        self.log(f"→ блок «{key}»")
        old_situation = (getattr(self, "_situation_owner", self.scenario_key),
                         getattr(self, "_situation_step_uid", ""),
                         getattr(self, "_situation_leaf", None),
                         getattr(self, "_situation_step_index", -1),
                         getattr(self, "_situation_generation", 0))
        self._situation_owner = key
        self._situation_step_uid = ""
        self._situation_leaf = sc
        self._situation_step_index = -1
        снаружи = self.params
        outer_assets = self.scenario_assets
        self.scenario_assets = Path(sc.path).with_name(Path(sc.path).stem + "_assets")
        self._stack.append(key)
        глубина = self._optional_depth
        self._optional_depth = 0      # обязательные шаги блока не «необязательные» по наследству
        try:
            self.params = scenarios.resolve_params(sc, params)
            from .devices.runner import verified_line_map
            from .stepflow import StepTracer
            line_map = verified_line_map(sc)
            if line_map:
                with StepTracer(sc.module.run.__code__, line_map, lambda i: self._situation_enter(sc, i)):
                    sc.module.run(self)
            else:
                sc.module.run(self)
        except BudgetReached:
            raise                     # потолок останавливает весь прогон, не блок
        except Finished as e:
            self.log(f"блок «{key}» закончен: {e}")   # конец блока, не всего прогона
        except TERMINAL_STEP_ERRORS:
            raise
        except StepFailed as e:
            # имя блока в сообщении: иначе «не найден элемент» непонятно чей
            raise StepFailed(f"блок «{key}»: {e}") from e
        finally:
            self._stack.pop()
            (self._situation_owner, self._situation_step_uid, self._situation_leaf,
             self._situation_step_index, self._situation_generation) = old_situation
            self.params = снаружи
            self.scenario_assets = outer_assets
            self._optional_depth = глубина
        self.log(f"← блок «{key}» готов")

    def _situation_enter(self, scenario, index):
        from .devices.runner import _recipe_for
        recipe = _recipe_for(scenario)
        self._situation_owner = getattr(scenario, "key", self.scenario_key)
        self._situation_leaf = scenario
        self._situation_step_index = index
        steps = recipe.get("steps") or []
        self._situation_step_uid = steps[index].get("uid", "") if 0 <= index < len(steps) else ""
        self._situation_generation = getattr(self, "_situation_generation", 0) + 1
        self._situation_probe("screen_obstacle")

    def _situation_probe(self, event):
        from .situation_runtime import SituationRuntime, SituationBlocked, SituationRetry
        runtime = getattr(self, "_situation_runtime", None)
        if runtime is None:
            runtime = self._situation_runtime = SituationRuntime(self)
        try:
            return runtime.recover(event)
        except SituationBlocked as error:
            decision = self._stuck(str(error), kind="branch_unknown" if event == "branch_unknown" else "situation")
            if decision == HOLD_HANDLED and event == "branch_unknown":
                return True
            if decision == HOLD_RETRY:
                if event == "branch_unknown":
                    raise SituationRetry() from None
                return True
            raise

    def _rescue(self) -> bool:
        """One shared rule mechanism first; legacy guards only on no match."""
        runtime = getattr(self, "_situation_runtime", None)
        if runtime is not None and runtime.active:
            return False
        event = getattr(self, "_situation_rescue_event", "step_missing")
        probe = getattr(self, "_situation_probe", None)
        if probe is not None and probe(event):
            return True
        if probe is not None and event != "screen_obstacle" and probe("screen_obstacle"):
            return True
        enabled = getattr(self, "_guards_enabled_override", None)
        if enabled is False:
            return False
        key = getattr(self, "scenario_key", "") or ""
        if enabled is None and key and key in guards.scenarios_off():
            return False   # человек выключил правила окон для этого сценария
        try:
            return bool(self._guards.try_all(self))
        except TERMINAL_STEP_ERRORS:
            raise  # отмена пользователем — не сбой стражей, как в retry
        except Exception as e:  # noqa: BLE001 — стражи не должны ронять сценарий
            self.log(f"стражи упали: {e}")
            return False

    def _emit_retry(self, event: str, frame: dict) -> None:
        if self.retry_note is not None:
            state = {key: value for key, value in frame.items() if key != "token"}
            try:
                self.retry_note(event, frame["token"], state)
            except Exception:  # Telemetry must not turn a completed action into a retry.
                log.warning("retry progress observer failed", exc_info=True)

    @contextlib.contextmanager
    def _retry_scope(self, total: int):
        frame = {"token": object(), "attempt": 1, "max_attempts": total, "phase": "running"}
        self._retry_stack.append(frame)
        self._emit_retry("start", frame)
        try:
            yield frame
        finally:
            self._emit_retry("end", frame)
            self._retry_stack.pop()
            if self._retry_stack:
                self._emit_retry("update", self._retry_stack[-1])

    def _retry_running(self, frame: dict, attempt: int) -> None:
        frame.update(attempt=attempt, phase="running")
        frame.pop("wait_deadline", None)
        self._emit_retry("update", frame)

    def _retry_wait(self, frame: dict, delay: float, *, scale_speed: bool) -> None:
        # attempt historically uses speed-scaled sleep; retry uses raw delay.
        seconds = float(delay)
        if scale_speed and self.speed and self.speed < 1:
            seconds /= self.speed
        if not math.isfinite(seconds):
            raise ValueError("retry delay must be finite")
        if seconds < 0 and not scale_speed:
            raise ValueError("sleep length must be non-negative")
        if seconds <= 0:
            return
        end = time.monotonic() + seconds
        frame.update(phase="waiting", wait_deadline=end)
        self._emit_retry("update", frame)
        with self.spend("sleep"):
            while True:
                self.check_cancel()
                remaining = end - time.monotonic()
                if remaining <= 0:
                    break
                time.sleep(min(.2, remaining))

    def attempt(self, fn: Callable[[], Any], retries: int = 0,
                optional: bool = False, what: str = "шаг", delay: float = 1.0):
        """Шаг с запасом прочности: `retries` повторов, затем пропуск или падение.

        Отличие от `retry`: у необязательного шага исчерпание попыток — не
        ошибка, а «пропущено», сценарий идёт дальше; отмена и ожидание человека
        (HELD) работают как обычно, потому что fn — обычный вызов ctx.
        """
        total = max(1, int(retries) + 1)
        with self._retry_scope(total) as frame:
            last: Exception | None = None
            for i in range(1, total + 1):
                self.check_cancel()
                self._retry_running(frame, i)
                # Глубину «необязательности» вложенный обязательный шаг не наследует:
                # иначе его провал тихо превратился бы в «пропущено».
                saved_depth = self._optional_depth
                self._optional_depth = saved_depth + 1 if optional else 0
                try:
                    return fn()
                except TERMINAL_STEP_ERRORS:
                    raise
                except Exception as e:  # noqa: BLE001
                    if getattr(e, "failure_kind", "") == "situation_blocked":
                        raise
                    last = e
                    if i < total:
                        self.log(f"{what}: попытка {i}/{total} не удалась ({e}), повторяю")
                        if self.step_mark:
                            self.step_mark("retried")
                        self._retry_wait(frame, delay, scale_speed=True)
                finally:
                    self._optional_depth = saved_depth
            if optional:
                self.log(f"{what}: необязательный шаг пропущен ({last})")
                shot = ""
                try:
                    путь = self.screenshot("skipped")
                    shot = Path(путь).name if self.artifacts_dir else ""
                except Exception:  # noqa: BLE001 — кадр пропуска не должен ронять сценарий
                    pass
                self._report_skipped(what, last, shot)
                if self.step_mark:
                    self.step_mark("skipped")
                return None
            raise last

    def optional(self, fn: Callable[[], Any], what: str = "шаг", retries: int = 0):
        """Необязательный шаг: не нашёл — записал отклонение и пошёл дальше.

        То же, что `attempt(..., optional=True)`, но читается в ручном сценарии
        как намерение, а не как набор флагов.
        """
        return self.attempt(fn, retries=retries, optional=True, what=what)

    def _report_skipped(self, what: str, причина, shot: str = "") -> None:
        """Пропущенный необязательный шаг — в «Отклонения».

        Сам прогон он не роняет и в журнале задач выглядит зелёным, так что
        без записи «кнопка исчезла из приложения» обнаружилась бы только когда
        пропусков наберётся на целый сломанный сценарий.
        """
        try:
            dv.deviations.record(
                kind=dv.SKIPPED_OPTIONAL,
                title=f"необязательный шаг пропущен: {what}",
                detail=f"Шаг не удался ({причина}), но он помечен «не критично», "
                       "поэтому сценарий пошёл дальше. Если шаг нужен — проверьте, "
                       "не изменилось ли приложение.",
                device_name=self.device_name,
                job_id=self.job_id,
                scenario_key=self.scenario_key,
                scenario_name=self.scenario_name,
                shot=shot,
                signature=f"skipped|{what}",
            )
        except Exception as e:  # noqa: BLE001 — запись не роняет прогон
            self.log(f"отклонение о пропущенном шаге не записалось: {e}")

    def retry(self, fn: Callable[[], Any], attempts: int = 3, delay: float = 1.0, what: str = "действие"):
        """Повторить нестабильное действие."""
        with self._retry_scope(attempts) as frame:
            last = None
            for i in range(1, attempts + 1):
                self.check_cancel()
                self._retry_running(frame, i)
                try:
                    return fn()
                except TERMINAL_STEP_ERRORS:
                    raise
                except Exception as e:  # noqa: BLE001
                    last = e
                    self.log(f"{what}: попытка {i}/{attempts} не удалась ({e})")
                    if i < attempts:
                        self._retry_wait(frame, delay, scale_speed=False)
            raise StepFailed(f"{what}: не удалось за {attempts} попыток — {last}")
