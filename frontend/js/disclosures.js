/* Keep the summary under the pointer when a centred sheet grows. openModal
   resets the sheet's classes with each new dialog. Native keyboard clicks
   follow the same path as pointer clicks. */
document.addEventListener('click', event => {
    const summary = event.target.closest?.('#modal.on #mBody details > summary');
    if (event.defaultPrevented || event.target.closest?.('button,a,input,label,select')) return;
    if (!summary) return revealStepSettings(event);
    const details = summary.parentElement;
    if (details.matches('.recmore, [data-runs-menu], [role="menu"]') || summary.hasAttribute('aria-haspopup')) return;
    const sheet = summary.closest('.sheet');
    if (!sheet || sheet.matches('.inbox-sheet, .fleet-diagnostics-sheet')) return;
    if (!sheet.classList.contains('disclosure-anchored')) {
        sheet.style.setProperty('--sheet-anchor', sheet.getBoundingClientRect().top + 'px');
        sheet.classList.add('disclosure-anchored');
    }
    if (details.open) return;
    const body = summary.closest('#mBody');
    requestAnimationFrame(() => {
        if (!details.isConnected || !details.open || !sheet.classList.contains('disclosure-anchored')) return;
        const row = summary.getBoundingClientRect();
        const view = body.getBoundingClientRect();
        // Reveal just the start of the content without scrolling past the heading.
        const first = details.querySelector?.('input:not([type=hidden]), select, button, textarea');
        const preview = first ? Math.min(196, Math.max(76, first.getBoundingClientRect().bottom - row.bottom + 12)) : 76;
        const end = Math.min(row.bottom + preview, details.getBoundingClientRect().bottom);
        if (end > view.bottom && row.top > view.top) body.scrollTop += Math.min(end - view.bottom, row.top - view.top);
    });
}, true);

// Reveal the content of a step within its list, without moving the phone.
function revealStepSettings(event) {
    const summary = event.target.closest?.('#recSteps .rs-body details > summary');
    if (!summary || event.defaultPrevented || summary.parentElement.open) return;
    const list = summary.closest('#recSteps'), details = summary.parentElement;
    requestAnimationFrame(() => {
        if (!details.isConnected || !details.open) return;
        const bounds = list.getBoundingClientRect();
        const top = bounds.top + (list.querySelector('.selbar')?.offsetHeight || 0);
        const area = details.getBoundingClientRect();
        if (area.bottom > bounds.bottom && area.top > top)
            list.scrollTop += Math.min(area.top - top,area.bottom - bounds.bottom + 8);
    });
}

// Pick by component, never by translated title or the previous dialog's state.
const dialogMarks = [
    ['.inbox-sheet', 'bell', 'amber'],
    ['.repair-sheet,.repair-rollout-sheet,#failureClustersBody,.dvn-big', 'wrench', 'amber'],
    ['.device-diagnostics-sheet,.fleet-diagnostics-sheet,#dfRoot', 'activity', 'blue'],
    ['.agent,#aiSet,.vlm-form,.ai-wizard', 'sparkle', 'blue'],
    ['.prep-sheet,.device-tools-sheet,.tool-choices', 'sliders', 'blue'],
    ['.phone-picker-sheet,.device-connect-sheet,.device-info-sheet,.acc-phone-sheet', 'phone'],
    ['.files-sheet', 'download', 'blue'],
    ['.capture-sheet,.cut-sheet', 'video', 'blue'],
    ['.fork-sheet,.situations-sheet', 'branch', 'blue'],
    ['.addpick-sheet', 'plus'],
    ['.rec-save-form', 'save'],
    ['.selection-sheet,.row-actions-sheet', 'layers'],
    ['.story-sheet,.story-shortcuts,.gal-preview', 'layers'],
    ['.cp-sheet', 'timer', 'blue'],
    ['.rd-flow,#rdWho,#rdScenario,.bulk-actions-sheet', 'play'],
    ['.mbody > .log,.ap-usage', 'list-checks', 'blue'],
];
function paintDialogMark(modal) {
    const mark = $('dialogMark');
    if (!mark) return;
    const [,icon, tone='mint'] = dialogMarks.find(([selector])=>modal.querySelector(selector))
        || [null, 'grid', 'blue'];
    mark.dataset.tone = tone;
    mark.querySelector('use').setAttribute('href', '#i-' + icon);
}
