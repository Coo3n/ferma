/* List-only projection: these controls navigate to details, never submit work. */
function tpPackageListCounts(pkg) {
    const s=pkg.execution_summary;
    if(!s || typeof s!=='object' || Array.isArray(s) || s.version!==1)return null;
    const keys=['total_rows','clean_rows','pending_rows','active_rows','attention_rows','unknown_rows'];
    if(keys.some(key=>!Number.isSafeInteger(s[key]) || s[key]<0))return null;
    if(!Number.isSafeInteger(pkg.total) || pkg.total!==s.total_rows || s.total_rows<1
        || s.clean_rows+s.pending_rows+s.active_rows+s.attention_rows!==s.total_rows
        || s.unknown_rows>s.attention_rows)return null;
    const transfer=pkg.transfer_summary;
    if(transfer!==undefined && (!transfer || transfer.version!==1
        || !['total_rows','pending_rows','attention_rows'].every(key=>Number.isSafeInteger(transfer[key]) && transfer[key]>=0)
        || transfer.total_rows!==transfer.pending_rows+transfer.attention_rows
        || transfer.pending_rows>s.pending_rows || transfer.attention_rows>s.attention_rows-s.unknown_rows
        || !Array.isArray(transfer.successor_package_ids)
        || transfer.successor_package_ids.some(id=>typeof id!=='string' || !/^[a-f0-9]{32}$/.test(id) || id===pkg.package_id)
        || new Set(transfer.successor_package_ids).size!==transfer.successor_package_ids.length
        || (transfer.total_rows===0?transfer.successor_package_ids.length!==0:!transfer.successor_package_ids.length || transfer.successor_package_ids.length>transfer.total_rows)))return null;
    return {total:s.total_rows,clean:s.clean_rows,pending:s.pending_rows-(transfer?.pending_rows || 0),active:s.active_rows,
        attention:s.attention_rows-(transfer?.attention_rows || 0),unknown:s.unknown_rows,transferred:transfer?.total_rows || 0};
}
function tpPackageListProject(value) {
    const pkg=value && typeof value==='object' && !Array.isArray(value)?value:{};
    const counts=tpPackageListCounts(pkg);
    const result={state:'unknown',label:'Состояние не определено',needsAction:true,
        context:'results',action:'Посмотреть результат',counts,nextCount:0};
    const status=(state,label,needsAction,context,action)=>({...result,state,label,needsAction,context,action});
    // Cancellation is independent of evidence completeness; in-flight work stays visible.
    if(pkg.cancelled===true)return status('cancelled',!counts || counts.active || counts.unknown?'Остановка запрошена':'Запуск остановлен',false,'results','Посмотреть результат');
    if(!counts || pkg.cancelled!==false || typeof pkg.can_start!=='boolean'
        || typeof pkg.snapshot_available!=='boolean'
        || !['available','restorable','unavailable','completed'].includes(pkg.snapshot_state)
        || pkg.snapshot_available!==['available','restorable'].includes(pkg.snapshot_state)
        || !Number.isSafeInteger(pkg.next_wave_count) || pkg.next_wave_count<0 || pkg.next_wave_count>counts.pending
        || (pkg.can_start && (!pkg.snapshot_available || !pkg.next_wave_count || !counts.pending)))return result;
    // Reviewed unknown outcomes still count as attention: permission is not evidence.
    if(counts.attention)return status('attention','Требует внимания',true,'attention','Посмотреть проблему');
    if(counts.transferred && counts.clean+counts.transferred===counts.total)return status('transferred','Оставшиеся задания переданы',false,'results','Посмотреть результат');
    if(counts.clean===counts.total)return status('completed','Сценарии завершены',false,'results','Посмотреть результат');
    if(counts.pending && !pkg.snapshot_available)return status('blocked','Продолжение недоступно',true,'attention','Посмотреть проблему');
    if(pkg.can_start)return {...status('ready','Готов к следующему этапу',true,'continuation','К следующему этапу'),nextCount:pkg.next_wave_count};
    // The backend also returns a block reason while an ordinary wave is still running.
    if(counts.active)return status('running','В работе',false,'results','Посмотреть результат');
    if(counts.pending)return status('blocked','Продолжение требует проверки',true,'attention','Посмотреть проблему');
    return result;
}
function tpPackageListEscape(value) {
    return String(value??'').replace(/[&<>"']/g,char=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[char]));
}
function tpPackageListDate(timestamp) {
    if(typeof timestamp!=='number' || !Number.isFinite(timestamp) || timestamp<0)return 'Дата неизвестна';
    const date=new Date(timestamp*1000);
    if(!Number.isFinite(date.getTime()))return 'Дата неизвестна';
    return `<time datetime="${date.toISOString()}">${tpPackageListEscape(date.toLocaleString('ru-RU',{year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit'}))}</time>`;
}
function tpPackageListMarkup(items,filter='all',scenarios=[]) {
    const escape=tpPackageListEscape;
    const rows=(Array.isArray(items)?items:[]).map(value=>{
        const pkg=value && typeof value==='object' && !Array.isArray(value)?value:{};
        return {pkg,projection:tpPackageListProject(pkg)};
    });
    const actionCount=rows.filter(row=>row.projection.needsAction).length;
    const actionOnly=filter==='action';
    const visible=actionOnly?rows.filter(row=>row.projection.needsAction):rows;
    const names=Array.isArray(scenarios)?scenarios:[];
    return `<div class="tp-package-list">
      <div class="tp-package-list-filters" role="group" aria-label="Показать запуски">
        <button type="button" id="tpPackageListFilter-all" aria-pressed="${!actionOnly}" onclick="tpPackageListFilter('all')">Все · ${rows.length}</button>
        <button type="button" id="tpPackageListFilter-action" aria-pressed="${actionOnly}" onclick="tpPackageListFilter('action')">Требуют действия · ${actionCount}</button>
      </div>
      ${visible.length?`<ul class="tp-package-list-items">${visible.map(({pkg,projection:p})=>{
          const id=typeof pkg.package_id==='string'?pkg.package_id:'';
          const validId=/^[a-f0-9]{32}$/.test(id);
          const title=names.find(s=>s && s.key===pkg.scenario)?.name || (typeof pkg.scenario==='string'?pkg.scenario:'') || 'Запуск сценария';
          const shortId=validId?id.slice(0,8):'ID неизвестен';
          const c=p.counts;
          return `<li class="tp-package-list-card" data-state="${p.state}">
            <div class="tp-package-list-heading"><strong>${escape(title)}</strong><span class="tp-package-list-status">${p.label}</span></div>
            <div class="tp-package-list-meta">${tpPackageListDate(pkg.created_at)}<span title="${escape(id)}">${escape(shortId)}</span></div>
            ${c?`<dl class="tp-package-list-counts">${[['clean','Без замечаний'],['active','В работе'],['attention','Требуют внимания'],['pending','Осталось'],['transferred','Передано']].filter(([key])=>c[key]>0).map(([key,label])=>`<div${key==='attention'?' class="tp-package-list-attention"':''}><dt>${label}</dt><dd>${c[key]}</dd></div>`).join('')}</dl>`:'<p class="tp-package-list-meta">Нет сводки выполнения</p>'}
            <button type="button" class="tp-package-list-open" data-package="${escape(id)}" data-context="${p.context}" onclick="tpShow(this.dataset.package,this.dataset.context)" aria-label="${escape(p.action+': '+title+', '+shortId)}"${validId?'':' disabled'}>${p.action}${p.nextCount?` · ${p.nextCount}`:''}</button>
          </li>`;
      }).join('')}</ul>`:`<p class="tp-package-list-empty" role="status">${actionOnly?'Нет запусков, требующих действия.':'Запусков пока нет.'}</p>`}
    </div>`;
}
function tpPackageListFilter(value) {
    if(!['all','action'].includes(value) || typeof TP==='undefined' || !TP || TP.view!=='list' || !tpCurrent(TP))return;
    const host=$('tpPackageList');
    if(!host)return;
    TP.packageListFilter=value;
    host.innerHTML=tpPackageListMarkup(TP.packageList,value,typeof S==='undefined'?[]:S.scenarios);
    $('tpPackageListFilter-'+value)?.focus({preventScroll:true});
}
