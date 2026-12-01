'use strict';

/* Статус помощника в «Проблемах». Все входы ведут в единые настройки ИИ. */
const VLM = {data: null, revision: 0};

function vlmPresets() {
    return [
        {id: 'qwen', model: 'qwen/qwen3-vl-30b',
            name: t('vlm.preset_qwen'), hint: t('vlm.preset_qwen_hint')},
        {id: 'autoglm', model: 'autoglm-phone-9b',
            name: t('vlm.preset_autoglm'), hint: t('vlm.preset_autoglm_hint')},
        {id: 'autoglm_ml', model: 'autoglm-phone-9b-multilingual',
            name: t('vlm.preset_autoglm_ml'), hint: t('vlm.preset_autoglm_ml_hint')},
        {id: 'other', model: null,
            name: t('vlm.preset_other'), hint: t('vlm.preset_other_hint')},
    ];
}

function vlmPresetOf(model) {
    return vlmPresets().find(p => p.model === model) || vlmPresets().find(p => p.id === 'other');
}

async function vlmChipRefresh() {
    const revision = ++VLM.revision;
    let data;
    try { data = await api('/api/vlm'); } catch (e) { return; }
    if (revision !== VLM.revision) return;
    VLM.data = data;
    vlmChipPaint();
}

function vlmChipSet(data) {
    VLM.revision++;
    VLM.data = data;
    vlmChipPaint();
}

function vlmChipPaint() {
    const d = VLM.data, chip = $('vlmChip');
    if (!d || !chip) return;
    const configured = !!d.url, on = configured && d.enabled;
    chip.dataset.on = on ? '1' : '0';
    setText($('vlmChipText'), !configured ? t('vlm.chip_unconfigured') : on ? t('vlm.chip_vkl') : t('vlm.chip_vykl'));
}

function vlmOpen() { return aiSettings(); }
