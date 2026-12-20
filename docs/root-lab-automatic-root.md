# Root Lab — полный автоматический root для физических телефонов

Документ описывает реализацию Automatic Root поверх существующего Root Lab:
реестр провайдеров, автоматическое получение root на физических Android‑телефонах
через ADB, сокрытие root (Magisk), верификацию, эталон, журнал, карантин и откат.
Phase‑1 (AVD‑консольные снимки) сохранена и работает как провайдер
`adb_root_avd` — эмуляторы остаются референсным профилем.

Честные границы продукта:

- Подтверждённый root — это права **ADB shell** (uid 0) либо **root через `su`**.
  Это не подтверждает root у приложения (app root), Magisk‑маскировку без
  настроенного провайдера, Play Integrity, SafetyNet или аттестацию сервером.
- Успех фиксируется только по **свежим доказательствам**, измеренным после
  переподключения (перезапуск adbd) или после перезагрузки (новый boot id).
  Ни команда, ни конфигурация не считаются доказательством.
- Провайдер, не настроенный для устройства, не выполняет ни одной ADB‑команды
  и возвращает явный код причины (HTTP 409).

---

## 1. Реестр провайдеров

`backend/farm/root_lab/root_providers.py` — интерфейсы, адаптеры, реестр.

Интерфейсы:

- `AcquisitionProvider` — получение root: `capability(cfg, summary)`,
  `acquire(job, cfg) -> evidence`, `acquired(fresh) -> bool`, `undo(job, cfg, point)`.
- `HidingProvider` — сокрытие root: `capability`, `hide(job, cfg, packages)`,
  `unhide(job, cfg, packages)`, `restore(job, cfg, point)`.

| Провайдер | Тип | Путь реализации | Откат (`undo`/`restore`) |
|---|---|---|---|
| `adb_root_avd` | получение | `adb root` на отладочном AVD, консольные снимки AVD | `adb unroot` / загрузка снимка |
| `adb_debuggable` | получение | `adb root` на физическом eng/userdebug, свежая проверка uid 0 после reconnect | `adb unroot`, сверка uid |
| `magisk_su` | получение | Magisk su‑демон: `su -c id -u` == 0, подтверждение после перезагрузки | нет(`provider_undo_unavailable`) — гранты выдаёт Magisk |
| `fastboot` | получение (будущее) | реальные команды `fastboot getvar product`, `flashing unlock`, `flash boot`, `reboot`; только при полной конфигурации | `flash boot <original_image>` |
| `exploit` | получение (будущее) | интерфейс без реализации | `exploit_provider_absent` |
| `magisk_denylist` | сокрытие | `su -c 'magisk --denylist add/rm <pkg>'`, проверка `magisk --denylist ls` после перезагрузки | возврат списка к записи точки |
| `shamiko` | сокрытие (будущее) | интерфейс без реализации | `provider_absent_root_hiding` |

Коды отсутствия провайдеров (409, без ADB‑команд):

| Ситуация | Код |
|---|---|
| Физический телефон без провайдера получения root | `physical_device_root_not_supported` (+ `provider_absent_root_acquisition`) |
| Нет провайдера сокрытия | `provider_absent_root_hiding` |
| Magisk‑провайдер не настроен | `magisk_provider_absent` |
| Fastboot не настроен | `fastboot_provider_absent` |
| Fastboot настроен без образа/разрешения | `fastboot_image_missing` |
| Модель не совпадает с настроенной | `fastboot_product_mismatch` |
| Exploit‑провайдер | `exploit_provider_absent` |
| Bootloader‑профиль | `bootloader_provider_absent` |
| App root | `app_root_provider_absent` |
| Такой провайдер не зарегистрирован | `unknown_provider` (422, PUT /providers) |

Поле `profile` в запросе — утверждение клиента о том, какой провайдер должен
работать (`avd_adb`, `adb_root_avd`, `adb_debuggable`, `magisk_su`, `magisk`,
`fastboot`, `exploit`, `physical_root`, `root_hiding`, `mask`, `app_root`,
`bootloader`). Если на устройстве настроен другой провайдер, запрос получает
код причины запрошенного провайдера.

## 2. Конфигурация провайдеров

Хранится в SQLite (см. §5), таблица `root_provider_config`, и управляется API
`PUT /api/devices/{serial}/root/providers`. Конфигурация только выбирает
скомпилированный адаптер и его параметры — она не устанавливает код и не
расширяет контракт провайдера.

```json
{
  "acquisition": {"provider": "magisk_su", "verify": "reboot"},
  "hiding": {"provider": "magisk_denylist",
             "packages": ["com.example.app"],
             "verify": "reboot"}
}
```

- `verify: "reconnect"` — свежая проверка после перезапуска adbd;
  `"reboot"` — после полной перезагрузки (новый boot id обязателен).
- `packages` — приложения для списка сокрытия; можно передать и в запросе
  (`packages` в `RootRequest`).
- Для `fastboot`: `image`, `original_image`, `product`, `allow_flash`.

## 3. Бизнес‑процесс изменения (auto-root, mask, unmask, restore)

1. **Предпросмотр** (`dry_run`) — read‑only измерение identity и root‑
   доказательств, `preview_id` + `identity_digest` клиенту.
2. **Подтверждение** — `confirm=true` + `preview_id` + `identity_digest`;
   без них мутация не проходит (`confirmation_required`), протухший
   предпросмотр — `preview_stale`.
3. **Автоматический pre‑mutation baseline + recovery** — перед первой мутацией
   создаётся baseline (если своей точки ещё нет) и recovery‑точка. Для
   физических телефонов точка — evidence‑приёмка (identity + root‑доказательства
   + план отката провайдера), для AVD — консольный снимок.
4. **Аренда устройства** — операция держит `idle_action`‑аренду и запрещает
   обычные действия и параллельные операции Root Lab (одна активная на serial).
5. **Проверки телеметрии** — температура/память/свежесть данных:
   `temperature_anomaly`, `memory_anomaly`, `telemetry_unavailable`.
6. **Мутация через провайдер** — только аудируемые команды (см. §5).
7. **Свежая верификация** после reconnect или reboot: identity та же
   (boot id при перезагрузке обязан измениться), доказательства перечитаны.
   Совпадение ожидания → состояние успеха. Чистое несовпадение → автоматический
   откат к recovery с кодом (`root_evidence_mismatch`, `hiding_evidence_mismatch`).
   Неопределённый результат команды (таймаут/код) → **карантин без повтора** и
   без слепого отката (`ambiguous_command_result`, флаг ambiguity в журнале).
8. Итог публикуется в SQLite; при успехе арена/барьер снимаются только после
   проверенного восстановления.

Состояния успеха: `verified_root_adb_scope`, `verified_root_via_su`,
`mask_verified`, `unmask_verified`, `snapshot_saved`, `restored_adb_rooted`,
`restored_adb_unrooted`, `restored_root_acquired`, `restored_root_absent`.
Карантин: `quarantine`, `identity_mismatch_quarantine`, `mask_failed`,
`root_failed`, `restore_failed`, `reconnect_failed_after_root`.

## 4. API

База: `/api/devices/{serial}/root`. Все ответы содержат поля статуса
(`FIELDS`: `job_id`, `serial`, `identity_digest`, `state`, `adb_root_status`,
`app_root_status`, `mask_status`, `capability`, `providers`, `method_used`,
`reason_code`, `reason_codes`, `snapshot_ids`, `event_cursor`, `warnings`,
`baseline_status`, `device_state`, `quarantine`, `readiness`, `feature_flags`,
`telemetry_paused`, `terminal`, `provider`, `provider_evidence`, …).

| Метод | Путь | Назначение | Ответ |
|---|---|---|---|
| POST | `/status` | статус операции (по `job_id` или `request_id`) | 200 + статус |
| GET | `/logs?after=N` | журнал событий и команд (bounded) | 200 `{events,commands,event_cursor}` |
| GET | `/providers` | реестр провайдеров и конфигурация устройства | 200 |
| PUT | `/providers` | настроить провайдера для устройства | 200, 422 `unknown_provider` |
| POST | `/preview` | read‑only предпросмотр | 200/202 |
| POST | `/verify` | read‑only проверка прав | 200/202 |
| POST | `/auto-root` | получение root провайдером | 200/202/409 |
| POST | `/mask` | сокрытие root от приложений | 200/202/409 |
| POST | `/unmask` | снятие сокрытия | 200/202/409 |
| POST | `/snapshot` | сохранить эталон | 200/202/409 |
| POST | `/restore` | восстановить точку (`snapshot_id`/`recovery_id`) | 200/202/409 |
| POST | `/rollback` | откат к точке из инцидента | 200/202/409 |

Тело операции (`RootRequest`):

```json
{"request_id": "uuid",           // идемпотентность: повтор = тот же job
 "profile": "avd_adb",           // утверждение о провайдере (см. §1)
 "dry_run": true,                // false только с confirm
 "confirm": false,
 "identity_digest": null,        // sha256 identity из предпросмотра
 "preview_id": null,             // предпросмотр, на который ссылается confirm
 "snapshot_id": null,            // точка для restore/rollback
 "packages": null}               // приложения для mask/unmask
```

Коды ответов: 200 (terminal), 202 (в работе), 409 (конфликт состояния/провайдер,
`reason_code`), 422 (валидация), 404 (`job_not_found`), 503
(`audit_storage_unavailable`, `dispatcher_unavailable`).

Ключевые коды причин (полный список — в `frontend/strings/ru.json`,
префикс `root.reason_*`): `device_root_provider_disabled`, `physical_device_root_not_supported`,
`provider_absent_root_hiding`, `magisk_provider_absent`, `fastboot_provider_absent`,
`fastboot_image_missing`, `exploit_provider_absent`, `app_root_provider_absent`,
`root_evidence_mismatch`, `su_unavailable`, `root_grant_denied`,
`hiding_evidence_mismatch`, `provider_undo_unavailable`, `packages_required`,
`reconnect_recheck_required`, `reconnect_failed_after_root`, `identity_mismatch`,
`avd_metadata_mismatch`, `fingerprint_mismatch`, `ambiguous_command_result`,
`preview_stale`, `confirmation_required`, `request_id_conflict`, `quarantine_active`,
`snapshot_unavailable`, `snapshot_ownership_mismatch`, `restore_verification_failed`,
`temperature_anomaly`, `memory_anomaly`, `telemetry_unavailable`, `interrupted`.
Строка `reason_codes` добавляет контекст: `adb_scope_only`, `su_scope_only`,
`baseline_missing`, `baseline_mismatch`, `quarantine_active`,
`provider_absent_root_acquisition`.

## 5. SQLite: схема и журнал

`backend/farm/root_lab/schema.sql` (v1), `migration_002.sql` (v2),
`migration_003.sql` (v3 — конфигурация провайдеров).

```sql
-- v3
CREATE TABLE root_provider_config (
 serial TEXT PRIMARY KEY,
 acquisition_provider TEXT,
 acquisition_json TEXT NOT NULL DEFAULT '{}',
 hiding_provider TEXT,
 hiding_json TEXT NOT NULL DEFAULT '{}',
 updated_at REAL NOT NULL
);
```

Журналируемые таблицы:

- `root_jobs` — операции: action/state, dry_run/confirm, `request_id`
  (идемпотентность, `UNIQUE(serial, request_id)`), `payload_digest`, таймауты
  (`deadline_at`), связи с точками, `result_json`, `request_json`.
- `root_events` — поток решений: `admitted`, `fence`, `fence_released`, `evidence`
  (identity, adb_uid, provider_evidence), `preview_identity`, `snapshot_verified`,
  `reconnect_recheck`, `trusted_identity`, состояния.
- `root_commands` — **intent до отправки** каждой команды: `argv_json`
  (полный argv включая `adb -s <serial>` или `fastboot -s <serial>`),
  `started_at/finished_at`, `timeout_ms`, `exit_code_if_known`, `result_state`
  (`ok`/`failed`/`ambiguous`/`interrupted`), `stdout_bounded`/`stderr_bounded`
  (≤16 КБ с признаками `*_truncated`), `ambiguity_flag`, `mutating`.
- `root_devices` — последние подтверждённые сведения по serial/identity.
- `root_provider_config` — конфигурация провайдеров.

Восстановление после смерти процесса: активные задания закрываются как
`interrupted`/`ambiguous_command_result`, незавершённые команды помечаются
`ambiguous` — изменяющая команда никогда не повторяется автоматически.

## 6. Интерфейс (RU)

Панель Root Lab (`frontend/js/root-lab.js`, строки `root.*` в
`frontend/strings/ru.json`): статус прав (`ADB root: …`, `… через su`), эталон,
провайдеры («Получение root», «Сокрытие root»), кнопки «Проверить ADB root»,
«Предпросмотр», «Auto ADB root», «Скрыть root от приложений»,
«Показать root приложениям», «Сохранить эталон», «Восстановить снимок»,
«Откатить к точке», журнал команд и русские причины недоступности для каждой
кнопки (title + панель причин). Маскировочные кнопки недоступны без провайдера
с текстом «Маскировка недоступна без провайдера». Новые строки включают
`root.mask_btn`, `root.unmask_btn`, `root.providers_root`, `root.providers_hide`,
`root.stage_mask_verified`, `root.stage_verified_root_via_su`,
`root.reason_root_evidence_mismatch`, `root.reason_hiding_evidence_mismatch` и др.

## 7. Приёмочные тесты

`backend/tests/test_root_lab_physical.py` (19 сценариев, имитация ADB, реальные
SQLite/реестр/воркеры):

1. реестр: состав адаптеров и явные коды отсутствия (`physical_root`, `exploit`,
   `fastboot`, `shamiko`);
2. отсутствие провайдера — 409 с кодом и **ноль** ADB‑команд (auto-root/mask/
   unmask + профили exploit/fastboot/magisk/bootloader);
3. fastboot‑адаптер требует полной конфигурации (`fastboot_image_missing`);
4. `adb_debuggable`: успех только со свежим uid 0 после reconnect,
   автоматические baseline+recovery, журнал (argv, mutating, timeout_ms);
5. отказ `adb root` («adbd cannot run as root») — **не** успех: откат к точке,
   `root_evidence_mismatch`;
6. `magisk_su`: подтверждение только после перезагрузки (boot id);
7. `magisk_su` без su — `su_unavailable`; отказ гранта — `root_grant_denied`;
8. mask/unmask подтверждаются после перезагрузки, журнал содержит denylist‑команды;
9. mask без приложений — `packages_required`;
10. сокрытие без su не заявляется;
11. сокрытие, пропавшее после перезагрузки, — честный откат + причина;
12. restore/rollback возвращает denylist к записи точки;
13. неопределённая denylist‑запись — `ambiguous_command_result`, карантин,
   ambiguity‑ receipt, без повтора;
14. идемпотентность `request_id` (мутация один раз) и `request_id_conflict`;
15. после смены подключения претензия на root снимается (`verification_required`);
16. подменённый телефон карантинится вместо наследования root;
17. расхождение root‑доказательств даёт `mismatch` с `root_evidence` в diff;
18. операция держит аренду телефона.

Регрессии Phase‑1 покрыты `test_root_lab.py`, `test_root_lab_api.py`,
`test_root_lab_providers.py`, `test_root_lab_release.py`, UI —
`test_root_lab_ui_js.py` (headless Chrome, 1280/1728).
