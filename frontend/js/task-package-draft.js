'use strict';
/* Editable preparation only. No requests, persistent storage, or launch commands. */
let TP_DRAFT_SAVED = null, TP_DRAFT_SEQUENCE = 0;
const TP_DRAFT_COMMANDS = new Map();
function tpDraftCopy(value) { return JSON.parse(JSON.stringify(value)); }
function tpDraftSpec(raw) { return raw && typeof raw==='object' && !Array.isArray(raw)?raw:{default:raw}; }
function tpDraftSensitive(name,spec) {
    return spec.secret || spec.sensitive || spec.private || spec.persist===false
        || /password|passwd|passphrase|secret|token|credential|api.?key|private.?key|cookie|session|auth|login|account|otp|парол|секрет|токен|ключ|аккаунт|логин|авторизац|(?:^|[\s_-])(?:pin|code|key|pass)(?:$|[\s_-])/i.test([name,spec.type,spec.label,spec.help].filter(Boolean).join(' '));
}
function tpDraftBuild(handoff) {
    const serials=[...new Set(handoff.serials || [])],repeat=Number(handoff.repeat ?? 1);
    if(!Number.isInteger(repeat) || repeat<1 || repeat>200)throw Error('Повторов должно быть от 1 до 200.');
    if(serials.length*repeat>200)throw Error(`${serials.length} ${declOfNum(serials.length,['телефон','телефона','телефонов'])} × ${repeat} ${declOfNum(repeat,['повтор','повтора','повторов'])} = ${serials.length*repeat} ${declOfNum(serials.length*repeat,['задание','задания','заданий'])}. В пакете не более 200. Уменьшите выбор или число повторов.`);
    const schema=tpDraftCopy(handoff.schema || {}),columns=Object.entries(schema).map(([name,raw])=>{
        const spec=tpDraftSpec(raw);
        if(tpDraftSensitive(name,spec))throw Error(`«${spec.label || name}»: секретные параметры нельзя передавать в пакет. Используйте аккаунт сценария.`);
        if((spec.default!=null && typeof spec.default==='object') || ['object','array','dict','list'].includes(spec.type)
            || (spec.options && (!Array.isArray(spec.options) || spec.options.some(v=>v!=null && typeof v==='object'))))
            throw Error(`«${spec.label || name}»: пакет поддерживает только скалярные значения.`);
        const type=spec.type || (typeof spec.default==='boolean'?'bool':typeof spec.default==='number'?'number':'string');
        return {name,spec,type,mode:'param'};
    });
    if(columns.length+1>64)throw Error('В пакете не более 64 столбцов, включая телефон.');
    const values=Object.fromEntries(columns.map(col=>[col.name,String(handoff.values?.[col.name] ?? col.spec.default ?? '')]));
    const rows=serials.flatMap(serial=>Array.from({length:repeat},(_,index)=>({serial,name:handoff.devices?.find(d=>d.serial===serial)?.name || serial,
        repeat:index+1,values:{...values},files:Object.create(null),account_id:''})));
    return {schema,columns,rows,phoneCount:serials.length,repeat,accounts:false};
}
function tpDraftPayload(grid) {
    const targets=['serial',...grid.columns.map(col=>col.mode+':'+col.name),...(grid.accounts?['account_id']:[])];
    const headers=targets.map((_,i)=>'c'+i),quote=value=>'"'+String(value ?? '').replaceAll('"','""')+'"';
    const rows=grid.rows.map(row=>[row.serial,...grid.columns.map(col=>col.mode==='file'?row.files[col.name] || '':row.values[col.name]),...(grid.accounts?[row.account_id]:[])]);
    return {csv:[headers,...rows].map(row=>row.map(quote).join(',')).join('\n'),delimiter:',',mapping:Object.fromEntries(headers.map((h,i)=>[h,targets[i]]))};
}
function tpDraftCapture(state) {
    if(!state || state.package || state.draftAccepted || state.draftChoice || ['list','detail'].includes(state.view))return null;
    if(!state.grid && !state.csv?.trim() && !state.assets?.length && !state.requirements?.min_api && !state.requirements?.apps?.length && state.requirements?.emulator_policy!=='physical_only')return null;
    const fields=['draftId','scenario','grid','csv','csvFileName','csvFileEdited','sourceOpen','delimiter','mapping','requirements','requirementsOpen','assets','assetsOpen','assetLibraryOpen','rollout_mode','wave_selection'];
    return tpDraftCopy(Object.fromEntries(fields.filter(key=>state[key]!==undefined).map(key=>[key,state[key]])));
}
function tpDraftPrepare(previous,scenario,options,pending) {
    const captured=tpDraftCapture(previous);
    if(captured)TP_DRAFT_SAVED={...captured,savedAt:Date.now()};
    if(pending)return {};
    if(options.entry==='list' || options.entry==='detail')return {draftId:'draft-'+(++TP_DRAFT_SEQUENCE)};
    if(options.resume && TP_DRAFT_SAVED)return {...tpDraftCopy(TP_DRAFT_SAVED),draftNotice:'Подготовка восстановлена. Перед запуском проверьте данные заново.'};
    if(TP_DRAFT_SAVED && !options.fresh)return {draftChoice:{scenario,handoff:options.handoff?tpDraftCopy(options.handoff):null}};
    if(options.fresh)TP_DRAFT_SAVED=null;
    const draftId='draft-'+(++TP_DRAFT_SEQUENCE);
    if(!options.handoff)return {draftId};
    const grid=tpDraftBuild(options.handoff),rules=options.handoff.requirements;
    const conditions=rules?{requirements:{min_api:rules.min_api==null?'':String(rules.min_api),
        apps:tpDraftCopy(rules.apps || []),emulator_policy:rules.emulator_policy || 'unspecified'}}:{};
    return {draftId,scenario:options.handoff.scenario,grid,...tpDraftPayload(grid),...conditions,draftNotice:'Выбор и общие значения перенесены. Измените нужные ячейки.'};
}
function tpDraftRememberCommand(state,pending) {
    if(pending.action==='accept' && state.draftId)TP_DRAFT_COMMANDS.set(pending.payload.command_id,state.draftId);
}
function tpDraftAccepted(state,pending) {
    if(pending.action!=='accept')return;
    const id=TP_DRAFT_COMMANDS.get(pending.payload.command_id) || state.draftId;
    if(id && TP_DRAFT_SAVED?.draftId===id)TP_DRAFT_SAVED=null;
    if(id && state.draftId===id)state.draftAccepted=true;
    // The closed original owner must not be recaptured after successful recovery.
    if(typeof TP!=='undefined' && TP?.draftId===id)TP.draftAccepted=true;
    TP_DRAFT_COMMANDS.delete(pending.payload.command_id);
}
function tpDraftGuard(event) {
    const active=typeof TP==='undefined'?null:tpDraftCapture(TP);
    if(!active && !TP_DRAFT_SAVED)return;
    event.preventDefault();event.returnValue='';
}
if(typeof window.addEventListener==='function')window.addEventListener('beforeunload',tpDraftGuard);
function tpDraftChoiceRender(state) {
    const saved=TP_DRAFT_SAVED,sc=S.scenarios.find(s=>s.key===saved?.scenario);
    state.root.innerHTML=`<div class="tp-draft-choice"><p>Есть незавершённая подготовка: <strong>${esc(sc?.name || saved?.scenario || 'пакет')}</strong>${saved?.grid?` · ${saved.grid.rows.length} ${declOfNum(saved.grid.rows.length,['задание','задания','заданий'])}`:''}.</p><p class="tp-readiness-meta">Сохранена ${esc(new Date(saved.savedAt).toLocaleTimeString('ru-RU',{hour:'2-digit',minute:'2-digit'}))}. Черновик хранится до обновления этой страницы.</p><p class="tp-readiness-meta">Новая подготовка заменит этот черновик.</p></div>`;
    $('mActs').innerHTML='<button onclick="tpDraftChoose(false)">Начать заново</button><button class="primary" onclick="tpDraftChoose(true)">Продолжить подготовку</button>';
}
function tpDraftChoose(resume) {
    const choice=TP?.draftChoice;if(!choice || TP.pending || TP.busy)return;
    tpOpen(choice.scenario,{resume:resume===true,fresh:resume!==true,handoff:resume?null:choice.handoff});
}
function tpDraftResumeLink() {
    return TP_DRAFT_SAVED?'<button type="button" class="tp-draft-resume" onclick="tpOpen(null,{resume:true})">Продолжить незавершённую подготовку</button>':'';
}
function tpDraftSchemaIssue(state) {
    if(!state.grid)return '';
    const sc=S.scenarios.find(s=>s.key===state.scenario);
    if(!sc)return 'Сценарий больше недоступен. Данные сохранены; для нового сценария начните подготовку заново.';
    if(JSON.stringify(sc.params || {})!==JSON.stringify(state.grid.schema))return 'Параметры сценария изменились. Прежние значения сохранены. Для новой схемы начните подготовку заново.';
    return '';
}
function tpDraftSync(state) {
    if(state.grid)Object.assign(state,tpDraftPayload(state.grid));
}
function tpDraftCell(rowIndex,columnIndex,value) {
    const state=TP;if(!state?.grid || state.busy || state.pending || !tpCurrent(state))return;
    const row=state.grid.rows[rowIndex],col=state.grid.columns[columnIndex];if(!row)return;
    if(columnIndex===-1)row.account_id=value;
    else if(col) (col.mode==='file'?row.files:row.values)[col.name]=value;
    else return;
    tpDraftSync(state);tpChange('csv',state.csv,false);
    // Errors belong to the previous preview; keep the edited native input/caret.
    for(const node of state.root.querySelectorAll?.('.tp-draft-cell-error') || [])node.hidden=true;
    for(const node of state.root.querySelectorAll?.('[aria-invalid="true"]') || [])node.setAttribute('aria-invalid','false');
    for(const node of state.root.querySelectorAll?.('.tp-draft-status') || [])node.textContent='Данные изменены — проверьте заново.';
    for(const node of state.root.querySelectorAll?.('.tp-draft-trial') || [])node.hidden=true;
    for(const node of state.root.querySelectorAll?.('input[name="tpTrial"]') || []){node.disabled=true;node.checked=false;}
}
function tpDraftColumn(index,mode) {
    const state=TP,col=state?.grid?.columns[index];
    if(!col || state.busy || state.pending || !tpCurrent(state) || !['param','file'].includes(mode))return;
    if(mode==='file' && (state.assetsSupported!==true || !tpFileParams({params:state.grid.schema}).some(([name])=>name===col.name)))return;
    col.mode=mode;tpDraftSync(state);tpChange('csv',state.csv);
}
function tpDraftAccounts(value) {
    if(!TP?.grid || TP.busy || TP.pending || !tpCurrent(TP))return;
    if(value && TP.grid.columns.length+2>64){TP.error='С аккаунтом получится больше 64 столбцов.';tpRender();return;}
    TP.grid.accounts=value===true;tpDraftSync(TP);tpChange('csv',TP.csv);
}
function tpDraftCellHtml(state,row,index,col,columnIndex) {
    const file=col?.mode==='file',value=columnIndex===-1?row.account_id:file?row.files[col.name] || '':row.values[col.name];
    const label=columnIndex===-1?'ID аккаунта':col.spec.label || col.name;
    const target=columnIndex===-1?'account_id':col.mode+':'+col.name;
    const messages=(state.preview?.rows?.[index]?.errors || []).filter(e=>e.column===target || e.column===Object.keys(state.mapping).find(k=>state.mapping[k]===target)).map(e=>e.message || e);
    const errorId=`tpCellError-${index}-${columnIndex}`,disabled=state.busy?' disabled':'';
    const attrs=`id="tpDraftCell-${index}-${columnIndex}" aria-label="${esc(row.name)} · ${row.repeat} · ${esc(label)}" aria-describedby="${errorId}" aria-invalid="${messages.length>0}"${disabled}`;
    const call=`tpDraftCell(${index},${columnIndex},this.value)`;
    let input;
    if(file){
        const assets=state.assets || [],missing=value && !assets.some(a=>a.name===value);
        input=`<select ${attrs} onchange="${call}"><option value="">Выберите файл</option>${missing?`<option value="${esc(value)}" selected>${esc(value)} · не выбран</option>`:''}${assets.map(a=>`<option value="${esc(a.name)}"${a.name===value?' selected':''}>${esc(a.name)}</option>`).join('')}</select>`;
    } else if(col?.spec.options?.length || ['bool','boolean'].includes(col?.type)){
        const options=col.spec.options?.length?col.spec.options:[true,false],hasValue=options.some(v=>String(v)===value);
        input=`<select ${attrs} onchange="${call}"><option value=""${value===''?' selected':''}>Не задано</option>${value!=='' && !hasValue?`<option value="${esc(value)}" selected>${esc(value)} · проверить</option>`:''}${options.map(v=>`<option value="${esc(String(v))}"${String(v)===value?' selected':''}>${v===true?'Да':v===false?'Нет':esc(String(v))}</option>`).join('')}</select>`;
    } else if(col && (['text','textarea'].includes(col.type) || String(value).includes('\n'))){
        input=`<textarea rows="2" ${attrs} oninput="${call}">${esc(value)}</textarea>`;
    } else input=`<input type="text" ${attrs}${['number','int','integer','float'].includes(col?.type)?' inputmode="decimal"':''} value="${esc(value)}" oninput="${call}" autocomplete="off">`;
    return `<td>${input}<small id="${errorId}" class="tp-error tp-draft-cell-error"${messages.length?'':' hidden'}>${esc(messages.join(' · '))}</small></td>`;
}
function tpDraftTrialHtml(state,index) {
    const row=state.preview?.rows?.[index];if(!row)return '';
    return `<label class="tp-draft-trial"><input id="tpDraftTrial-${index}" type="radio" name="tpTrial" value="${esc(row.row_id)}" aria-label="Проба: задание ${index+1}"${state.trial===row.row_id?' checked':''}${state.busy || !state.preview.valid || row.errors?.length?' disabled':''} onchange="tpTrial(this.value)"><span>Проба</span></label>`;
}
function tpDraftStatusHtml(state,index) {
    const row=state.preview?.rows?.[index];
    if(!row)return '<td class="tp-draft-status"><span class="tp-readiness-meta">Не проверено</span></td>';
    // Field errors stay next to the input. All other errors (including serial,
    // bindings without an account column, and unnamed errors) stay in this row.
    const targets=new Set(state.grid.columns.map(col=>col.mode+':'+col.name));
    if(state.grid.accounts)targets.add('account_id');
    const errors=row.errors || [],general=errors.filter(error=>!targets.has(state.mapping?.[error.column] || error.column));
    const warnings=row.warnings || [];
    return `<td class="tp-draft-status">${general.length?`<ul class="tp-error">${general.map(error=>`<li>${esc(tpErrorText([error]))}</li>`).join('')}</ul>`:''}${errors.length>general.length?'<p class="tp-error">Проверьте отмеченные поля.</p>':''}${!errors.length && !warnings.length?'<p class="tp-readiness-meta">Данные корректны</p>':''}${warnings.length?`<ul class="tp-draft-warnings">${warnings.map(warning=>`<li>${esc(typeof warning==='string'?warning:warning.message || tpErrorText([warning]))}</li>`).join('')}</ul>`:''}${row.files?.length?tpRowFiles(row,true):''}</td>`;
}
// A background asset catalog response must not steal a cell's caret or scroll.
function tpDraftPaint(state) {
    if(!tpCurrent(state))return;
    const active=typeof document==='undefined'?null:document.activeElement;
    const id=state.root.contains?.(active)?active?.id:null;
    const start=active?.selectionStart,end=active?.selectionEnd;
    const region=state.root.querySelector?.('.tp-draft-scroll');
    const scroll=region?{top:region.scrollTop,left:region.scrollLeft}:null;
    tpRender();
    const next=id?$(id):null;
    if(next && !next.disabled){next.focus({preventScroll:true});if(typeof start==='number')next.setSelectionRange?.(start,end);}
    const restored=state.root.querySelector?.('.tp-draft-scroll');
    if(scroll && restored){restored.scrollTop=scroll.top;restored.scrollLeft=scroll.left;}
}
function tpDraftGridHtml(state) {
    const grid=state.grid,issue=tpDraftSchemaIssue(state),disabled=state.busy?' disabled':'';
    const files=new Set(tpFileParams({params:grid.schema}).map(([name])=>name));
    return `<section class="tp-draft-editor" aria-label="Индивидуальные данные"><div class="tp-draft-summary"><strong>${grid.phoneCount} ${declOfNum(grid.phoneCount,['телефон','телефона','телефонов'])} · ${grid.rows.length} ${declOfNum(grid.rows.length,['задание','задания','заданий'])}</strong><span>${esc(S.scenarios.find(s=>s.key===state.scenario)?.name || state.scenario)}</span></div>
      ${state.draftNotice?`<p class="tp-readiness-meta" role="status">${esc(state.draftNotice)}</p>`:''}${grid.repeat>1?'<p class="tp-readiness-meta">Повторы представлены отдельными строками. Сначала проба, затем остальные строки в выбранном порядке.</p>':''}
      ${issue?`<p class="tp-error" role="alert">${esc(issue)}</p><button onclick="tpOpen(TP.scenario)"${disabled}>Начать подготовку заново</button>`:''}
      ${grid.rows.length?`<div id="tpDraftTable" class="tp-draft-scroll" tabindex="0" role="region" aria-label="Редактируемая таблица заданий"><table><caption>Индивидуальные данные для каждого задания</caption><thead><tr><th scope="col">Телефон</th>${grid.columns.map((col,i)=>`<th scope="col"><span>${esc(col.spec.label || col.name)}${col.spec.required?' *':''}</span>${files.has(col.name) && state.assetsSupported===true?`<select aria-label="Источник: ${esc(col.spec.label || col.name)}" onchange="tpDraftColumn(${i},this.value)"${disabled}><option value="param"${col.mode==='param'?' selected':''}>Значение</option><option value="file"${col.mode==='file'?' selected':''}>Файл</option></select>`:''}</th>`).join('')}${grid.accounts?'<th scope="col">ID аккаунта</th>':''}<th scope="col" class="tp-draft-check-heading">Проверка</th></tr></thead><tbody>${grid.rows.map((row,i)=>`<tr><th scope="row"><strong>${esc(row.name)}</strong>${grid.repeat>1?`<small>Повтор ${row.repeat} из ${grid.repeat}</small>`:''}${tpDraftTrialHtml(state,i)}<details><summary>Serial</summary><code>${esc(row.serial)}</code></details></th>${grid.columns.map((col,j)=>tpDraftCellHtml(state,row,i,col,j)).join('')}${grid.accounts?tpDraftCellHtml(state,row,i,null,-1):''}${tpDraftStatusHtml(state,i)}</tr>`).join('')}</tbody></table></div>`:'<p class="tp-note">Телефоны не выбраны. Закройте пакет и выберите нужные телефоны в окне запуска.</p>'}
      <div class="tp-draft-tools"><label><input type="checkbox" onchange="tpDraftAccounts(this.checked)"${grid.accounts?' checked':''}${disabled}> Проверять ID аккаунта в каждой строке</label><button type="button" class="sm" onclick="$('tpCsvFile').click()"${disabled}>Заменить таблицу CSV</button><input id="tpCsvFile" type="file" accept=".csv,text/csv,.tsv" onchange="tpFile(this.files[0])"${disabled} hidden></div>${grid.accounts?'<p class="tp-readiness-meta">ID проверяет существующую привязку, не переключает вход. Оставьте пустым, чтобы использовать текущие аккаунты сценария.</p>':''}
      <p class="tp-readiness-meta">Черновик хранится до обновления этой страницы.</p></section>`;
}
