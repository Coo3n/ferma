'use strict';

/* Черновик конструктора: спрашивать ли о нём сейчас.

   Раньше диалог «Восстановить?» всплывал при каждом входе в конструктор и
   «нет» ничего не запоминало — бесконечно. Теперь:
   - удаляется только пустой черновик без правок и параметров;
   - «Не сейчас» молчит до конца сеанса (перезагрузки страницы);
   - «Удалить» стирает совсем.
   Чистая функция: её проверяет backend/tests/test_draft_js.py. */

/* 'drop' — стереть молча, 'skip' — не спрашивать, 'ask' — показать диалог.
   Возраст и количество шагов не определяют ценность работы. */
function draftPlan(draft, now, snoozed) {
    if (!draft || !Array.isArray(draft.steps)) return 'drop';
    if (!draft.steps.length && !draft.edited && !draft.situations?.length && !draft.form && !Object.keys(draft.params || {}).length) return 'drop';
    return snoozed ? 'skip' : 'ask';
}

/* «только что» / «5 мин назад» / «2 ч назад» / «3 дн назад». */
function draftAgo(savedAt, now) {
    if (!savedAt) return '';
    const min = Math.max(0, Math.round((now - savedAt) / 60000));
    if (min < 1) return t('draft.tolko_chto');
    if (min < 60) return t('draft.min_nazad', {n: min});
    if (min < 48 * 60) return t('draft.ch_nazad', {n: Math.round(min / 60)});
    return t('draft.dn_nazad', {n: Math.round(min / 1440)});
}
