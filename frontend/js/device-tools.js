'use strict';

/* Разовые команды телефону. Один режим — одна задача; диагностика и её
   вывод не занимают место при открытии приложения или ссылки. */

const LOGCAT_LINES = 300;

function devToolsOpen(mode = 'app') {
    if (!S.active) {
        toast('сначала откройте телефон', 'bad');
        return;
    }
    const device = (S.devices || []).find(d => d.serial === S.active);
    $('mTitle').textContent = 'Действия с телефоном';
    $('mBody').innerHTML = `
    <div id="devTools" data-serial="${esc(S.active)}" data-mode="app">
      <div class="dev-tools-context">
        <svg class="ic" aria-hidden="true"><use href="#i-phone"/></svg>
        <b>${esc(device ? device.name : 'Телефон')}</b>
        <span>${esc(device ? fleetMeta(device) : S.active)}</span>
      </div>
      <div class="dev-tools-tabs" role="tablist" aria-label="Действия с телефоном" onkeydown="devToolsTabKey(event)">
        ${[['app', 'Приложение'], ['url', 'Ссылка'], ['diagnostics', 'Диагностика']].map(([id, label]) =>
            `<button type="button" role="tab" id="devTab-${id}" aria-controls="devPanel-${id}" aria-selected="${id === 'app'}" tabindex="${id === 'app' ? 0 : -1}" onclick="devToolsMode('${id}')">${label}</button>`).join('')}
      </div>
      <form id="devPanel-app" class="dev-tools-panel" role="tabpanel" aria-labelledby="devTab-app" onsubmit="event.preventDefault();launchPkg()">
        <div class="dev-tool-field">
          <label for="pkgSelect">Установленное приложение</label>
          <div class="dev-tool-input">
            <select id="pkgSelect" disabled onchange="devToolsPackageChanged(true)"><option value="">Загружаю список…</option></select>
            <button type="button" id="devAppsReload" class="ghost" onclick="loadPackages()" aria-label="Обновить приложения" title="Обновить приложения"><svg class="ic" aria-hidden="true"><use href="#i-refresh"/></svg></button>
          </div>
          <p id="devAppsStatus" class="dev-tool-hint" role="status" hidden></p>
        </div>
        <details id="devManual" class="dev-tool-manual" ontoggle="if(this.isConnected)devToolsPackageChanged()">
          <summary>Указать код вручную<svg class="ic chev" aria-hidden="true"><use href="#i-down"/></svg></summary>
          <label for="pkgInput">Код приложения</label>
          <input type="text" id="pkgInput" placeholder="com.example.app" autocomplete="off" spellcheck="false" oninput="devToolsPackageChanged()">
        </details>
        <div class="dev-tool-primary">
          <button id="devLaunch" class="primary" type="submit" disabled>Открыть на телефоне</button>
          <button id="devStop" class="ghost" type="button" onclick="stopPkg()" disabled>Закрыть приложение</button>
        </div>
        <p id="devAppFeedback" class="dev-tool-feedback" role="status" hidden></p>
      </form>
      <form id="devPanel-url" class="dev-tools-panel" role="tabpanel" aria-labelledby="devTab-url" hidden onsubmit="event.preventDefault();openUrl()">
        <div class="dev-tool-field">
          <label for="urlInput">Ссылка для телефона</label>
          <input type="text" inputmode="url" id="urlInput" placeholder="https://example.com" autocomplete="url" spellcheck="false" oninput="devToolsControls()">
          <p class="dev-tool-hint">Откроется в подходящем приложении или браузере.</p>
        </div>
        <div class="dev-tool-primary"><button id="devOpenUrl" class="primary" type="submit" disabled>Открыть ссылку</button></div>
        <p id="devUrlFeedback" class="dev-tool-feedback" role="status" hidden></p>
      </form>
      <form id="devPanel-diagnostics" class="dev-tools-panel" role="tabpanel" aria-labelledby="devTab-diagnostics" hidden onsubmit="event.preventDefault();devToolsDiagnostic()">
        <div class="dev-tool-field">
          <label for="devDiagnosticKind">Что нужно сделать</label>
          <select id="devDiagnosticKind" onchange="devToolsDiagnosticChanged()">
            <option value="diagnostics">Проверка устройства</option>
            <option value="diagnostic_history">История проверок устройства</option>
            <option value="capabilities">Профиль окружения ADB</option>
            <option value="history">История профиля</option>
            <option value="logcat">Получить журнал телефона</option>
            <option value="hierarchy">Получить разметку экрана</option>
            <option value="shell">Выполнить команду ADB</option>
            <option value="recover">Переподключить телефон</option>
          </select>
          <p id="devDiagnosticHint" class="dev-tool-hint">Система, инструменты вмешательства, датчики, сеть и готовность Google Play Integrity. Только чтение.</p>
        </div>
        <div id="devShellField" class="dev-tool-field" hidden>
          <label for="shellInput">Команда ADB</label>
          <input type="text" id="shellInput" placeholder="dumpsys battery" autocomplete="off" spellcheck="false" oninput="devToolsControls()">
        </div>
        <div class="dev-tool-primary"><button id="devDiagnosticRun" class="primary" type="submit">Проверить устройство</button></div>
        <p id="devDiagnosticStatus" class="dev-tool-feedback" role="status" hidden></p>
        <section id="devOutput" class="dev-tool-output" hidden>
          <div class="dev-tool-output-head"><b>Результат</b><button type="button" class="sm ghost" onclick="clearDevOut()">Очистить</button></div>
          <pre class="log" id="devOut" tabindex="0" aria-label="Результат диагностики"></pre>
          <div id="devCapabilityReport" class="dev-capability-report" hidden></div>
        </section>
      </form>
      </div>
    `;
    $('mActs').innerHTML = '';
    modalSheet('wide', 'device-tools-sheet');
    openModal();
    loadPackages();
    if (mode === 'diagnostics') devToolsMode('diagnostics');
}

function devToolsMode(mode) {
    const root = $('devTools');
    if (!root || !['app', 'url', 'diagnostics'].includes(mode)) return;
    root.dataset.mode = mode;
    for (const id of ['app', 'url', 'diagnostics']) {
        const tab = $('devTab-' + id), panel = $('devPanel-' + id);
        tab.setAttribute('aria-selected', String(id === mode));
        tab.tabIndex = id === mode ? 0 : -1;
        panel.hidden = id !== mode;
    }
}

function devToolsTabKey(ev) {
    const modes = ['app', 'url', 'diagnostics'];
    const index = modes.indexOf($('devTools')?.dataset.mode);
    const next = ev.key === 'Home' ? 0 : ev.key === 'End' ? 2
        : ev.key === 'ArrowRight' ? (index + 1) % 3 : ev.key === 'ArrowLeft' ? (index + 2) % 3 : -1;
    if (next < 0) return;
    ev.preventDefault();
    devToolsMode(modes[next]);
    $('devTab-' + modes[next]).focus();
}

function packageField() {
    return $('devManual')?.open ? $('pkgInput').value.trim() : ($('pkgSelect')?.value || '');
}

function devToolsPackageChanged(selected) {
    if (selected && $('devManual')) $('devManual').open = false;
    devToolsControls();
}

function devToolsControls() {
    const root = $('devTools');
    if (!root) return;
    const busy = !!root._actionPending || root.dataset.serial !== S.active;
    const apps = $('pkgSelect');
    if (apps) apps.disabled = busy || apps._loading || !apps._loaded;
    if ($('devAppsReload')) $('devAppsReload').disabled = busy || Boolean(apps?._loading);
    for (const id of ['pkgInput', 'urlInput', 'shellInput', 'devDiagnosticKind']) if ($(id)) $(id).disabled = busy;
    for (const id of ['devLaunch', 'devStop']) if ($(id)) $(id).disabled = busy || !packageField();
    if ($('devOpenUrl')) $('devOpenUrl').disabled = busy || !$('urlInput').value.trim();
    if ($('devDiagnosticRun')) $('devDiagnosticRun').disabled = busy
        || ($('devDiagnosticKind').value === 'shell' && !$('shellInput').value.trim());
}

function devToolsFeedback(id, text, error = false) {
    const box = $(id);
    if (!box) return;
    box.textContent = text;
    box.hidden = !text;
    box.classList.toggle('bad', error);
}

/* Диалог пересобирается при каждом открытии — вывода может уже не быть
   (например, команда доехала после закрытия). Молча пропускаем: тост об
   ошибке команда показывает сама. */
function devOut(text) {
    const box = $('devOut');
    if (box) { box.textContent = text; box.hidden = false; }
    const report = $('devCapabilityReport');
    if (report) { report.innerHTML = ''; report.hidden = true; report._reports = []; report._serial = null; }
    if ($('devOutput')) $('devOutput').hidden = !text;
}

/* Вывод общий для четырёх команд. Применяется только последний запрос
   того же телефона и того же окна; «Очистить» тоже отменяет старый вывод. */
let devOutRequest = 0;
function devOutOwner() {
    const request = ++devOutRequest, serial = S.active, box = $('devOut');
    return () => request === devOutRequest && serial === S.active
        && box === $('devOut') && $('modal').classList.contains('on');
}

async function loadPackages() {
    const select = $('pkgSelect'), serial = S.active;
    if (!serial || !select || select._loading || ($('devTools') && $('devTools').dataset.serial !== serial)) return;
    const current = () => serial === S.active && select === $('pkgSelect') && $('modal').classList.contains('on');
    const value = select.value;
    select._loading = true;
    select.disabled = true;
    select.setAttribute('aria-busy', 'true');
    if (!select._loaded) select.innerHTML = '<option value="">Загружаю список…</option>';
    if ($('devAppsReload')) $('devAppsReload').disabled = true;
    devToolsFeedback('devAppsStatus', '');
    try {
        let list;
        try {
            list = await api(`/api/devices/${serial}/apps`);
        } catch (e) {
            if (!current()) return;
            list = (await api(`/api/devices/${serial}/packages`)).map(package_ => ({package: package_}));
        }
        if (!current()) return;
        const rows = list.map(a => ({package: a.package, label: a.label || appLabel(a.package)}))
            .sort((a, b) => a.label.localeCompare(b.label, 'ru'));
        select.innerHTML = '<option value="">Выберите приложение</option>'
            + rows.map(a => `<option value="${esc(a.package)}">${esc(a.label)}</option>`).join('');
        select.value = rows.some(a => a.package === value) ? value : '';
        select._loaded = rows.length > 0;
        devToolsFeedback('devAppsStatus', rows.length ? '' : 'Приложения не найдены. Можно указать код вручную.');
    } catch (e) {
        if (current()) {
            if (!select._loaded) select.innerHTML = '<option value="">Список недоступен</option>';
            devToolsFeedback('devAppsStatus', `Не удалось получить приложения: ${e.message}. Повторите или укажите код вручную.`, true);
        }
    } finally {
        select._loading = false;
        if (current()) {
            select.removeAttribute('aria-busy');
            select.disabled = !select._loaded;
            if ($('devAppsReload')) $('devAppsReload').disabled = false;
            devToolsControls();
        }
    }
}

function launchPkg() {
    const name = packageField();
    if (name) return devToolsAction('devLaunch', 'devAppFeedback', () => act({type: 'launch', package: name}), 'Запрос на открытие отправлен.');
}

function stopPkg() {
    const name = packageField();
    if (name) return devToolsAction('devStop', 'devAppFeedback', () => act({type: 'stop', package: name}), 'Запрос на закрытие отправлен.');
}

function openUrl() {
    const url = $('urlInput').value.trim();
    if (url) return devToolsAction('devOpenUrl', 'devUrlFeedback', () => act({type: 'url', url}), 'Запрос на открытие отправлен.');
}

async function devToolsAction(buttonId, feedbackId, action, done = '') {
    const root = $('devTools'), serial = S.active, button = $(buttonId);
    if (!root || root._actionPending || root.dataset.serial !== serial || !$('modal').classList.contains('on')) return;
    const current = () => root === $('devTools') && serial === S.active && $('modal').classList.contains('on');
    root._actionPending = true;
    const label = button.textContent;
    button.textContent = 'Выполняю…';
    devToolsFeedback(feedbackId, '');
    devToolsControls();
    try {
        const result = await action();
        if (current() && done && result !== undefined) devToolsFeedback(feedbackId, done);
        return result;
    } catch (e) {
        if (current()) devToolsFeedback(feedbackId, e.message, true);
    } finally {
        root._actionPending = false;
        if (current()) {
            button.textContent = label;
            devToolsControls();
        }
    }
}

function devToolsDiagnosticChanged() {
    const kind = $('devDiagnosticKind').value;
    const copy = {
        diagnostics: ['Проверить устройство', 'Система, инструменты вмешательства, датчики, сеть и готовность Google Play Integrity. Обычно до 20 секунд; настройки не меняются.'],
        diagnostic_history: ['Показать историю', 'Предыдущие проверки этого устройства. Доступны и без подключения телефона.'],
        capabilities: ['Получить профиль', 'Android, права ADB и признаки эмулятора. Только чтение, без запроса root.'],
        history: ['Показать историю', 'Последние 20 сохранённых событий. Доступны и без подключения телефона.'],
        logcat: ['Получить журнал', `Последние ${LOGCAT_LINES} строк системного журнала.`],
        hierarchy: ['Получить разметку', 'Элементы, которые сейчас видит Android на экране.'],
        shell: ['Выполнить команду', 'Команда выполнится на выбранном телефоне.'],
        recover: ['Переподключить телефон', 'Восстановить соединение только с этим телефоном.'],
    }[kind];
    if (!copy) return;
    $('devShellField').hidden = kind !== 'shell';
    $('devDiagnosticRun').textContent = copy[0];
    $('devDiagnosticHint').textContent = copy[1];
    clearDevOut();
    devToolsFeedback('devDiagnosticStatus', '');
    devToolsControls();
}

function devToolsDiagnostic() {
    const kind = $('devDiagnosticKind').value;
    const action = {diagnostics: showDeviceDiagnostics, diagnostic_history: showDeviceDiagnosticHistory, capabilities: showCapabilities, history: showCapabilityHistory, logcat: showLogcat, hierarchy: dumpUi, shell: runShell, recover: devToolsRecover}[kind];
    if (action) return devToolsAction('devDiagnosticRun', 'devDiagnosticStatus', action);
}

async function devToolsRecover() {
    const current = devOutOwner(), serial = S.active;
    const result = await post(`/api/devices/${serial}/recover`);
    if (!current()) return;
    devToolsFeedback('devDiagnosticStatus', result.message || 'Переподключение выполнено.');
    startStream();
}

async function runShell() {
    const command = $('shellInput').value.trim();
    if (!command) return;
    const current = devOutOwner();
    try {
        const result = await act({type: 'shell', cmd: command});
        if (current()) {
            devOut(result?.output || '');
            devToolsFeedback('devDiagnosticStatus', result?.output ? '' : 'Команда выполнена без вывода.');
        }
    } catch (e) {
        if (current()) {
            devOut('');
            devToolsFeedback('devDiagnosticStatus', e.message, true);
        }
    }
}

function clearDevOut() {
    ++devOutRequest;
    devOut('');
}

const DEV_SIGNAL_LABELS = {
    adb_uid: 'UID ADB', adb_shell_root: 'Root у ADB shell', su_present: 'su в PATH',
    'os.release': 'Android', 'os.sdk': 'Уровень API', 'os.security_patch': 'Обновление безопасности',
    'build.type': 'Тип сборки', 'build.tags': 'Метки сборки', 'build.debuggable': 'Отладочная сборка',
    selinux: 'SELinux', emulator: 'Признаки эмулятора', 'boot.verified_boot': 'Состояние загрузки',
    'boot.bootloader_locked': 'Загрузчик заблокирован', 'settings.adb_enabled': 'ADB по USB',
    'settings.development_settings_enabled': 'Настройки разработчика', root_granted: 'Права root у приложения',
    play_integrity: 'Play Integrity', server_acceptance: 'Допуск тестовым backend',
};

function devSignalValue(value, status) {
    if (status === 'unknown' || value == null) return 'Неизвестно';
    if (value === true) return 'Да';
    if (value === false) return 'Нет';
    if (Array.isArray(value)) return value.join(', ') || 'Нет';
    if (typeof value === 'object') {
        if (value.status === 'hints_found') {
            const labels = {qemu_property: 'Свойство QEMU', emulator_hardware: 'Оборудование эмулятора',
                emulator_model: 'Модель эмулятора', emulator_manufacturer: 'Производитель эмулятора'};
            const hints = Array.isArray(value.hints) ? [...new Set(value.hints.slice(0,16))]
                .filter(key => typeof key === 'string' && Object.hasOwn(labels,key)).map(key => labels[key]) : [];
            return hints.length ? hints.join(', ') : 'Есть признаки; основания неизвестны';
        }
        return value.status === 'not_observed' ? 'Не обнаружены' : 'Неизвестно';
    }
    return String(value);
}

function devCapabilityTime(value) {
    const date = new Date(value);
    return value && Number.isFinite(date.getTime())
        ? date.toLocaleString('ru-RU', {day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit', second: '2-digit'})
        : 'Время неизвестно';
}

function devCapabilityChangesHtml(changes, previousId) {
    if (!Array.isArray(changes) || !changes.length) {
        return `<p class="dev-tool-hint">${previousId == null ? 'Первый сохранённый снимок — сравнивать пока не с чем.' : 'Изменений сигналов с прошлого снимка нет.'}</p>`;
    }
    return `<details class="dev-capability-details dev-capability-changes">
      <summary>Изменения сигналов: ${changes.length}<svg class="ic chev" aria-hidden="true"><use href="#i-down"/></svg></summary>
      <dl>${changes.map(change => `<div class="dev-capability-row">
        <dt>${esc(DEV_SIGNAL_LABELS[change.signal_id] || change.signal_id)}</dt>
        <dd><span>${esc(devSignalValue(change.before, change.before_status))}</span><span class="dev-capability-change-arrow" aria-label="теперь"> → </span><strong>${esc(devSignalValue(change.after, change.after_status))}</strong>
        ${change.after_status === 'unknown' && change.before_status === 'measured' ? '<small>Потеря наблюдения, не исчезновение признака.</small>' : ''}</dd>
      </div>`).join('')}</dl>
    </details>`;
}

function devCapabilitySignalsHtml(signals) {
    const reasons = {
        unavailable_or_invalid: 'Поле недоступно или формат не распознан. Причина отказа приложения не установлена.',
        requires_app_integration: 'Нужен результат конкретного приложения или разрешённой тестовой среды.',
        observed_in_adb_shell: 'Наблюдение через ADB shell. Само по себе не доказывает отказ приложения.',
    };
    const unknownCount = signals.filter(signal => signal.status !== 'measured' || signal.value == null).length;
    return `<details class="dev-capability-details">
      <summary>Сигналы: ${signals.length}${unknownCount ? ` · неизвестно ${unknownCount}` : ''}<svg class="ic chev" aria-hidden="true"><use href="#i-down"/></svg></summary>
      <p class="dev-tool-hint">Уверенность относится к наблюдению, а не к допуску приложением.</p>
      <div class="dev-capability-signals">${signals.map(signal => {
        const unknown = signal.status !== 'measured' || signal.value == null;
        const confidence = unknown ? 'Нет данных' : {high: 'Высокая', medium: 'Средняя', none: 'Нет данных'}[signal.confidence] || 'Неизвестно';
        return `<details class="dev-capability-signal">
          <summary><span>${esc(DEV_SIGNAL_LABELS[signal.id] || signal.id)}</span><b class="${unknown ? 'is-unknown' : ''}">${esc(devSignalValue(signal.value, unknown ? 'unknown' : 'measured'))}</b><svg class="ic chev" aria-hidden="true"><use href="#i-down"/></svg></summary>
          <dl>
            <div class="dev-capability-row"><dt>Способ проверки</dt><dd>${esc(signal.method === 'not_checked' ? 'Не проверено' : signal.method || 'Неизвестно')}</dd></div>
            <div class="dev-capability-row"><dt>Уверенность</dt><dd>${esc(confidence)}</dd></div>
          </dl>
          <p class="dev-tool-hint">${esc(reasons[signal.reason] || 'Причина не установлена.')}</p>
          ${signal.action ? `<p class="dev-capability-action">${esc(signal.action)}</p>` : ''}
        </details>`;
      }).join('')}</div>
    </details>`;
}

function devCapabilityExport(report) {
    // Export the diagnostic schema only: never include device identity, credentials,
    // arbitrary backend responses, or other application state.
    return {
        checked_at: report.checked_at,
        status: report.status,
        signals: (report.signals || []).filter(signal => Object.hasOwn(DEV_SIGNAL_LABELS, signal.id)).map(signal => ({
            id: signal.id, value: signal.status === 'measured' ? signal.value : null,
            status: signal.status, method: signal.method, confidence: signal.confidence,
            reason: signal.reason, action: signal.action,
        })),
    };
}

function devCapabilityDownload(index) {
    const box = $('devCapabilityReport');
    if (!box || box.hidden || box._serial !== S.active || !$('modal').classList.contains('on')) return;
    const report = box._reports?.[index];
    if (!report) return;
    const url = URL.createObjectURL(new Blob([JSON.stringify(devCapabilityExport(report), null, 2)], {type: 'application/json'}));
    const link = document.createElement('a');
    link.href = url;
    link.download = 'android-diagnostic-report.json';
    document.body.appendChild(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function devCapabilitiesHtml(report, savedSnapshot = false, exportIndex = 0) {
    const unknown = 'Не удалось прочитать', os = report.os || {}, build = report.build || {};
    const yesNo = value => value === true ? 'Да' : value === false ? 'Нет' : unknown;
    const row = (label, value) => `<div class="dev-capability-row"><dt>${esc(label)}</dt><dd>${esc(value ?? unknown)}</dd></div>`;
    const fact = (label, value) => `<div><dt>${esc(label)}</dt><dd>${esc(value ?? 'Неизвестно')}</dd></div>`;
    const hints = {
        qemu_property: 'свойство QEMU', emulator_hardware: 'оборудование эмулятора',
        emulator_model: 'модель эмулятора', emulator_manufacturer: 'производитель эмулятора',
    };
    const emulator = report.emulator || {};
    const emulatorText = emulator.status === 'hints_found' ? 'Есть признаки'
        : emulator.status === 'not_observed' ? 'Не обнаружены' : 'Неизвестно';
    const emulatorHint = (emulator.hints || []).map(key => hints[key]).filter(Boolean).join(', ');
    const selinux = {enforcing: 'Enforcing', permissive: 'Permissive', disabled: 'Disabled'}[report.selinux] || unknown;
    const buildName = {user: 'Пользовательская', userdebug: 'С отладкой', eng: 'Инженерная'}[build.type];
    const adbRights = report.adb_shell_root === true ? 'Root'
        : report.adb_shell_root === false ? 'Без root' : 'Неизвестно';
    const signals = Array.isArray(report.signals) ? report.signals : [];
    const history = report.history;
    const saved = history?.saved === true;
    const saveText = saved ? 'Сохранён в истории' : history?.saved === false ? 'Не сохранён — хранилище недоступно' : 'Сохранение не подтверждено';
    return `${savedSnapshot ? '' : `<div class="dev-capability-stamp"><span>${esc(devCapabilityTime(report.checked_at))}</span><span class="${saved ? 'is-saved' : 'is-unknown'}">${saveText}</span></div>`}
      <dl class="dev-capability-facts">
        ${fact('Android', os.release)}
        ${fact('Права ADB', adbRights)}
        ${fact('Сборка', buildName)}
        ${fact('Признаки эмулятора', emulatorText)}
      </dl>
      <p class="dev-capability-note">Снимок ADB не подтверждает права приложения, Play Integrity, допуск backend или физическое устройство.</p>
      ${saved && !savedSnapshot ? devCapabilityChangesHtml(history.changes, history.previous_report_id) : ''}
      ${signals.length ? devCapabilitySignalsHtml(signals) : `<details class="dev-capability-details">
        <summary>Технические подробности<svg class="ic chev" aria-hidden="true"><use href="#i-down"/></svg></summary>
        <dl>
        ${row('Уровень API', os.sdk)}
        ${row('Обновление безопасности', os.security_patch)}
        ${row('Тип сборки', build.type)}
        ${row('Ключи сборки', Array.isArray(build.tags) && build.tags.length ? build.tags.join(', ') : null)}
        ${row('ro.debuggable', yesNo(build.debuggable))}
        ${row('SELinux', selinux)}
        ${row('UID ADB', report.adb_uid)}
        ${row('su в PATH · без запуска', report.su_present === true ? 'Найдена' : report.su_present === false ? 'Не найдена' : unknown)}
        ${emulatorHint ? row('Признаки эмулятора', emulatorHint) : ''}
        ${row('Права root у приложения', 'Не проверено')}
        ${row('Play Integrity', 'Не проверено')}
        </dl>
        ${report.status === 'partial' ? '<p class="dev-tool-hint">Часть данных недоступна для чтения.</p>' : ''}
      </details>`}
      ${signals.length ? `<button type="button" class="sm ghost dev-capability-download" onclick="devCapabilityDownload(${exportIndex})">Скачать JSON</button>` : ''}`;
}

function devCapabilityHistoryHtml(items) {
    if (!items.length) return '<p class="dev-tool-hint">Сохранённых отчётов пока нет. Выберите «Профиль окружения» и получите первый снимок.</p>';
    return `<p class="dev-capability-note">Снимки прошлого, не текущее состояние телефона. Последние события: ${items.length} из сохранённых, максимум 20.</p>
      <div class="dev-capability-history">${items.map((item, index) => {
        const error = item.status === 'error' || !item.report;
        const status = error ? 'Замер не выполнен' : item.status === 'partial' ? 'Часть данных недоступна' : 'Локальные данные прочитаны';
        const errorText = item.error_code === 'offline' ? 'Телефон был не в сети. Подключите его и получите новый профиль.'
            : 'Не удалось прочитать данные телефона. Проверьте подключение и получите новый профиль.';
        const changes = Array.isArray(item.changes) ? item.changes : [];
        return `<details class="dev-capability-details dev-capability-event">
          <summary><span><time>${esc(devCapabilityTime(item.checked_at))}</time><small class="${error ? 'is-unknown' : ''}">${status}${!error && changes.length ? ` · Изменений: ${changes.length}` : ''}</small></span><svg class="ic chev" aria-hidden="true"><use href="#i-down"/></svg></summary>
          ${error ? `<p class="dev-tool-hint">${errorText}</p>` : devCapabilityChangesHtml(changes, item.previous_report_id) + devCapabilitiesHtml(item.report, true, index)}
        </details>`;
      }).join('')}</div>`;
}

async function showCapabilityHistory() {
    if (!S.active) return;
    const current = devOutOwner(), serial = S.active;
    devOut('');
    try {
        const result = await api(`/api/devices/${encodeURIComponent(serial)}/capabilities/history?limit=20`);
        if (!current()) return;
        if (!Array.isArray(result.items)) throw new Error('Не удалось прочитать историю. Повторите запрос.');
        const box = $('devCapabilityReport');
        if (!box) return;
        box.innerHTML = devCapabilityHistoryHtml(result.items);
        box._reports = result.items.map(item => item.report);
        box._serial = serial;
        box.hidden = false;
        $('devOut').hidden = true;
        $('devOutput').hidden = false;
        devToolsFeedback('devDiagnosticStatus', '');
    } catch (e) {
        if (current()) {
            devOut('');
            devToolsFeedback('devDiagnosticStatus', e.message, true);
        }
    }
}

async function showCapabilities() {
    if (!S.active) return;
    const current = devOutOwner(), serial = S.active;
    devOut('');
    try {
        const report = await api(`/api/devices/${encodeURIComponent(serial)}/capabilities`);
        if (!current()) return;
        const box = $('devCapabilityReport');
        if (!box) return;
        box.innerHTML = devCapabilitiesHtml(report);
        box._reports = [report];
        box._serial = serial;
        box.hidden = false;
        $('devOut').hidden = true;
        $('devOutput').hidden = false;
        devToolsFeedback('devDiagnosticStatus', '');
    } catch (e) {
        if (current()) {
            devOut('');
            devToolsFeedback('devDiagnosticStatus', e.message, true);
        }
    }
}

async function dumpUi() {
    if (!S.active) return;
    const current = devOutOwner();
    try {
        const result = await api(`/api/devices/${S.active}/hierarchy`);
        if (current()) {
            devOut(result);
            devToolsFeedback('devDiagnosticStatus', result ? '' : 'Разметка не получена.');
        }
    } catch (e) {
        if (current()) devToolsFeedback('devDiagnosticStatus', e.message, true);
    }
}

async function showLogcat() {
    if (!S.active) return;
    const current = devOutOwner();
    try {
        const result = await api(`/api/devices/${S.active}/logcat?lines=${LOGCAT_LINES}`);
        if (current()) {
            devOut(result);
            devToolsFeedback('devDiagnosticStatus', result ? '' : 'Журнал пуст.');
        }
    } catch (e) {
        if (current()) devToolsFeedback('devDiagnosticStatus', e.message, true);
    }
}
