# Инструменты разработки

Запускайте команды из корня проекта. Основной код приложения находится
в `backend/` и `frontend/`; серверные утилиты — в `backend/tools/`.

| Файл | Назначение |
| --- | --- |
| `screenshots.js` | Скриншоты документации в `docs/images/` на подставных данных |
| `cover.html` | Обложка README с логотипом фермы и демоэкранами |
| `tokens.html` | Шаблон для скриншота дизайн-токенов; открывается через `screenshots.js` |
| `onboarding.html` | Исходник печатного руководства |
| `onboarding-pdf.js` | Печать руководства в `docs/onboarding.pdf` через Chromium |
| `accounts-preview.js` | Фикстура Playwright `browser_run_code` для демонстрации аккаунтов |
| `accounts-interaction-check.js` | Проверка взаимодействий после `accounts-preview.js` |

## Обновить снимки

```sh
npm install --no-save playwright
npx playwright install chromium
node tools/screenshots.js
```

Сценарий берёт интерфейс из `frontend/`, подставляет тестовые ответы API
и демоэкраны из `docs/images/screens/`. Сервер фермы и телефоны не нужны.
Путь к установленному Chromium можно передать в `CHROMIUM`, путь к пакету
Playwright — первым аргументом. Проверьте [галерею](../docs/gallery.md) после съёмки.

Для PDF запустите `node tools/onboarding-pdf.js [путь-к-playwright]`.
Фикстуры аккаунтов предназначены для браузерного инструмента.

Временные результаты проверок сохраняются в `artifacts/` (вне Git).
Снимки и отчёты после проверки можно удалять; фикстуры, скрипты и патчи сохраняйте.
Новые временные результаты также складывайте туда, а не в корень проекта.
