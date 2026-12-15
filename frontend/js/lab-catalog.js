'use strict';

// The baseline belongs to this tab, never to the shared phone or its accounts.
const labCatalogSamples = new Map();

function labCatalogMount(container, d) {
    container.replaceChildren();
    if (d?.lab_only !== true || !d.serial || d.lab_state_error) return;
    const tools = [
        ["Battery Monitor","tswistak/Battery-Monitor","codes.swistak.batterymonitor","power","История заряда"],
        ["BatStats","mlm-games/BatStats","org.mlm.batstats","power","Статистика батареи"],
        ["Plus Plus Battery","dijia1124/PlusPlusBattery","com.dijia1124.plusplusbattery","power","Оценка батареи OnePlus, OPPO и realme"],
        ["CPU Info","kamgurgul/cpu-info","com.kgurgul.cpuinfo","power","Характеристики телефона и датчики"],
        ["IslandRecorder","wxxsfxyzm/IslandRecorder","com.island.recorder","media","Запись экрана HyperOS"],
        ["Image Toolbox","T8RIN/ImageToolbox","ru.tech.imageresizershrinker","media","Размер и формат кадров"],
        ["Fossify Gallery","FossifyOrg/Gallery","org.fossify.gallery","media","Отбор фото и видео"],
        ["Fossify Voice Recorder","FossifyOrg/Voice-Recorder","org.fossify.voicerecorder","media","Запись закадрового голоса"],
        ["Fossify File Manager","FossifyOrg/File-Manager","org.fossify.filemanager","files","Архивы и материалы съёмки"],
        ["Material Files","zhanghai/MaterialFiles","me.zhanghai.android.files","files","Навигация по папкам"],
        ["Droid-ify","Droid-ify/client","com.looker.droidify","apps","Каталог приложений F-Droid"],
        ["Neo Store","NeoApplications/Neo-Store","com.machiav3lli.fdroid","apps","Поиск сборок F-Droid"]
    ];
    const link = (path, name) => `<a href="https://github.com/${path}" target="_blank" rel="noopener noreferrer">${name}</a>`;
    container.innerHTML = `<details class="lab-catalog">
        <summary><strong>Заряд и температура</strong><span></span> · Инструменты (${tools.length})</summary>
        <div class="lab-measure"><span role="status"></span>
          <button type="button" class="sm ghost">Запомнить замер</button></div>
        <div class="lab-toolbar">
            <select aria-label="Инструменты лаборатории">
                <option value="all">Все инструменты</option>
                <option value="found">Установленные</option>
                <option value="power">Диагностика</option>
                <option value="media">Запись экрана</option>
                <option value="files">Файлы</option>
                <option value="apps">Каталоги приложений</option>
            </select>
            <span role="status"></span>
        </div>
        <div class="lab-tools">${tools.map(([name,path,,,hint]) =>
            `<div><span>${link(path,name)}<span>${hint}</span></span><small>Не проверено</small></div>`).join('')}</div>
        <small class="lab-source">Проверяется только наличие приложений. Источники · ${link('awesome-android-root/awesome-android-root/blob/main/docs/apps-and-modules/performance.md','Awesome Android Root')} и <a href="https://f-droid.org/" target="_blank" rel="noopener noreferrer">F-Droid</a></small>
    </details>`;
    const panel = container.querySelector('details');
    const note = panel.querySelector('.lab-measure span');
    const button = panel.querySelector('button');
    const metrics = d.online && !d.power_observation_error ? [d.battery, d.temperature] : [];
    const format = n => n.toLocaleString('ru-RU', {maximumFractionDigits:1});
    panel.querySelector('summary span').textContent = ['%', ' °C'].map((unit,i) =>
        Number.isFinite(metrics[i]) ? format(metrics[i])+unit : '—').join(' · ');
    const remember = () => {
        labCatalogSamples.set(d.serial, metrics);
        note.textContent = 'Сравним при следующем открытии карточки';
        button.disabled = true;
    };
    button.onclick = remember;
    if (!metrics.some(Number.isFinite)) {
        note.textContent = 'Нет свежего замера';
        button.disabled = true;
    } else if (!labCatalogSamples.has(d.serial)) {
        remember();
    } else {
        const previous = labCatalogSamples.get(d.serial);
        const delta = ['Заряд', 'Температура'].map((label,i) => {
            const diff = Math.round((metrics[i]-previous[i])*10)/10;
            if (!Number.isFinite(previous[i]) || !Number.isFinite(metrics[i])) return '';
            return label+' '+(diff>0?'+':'')+format(diff)+(i?' °C':' п. п.');
        }).filter(Boolean);
        note.textContent = delta.length ? 'От исходного замера · '+delta.join(' · ') : 'Нет общих показателей для сравнения';
    }
    const statuses = panel.querySelectorAll('.lab-tools small');
    const filter = panel.querySelector('select');
    const result = panel.querySelector('.lab-toolbar span');
    let installed = null, pending = false;
    const show = () => {
        let found = 0, total = 0;
        statuses.forEach((el,i) => {
            const present = installed?.has(tools[i][2]);
            const visible = filter.value === 'all' || filter.value === tools[i][3] ||
                (filter.value === 'found' && present);
            el.parentElement.hidden = !visible;
            if (visible) { total++; if (present) found++; }
        });
        if (installed) result.textContent = filter.value === 'found'
            ? (found ? 'Найдено · '+found : 'Нет установленных из подборки')
            : 'Установлено · '+found+' из '+total;
    };
    filter.onchange = show;
    const report = text => {
        installed = null;
        result.textContent = text;
        statuses.forEach(el => {el.textContent = '—';delete el.dataset.found;});
        show();
    };
    panel.ontoggle = async () => {
        if (!panel.open || pending || !panel.isConnected) return;
        // available is always false for lab phones because it refers to scenario runs.
        if (d.lab_only !== true || d.lab_state_error || !d.online || d.enabled === false ||
            d.busy_job || d.busy_action || d.rest || d.power_observation_error) {
            report('Проверка недоступна');
            return;
        }
        pending = true;
        report('Проверяем…');
        try {
            const data = await api('/api/devices/'+encodeURIComponent(d.serial)+'/lab-tools');
            if (!panel.isConnected) return;
            if (!Array.isArray(data?.packages) || !data.packages.every(p=>tools.some(t=>t[2]===p)))
                throw Error('Некорректный ответ');
            installed = new Set(data.packages);
            statuses.forEach((el,i) => {
                const found = installed.has(tools[i][2]);
                el.textContent = found ? 'Установлено' : 'Не найдено';
                el.dataset.found = String(found);
            });
            show();
        } catch {
            report('Не удалось проверить');
        } finally {
            pending = false;
        }
    };
}
