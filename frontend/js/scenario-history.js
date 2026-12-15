'use strict';

async function scHistoryOpen() {
    const key = S.scenario;
    const url = '/api/recorder/history/' + encodeURIComponent(key);
    const name = S.scenarios.find(s => s.key === key)?.name || key;
    $('mTitle').textContent = 'Версии сценария';
    $('mBody').innerHTML = '<div id="scHistory" aria-live="polite">Загружаем версии…</div>';
    $('mActs').innerHTML = '';
    openModal();
    const box = $('scHistory');
    const active = () => $('scHistory') === box && $('modal').classList.contains('on');
    const empty = (title, text) => {
        box.innerHTML = `<div class="sh-empty"><img class="dialog-art" alt="" width="110" height="110" src="assets/illustrations/schedule-clock.png">
          <strong>${esc(title)}</strong><span>${esc(text)}</span></div>`;
    };
    const stamp = item => new Date(item.saved_at).toLocaleString('ru-RU',{day:'numeric', month:'long',year:'numeric',hour:'2-digit',minute:'2-digit'});
    const back = () => {
        $('mActs').innerHTML = '<button class="ghost">Все версии</button>';
        $('mActs').firstChild.onclick = scHistoryOpen;
    };
    async function preview(item) {
        const path = url + '/' + encodeURIComponent(item.id);
        back();
        box.textContent = 'Загружаем шаги…';
        try {
            const {recipe, revision} = await api(path);
            if (!active()) return;
            if (!recipe?.steps?.length || !revision) throw Error('Нет данных для восстановления.');
            const steps = recipe.steps;
            box.innerHTML = `<strong>${esc(item.name)}</strong><small class="sh-stamp">${stamp(item)}</small>
              <p>Эта версия заменит шаги, параметры и правила сценария «${esc(name)}». Текущая версия останется в истории. Расписание сохранится.</p>
              <ol class="sc-steps">${steps.map((step,i) => `<li><span class="sc-lbl">${scStepText(step, steps[i-1], recipe.params)}</span></li>`).join('')}</ol>`;
            $('mActs').insertAdjacentHTML('beforeend', '<button class="primary">Восстановить версию</button>');
            const button = $('mActs').lastChild;
            button.onclick = async () => {
                button.disabled = true;
                $('mActs').firstChild.disabled = true;
                try {
                    await post(path, {expected_revision: revision});
                } catch (e) {
                    if (active()) {
                        back();
                        box.textContent = e.message;
                    } else toast(e.message, 'bad');
                    return;
                }
                if (active()) closeModal();
                scRecipeCache.delete(key);
                await loadScenarios(true);
                toast('Версия восстановлена. Проверьте шаги перед запуском.', 'ok');
            };
            openModal();
        } catch (e) {
            if (active()) box.textContent = e.message;
        }
    }
    try {
        const data = await api(url);
        if (!active()) return;
        if (!Array.isArray(data?.versions)) return empty('История недоступна', 'Проверьте версию сервера фермы.');
        if (!data.versions.length) return empty('Это первая версия', 'Когда вы сохраните изменения, здесь появится предыдущая версия сценария.');
        box.innerHTML = `<strong>${esc(name)}</strong><p>Выберите версию, чтобы посмотреть шаги. В истории хранятся последние 10 версий.</p>
          ${data.versions.map(v => `<button class="sh-version"><svg class="sh-clock" aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M3 5v5h5M3 10a9 9 0 1 1 1 7M12 7v5l3 2"/></svg><span>${stamp(v)}<small>${v.name!==name?esc(v.name)+' · ':''}Шагов — ${Number(v.steps)}</small></span><svg class="ic" aria-hidden="true"><use href="#i-right"/></svg></button>`).join('')}`;
        box.querySelectorAll('button').forEach((b,i) => b.onclick = () => preview(data.versions[i]));
        openModal();
    } catch (e) {
        if (!active()) return;
        empty('Не удалось открыть историю', e.status === 404 ? 'Обновите список сценариев и проверьте версию сервера фермы.' : e.message);
        $('mActs').innerHTML = '<button>Повторить</button>';
        $('mActs').firstChild.onclick = scHistoryOpen;
    }
}
