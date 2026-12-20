'use strict';

window.rootLab = (() => {
    const labels = {
        'uid.unverified': t('root.uid_unverified'),
        'uid.unsupported': t('root.uid_unsupported'),
        'uid.disconnected': t('root.uid_disconnected'),
        'uid.unauthorized': t('root.uid_unauthorized'),
        'uid.missing': t('root.uid_missing'),
        'uid.in_progress': t('root.uid_in_progress'),
        'uid.verified_adb_root': t('root.uid_verified_adb_root'),
        'uid.verified_adb_scope': t('root.uid_verified_adb_root'),
        'uid.verified_su_scope': t('root.uid_verified_su_scope'),
        'uid.failed': t('root.uid_failed'),
        'uid.error': t('root.uid_error'),
        'base.missing': t('root.base_missing'),
        'base.matching': t('root.base_matching'),
        'base.mismatch': t('root.base_mismatch'),
        'base.unknown_due_to_identity_loss': t('root.base_unknown_due_to_identity_loss'),
        'base.unknown_due_to_identity_mismatch': t('root.base_unknown_due_to_identity_loss'),
        'base.unknown_due_to_missing_evidence': t('root.base_unknown_due_to_identity_loss'),
        'preview': t('root.inspect'),
        'verify': t('root.verify'),
        'auto-root': t('root.auto_root'),
        'snapshot': t('root.snapshot'),
        'restore': t('root.restore'),
        'rollback': t('root.rollback'),
        'return': t('root.return'),
        'baseline': t('root.baseline'),
        'recovery': t('root.recovery'),
        'stage.pending': t('root.stage_pending'),
        'stage.verification_required': t('root.recheck'),
        'trigger.reconnect': t('root.reconnect'),
        'trigger.initial': t('root.initial'),
        'trigger.boot_change': t('root.boot_change'),
        'diff.boot': t('root.diff_boot'),
        'diff.adb_uid': t('root.diff_uid'),
        'diff.ro.build.fingerprint': t('root.diff_build'),
        'diff.root_evidence': t('root.diff_evidence'),
        'mask': t('root.mask_btn'),
        'unmask': t('root.unmask_btn'),
        'stage.connected': t('root.stage_connected'),
        'stage.verify_root': t('root.stage_verify_root'),
        'stage.verified_root_adb_scope': t('root.stage_verified_root_adb_scope'),
        'stage.root_unconfirmed': t('root.stage_root_unconfirmed'),
        'stage.preview': t('root.stage_preview'),
        'stage.snapshot_saved': t('root.stage_snapshot_saved'),
        'stage.saving_baseline': t('root.stage_saving_baseline'),
        'stage.saving_return': t('root.stage_saving_return'),
        'stage.saving_recovery': t('root.stage_saving_recovery'),
        'stage.root_attempt': t('root.stage_root_attempt'),
        'stage.rebooting': t('root.stage_rebooting'),
        'stage.flashing_boot': t('root.stage_flashing_boot'),
        'stage.mask_attempt': t('root.stage_mask_attempt'),
        'stage.unmask_attempt': t('root.stage_unmask_attempt'),
        'stage.mask_verified': t('root.stage_mask_verified'),
        'stage.unmask_verified': t('root.stage_unmask_verified'),
        'stage.mask_failed': t('root.stage_mask_failed'),
        'stage.unmask_failed': t('root.stage_unmask_failed'),
        'stage.verified_root_via_su': t('root.stage_verified_root_via_su'),
        'stage.restored_root_acquired': t('root.stage_restored_root_acquired'),
        'stage.restored_root_absent': t('root.stage_restored_root_absent'),
        'stage.waiting_for_device': t('root.stage_waiting_for_device'),
        'stage.restoring': t('root.stage_restoring'),
        'stage.restore_failed': t('root.stage_restore_failed'),
        'stage.restored_adb_unrooted': t('root.stage_restored_adb_unrooted'),
        'stage.restored_adb_rooted': t('root.stage_restored_adb_rooted'),
        'reason.temperature_anomaly': t('root.reason_temperature_anomaly'),
        'reason.memory_anomaly': t('root.reason_memory_anomaly'),
        'reason.telemetry_unavailable': t('root.reason_telemetry_unavailable'),
        'reason.ambiguous_command_result': t('root.reason_ambiguous_command_result'),
        'reason.identity_mismatch': t('root.reason_identity_mismatch'),
        'reason.not_debuggable': t('root.reason_not_debuggable'),
        'reason.build_type_not_debuggable': t('root.reason_build_type_not_debuggable'),
        'reason.snapshot_unavailable': t('root.reason_snapshot_unavailable'),
        'reason.audit_storage_unavailable': t('root.reason_audit_storage_unavailable'),
        'reason.device_root_provider_disabled': t('root.disabled'),
        'reason.app_root_provider_absent': t('root.apps'),
        'reason.provider_absent_root_hiding': t('root.mask_disabled'),
        'reason.physical_device_root_not_supported': t('root.phone_disabled'),
        'reason.provider_absent_root_acquisition': t('root.phone_disabled'),
        'reason.profile_not_lab_configurable': t('root.profile_disabled'),
        'reason.adb_root_unavailable_on_profile': t('root.profile_disabled'),
        'reason.reconnect_recheck_required': t('root.recheck'),
        'reason.reconnect_failed_after_root': t('root.reconnect_failed'),
        'reason.reconnect_failed': t('root.reconnect_failed'),
        'reason.identity_incomplete': t('root.incomplete'),
        'reason.avd_metadata_mismatch': t('root.avd_changed'),
        'reason.fingerprint_mismatch': t('root.fingerprint_changed'),
        'reason.quarantine_active': t('root.quarantine'),
        'reason.device_busy': t('root.busy'),
        'reason.queue_full': t('root.queue_full'),
        'reason.request_id_conflict': t('root.request_conflict'),
        'reason.preview_stale': t('root.expired'),
        'reason.snapshot_ownership_mismatch': t('root.owner'),
        'reason.snapshot_incompatible_metadata': t('root.point_invalid'),
        'reason.restore_verification_failed': t('root.restore_check'),
        'reason.offline_device': t('root.offline'),
        'reason.disconnected_device': t('root.offline'),
        'reason.unauthorized_device': t('root.uid_unauthorized'),
        'reason.dispatcher_unavailable': t('root.dispatcher'),
        'reason.invalid_profile': t('root.profile_disabled'),
        'reason.lab_safety_check_failed': t('root.safety'),
        'reason.snapshot_capacity': t('root.capacity'),
        'reason.adb_read_failed': t('root.read_failed'),
        'reason.deadline_exceeded': t('root.timeout'),
        'reason.baseline_missing': t('root.reason_baseline_missing'),
        'reason.baseline_mismatch': t('root.base_mismatch'),
        'reason.adb_scope_only': t('root.reason_adb_scope_only'),
        'reason.mask_status_unverified': t('root.reason_mask_status_unverified'),
        'reason.invalid_uid': t('root.read_failed'),
        'reason.interrupted': t('root.reason_interrupted'),
        'reason.internal_error': t('root.uid_error'),
        'reason.lab_isolation_required': t('root.safety'),
        'reason.command_denied': t('root.safety'),
        'reason.confirmation_required': t('root.confirm'),
        'reason.invalid_preview': t('root.expired'),
        'reason.invalid_action': t('root.profile_disabled'),
        'reason.job_not_found': t('root.reason_job_not_found'),
        'reason.exploit_provider_absent': t('root.phone_disabled'),
        'reason.fastboot_provider_absent': t('root.phone_disabled'),
        'reason.bootloader_provider_absent': t('root.phone_disabled'),
        'reason.su_scope_only': t('root.reason_su_scope_only'),
        'reason.root_evidence_mismatch': t('root.reason_root_evidence_mismatch'),
        'reason.su_unavailable': t('root.reason_su_unavailable'),
        'reason.root_grant_denied': t('root.reason_root_grant_denied'),
        'reason.hiding_evidence_mismatch': t('root.reason_hiding_evidence_mismatch'),
        'reason.provider_undo_unavailable': t('root.reason_provider_undo_unavailable'),
        'reason.packages_required': t('root.reason_packages_required'),
        'reason.magisk_provider_absent': t('root.reason_magisk_provider_absent'),
        'reason.fastboot_image_missing': t('root.reason_fastboot_image_missing'),
        'reason.fastboot_product_mismatch': t('root.reason_fastboot_product_mismatch'),
        'reason.unknown_provider': t('root.reason_unknown_provider'),
        'stage.identity_mismatch_quarantine': t('root.quarantine'),
        'stage.disconnected': t('root.offline'),
        'stage.error': t('root.uid_error'),
        'stage.adb_root_unsupported': t('root.profile_disabled'),
        'stage.root_failed': t('root.uid_failed'),
        'stage.quarantine': t('root.quarantine'),
        'stage.reconnect_failed_after_root': t('root.reconnect_failed')
    };
    const text = key => labels[key] || key;
    const reason = code => labels['reason.' + code] || (code ? `${t('root.error_code')}: ${code}` : '');
    const inFlight = new Map();
    const mounts = new WeakMap();
    const stamp = seconds => new Date(seconds * 1000).toLocaleString('ru-RU');
    function mount(host, device) {
        if (!host || !device.lab_only) return;
        mounts.get(host)?.();
        const url = '/api/devices/' + encodeURIComponent(device.serial) + '/root/';
        const button = (action, extra = '') => `<button type="button" class="sm" ${extra} data-action="${action}">${esc(text(action))}</button>`;
        host.innerHTML = `<details class="avd-sheet root-panel"><summary>
          <span>${esc(t('root.title'))}</span><span class="root-health" data-health>${esc(t('root.uid_unverified'))}</span>
          </summary><div class="root-content">
          <section class="root-overview">
            <div class="root-section-head"><h3>${esc(t('root.evidence_title'))}</h3>
              <button class="sm ghost" type="button" data-refresh>${esc(t('root.refresh'))}</button></div>
            <div class="root-metrics">
              <div><span class="root-label">${esc(t('root.label_adb'))}</span><strong data-uid></strong></div>
              <div><span class="root-label">${esc(t('root.label_baseline'))}</span><strong data-base></strong></div>
              <div><span class="root-label">${esc(t('root.label_apps'))}</span><span data-apps title="${esc(t('root.apps'))}"></span></div>
              <div><span class="root-label">${esc(t('root.label_mask'))}</span><span data-masking title="${esc(t('root.mask'))}"></span></div>
            </div>
            <div class="root-live" aria-live="polite"><p role="status"></p><small data-paused hidden>${esc(t('root.paused'))}</small></div>
            <p data-alert role="alert"></p>
            <div class="root-buttons">${button('verify')}${button('preview')}</div>
          </section>
          <section class="root-section">
            <h3>${esc(t('root.providers_title'))}</h3>
            <div class="root-action-row"><div><strong>${esc(t('root.providers_root'))}</strong><small data-root-reason></small></div>
              ${button('auto-root')}</div>
            <div class="root-action-row"><div><strong>${esc(t('root.providers_hide'))}</strong><small data-mask-reason></small></div>
              <div class="root-buttons">${button('mask', 'data-mask')}${button('unmask', 'data-mask')}</div></div>
          </section>
          <fieldset class="root-section" hidden><legend>${esc(t('root.recovery_title'))}</legend>
             <label>${esc(t('root.point'))}<select></select></label>
             <div class="root-buttons">${button('snapshot')}${button('restore')}${button('rollback')}</div>
             <small data-recovery-note>${esc(t('root.local'))}</small>
          </fieldset>
          <section class="root-confirm" data-confirm hidden>
               <h3>${esc(t('root.confirm_title'))}</h3><p data-summary></p>
               <label class="avd-consent"><input type="checkbox">${esc(t('root.confirm'))}</label>
               <button type="button" class="sm primary" data-apply disabled></button>
          </section>
          <details class="root-disclosure"><summary>${esc(t('root.details_title'))}</summary>
            <div class="root-details"><small data-check></small><small data-provider></small><small data-job></small>
              <small data-snapshots></small><small>${esc(t('root.scope'))}</small></div>
          </details>
          <details class="root-disclosure" data-log><summary>${esc(t('root.log'))}</summary>
            <p class="root-log-error" data-log-error role="status"></p><pre>${esc(t('root.empty'))}</pre>
            <button type="button" class="sm ghost" data-more hidden>${esc(t('root.log_more'))}</button>
          </details>
        </div></details>`;
        const get = selector => host.querySelector(selector);
        const panel = get('details'), select = get('select'), consent = get('input');
        const apply = get('[data-apply]'), fieldset = get('fieldset');
        const status = get('[role=status]'), alert = get('[role=alert]'), logPanel = get('[data-log]');
        let current, pending, busy = false, timer, until = 0, cursor = 0, epoch = 0;
        let logBusy = false, logLoaded = false, moreLogs = false, pointsKey = '';
        let disposed = false;
        let lines = [], ticket = null, lastRestore = null;
        const live = () => !disposed && !document.hidden && panel.open && host.isConnected && host.closest('#modal.on');
        const storageKey = 'farm.rootLab.pending.' + device.serial;
        function remember(value) {
            if (value) inFlight.set(storageKey, value); else inFlight.delete(storageKey);
            try {
                if (value) sessionStorage.setItem(storageKey, JSON.stringify(value));
                else sessionStorage.removeItem(storageKey);
            } catch (_) {}
        }
        function lookup() {
            let key = inFlight.get(storageKey);
            try { key ||= JSON.parse(sessionStorage.getItem(storageKey)); } catch (_) {}
            if (key?.job_id) return {job_id:key.job_id};
            return key?.request_id ? {request_id:key.request_id} : {};
        }
        function reset() {
            pending = null;
            consent.checked = false;
            apply.disabled = true;
            get('[data-confirm]').hidden = true;
        }
        function controls() {
            const locked = busy || !current?.terminal;
            const selected = current?.points?.find(p => p.id === select.value);
            fieldset.disabled = locked;
            get('[data-refresh]').disabled = busy;
            get('[data-action="verify"]').classList.toggle('primary', !pending);
            panel.setAttribute('aria-busy', String(busy || current?.terminal === false));
            for (const b of host.querySelectorAll('[data-action]')) {
                const action = b.dataset.action;
                const auto = current?.capability?.auto_root;
                const masking = current?.capability?.masking;
                if (action === 'auto-root') b.title = auto?.available ? '' : reason(auto?.reason_code || 'reconnect_recheck_required');
                if (action === 'mask' || action === 'unmask')
                    b.title = masking?.available ? '' : reason(masking?.reason_code || 'provider_absent_root_hiding');
                b.disabled = locked || (action === 'auto-root' && !auto?.available)
                    || ((action === 'mask' || action === 'unmask') && !masking?.available)
                    || (current.quarantine && !['verify', 'preview', 'restore', 'rollback'].includes(action))
                    || (action === 'restore' && (!selected || (current.quarantine && !selected.rollback_allowed)))
                    || (action === 'rollback' && !selected?.rollback_allowed);
            }
            apply.disabled = locked || !pending || !consent.checked || Date.now() >= pending.expires;
        }
        function paint(data) {
            current = data;
            const uid = get('[data-uid]');
            const measured = data.adb_root_status || data.root_status;
            uid.textContent = text('uid.' + measured);
            uid.toggleAttribute('data-good', ['verified_adb_scope','verified_adb_root'].includes(measured));
            get('[data-base]').textContent = text('base.' + data.baseline_status);
            get('[data-base]').toggleAttribute('data-alert', data.baseline_status === 'mismatch');
            const summary = data.identity_summary;
            const trigger = data.trigger === 'reconnect' && data.reason_code ? t('root.reconnect_failed')
                : data.terminal && labels['trigger.' + data.trigger];
            get('[data-check]').textContent = [trigger, data.avd_name, summary?.build_id, summary?.build_type,
                data.identity_digest?.slice(0, 12),
                data.checked_at && stamp(data.checked_at),
                data.adb_uid != null && 'UID ' + data.adb_uid].filter(Boolean).join(' · ');
            get('[data-job]').textContent = data.job_id ? t('root.last_job') + ': ' + data.job_id : '';
            const autoCap = data.capability?.auto_root || {};
            const maskingCap = data.capability?.masking || {};
            get('[data-root-reason]').textContent = reason(autoCap.reason_code)
                || autoCap.provider || t('root.recheck');
            get('[data-mask-reason]').textContent = reason(maskingCap.reason_code)
                || maskingCap.provider || t('root.mask_disabled');
            const maskStates = {
                masked_verified:t('root.mask_config_verified'),
                unmasked_verified:t('root.mask_config_removed'),
                applying:t('root.stage_mask_attempt'), in_progress:t('root.stage_mask_attempt'),
                failed:t('root.uid_failed'), error:t('root.uid_error')
            };
            const fresh = !!data.identity_digest && data.state !== 'verification_required';
            get('[data-masking]').textContent = fresh && maskStates[data.mask_status]
                || (maskingCap.status === 'provider_absent' || !maskingCap.provider ? t('root.mask_absent_short') : t('root.reason_mask_status_unverified'));
            get('[data-apps]').textContent = t('root.apps_absent_short');
            get('[data-provider]').textContent = [
                data.providers?.adb_uid?.available && t('root.provider_uid'),
                data.providers?.avd_baseline?.available && t('root.provider_avd'),
                autoCap.available && t('root.providers_root') + ': ' + (autoCap.provider || autoCap.scope || ''),
                maskingCap.available && t('root.providers_hide') + ': ' + (maskingCap.provider || maskingCap.scope || '')
            ].filter(Boolean).join(' · ');
            const stage = labels['stage.' + data.state] || data.state;
            status.textContent = [stage,
                data.quarantine_cleared && !data.quarantine &&
                    (data.action === 'restore' ? t('root.cleared_restore') : t('root.cleared')),
                data.feature_flags?.avd && data.terminal &&
                    (data.points?.length && !data.quarantine ? t('root.available') : t('root.unavailable')),
                ].filter(Boolean).join(' · ');
            get('[data-snapshots]').textContent = Object.entries(data.snapshot_ids || {})
                .map(([role, id]) => `${text(role)}: ${id}`).join(' · ');
            get('[data-paused]').hidden = !data.telemetry_paused;
            const health = get('[data-health]');
            health.textContent = data.quarantine ? t('root.health_quarantine')
                : !data.terminal ? t('root.health_running')
                : data.reason_code || data.baseline_status === 'mismatch' ? t('root.health_attention')
                : t('root.health_idle');
            panel.dataset.tone = data.quarantine ? 'bad' : !data.terminal ? 'busy'
                : data.reason_code || data.baseline_status === 'mismatch' ? 'warn' : 'normal';
            alert.textContent = [data.quarantine && t('root.quarantine'),
                data.baseline_status === 'mismatch' && data.baseline_diff?.length > 0 &&
                    t('root.changed') + ': ' + data.baseline_diff.map(key => labels['diff.' + key] || key).join(', '),
                ...new Set([data.reason_code, ...(data.reason_codes || []), ...(data.warnings || [])]
                    .filter(Boolean).map(reason))].filter(Boolean).join(' · ');
            fieldset.hidden = !(data.feature_flags?.avd || data.points?.length || autoCap.provider || maskingCap.provider);
            get('[data-recovery-note]').textContent = data.feature_flags?.avd ? t('root.local') : t('root.physical_checkpoint');
            const previous = select.value;
            const points = data.points || [];
            const nextKey = JSON.stringify(points);
            if (nextKey !== pointsKey) {
                select.replaceChildren(...points.map(p => new Option(
                    `${text(p.role)} · ${stamp(p.created_at)} · ${p.id}`, p.id)));
                if (points.some(p => p.id === previous)) select.value = previous;
                pointsKey = nextKey;
            }
            select.parentElement.hidden = !points.length;
            if (data.terminal && ticket && data.job_id === ticket.job_id) {
                if (data.state === 'preview' && data.preview_id && ticket.action !== 'preview') {
                    pending = {...ticket, preview_id:data.preview_id, identity_digest:data.identity_digest,
                        expires:data.preview_expires_at * 1000};
                    get('[data-confirm]').hidden = false;
                    get('[data-summary]').textContent = [text(ticket.action), data.avd_name,
                        ticket.snapshot_id, t('root.expires') + ' ' + stamp(data.preview_expires_at)].filter(Boolean).join(' · ');
                    apply.textContent = text(ticket.action);
                }
                ticket = null;
            }
            if (data.terminal && data.state.startsWith('restored_') && data.job_id !== lastRestore) {
                lastRestore = data.job_id;
                document.getElementById('labSnapshots')?.dispatchEvent(new Event('avdrestored'));
            }
        }
        async function loadLogs() {
            if (logBusy || !live() || !logPanel.open) return;
            if (logLoaded && !moreLogs && Number.isFinite(current?.event_cursor)
                    && cursor >= current.event_cursor) return;
            logBusy = true;
            const turn = epoch;
            get('[data-more]').disabled = true;
            try {
                const logs = await api(url + 'logs?after=' + cursor);
                if (turn !== epoch || !live() || !logPanel.open) return;
                cursor = logs.event_cursor;
                logLoaded = true;
                moreLogs = logs.events.length === 100;
                lines = lines.concat(logs.commands.map(c =>
                    `${stamp(c.started_at)} · ${c.result_state} · ${c.timeout_ms} ms` +
                    ` · exit ${c.exit_code_if_known ?? '—'}` +
                    (c.ambiguity_flag ? ' · ' + t('root.reason_ambiguous_command_result') : '') +
                    `\n${c.argv_json}` +
                    (c.stdout_bounded ? '\nstdout: ' + c.stdout_bounded.slice(0, 2048) : '') +
                    (c.stderr_bounded ? '\nstderr: ' + c.stderr_bounded.slice(0, 2048) : ''))).slice(-100);
                get('pre').textContent = lines.join('\n\n') || t('root.empty');
                get('[data-log-error]').textContent = '';
                get('[data-more]').hidden = !moreLogs;
            } catch (_) {
                if (turn === epoch && live()) {
                    get('[data-log-error]').textContent = t('root.log_failed');
                    get('[data-more]').hidden = false;
                }
            } finally {
                logBusy = false;
                get('[data-more]').disabled = false;
            }
        }
        function schedule() {
            clearTimeout(timer);
            if (!live() || current?.terminal) return;
            if (Date.now() < until) timer = setTimeout(() => refresh(), 2000);
            else alert.textContent = t('root.manual');
        }
        async function refresh(action, payload) {
            if (busy || !live()) return;
            busy = true;
            const turn = epoch;
            clearTimeout(timer);
            controls();
            try {
                let data;
                if (action) {
                    const result = await post(url + action, payload);
                    if (result.job_id) remember({job_id:result.job_id});
                    if (turn !== epoch || !live()) return;
                    if (ticket) ticket.job_id = result.job_id;
                    // The accepted response already contains the running stage.
                    // Wait for the next polling tick instead of repeating /status.
                    if (result.terminal === false) data = {...result, points:current?.points || []};
                }
                if (turn !== epoch || !live()) return;
                data ||= await post(url + 'status', lookup());
                if (turn !== epoch || !live()) return;
                if (data.terminal) remember(null);
                paint(data);
                schedule();
                loadLogs();
            } catch (e) {
                if (turn !== epoch || !live()) return;
                ticket = null;
                if (e.status === 404 || (action && [409,422].includes(e.status))) remember(null);
                if (action && live()) {
                    // A lost HTTP response may still have a durable job. Never replay a write.
                    try {
                        const latest = await post(url + 'status', lookup());
                        if (turn !== epoch || !live()) return;
                        if (latest.terminal) remember(null);
                        paint(latest);
                        schedule();
                    } catch (failure) {
                        if (failure.status === 404) remember(null);
                        current = null;
                    }
                }
                if (live()) alert.textContent = [current?.quarantine && t('root.quarantine'),
                    reason(e.message), t('root.manual')].filter(Boolean).join(' · ');
            } finally {
                busy = false;
                controls();
                if (turn !== epoch && live()) refresh();
            }
        }
        function submit(action, approved) {
            if (busy || !current?.terminal || !live()) return;
            const snapshot_id = ['restore','rollback'].includes(action) ? select.value : undefined;
            const payload = {request_id:crypto.randomUUID(), profile:'avd_adb', snapshot_id,
                confirm:!!approved, dry_run:!approved && action !== 'verify'};
            if (approved) {
                if (apply.disabled || !consent.checked || approved.snapshot_id !== snapshot_id
                        || Date.now() >= approved.expires) { reset(); alert.textContent = t('root.expired'); return; }
                payload.preview_id = approved.preview_id;
                payload.identity_digest = approved.identity_digest;
            }
            reset();
            ticket = {action, snapshot_id};
            remember({request_id:payload.request_id});
            until = Date.now() + 180000;
            refresh(action, payload);
        }
        for (const b of host.querySelectorAll('[data-action]')) b.onclick = () => submit(b.dataset.action);
        apply.onclick = () => { if (pending) submit(pending.action, pending); };
        select.onchange = () => { reset(); controls(); };
        consent.onchange = controls;
        get('[data-refresh]').onclick = () => { reset(); until = Date.now() + 180000; refresh(); };
        logPanel.ontoggle = () => { if (logPanel.open) loadLogs(); };
        get('[data-more]').onclick = loadLogs;
        let visible = false;
        function visibility() {
            const next = !!live();
            if (next === visible) return;
            visible = next;
            epoch++;
            clearTimeout(timer);
            reset();
            ticket = null;
            if (next) {
                until = Date.now() + 180000;
                refresh();
            }
        }
        panel.ontoggle = () => {
            visibility();
        };
        const modal = host.closest('#modal');
        const observer = new MutationObserver(() => {
            if (!host.isConnected) dispose();
            else visibility();
        });
        if (modal) observer.observe(modal, {attributes:true, attributeFilter:['class'], childList:true, subtree:true});
        document.addEventListener('visibilitychange', visibility);
        function dispose() {
            disposed = true;
            epoch++;
            clearTimeout(timer);
            observer.disconnect();
            document.removeEventListener('visibilitychange', visibility);
        }
        mounts.set(host, dispose);
        controls();
    }
    return {mount};
})();
