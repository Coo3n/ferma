# Таблица заданий — проверка интерфейса 2026-12-01

## Проверено

На изолированном синтетическом стенде 8843 через MCP (реальные frontend handlers и API пакетов, без реального Android и внешних запросов):

- В обычном запуске выбраны DEMO-01/02, общее сообщение и 2 повтора. Переход создал ровно 4 редактируемые строки в порядке A1/A2/B1/B2; общий параметр перенёсся без ручного CSV.
- Изменено сообщение только у B1; закрытие → Аккаунты → Запуски → Пакеты → продолжение подготовки сохранило все значения. Новая проверка API показала исходные три значения и изменённое четвёртое в нужной строке.
- После продуктовой корректировки preview использует ровно одну таблицу. Выбор пробы доступен в строке. Правка после preview скрывает выбор пробы, убирает актуальность проверки и действие запуска, сохраняя фокус и введённое значение.
- Повторная проверка восстановила выбор пробы; выбран DEMO-02. После read-only диагностики отдельное нажатие приняло только эту строку. API package 7806912128354cd48fb1f38adb502444 подтвердил total=2, trial_row_id=2, DEMO-02 queued/1 attempt и DEMO-01 pending/0 attempts. Исполнение не проверялось: worker на этом стенде намеренно отсутствует.
- До добавления колонки состояния проверен viewport390×844: sheet357px/body348px без горизонтального overflow, таблица прокручивается внутри. Это не доказательство адаптивности всех разделов.

## Автоматические проверки и review

Root: 15 passed in1.23s — draft/handoff/recipient/import/recovery/readiness/selection/waves. Независимый review нашёл type:textarea; исправлено с RED/GREEN. После объединения таблиц дополнительный review не нашёл P1/P2; целевой regression о сохранности row evidence и invalidation прошёл.

## Продуктовый эффект и ограничения

Подтверждённое сокращение действий: больше не нужно повторно выбирать телефоны и переносить общие значения через CSV для этого пути. Время на реальных операторах не измерялось. Черновик хранится только до обновления страницы; UI предупреждает об этом. Подготовка и диагностика сами не запускают задачи. Работа с реальными аккаунтами/устройствами в этой проверке не выполнялась.

## Final list verification

- MCP: three packages distinguishable by timestamp/ID and execution state; action filter leaves one next-wave package. Opening its continuation context keeps the row pending and presents the existing explicit start control.
- Zero counters hidden; the single contextual CTA has visible background and border. Desktop and 390x844 verified: document.scrollWidth=390; mBody clientWidth=scrollWidth=348.
- Combined package UI group: 32 passed in 2.61s. After final markup/status updates: 16 passed in 1.08s.
- Root RED/GREEN regression: cancelled plus unknown outcome no longer claims confirmed cancellation.
