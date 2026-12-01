# Управление фермой из своих программ

Всё, что можно сделать мышью на сайте фермы, доступно и через API. Интерактивная
справка по всем маршрутам открывается на работающей ферме:
`https://127.0.0.1:8777/docs`.

## Адрес и защита

- По умолчанию ферма слушает `127.0.0.1:8777` — только ваш компьютер, через
  HTTPS. Подготовка локального сертификата описана в [README](../README.md).
- Для доступа из сети (`FARM_HOST=0.0.0.0`) обязательны `FARM_HTTPS=1`,
  TLS-сертификат и случайный секрет `FARM_TOKEN` длиной не менее 32 символов.
  Без HTTPS или подходящего токена сервер не запустится в сетевом режиме.
  Каждый запрос должен нести
  заголовок `X-Farm-Token: <секрет>`; без него ферма отвечает отказом.
- Все запросы API из браузера принимаются только со страницы самой
  фермы. Скриптам (curl, Python) это не мешает: у них нет заголовка `Origin`.
- HTTP разрешён только для локальной разработки: явно запустите
  `FARM_HTTPS=0 FARM_HOST=127.0.0.1 ./run.sh`. Примеры ниже используют HTTPS.

Пример сетевого запуска. Замените `192.168.1.10` на адрес компьютера с фермой;
сертификат должен включать этот адрес. Команда `--renew` перевыпускает локальный
сертификат, добавляя адрес сети:

```bash
export FARM_TOKEN="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')"
export FARM_HTTPS=1
python3 backend/tools/setup_https.py --host 192.168.1.10 --renew
FARM_HOST=0.0.0.0 ./run.sh
```

Из другого терминала или программы используйте тот же токен. Сертификат должен
быть доверенным для клиента; для локального центра сертификации укажите путь
к его публичному сертификату `rootCA.pem`:

```bash
curl --cacert /путь/к/rootCA.pem -H "X-Farm-Token: $FARM_TOKEN" \
     https://192.168.1.10:8777/api/devices
```

На компьютере с фермой путь к этому сертификату — `$(mkcert -CAROOT)/rootCA.pem`.
Для запросов из другого компьютера `FARM_TOKEN` должен содержать тот же секрет,
что и у сервера.

## Самое нужное

| Маршрут | Что делает |
|---|---|
| `GET /api/status` | сколько телефонов в сети, сколько задач |
| `GET /api/devices` | все телефоны: имя, заряд, температура, память, группа, теги |
| `GET /api/devices/{serial}/screenshot` | снимок экрана телефона (JPEG) |
| `GET /api/devices/{serial}/frame` | свежий кадр экрана |
| `POST /api/devices/{serial}/action` | одно действие на одном телефоне |
| `POST /api/bulk/action` | то же действие на нескольких телефонах |
| `POST /api/bulk/text_lines` | «каждому своё»: строка файла — на свой телефон |
| `POST /api/bulk/display` | текущее разрешение выбранных телефонов |
| `GET /api/scenarios` | список сценариев и их настройки |
| `POST /api/run` | запустить сценарий на телефонах |
| `GET /api/jobs` | список запусков |
| `GET /api/jobs/{job_id}` | один запуск: статус, журнал |
| `POST /api/jobs/{job_id}/cancel` | остановить запуск |
| `GET /api/notifications` | уведомления в шторках телефонов |
| `POST /api/backup/export` | скачать резервную копию (zip) |
| `GET /api/gallery` | готовые сюжеты; у каждого `kind` (`recipe` или `code`), `editable`, `steps_text` (шаги словами: `text` и `depth`), `params` |
| `POST /api/gallery/{key}/add` | добавить готовый сюжет в «Мои» (рецепт — как записанный сценарий; занятое имя получает суффикс `_2`) |
| `GET /api/phrases` | группы быстрых фраз F1–F9 |
| `PUT /api/phrases` | заменить все группы целиком (до 30 групп, до 100 фраз в группе) |
| `POST /api/phrases/import` | добавить фразы из текста файла (`.txt`/`.csv`) в группу |
| `GET /api/phrases/export` | скачать группу (`?group=`) по фразе в строке |
| `POST /api/vlm/plan` | черновик по описанию: нейросеть предлагает список шагов, ничего не нажимая |
| `POST /api/vlm/agent/step` | ИИ-агент: следующее действие (`action`), «готово» (`done`) или «нужен человек» (`ask`); телефон не трогает |
| `POST /api/vlm/agent/do` | ИИ-агент: выполнить на телефоне одно проверенное действие, ответ `{"ok": true}` |
| `POST /api/vlm/agent/recipe` | ИИ-агент: собрать из истории шагов рецепт для `POST /api/recorder/save` |

`{serial}` — серийный номер телефона из `GET /api/devices` (поле `serial`).

## Примеры

Нажать в центр экрана на одном телефоне (координаты — доли экрана от 0 до 1):

```bash
curl --cacert "$(mkcert -CAROOT)/rootCA.pem" \
     -X POST https://127.0.0.1:8777/api/devices/ABC123/action \
     -H 'Content-Type: application/json' \
     -d '{"type": "tap", "x": 0.5, "y": 0.5}'
```

Открыть ссылку на всех телефонах группы:

```bash
curl --cacert "$(mkcert -CAROOT)/rootCA.pem" \
     -X POST https://127.0.0.1:8777/api/bulk/action \
     -H 'Content-Type: application/json' \
     -d '{"serials": ["ABC123", "DEF456"], "action": {"type": "url", "url": "https://example.com"}}'
```

Локальные примеры выше предполагают, что `FARM_TOKEN` не задан. Если он задан,
добавьте `-H "X-Farm-Token: $FARM_TOKEN"`.

Запустить сценарий и дождаться конца (Python). Для локального сертификата
перед запуском скрипта задайте
`export REQUESTS_CA_BUNDLE="$(mkcert -CAROOT)/rootCA.pem"`:

```python
import os
import time
import requests

farm = "https://127.0.0.1:8777"
head = {"X-Farm-Token": os.environ["FARM_TOKEN"]} if os.environ.get("FARM_TOKEN") else {}

run = requests.post(f"{farm}/api/run", headers=head, json={
    "scenario": "smoke", "serials": ["ABC123"], "params": {}}).json()
job_id = run["jobs"][0]["id"]
while True:
    job = requests.get(f"{farm}/api/jobs/{job_id}", headers=head).json()
    if job["status"] in ("passed", "failed", "cancelled"):
        print(job["status"])
        break
    time.sleep(2)
```

Виды действий (`type`): `tap`, `long_tap`, `swipe`, `text`, `key`, `launch`,
`stop`, `close_recent`, `url`, `unlock`, `shell`, `screen_off`, `rotate`, `resolution_set`,
`resolution_reset`, `contacts_add`, `contacts_clear`. Поля каждого видно в
справке `/docs`.

Агент работает, только если включён помощник-нейросеть; запросы идут в общий
дневной лимит нейросети. Сессия агента на сервере не хранится: историю шагов
(`history`) присылает вызывающий, сервер каждый раз проверяет её заново и
выполняет только разрешённые действия (нажать, провести, ввести текст, клавиша,
открыть приложение или ссылку, подождать), без `shell`.

## Осторожно

- `shell` выполняет любую команду на телефоне. Доступ к API даёт управление
  подключёнными телефонами; передавайте токен только доверенным программам.
- Пароли аккаунтов лежат в `GET /api/accounts/{id}/password`, ключ adb — в
  резервной копии. Берегите токен так же, как их.
