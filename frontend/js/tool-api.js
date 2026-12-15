'use strict';

/* Инструмент «API фермы»: адрес и справка API. Сам API уже есть —
   здесь только подсказка, куда смотреть и как закрыть доступ из сети. */

function apiToolOpen() {
    const base = location.origin;
    $('mTitle').textContent = 'API фермы';
    $('mBody').innerHTML = `
      <p class="tool-note">${esc(t('api.protocol_note'))}</p>
      <ul>
        <li>Справка: <a href="${esc(base)}/docs" target="_blank" rel="noopener">${esc(base)}/docs</a></li>
        <li>Адрес API: <code>${esc(base)}/api</code></li>
        <li>Примеры в <code>docs/public-api.md</code></li>
      </ul>
      <p class="tool-warn">${esc(t('api.network_requirements'))}</p>`;
    $('mActs').innerHTML = `${toolsBackButton()}<span class="sp"></span><button onclick="closeModal()">Закрыть</button>`;
    modalSheet('wide');
    openModal();
}

toolsRegister({id: 'api', icon: 'external', title: 'API фермы',
               sub: 'Справка и подключение', open: apiToolOpen});
