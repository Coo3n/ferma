/* «Ферма ждёт вас»: запуск встал и спрашивает человека (HELD). Простой
   телефона стоит денег, а вопрос в закрытой вкладке никто не видит, поэтому
   три сигнала разом: число в заголовке вкладки, короткий звук и системное
   уведомление браузера, если вкладка не на виду.

   Разрешение спрашиваем только при явном включении уведомлений. */

const NOTIFY = {held:0, episodes:null, title:document.title};
function alertSoundOn() {
    try { return localStorage.getItem('farm.alert.sound') !== 'off'; } catch { return true; }
}
function alertSound(value) {
    try { localStorage.setItem('farm.alert.sound', value ? 'on' : 'off'); }
    catch { toast(t('alerts.storage'), 'bad'); }
}
function alertDesktopOn() {
    try { return localStorage.getItem('farm.alert.desktop') !== 'off'; } catch { return true; }
}
function alertDesktop(value) {
    try { localStorage.setItem('farm.alert.desktop', value ? 'on' : 'off'); }
    catch { toast(t('alerts.storage'), 'bad'); }
    if (!value && NOTIFY.banner) {
        NOTIFY.banner.close();
        NOTIFY.banner = null;
    }
}
async function alertPermission(button) {
    if (!window.Notification) return;
    button.disabled = true;
    try {
        const permission = await Notification.requestPermission();
        if (permission === 'granted') {
            alertDesktop(true);
            button.hidden = true;
            const label = $('alertDesktopLabel');
            if (label) {
                label.hidden = false;
                label.querySelector('input').focus();
            }
        } else {
            button.disabled = permission === 'denied';
            button.textContent = button.disabled ? t('alerts.blocked') : t('alerts.enable');
        }
    } catch { button.disabled = false; toast(t('alerts.blocked'),'bad'); }
}
function notifyHeld(held, episodes) {
    // Один телефон мог продолжить работу, пока другой остановился.
    const next = Array.isArray(episodes) && episodes.length === held
        ? new Set(episodes.map(item => JSON.stringify(item))) : null;
    const arrived = NOTIFY.episodes && next
        ? [...next].some(key => !NOTIFY.episodes.has(key)) : held > NOTIFY.held;
    NOTIFY.episodes = next;
    NOTIFY.held = held;
    const title = held ? t('notify.zagolovok_vkladki', {n:held,title:NOTIFY.title}) : NOTIFY.title;
    if (document.title !== title) document.title = title;
    if (!held && NOTIFY.banner) {
        NOTIFY.banner.close();
        NOTIFY.banner = null;
    }
    if (!arrived) return;
    if (!document.hidden && typeof pollJobs === 'function') pollJobs();
    notifyBeep();
    if (document.hidden && alertDesktopOn() && window.Notification && Notification.permission === 'granted') {
        try {
            const n = new Notification(t('notify.ferma_zhdet'), {
                body: held === 1 ? t('notify.odin_zhdet') : t('notify.zhdut_resheniya', {n: held}),
                tag: 'farm-held',
                renotify: true,
            });
            NOTIFY.banner = n;
            n.onclick = () => {
                window.focus();
                if (typeof inboxOpen === 'function' && !document.querySelector('#modal.on')) inboxOpen();
                else if (!document.querySelector('#modal.on')) showView('deviations');
                n.close();
            };
        } catch (e) {
            /* уведомления недоступны (файл открыт не с сервера) — хватит звука */
        }
    }
}

/* Разряд/перегрев: один сигнал на переход состояния телефона (power.py),
   а не на каждый опрос. Первый опрос только запоминает — без шквала при загрузке. */
const POWER_SEEN = {};

function notifyPower(devices) {
    const first = !Object.keys(POWER_SEEN).length;
    (devices || []).forEach(d => {
        // A disconnect or missing measurement is not evidence of recovery.
        if (!d.online || !d.power) return;
        const st = d.power.state;
        if (d.power_observation_error && st !== 'rest') return;
        if ((st === 'low' || st === 'critical') && !Number.isFinite(d.power.level)) return;
        const was = POWER_SEEN[d.serial];
        POWER_SEEN[d.serial] = st;
        if (first || was === undefined || was === st) return;
        const vars = {name: d.name, n: d.power.level, reason: d.rest || d.power.rest_reason};
        let text = '';
        if (st === 'rest') text = t('power.t_rest', vars);
        else if (st === 'critical') text = t('power.t_critical', vars);
        else if (st === 'low' && was === 'ok') text = t('power.t_low', vars);
        else if (st === 'ok' && was === 'rest') text = t('power.t_back', vars);
        if (!text) return;
        toast(text, st === 'ok' ? 'ok' : 'bad');
        if (st === 'ok' || st === 'low') return;
        notifyBeep();
        if (document.hidden && alertDesktopOn() && window.Notification && Notification.permission === 'granted') {
            try { new Notification(t('notify.ferma_zhdet'), {body: text, tag: 'farm-power-' + d.serial}); } catch (e) { /* только звук */ }
        }
    });
}

/* Два коротких тона без файла: ферма работает без интернета, а лишний
   ассет ради одного писка не нужен. */
function notifyBeep() {
    if (!alertSoundOn()) return;
    try {
        const Ctx = window.AudioContext || window.webkitAudioContext;
        if (!Ctx) return;
        NOTIFY.audio = NOTIFY.audio || new Ctx();
        const ac = NOTIFY.audio;
        [0, 0.18].forEach((at, i) => {
            const osc = ac.createOscillator();
            const gain = ac.createGain();
            osc.frequency.value = i ? 880 : 660;
            gain.gain.setValueAtTime(0.0001, ac.currentTime + at);
            gain.gain.exponentialRampToValueAtTime(0.15, ac.currentTime + at + 0.02);
            gain.gain.exponentialRampToValueAtTime(0.0001, ac.currentTime + at + 0.16);
            osc.connect(gain).connect(ac.destination);
            osc.start(ac.currentTime + at);
            osc.stop(ac.currentTime + at + 0.17);
        });
    } catch (e) {
        /* звук не обязателен */
    }
}

document.addEventListener('click', () => {
    /* Звук в браузере тоже разрешается только после клика — будим его здесь. */
    try {
        const Ctx = window.AudioContext || window.webkitAudioContext;
        if (Ctx && !NOTIFY.audio) NOTIFY.audio = new Ctx();
        if (NOTIFY.audio && NOTIFY.audio.state === 'suspended') NOTIFY.audio.resume();
    } catch (e) { /* без звука */ }
}, {once: true, capture: true});
