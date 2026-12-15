'use strict';

/* Инструмент «Резервная копия»: один архив с аккаунтами, группами,
   расписанием и записанными сценариями. Ключ adb кладётся только по галке. */

async function backupDownload() {
    const withKey = $('backupKey').checked;
    let res;
    try {
        res = await fetch('/api/backup/export', {
            method: 'POST', headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({adb_key: withKey})});
    } catch (e) {
        return toast('нет связи с фермой', 'bad');
    }
    if (!res.ok) return toast('не удалось собрать копию', 'bad');
    const url = URL.createObjectURL(await res.blob());
    const a = document.createElement('a');
    a.href = url;
    a.download = (res.headers.get('content-disposition') || '').match(/filename="([^"]+)"/)?.[1] || 'farm-backup.zip';
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 5000);
}

let BACKUP_FILE = null;
let BACKUP_SCENARIOS = 0;
let BACKUP_PICK = 0;
let BACKUP_RESTORING = false;

async function backupPick(file) {
    const pick = ++BACKUP_PICK;
    BACKUP_FILE = null;
    BACKUP_SCENARIOS = 0;
    const box = $('backupInfo'), btn = $('backupRestoreBtn');
    if (!box || !btn) return;
    btn.disabled = true;
    if (btn.dataset.armed) {
        delete btn.dataset.armed;
        btn.classList.remove('armed');
        if (btn.dataset.label !== undefined) (btn.querySelector('span') || btn).textContent = btn.dataset.label;
    }
    box.textContent = '';
    if (!file) return;
    const current = () => pick === BACKUP_PICK && box === $('backupInfo')
        && btn === $('backupRestoreBtn') && $('modal').classList.contains('on');
    try {
        const info = await api('/api/backup/inspect', {method: 'POST', body: file});
        if (!current()) return;
        box.textContent = `В архиве файлов: ${info.files.length}`
            + (info.has_adb_key ? ' · ' + t('backup.connection_included') : '')
            + (info.scenarios ? ` · сценариев: ${info.scenarios}` : '');
        BACKUP_SCENARIOS = info.scenarios || 0;
        BACKUP_FILE = file;
        btn.disabled = BACKUP_RESTORING;
    } catch (e) {
        if (!current()) return;
        box.textContent = e.message;
        btn.disabled = true;
    }
}

async function backupRestore(ev) {
    if (!BACKUP_FILE || BACKUP_RESTORING) return;
    const withSc = $('backupRestoreSc').checked ? 1 : 0;
    const ask = 'Заменить текущие данные фермы данными из архива?'
        + (withSc ? ` Сценариев в архиве: ${BACKUP_SCENARIOS} — они будут выполняться на этом компьютере.` : '');
    if (!armConfirm(ev.currentTarget, ask)) return;
    BACKUP_RESTORING = true;
    ev.currentTarget.disabled = true;
    try {
        const res = await api('/api/backup/restore?adb_key=' + ($('backupRestoreKey').checked ? 1 : 0)
                              + '&scenarios=' + withSc, {method: 'POST', body: BACKUP_FILE});
        toast(`Восстановлено: ${res.restored.length}`
            + (res.restart_needed ? '. Перезапустите ферму, чтобы восстановленные данные подхватились' : '')
            + (res.skipped.length ? `, пропущено: ${res.skipped.length}` : '')
            + (res.saved_previous_to ? '. Прежние файлы сохранены в data/.restore-backup' : ''), 'ok');
    } catch (e) {
        toast(e.message, 'bad');
    } finally {
        BACKUP_RESTORING = false;
        const btn = $('backupRestoreBtn');
        if (btn) btn.disabled = !BACKUP_FILE;
    }
}

function backupOpen() {
    ++BACKUP_PICK;
    BACKUP_FILE = null;
    BACKUP_SCENARIOS = 0;
    $('mTitle').textContent = 'Резервная копия';
    $('mBody').innerHTML = `
      <div class="tool-backup">
      <div class="backup-intro"><img src="assets/illustrations/farm-shield.svg" alt="" width="68" height="68">
      <div><b>Архив ZIP</b>
      <p class="tool-note">${esc(t('backup.description'))}</p></div></div>
      <details><summary>${esc(t('backup.details'))}</summary>
        <p class="tool-note">${esc(t('backup.contents'))}</p>
        <p class="tool-note">${esc(t('backup.limits'))}</p>
      </details>
      <label title="${esc(t('backup.connection_hint'))}"><input type="checkbox" id="backupKey"> ${esc(t('backup.save_connection'))}</label>
      <p class="tool-warn">В архиве могут быть ключ и пароли. Храните его только у себя.</p>
      <div class="bp-row"><button class="sm primary" onclick="backupDownload()">Скачать копию</button></div>
      <details class="backup-restore"><summary>Восстановить из ZIP</summary>
      <p class="tool-warn">Сценарии выполняют код. Используйте только свои архивы.</p>
      <div class="bp-row"><input type="file" accept=".zip" onchange="backupPick(this.files[0])" aria-label="Архив">
        <label title="${esc(t('backup.connection_hint'))}"><input type="checkbox" id="backupRestoreKey"> ${esc(t('backup.restore_connection'))}</label>
        <label><input type="checkbox" id="backupRestoreSc"> вернуть и сценарии</label>
        <button class="sm danger" id="backupRestoreBtn" disabled onclick="backupRestore(event)"><span>Восстановить</span></button></div>
      </details><small class="dim" id="backupInfo"></small></div>`;
    $('mActs').innerHTML = `${toolsBackButton()}<span class="sp"></span><button onclick="closeModal()">Закрыть</button>`;
    modalSheet('wide');
    openModal();
}

toolsRegister({id: 'backup', icon: 'upload', title: 'Резервная копия',
               sub: 'Скачать или восстановить', open: backupOpen});
