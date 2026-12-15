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
// Deliberate allowlist: never copy editor contents or account credentials.
function tpDraftAccountTargets(rows) {
    return rows.map(row=>({account_id:String(row.account_id || ''),serial:String(row.serial || ''),platform:String(row.platform || ''),...(row.missing?{missing:true}:{})}));
}
function tpDraftBuild(handoff) {
    const accountTargets=Array.isArray(handoff.accountTargets)?tpDraftAccountTargets(handoff.accountTargets):null;
    const serials=[...new Set(accountTargets?accountTargets.map(row=>row.serial).filter(Boolean):handoff.serials || [])],repeat=Number(handoff.repeat ?? 1);
    const targets=accountTargets || serials.map(serial=>({serial,account_id:''}));
    if(!Number.isInteger(repeat) || repeat<1 || repeat>200)throw Error('Повторов должно быть от 1 до 200.');
    if(targets.length*repeat>200)throw Error(`${targets.length} ${accountTargets?'аккаунтов':declOfNum(targets.length,['телефон','телефона','телефонов'])} × ${repeat} ${declOfNum(repeat,['повтор','повтора','повторов'])} = ${targets.length*repeat} ${declOfNum(targets.length*repeat,['задание','задания','заданий'])}. В запуске не более 200. Уменьшите выбор или число повторов.`);
    const schema=tpDraftCopy(handoff.schema || {}),columns=Object.entries(schema).map(([name,raw])=>{
        const spec=tpDraftSpec(raw);
        if(tpDraftSensitive(name,spec))throw Error(`«${spec.label || name}»: секретные параметры нельзя добавлять в таблицу. Используйте аккаунт сценария.`);
        if((spec.default!=null && typeof spec.default==='object') || ['object','array','dict','list'].includes(spec.type)
            || (spec.options && (!Array.isArray(spec.options) || spec.options.some(v=>v!=null && typeof v==='object'))))
            throw Error(`«${spec.label || name}»: запуск поддерживает только скалярные значения.`);
        const type=spec.type || (typeof spec.default==='boolean'?'bool':typeof spec.default==='number'?'number':'string');
        return {name,spec,type,mode:'param'};
    });
    if(columns.length+(accountTargets?2:1)>64)throw Error('В таблице не более 64 столбцов, включая телефон.');
    const values=Object.fromEntries(columns.map(col=>[col.name,String(handoff.values?.[col.name] ?? col.spec.default ?? '')]));
    const rows=targets.flatMap(target=>Array.from({length:repeat},(_,index)=>({serial:target.serial,name:handoff.devices?.find(d=>d.serial===target.serial)?.name || target.serial || 'Телефон не привязан',
        repeat:index+1,values:{...values},files:Object.create(null),account_id:target.account_id,
        ...(accountTargets?{accountTarget:{...target}}:{})})));
    rows.forEach((row,index)=>{row.draftRowId='row-'+(index+1);});
    return {schema,columns,rows,phoneCount:serials.length,repeat,accounts:!!accountTargets,...(accountTargets?{accountTargets:true}:{})};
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
    const fields=['draftId','scenario','grid','csv','csvFileName','csvFileEdited','sourceOpen','delimiter','mapping','requirements','requirementsOpen','assets','assetsOpen','assetLibraryOpen','rollout_mode','wave_selection','failure_pause','remainder_source','remainderReport'];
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
    return {draftId,scenario:options.handoff.scenario,grid,...tpDraftPayload(grid),...conditions,draftNotice:''};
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
    state.root.innerHTML=`<div class="tp-draft-choice"><p>Есть незавершённая подготовка: <strong>${esc(sc?.name || saved?.scenario || 'запуск')}</strong>${saved?.grid?` · ${saved.grid.rows.length} ${declOfNum(saved.grid.rows.length,['задание','задания','заданий'])}`:''}.</p><p class="tp-readiness-meta">Сохранена ${esc(new Date(saved.savedAt).toLocaleTimeString('ru-RU',{hour:'2-digit',minute:'2-digit'}))}. Черновик хранится до обновления этой страницы.</p><p class="tp-readiness-meta">Новая подготовка заменит этот черновик.</p></div>`;
    $('mActs').innerHTML='<button onclick="tpDraftChoose(false)">Начать заново</button><button class="primary" onclick="tpDraftChoose(true)">Продолжить подготовку</button>';
}
function tpDraftChoose(resume) {
    const choice=TP?.draftChoice;if(!choice || TP.pending || TP.busy)return;
    tpOpen(choice.scenario,{resume:resume===true,fresh:resume!==true,handoff:resume?null:choice.handoff});
}
function tpDraftResumeLink() {
    if(!TP_DRAFT_SAVED)return '';
    const saved=TP_DRAFT_SAVED,scenario=S.scenarios.find(item=>item.key===saved.scenario);
    return `<section class="tp-draft-resume-card" aria-label="Незавершённая подготовка"><div><strong>Есть черновик</strong><p>${esc(scenario?.name || saved.scenario || 'Запуск с разными данными')}</p></div><button type="button" class="tp-draft-resume" onclick="tpOpen(null,{resume:true})" aria-label="Продолжить незавершённую подготовку">Продолжить</button></section>`;
}
function tpDraftSchemaIssue(state) {
    if(!state.grid)return '';
    const sc=S.scenarios.find(s=>s.key===state.scenario);
    if(!sc)return 'Сценарий больше недоступен. Данные сохранены; для нового сценария начните подготовку заново.';
    if(JSON.stringify(sc.params || {})!==JSON.stringify(state.grid.schema))return 'Параметры сценария изменились. Прежние значения сохранены. Для новой схемы начните подготовку заново.';
    return tpDraftAccountIssue(state);
}
function tpDraftAccountIssue(state) {
    const grid=state.grid;if(!grid?.accountTargets)return '';
    if(!grid.rows.length)return 'Все строки исключены. Выберите аккаунты заново.';
    if(!grid.accounts || grid.rows.some(row=>row.account_id!==row.accountTarget?.account_id || row.serial!==row.accountTarget?.serial))
        return 'Выбранные ID аккаунтов или привязки изменены. Начните подготовку из аккаунтов заново.';
    const platforms=[...new Set(grid.rows.map(row=>row.accountTarget.platform).filter(Boolean))];
    const sc=S.scenarios.find(s=>s.key===state.scenario),required=sc?.needs_accounts || [];
    if(platforms.length!==1 || required.length!==1 || required[0]!==platforms[0])
        return 'Для выбранных аккаунтов нужна одна платформа и сценарий с той же единственной платформой. Исключите несовместимые строки или начните подготовку с другим сценарием. Окончательную проверку выполняет сервер.';
    if(typeof ACC!=='undefined' && ACC.loaded) {
        if(ACC.bulkBusy || ACC.saving.size || ACC.binding.size)return 'Дождитесь сохранения аккаунтов и привязок, затем проверьте таблицу заново.';
        for(const row of grid.rows) {
            if(ACC.drafts.has(row.account_id))return 'У выбранного аккаунта есть несохранённые изменения. Сохраните или отмените их перед проверкой.';
            const item=ACC.items.find(a=>a.id===row.account_id);
            if(!item || (item.serial || '')!==row.serial || item.platform!==row.accountTarget.platform)
                return 'Аккаунт или его сохранённая привязка изменились. Исходные строки сохранены. Исключите их или начните подготовку из аккаунтов заново.';
        }
    }
    return '';
}
function tpDraftExcludeAccount(index) {
    const state=TP;if(!state?.grid?.accountTargets || state.busy || state.pending || !tpCurrent(state))return;
    if(!state.grid.rows[index])return;
    state.grid.rows.splice(index,1);
    state.grid.phoneCount=new Set(state.grid.rows.map(row=>row.serial).filter(Boolean)).size;
    tpDraftSync(state);tpChange('csv',state.csv);
}
function tpDraftAccountNote(row) {
    if(!row.accountTarget)return '';
    if(row.accountTarget.missing)return 'Аккаунт недоступен. Обновите список аккаунтов или исключите строку.';
    if(!row.serial)return 'Телефон не привязан. Назначьте привязку в аккаунтах и начните подготовку заново или исключите строку.';
    const device=S.devices?.find(d=>d.serial===row.serial);
    return !device?'Телефон недоступен. Строка сохранена для проверки.':!device.online?'Телефон не в сети. Строка сохранена для проверки.':'';
}
function tpDraftSync(state) {
    if(state.grid)Object.assign(state,tpDraftPayload(state.grid));
}
function tpDraftCell(rowIndex,columnIndex,value) {
    const state=TP;if(!state?.grid || state.busy || state.pending || !tpCurrent(state))return;
    const row=state.grid.rows[rowIndex],col=state.grid.columns[columnIndex];if(!row)return;
    if(state.grid.remainder && (columnIndex===-1 || col?.mode==='file'))return;
    if(columnIndex===-1 && state.grid.accountTargets)return;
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
    if(state?.grid?.remainder)return;
    if(!col || state.busy || state.pending || !tpCurrent(state) || !['param','file'].includes(mode))return;
    if(mode==='file' && (state.assetsSupported!==true || !tpFileParams({params:state.grid.schema}).some(([name])=>name===col.name)))return;
    col.mode=mode;tpDraftSync(state);tpChange('csv',state.csv);
}
function tpDraftAccounts(value) {
    if(TP?.grid?.accountTargets || TP?.grid?.remainder)return;
    if(!TP?.grid || TP.busy || TP.pending || !tpCurrent(TP))return;
    if(value && TP.grid.columns.length+2>64){TP.error='С аккаунтом получится больше 64 столбцов.';tpRender();return;}
    TP.grid.accounts=value===true;tpDraftSync(TP);tpChange('csv',TP.csv);
}
// Account names are display-only; serialized rows keep their accepted IDs and bindings.
function tpDraftAccountLabel(row) {
    const item=typeof ACC!=='undefined'?ACC.items?.find(account=>account.id===row.account_id):null;
    return String(item?.login || row.account_id);
}
function tpDraftRowLabel(row) {
    return row.accountTarget?`${tpDraftAccountLabel(row)} (${row.account_id}) · ${row.name}`:row.name;
}
function tpDraftCellHtml(state,row,index,col,columnIndex,proposal=null) {
    const file=col?.mode==='file',value=columnIndex===-1?row.account_id:file?row.files[col.name] || '':row.values[col.name];
    const label=columnIndex===-1?'ID аккаунта':col.spec.label || col.name;
    const target=columnIndex===-1?'account_id':col.mode+':'+col.name;
    const messages=((state.preview || state.remainderValidation)?.rows?.[index]?.errors || []).filter(e=>e.column===target || e.column===Object.keys(state.mapping).find(k=>state.mapping[k]===target)).map(e=>e.message || e);
    const errorId=`tpCellError-${index}-${columnIndex}`,disabled=state.busy?' disabled':'';
    const attrs=`id="tpDraftCell-${index}-${columnIndex}" aria-label="${esc(tpDraftRowLabel(row))} · ${row.repeat} · ${esc(label)}" aria-describedby="${errorId}" aria-invalid="${messages.length>0}"${disabled}`;
    const call=`tpDraftCell(${index},${columnIndex},this.value)`;
    let input;
    if(state.grid.remainder && (file || columnIndex===-1)){
        const accountLabel=columnIndex===-1?tpDraftAccountLabel(row):'';
        input=columnIndex===-1 && value?`<span class="tp-draft-fixed">${esc(accountLabel!==value?accountLabel:'Аккаунт выбран')}</span><details><summary>ID аккаунта</summary><code>${esc(value)}</code></details>`:`<span class="tp-draft-fixed">${esc(value || 'Не задано')}</span>`;
    } else if(file){
        const assets=state.assets || [],missing=value && !assets.some(a=>a.name===value);
        input=`<select ${attrs} onchange="${call}"><option value="">Выберите файл</option>${missing?`<option value="${esc(value)}" selected>${esc(value)} · не выбран</option>`:''}${assets.map(a=>`<option value="${esc(a.name)}"${a.name===value?' selected':''}>${esc(a.name)}</option>`).join('')}</select>`;
    } else if(col?.spec.options?.length || ['bool','boolean'].includes(col?.type)){
        const options=col.spec.options?.length?col.spec.options:[true,false],hasValue=options.some(v=>String(v)===value);
        input=`<select ${attrs} onchange="${call}"><option value=""${value===''?' selected':''}>Не задано</option>${value!=='' && !hasValue?`<option value="${esc(value)}" selected>${esc(value)} · проверить</option>`:''}${options.map(v=>`<option value="${esc(String(v))}"${String(v)===value?' selected':''}>${v===true?'Да':v===false?'Нет':esc(String(v))}</option>`).join('')}</select>`;
    } else if(col && (['text','textarea'].includes(col.type) || String(value).includes('\n'))){
        input=`<textarea rows="2" ${attrs} oninput="${call}">${esc(value)}</textarea>`;
    } else input=`<input type="text" ${attrs}${columnIndex===-1 && state.grid.accountTargets?' readonly':''}${['number','int','integer','float'].includes(col?.type)?' inputmode="decimal"':''} value="${esc(value)}" oninput="${call}" autocomplete="off">`;
    const error=`<small id="${errorId}" class="tp-error tp-draft-cell-error"${messages.length?'':' hidden'}>${esc(messages.join(' · '))}</small>`;
    if(columnIndex===-1 && state.grid.accountTargets)return `<th scope="row" class="tp-draft-account"><strong>${esc(tpDraftAccountLabel(row))}</strong>${state.grid.repeat>1?`<small>Повтор ${row.repeat} из ${state.grid.repeat}</small>`:''}${tpDraftTrialHtml(state,index)}<details><summary>Подробнее</summary><span class="tp-draft-id-label">ID аккаунта</span>${input}<span class="tp-draft-id-label">ID телефона</span><code>${esc(row.serial || 'Не привязан')}</code><button type="button" class="sm ghost" onclick="tpDraftExcludeAccount(${index})" aria-label="Исключить ${esc(tpDraftRowLabel(row))}, повтор ${row.repeat}"${disabled}>Исключить строку</button></details>${error}</th>`;
    return `<td role="cell">${state.grid.remainder || state.grid.accountTargets?`<span class="tp-draft-field-label" aria-hidden="true">${esc(label)}${col?.spec.required?' *':''}</span>`:''}${input}${tpDraftAssignmentCellHtml(state,row,col,proposal)}${error}</td>`;
}
function tpDraftTrialHtml(state,index) {
    const row=state.preview?.rows?.[index];if(!row)return '';
    return `<label class="tp-draft-trial"><input id="tpDraftTrial-${index}" type="radio" name="tpTrial" value="${esc(row.row_id)}" aria-label="Проба: ${esc(tpDraftRowLabel(state.grid.rows[index]))}, повтор ${state.grid.rows[index].repeat}"${state.trial===row.row_id?' checked':''}${state.busy || !state.preview.valid || row.errors?.length?' disabled':''} onchange="tpTrial(this.value)"><span>Проба</span></label>`;
}
function tpDraftStatusHtml(state,index) {
    const row=(state.preview || state.remainderValidation)?.rows?.[index];
    if(!row)return '<td role="cell" class="tp-draft-status"><span class="tp-draft-field-label" aria-hidden="true">Проверка</span><span class="tp-readiness-meta">Не проверено</span></td>';
    // Field errors stay next to the input. All other errors (including serial,
    // bindings without an account column, and unnamed errors) stay in this row.
    const targets=new Set(state.grid.columns.map(col=>col.mode+':'+col.name));
    if(state.grid.accounts && (!state.grid.remainder || state.grid.rows.some(row=>row.account_id)))targets.add('account_id');
    const errors=row.errors || [],general=errors.filter(error=>!targets.has(state.mapping?.[error.column] || error.column));
    const warnings=row.warnings || [];
    return `<td role="cell" class="tp-draft-status"><span class="tp-draft-field-label" aria-hidden="true">Проверка</span>${general.length?`<ul class="tp-error">${general.map(error=>`<li>${esc(tpErrorText([error]))}</li>`).join('')}</ul>`:''}${errors.length>general.length?'<p class="tp-error">Проверьте отмеченные поля.</p>':''}${!errors.length && !warnings.length?'<p class="tp-readiness-meta">Данные корректны</p>':''}${warnings.length?`<ul class="tp-draft-warnings">${warnings.map(warning=>`<li>${esc(typeof warning==='string'?warning:warning.message || tpErrorText([warning]))}</li>`).join('')}</ul>`:''}${row.files?.length?tpRowFiles(row,true):''}</td>`;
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
// A proposal belongs to this exact dialog/grid generation, never to a future selection.
let TP_DRAFT_ASSIGNMENT_SEQUENCE=0;
function tpDraftAssignmentEmpty(row,name) {
    return !Object.hasOwn(row.files || {},name) || row.files[name]==='';
}
function tpDraftAssignmentAllowed(state,columnName) {
    return !!state && typeof TP!=='undefined' && TP===state && tpCurrent(state) && !!state.grid
        && !state.grid.remainder && !state.package && !state.draftAccepted && !state.draftChoice && !state.busy && !state.pending
        && !state.assetLoading && !state.uploadProgress && !state.csvReading && state.assetsSupported===true
        && !tpDraftSchemaIssue(state) && state.grid.columns.some(col=>col.name===columnName && col.mode==='file')
        && tpFileParams({params:state.grid.schema}).some(([name])=>name===columnName);
}
function tpDraftAssignmentAsset(asset) {
    return {id:asset.id,name:asset.name,size:asset.size,sha256:asset.sha256};
}
function tpDraftAssignmentKey(state) {
    const assets=(state.assets || []).map(tpDraftAssignmentAsset).sort((a,b)=>a.id<b.id?-1:a.id>b.id?1:0);
    return JSON.stringify([state.scenario,state.draftId,state.grid.schema,state.grid.columns,state.grid.rows,state.grid.accounts,assets]);
}
function tpDraftAssignmentBuild(state,columnName) {
    if(!tpDraftAssignmentAllowed(state,columnName))throw Error('Таблица или файлы изменились. Сформируйте назначение заново.');
    const ids=state.grid.rows.map(row=>row.draftRowId);
    if(ids.some(id=>typeof id!=='string' || !id) || new Set(ids).size!==ids.length)throw Error('Строки таблицы изменились. Начните подготовку заново.');
    const rows=state.grid.rows.filter(row=>tpDraftAssignmentEmpty(row,columnName));
    const assets=(state.assets || []).map(tpDraftAssignmentAsset).sort((a,b)=>a.name<b.name?-1:a.name>b.name?1:0);
    if(!rows.length)throw Error('В этом столбце нет пустых строк.');
    if(assets.some(a=>!tpAssetValid(a) || !a.id) || new Set(assets.map(a=>a.id)).size!==assets.length || new Set(assets.map(a=>a.name)).size!==assets.length)
        throw Error('Выберите файлы с уникальными именами и идентификаторами. Назначения не изменены.');
    if(!assets.length || (assets.length!==1 && assets.length!==rows.length))
        throw Error(`Выбрано ${assets.length} файлов, пустых строк — ${rows.length}. Оставьте один общий файл или ровно ${rows.length} ${declOfNum(rows.length,['файл','файла','файлов'])}. Назначения не изменены.`);
    const pairs=Object.freeze(rows.map((row,i)=>Object.freeze({draftRowId:row.draftRowId,columnName,asset:Object.freeze({...assets[assets.length===1?0:i]})})));
    const proposal=Object.freeze({token:'assignment-'+(++TP_DRAFT_ASSIGNMENT_SEQUENCE),owner:state,gridOwner:state.grid,draftId:state.draftId,
        seq:state.seq,key:tpDraftAssignmentKey(state),columnName,pairs,assetCount:assets.length});
    return proposal;
}
function tpDraftAssignmentCurrent(state,token) {
    const proposal=state?.assetAssignment;
    if(!proposal || proposal.token!==token || proposal.owner!==state || proposal.gridOwner!==state.grid || proposal.draftId!==state.draftId
        || proposal.seq!==state.seq || !tpDraftAssignmentAllowed(state,proposal.columnName) || proposal.key!==tpDraftAssignmentKey(state))return false;
    const ids=new Set(state.grid.rows.map(row=>row.draftRowId));
    if(ids.size!==state.grid.rows.length)return false;
    // Missing catalog entries do not prove deletion; changed known metadata does revoke consent.
    if((state.assets || []).some(asset=>(state.assetCatalog || []).some(item=>item.id===asset.id
        && JSON.stringify(tpDraftAssignmentAsset(item))!==JSON.stringify(tpDraftAssignmentAsset(asset)))))return false;
    return proposal.pairs.every(pair=>ids.has(pair.draftRowId)
        && tpDraftAssignmentEmpty(state.grid.rows.find(row=>row.draftRowId===pair.draftRowId),pair.columnName));
}
function tpDraftAssignmentClear(state) {
    if(!state)return;
    state.assetAssignment=null;
    for(const node of state.root?.querySelectorAll?.('.tp-draft-assignment, .tp-draft-assignment-cell') || [])node.hidden=true;
}
function tpDraftAssignmentStart(columnName) {
    const state=TP;if(!state || !tpCurrent(state))return;
    tpDraftAssignmentClear(state);
    try {
        if(!tpDraftAssignmentAllowed(state,columnName))throw Error('Таблица или файлы изменились. Сформируйте назначение заново.');
        // Old in-memory drafts predate local IDs. Assign once before the immutable snapshot.
        if(state.grid.rows.every(row=>row.draftRowId===undefined))state.grid.rows.forEach((row,i)=>{row.draftRowId='row-'+(i+1);});
        state.assetAssignment=tpDraftAssignmentBuild(state,columnName);state.error='';state.draftNotice='';
        if(!tpDraftAssignmentCurrent(state,state.assetAssignment.token))throw Error('Таблица или файлы изменились. Сформируйте назначение заново.');
    } catch(error){tpDraftAssignmentClear(state);state.error=error.message;}
    tpDraftPaint(state);
}
function tpDraftAssignmentApply(token) {
    const state=TP;if(!state)return;
    if(!tpDraftAssignmentCurrent(state,token)){
        tpDraftAssignmentClear(state);state.error='Таблица или файлы изменились. Сформируйте назначение заново.';tpDraftPaint(state);return;
    }
    const proposal=state.assetAssignment,pairs=new Map(proposal.pairs.map(pair=>[pair.draftRowId,pair]));
    const rows=state.grid.rows.map(row=>{
        const pair=pairs.get(row.draftRowId);
        return pair?{...row,files:{...row.files,[pair.columnName]:pair.asset.name}}:row;
    });
    state.grid.rows=rows;tpDraftAssignmentClear(state);tpDraftSync(state);
    tpChange('csv',state.csv,false);
    state.draftNotice=`Файлы назначены: ${pairs.size} ${declOfNum(pairs.size,['строка','строки','строк'])}. Проверьте таблицу.`;
    tpDraftPaint(state);$('tpDraftTable')?.focus({preventScroll:true});
}
function tpDraftAssignmentCancel(token) {
    const state=TP;if(!state || !tpCurrent(state) || state.assetAssignment?.token!==token)return;
    const index=state.grid.columns.findIndex(col=>col.name===state.assetAssignment.columnName);
    tpDraftAssignmentClear(state);tpDraftPaint(state);
    ($('tpDraftAssignmentStart-'+index) || $('tpDraftTable'))?.focus({preventScroll:true});
}
function tpDraftAssignmentHtml(state,proposal) {
    if(!proposal)return '';
    const label=state.grid.columns.find(col=>col.name===proposal.columnName)?.spec.label || proposal.columnName,n=proposal.pairs.length;
    const target=`${n} ${declOfNum(n,['пустую строку','пустые строки','пустых строк'])}`;
    const summary=proposal.assetCount===1?`«${proposal.pairs[0].asset.name}» → ${target} · «${label}». Заполненные ячейки сохранятся.`:
        `${proposal.assetCount} выбранных файлов → ${target} · «${label}». Файлы — по точному имени; строки — сверху вниз.`;
    return `<div class="tp-draft-assignment"><p role="status">${esc(summary)}</p><div><button id="tpDraftAssignmentApply" type="button" class="primary" data-assignment-token="${proposal.token}" onclick="tpDraftAssignmentApply(this.dataset.assignmentToken)">Применить к ${n} ${n%10===1 && n%100!==11?'строке':'строкам'}</button><button type="button" data-assignment-token="${proposal.token}" onclick="tpDraftAssignmentCancel(this.dataset.assignmentToken)">Отмена</button></div></div>`;
}
function tpDraftAssignmentCellHtml(state,row,col,proposal) {
    const pair=proposal?.pairs.find(pair=>pair.draftRowId===row.draftRowId && pair.columnName===col?.name);
    return pair?`<small class="tp-draft-assignment-cell">Будет назначен: ${esc(pair.asset.name)}</small>`:'';
}
function tpDraftAssignmentButtonHtml(state,col,index) {
    if(col.mode!=='file' || state.assetsSupported!==true || !state.assets?.length || !state.grid.rows.some(row=>tpDraftAssignmentEmpty(row,col.name)))return '';
    return `<button id="tpDraftAssignmentStart-${index}" type="button" class="sm tp-draft-assignment-start" data-column="${esc(col.name)}" onclick="tpDraftAssignmentStart(this.dataset.column)" aria-label="Заполнить пустые: ${esc(col.spec.label || col.name)}"${tpDraftAssignmentAllowed(state,col.name)?'':' disabled'}>Заполнить пустые</button>`;
}

function tpDraftGridHtml(state) {
    const grid=state.grid,issue=tpDraftSchemaIssue(state),disabled=state.busy?' disabled':'';
    const files=new Set(tpFileParams({params:grid.schema}).map(([name])=>name));
    const proposal=state.assetAssignment && tpDraftAssignmentCurrent(state,state.assetAssignment.token)?state.assetAssignment:null;
    const accountFirst=grid.accountTargets===true,showAccounts=grid.accounts && (!grid.remainder || grid.rows.some(row=>row.account_id));
    const cards=grid.remainder || accountFirst;
    const phoneCell=(row,index)=>{
        const tag=accountFirst?'td':'th',attrs=accountFirst?' class="tp-draft-phone"':` scope="row"${grid.remainder?' role="rowheader"':''}`;
        return `<${tag}${attrs}>${accountFirst?'<span class="tp-draft-field-label" aria-hidden="true">Телефон</span>':''}<strong>${esc(row.name)}</strong>${!accountFirst && grid.repeat>1?`<small>Повтор ${row.repeat} из ${grid.repeat}</small>`:''}${row.accountTarget?`<small class="tp-readiness-meta">${esc(tpDraftAccountNote(row))}</small>`:''}${accountFirst?'':`${tpDraftTrialHtml(state,index)}<details><summary>Идентификатор телефона</summary><code>${esc(row.serial)}</code></details>`}</${tag}>`;
    };
    return `<section class="tp-draft-editor" aria-label="Индивидуальные данные"><div class="tp-draft-summary"><strong>${esc(S.scenarios.find(s=>s.key===state.scenario)?.name || state.scenario)}</strong>${grid.remainder?'':`<span>${grid.phoneCount} ${declOfNum(grid.phoneCount,['телефон','телефона','телефонов'])} · ${grid.rows.length} ${declOfNum(grid.rows.length,['задание','задания','заданий'])}</span>`}</div>
      ${grid.remainder?'':`<p class="tp-note-text">${grid.columns.length?'Измените данные в нужных строках.':'У этого сценария нет индивидуальных параметров.'} Сначала запустим одну строку для проверки, затем остальные.</p>`}
      ${state.draftNotice?`<p class="tp-readiness-meta" role="status">${esc(state.draftNotice)}</p>`:''}${grid.repeat>1?'<p class="tp-readiness-meta">Каждый повтор — отдельная строка.</p>':''}
      ${issue?`<p class="tp-error" role="alert">${esc(issue)}</p>${grid.remainder?`<button onclick="tpShow(TP.remainder_source.package_id)"${disabled}>Подготовить заново из результата</button>`:accountFirst?`<button onclick="closeModal()"${disabled}>Закрыть и исправить выбор</button>`:`<button onclick="openRunDialog({scenario:TP.scenario})"${disabled}>Выбрать сценарий заново</button>`}`:''}
      ${tpDraftAssignmentHtml(state,proposal)}
      ${grid.rows.length?`<div id="tpDraftTable" class="tp-draft-scroll${grid.remainder?' tp-draft-remainder':accountFirst?' tp-draft-account-rows':''}" tabindex="0" role="region" aria-label="Редактируемая таблица заданий"><table${cards?' role="table"':''}><caption>Индивидуальные данные для каждого задания</caption><thead role="rowgroup"><tr role="row">${accountFirst?'<th role="columnheader" scope="col">Аккаунт</th>':''}<th role="columnheader" scope="col">Телефон</th>${grid.columns.map((col,i)=>`<th role="columnheader" scope="col"><span>${esc(col.spec.label || col.name)}${col.spec.required?' *':''}</span>${!grid.remainder && files.has(col.name) && state.assetsSupported===true?`<select aria-label="Источник: ${esc(col.spec.label || col.name)}" onchange="tpDraftColumn(${i},this.value)"${disabled}><option value="param"${col.mode==='param'?' selected':''}>Значение</option><option value="file"${col.mode==='file'?' selected':''}>Файл</option></select>${tpDraftAssignmentButtonHtml(state,col,i)}`:''}</th>`).join('')}${showAccounts && !accountFirst?`<th role="columnheader" scope="col">${grid.remainder?'Аккаунт':'ID аккаунта'}</th>`:''}<th role="columnheader" scope="col" class="tp-draft-check-heading">Проверка</th></tr></thead><tbody role="rowgroup">${grid.rows.map((row,i)=>`<tr${cards?' role="row"':''}>${accountFirst?tpDraftCellHtml(state,row,i,null,-1):''}${phoneCell(row,i)}${grid.columns.map((col,j)=>tpDraftCellHtml(state,row,i,col,j,proposal)).join('')}${showAccounts && !accountFirst?tpDraftCellHtml(state,row,i,null,-1):''}${tpDraftStatusHtml(state,i)}</tr>`).join('')}</tbody></table></div>`:!accountFirst?'<p class="tp-note" role="status">Телефоны не выбраны. Вернитесь в окно запуска и выберите нужные телефоны.</p>':''}
      ${grid.remainder?'<p class="tp-readiness-meta">Меняйте только параметры. Телефоны, аккаунты и файлы сохранены из исходного запуска.</p>':accountFirst?'<p class="tp-readiness-meta">Проверяем текущую привязку аккаунта к телефону. Вход в приложении не переключаем. Для другого состава выберите аккаунты заново.</p>':`<details class="tp-draft-options"><summary>Дополнительно</summary><div class="tp-draft-tools"><label><input type="checkbox" onchange="tpDraftAccounts(this.checked)"${grid.accounts?' checked':''}${disabled}> Проверять ID аккаунта в каждой строке</label><button type="button" class="sm" onclick="$('tpCsvFile').click()"${disabled}>Импортировать CSV вместо таблицы</button><input id="tpCsvFile" type="file" accept=".csv,text/csv,.tsv" aria-label="Импортировать CSV вместо таблицы" onchange="tpFile(this.files[0])"${disabled} hidden></div>${grid.accounts?'<p class="tp-readiness-meta">ID проверяет существующую привязку, не переключает вход. Оставьте пустым, чтобы использовать текущие аккаунты сценария.</p>':''}</details>`}
      <p class="tp-readiness-meta">Черновик хранится до обновления этой страницы.</p></section>`;
}

// Receiver order and attachments belong to the source; only scalar inputs are editable.
function tpDraftRemainderBuild(draft,scenario) {
    const schema=tpDraftCopy(scenario.params || {}),original=draft.rows;
    if(!Array.isArray(original) || !original.length)throw Error('Нет заданий без попыток.');
    const grid=tpDraftBuild({schema,serials:[],repeat:1}),csvRows=tpDraftRemainderCsv(draft.csv,draft.delimiter);
    const headers=csvRows.shift();
    if(csvRows.length!==original.length)throw Error('Исходная таблица изменилась. Подготовьте оставшиеся задания заново.');
    const fileNames=new Set(original.flatMap(row=>(row.files || []).map(file=>file.parameter)));
    const names=[...new Set([...grid.columns.map(col=>col.name),...original.flatMap(row=>[...Object.keys(row.params || {}),...(row.files || []).map(file=>file.parameter)])])];
    grid.columns=names.map(name=>{
        const col=grid.columns.find(item=>item.name===name) || {name,spec:{label:name},type:'string'};
        if(tpDraftSensitive(name,col.spec))throw Error('В исходных данных есть закрытый параметр. Подготовка недоступна.');
        return {...col,mode:fileNames.has(name)?'file':'param'};
    });
    grid.rows=original.map((row,index)=>({draftRowId:row.source_row_id,source_row_id:row.source_row_id,
        serial:row.serial,account_id:row.account_id,name:S.devices?.find(device=>device.serial===row.serial)?.name || row.serial,
        repeat:1,values:Object.fromEntries(grid.columns.map(col=>{
            const value=Object.hasOwn(row.params || {},col.name)?row.params[col.name]:col.spec.default;
            if(value!==null && typeof value==='object')throw Error('Параметры должны быть простыми значениями. Исправьте схему сценария.');
            const sourceColumn=headers.findIndex(header=>(draft.mapping?.[header] || header)==='param:'+col.name);
            return [col.name,sourceColumn>=0?csvRows[index][sourceColumn]:String(value ?? '')];
        })),files:Object.fromEntries((row.files || []).map(file=>[file.parameter,file.name]))}));
    grid.accounts=true;grid.remainder=true;grid.phoneCount=new Set(grid.rows.map(row=>row.serial)).size;
    return grid;
}

// Read server-produced CSV without passing original numeric cells through JS Number.
function tpDraftRemainderCsv(csv,delimiter=',') {
    if(typeof csv!=='string' || typeof delimiter!=='string' || delimiter.length!==1)throw Error('Не удалось прочитать исходную таблицу.');
    const rows=[];let row=[],cell='',quoted=false;
    for(let i=0;i<csv.length;i++){
        const char=csv[i];
        if(char==='"'){
            if(quoted && csv[i+1]==='"'){cell+='"';i++;}
            else quoted=!quoted;
        }else if(!quoted && char===delimiter){row.push(cell);cell='';}
        else if(!quoted && (char==='\n' || char==='\r')){
            if(char==='\r' && csv[i+1]==='\n')i++;
            row.push(cell);rows.push(row);row=[];cell='';
        }else cell+=char;
    }
    if(quoted)throw Error('Не удалось прочитать исходную таблицу.');
    if(cell || row.length){row.push(cell);rows.push(row);}
    if(!rows.length || rows.some(row=>row.length!==rows[0].length))throw Error('Не удалось прочитать исходную таблицу.');
    return rows;
}
