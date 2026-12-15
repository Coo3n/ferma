'use strict';
/* One accepted table owns its commands. Never retry an uncertain HTTP response
   with a fresh command ID; never infer external success from runner status. */
const TP_PENDING_KEY = 'farm.task-package.pending.v1';
const TP_READINESS_TTL_MS = 30000;
let TP = window.TP = null;
function tpPendingRead() {
    try {
        const item=JSON.parse(sessionStorage.getItem(TP_PENDING_KEY) || 'null');
        if(item?.action==='series-continue' && (!tpSeriesPendingValid(item)
            || typeof item.payload?.command_id!=='string' || !/^[A-Za-z0-9_-]{1,128}$/.test(item.payload.command_id)
            || !/^[a-f0-9]{32}$/.test(item.package_id)))return {...item,invalid:true};
        return item && ['accept','start','retry-failed','cancel','reconcile','series-continue'].includes(item.action)
            && typeof item.payload?.command_id==='string' && item.payload.command_id.length<=128
            && (item.action==='accept' || /^[a-f0-9]{32}$/.test(item.package_id))
            && (item.action!=='series-continue' || tpSeriesPendingValid(item)) ? item : null;
    } catch (_) { return null; }
}
function tpPendingSave(item) {
    sessionStorage.setItem(TP_PENDING_KEY,JSON.stringify(item));
    if(sessionStorage.getItem(TP_PENDING_KEY)!==JSON.stringify(item))throw Error('Браузер не сохранил идентификатор команды. Запуск не отправлен.');
}
function tpPendingClear(item) {
    if(tpPendingRead()?.payload.command_id===item.payload.command_id)sessionStorage.removeItem(TP_PENDING_KEY);
}
function tpCurrent(state) {
    return !!state.root && TP === state && $('tpRoot') === state.root && $('modal').classList.contains('on');
}
function tpOpen(scenario,options={}) {
    tpAutoStop(TP);
    const pending=tpPendingRead();
    const prepared=typeof tpDraftPrepare==='function'?tpDraftPrepare(TP,scenario,options,pending):{};
    const key = scenario || S.scenarios[0]?.key || '';
    TP = window.TP = {scenario:key,csv:'',csvFileName:'',csvFileEdited:false,csvReading:'',sourceOpen:true,delimiter:',',mapping:{},preview:null,trial:'',rollout_mode:'all',wave_selection:'csv',wavePlan:null,failure_pause:false,
        package:null,resultFilter:'all',error:'',busy:false,seq:0,commands:{},readiness:null,root:null,pending,grid:null,view:pending?'create':options.entry || 'create',
        requirements:{min_api:'',emulator_policy:'unspecified',apps:[]},requirementsOpen:false,
        assets:[],assetCatalog:[],assetsSupported:null,assetLoading:false,assetError:'',uploadProgress:'',assetLibraryOpen:false,assetsOpen:false,...prepared};
    $('mTitle').textContent = TP.pending?'Восстановление запуска':'Запуск с разными данными';
    $('mBody').innerHTML = '<div id="tpRoot" class="tp"></div>';
    TP.root = $('tpRoot');
    modalSheet('wide'); openModal(); tpRender();
    if(!TP.pending && !TP.draftChoice)tpLoadAssets(TP);
}
// One visible dialog owns observation. Diagnostic requests never dispatch work.
function tpAutoVisible(state) {
    return tpCurrent(state) && (typeof document==='undefined' || !document.hidden)
        && (!state.auto || state.auto.view===S.view);
}
function tpAutoPause(state) {
    const auto=state?.auto;if(!auto)return;
    if(auto.timer!=null)clearTimeout(auto.timer);
    auto.timer=null;auto.generation++;auto.controller?.abort();
    if(auto.checking){state.seq++;state.busy=false;state.readiness=null;auto.checking=false;}
}
function tpAutoStop(state) {
    if(state)state.cancelIntent=null;
    const auto=state?.auto;if(!auto)return;
    tpAutoPause(state);auto.stopped=true;auto.observer?.disconnect();
    document.removeEventListener('visibilitychange',auto.visibility);
    window.removeEventListener('pagehide',auto.leave);
    window.removeEventListener('hashchange',auto.leave);
    window.removeEventListener('popstate',auto.leave);
}
function tpAutoScope(state) {
    if(state.cancelIntent)return null;
    const pkg=state.package,rows=pkg?.rows || [];
    if(!pkg?.can_start || pkg.cancelled || tpSeriesScopes(state).length || pkg.snapshot_available===false
        || !rows.some(r=>r.attempts?.length)
        || rows.some(r=>r.status!=='pending' && (r.status!=='passed' || r.attempts?.at(-1)?.clean_trial!==true)))return null;
    return tpReadinessScope(state,'start');
}
// Background reads preserve the view at response time, not the view that was
// focused when the request began. Keys follow rows/commands, never list indices.
function tpViewKey(element,root) {
    const parts=[];
    for(let node=element;node && node!==root;node=node.parentElement){
        const tag=node.tagName?.toLowerCase();
        const attr=['id','data-tp-key','data-job','data-row','data-tp-launch','onclick','href']
            .find(name=>node.getAttribute?.(name)!=null);
        if(attr){parts.push([tag,attr,node.getAttribute(attr)]);if(attr==='id')break;}
        else if(tag==='details')parts.push([tag,node.className]);
        else if(node===element && tag==='summary')parts.push([tag]);
        else if(node.matches?.('.tp-table, .tp-draft-scroll'))parts.push(['table-scroll']);
    }
    return parts.length?JSON.stringify(parts.reverse()):null;
}
function tpAutoRender(state,visibleOnly=true) {
    const current=()=>visibleOnly?tpAutoVisible(state):tpCurrent(state);
    if(!current())return;
    const root=state.root,acts=$('mActs'),body=$('mBody'),active=document.activeElement;
    const owner=[root,acts].find(node=>node?.contains?.(active));
    const focus=owner?tpViewKey(active,owner):null;
    const details=new Map([...(root.querySelectorAll?.('details') || [])].map(node=>[tpViewKey(node,root),node.open]));
    const scroll=[body,root,...(root.querySelectorAll?.('.tp-table, .tp-draft-scroll') || [])].filter(Boolean)
        .map(node=>({node,key:node===root || node===body?null:tpViewKey(node,root),top:node.scrollTop,left:node.scrollLeft}));
    tpRender();
    if(!current() || state.root!==root || $('mActs')!==acts)return;
    for(const node of root.querySelectorAll?.('details') || []){
        const key=tpViewKey(node,root);if(details.has(key))node.open=details.get(key);
    }
    // A render can trigger another UI handler. Never move focus away from it.
    if(focus && (document.activeElement===document.body || document.activeElement===active)){
        const target=[...(owner.querySelectorAll?.('button, input, select, textarea, a, summary, [tabindex]') || [])]
            .find(node=>tpViewKey(node,owner)===focus);
        if(target && !target.disabled && !target.closest?.('[hidden]'))target.focus({preventScroll:true});
        else if(['tpCancelKeep','tpCancelConfirm'].includes(active?.id))$('tpPackageSummary')?.focus({preventScroll:true});
    }
    for(const item of scroll){
        const node=item.key?[...(root.querySelectorAll?.('.tp-table, .tp-draft-scroll') || [])].find(node=>tpViewKey(node,root)===item.key):item.node;
        if(node){node.scrollTop=item.top;node.scrollLeft=item.left;}
    }
}
function tpAutoSync(state) {
    if(typeof document==='undefined' || typeof setTimeout!=='function' || !state.package)return;
    let auto=state.auto;
    if(!auto){
        auto=state.auto={timer:null,generation:0,attempted:new Set(),error:'',fetching:false,checking:false,
            deadline:Date.now()+15*60*1000,view:S.view,stopped:false};
        auto.leave=()=>tpAutoStop(state);
        auto.visibility=()=>{if(document.hidden)tpAutoPause(state);else if(!auto.stopped && tpCurrent(state))tpAutoRender(state);};
        document.addEventListener('visibilitychange',auto.visibility);
        window.addEventListener('pagehide',auto.leave);
        window.addEventListener('hashchange',auto.leave);
        window.addEventListener('popstate',auto.leave);
        if(typeof MutationObserver!=='undefined'){
            auto.observer=new MutationObserver(()=>{if(!tpCurrent(state) || auto.view!==S.view)tpAutoStop(state);});
            auto.observer.observe($('modal'),{attributes:true,attributeFilter:['class']});
            auto.observer.observe($('mBody'),{childList:true});
            const view=$('view-'+auto.view);if(view)auto.observer.observe(view,{attributes:true,attributeFilter:['class']});
        }
    }
    if(auto.stopped || !tpAutoVisible(state)){tpAutoPause(state);return;}
    if(state.busy || state.pending || auto.error || auto.fetching || auto.timer!=null)return;
    const scope=tpAutoScope(state),active=state.package.rows?.some(r=>['queued','preparing','running','executing','cancelling','held','parked'].includes(r.status));
    if(scope && tpReadinessFor(state,'start'))auto.attempted.add(scope.key);
    const prepare=scope && !auto.attempted.has(scope.key);
    if(!prepare && !active)return;
    auto.timer=setTimeout(async()=>{
        auto.timer=null;
        if(auto.stopped || !tpAutoVisible(state) || state.busy || state.pending)return;
        if(Date.now()>auto.deadline){auto.error='Автообновление приостановлено после 15 минут. Получите текущий результат.';tpAutoRender(state);return;}
        if(prepare){
            const current=tpAutoScope(state);
            if(current?.key!==scope.key){tpAutoSync(state);return;}
            auto.attempted.add(scope.key);auto.checking=true;
            await tpCheckReadiness('start',false,true);auto.checking=false;
        }else await tpAutoRefresh(state);
    },prepare?0:3000);
}
async function tpAutoRefresh(state) {
    const auto=state.auto,generation=auto.generation,pkg=state.package;
    auto.fetching=true;let changed=false;
    const controller=typeof AbortController==='function'?new AbortController():null;auto.controller=controller;
    const current=()=>!auto.stopped && tpAutoVisible(state) && generation===auto.generation && state.package===pkg && !state.pending && !state.busy;
    try {
        const data=await api(`/api/task-packages/${encodeURIComponent(pkg.package_id)}`,controller?{signal:controller.signal}:undefined);
        if(current()){
            if(data?.package_id!==pkg.package_id || data.manifest_revision!==pkg.manifest_revision)throw Error('Состояние запуска изменилось. Получите результат заново.');
            changed=JSON.stringify(data)!==JSON.stringify(pkg);
            if(changed)tpHydratePackage(state,data);
        }
    }catch(e){if(current())auto.error=e.message || 'Не удалось обновить результат.';}
    finally {
        auto.fetching=false;if(auto.controller===controller)auto.controller=null;
        if(!auto.stopped && tpAutoVisible(state)){if(changed || auto.error)tpAutoRender(state);else tpAutoSync(state);}
    }
}
function tpErrorText(errors) {
    return (errors || []).map(e => typeof e === 'string' ? e : `${e.column ? e.column + ': ' : ''}${e.message}`).join(' · ');
}
function tpCapacityRefusal(error) {
    let detail=error.body?.detail;
    if(!detail)try{detail=JSON.parse(error.message);}catch(_){}
    return error.status===429 && detail?.code==='queue_capacity_exceeded'
        && detail.submission_state==='not_enqueued' && !detail.command_consumed && !error.command_consumed;
}
function tpCommandErrorMessage(error) {
    if(typeof rdCommandErrorMessage==='function')return rdCommandErrorMessage(error);
    return tpCapacityRefusal(error)?'Очередь заполнена. Этот запуск не отправлен. Дождитесь завершения задач или уменьшите число повторов.':error.message;
}
function tpStatus(status) {
    return ({pending:'Не запускалась',queued:'В очереди',parked:'На паузе',preparing:'Подготовка',running:'Выполняется',
        executing:'Выполняется',cancelling:'Останавливается',passed:'Завершена',failed:'Ошибка',cancelled:'Отменена',
        needs_review:'Нужна проверка',unknown:'Результат неизвестен',clean:'Проба пройдена',
        blocked:'Запуск заблокирован',held:'Ждёт решения'})[status] || status || 'Не запускалась';
}
function tpRender() {
    const state = TP;
    if (!state || !tpCurrent(state) || state.view==='list') return;
    if(state.pending) return tpRecoveryRender(state);
    if(state.draftChoice && typeof tpDraftChoiceRender==='function')return tpDraftChoiceRender(state);
    const disabled = state.busy ? ' disabled' : '';
    if (state.package) return tpRenderPackage(state);
    const sc = S.scenarios.find(s => s.key === state.scenario), preview = state.preview;
    const fields = [{value:'serial',label:'Телефон · serial'}, {value:'account_id',label:'Аккаунт · ID'},
        ...Object.entries(sc?.params || {}).map(([name,spec]) => ({value:'param:'+name,label:spec?.label || name})),
        ...(state.assetsSupported ? tpFileParams(sc).map(([name,spec])=>({value:'file:'+name,label:'Файл → '+(spec?.label || name)})) : [])];
    const sampleFields = Object.keys(sc?.params || {}).filter(name => /^[a-zA-Z_][a-zA-Z0-9_]*$/.test(name)
        && !/(password|secret|token|key|login|account)/i.test(name)
        && !sc.params[name]?.secret && !sc.params[name]?.sensitive).slice(0, 3);
    const sample = [['serial', ...sampleFields], ['PHONE-01', ...sampleFields.map(() => '…')]]
        .map(row => row.join(state.delimiter || ',')).join('\n');
    const source = state.grid?tpDraftGridHtml(state):`<details id="tpSourceOptions" class="tp-source-options"${!preview?.valid || state.sourceOpen || state.error?' open':''} ontoggle="tpSourceToggle(this)"><summary><span>${preview?.valid?'Таблица и настройки':'Выберите CSV с данными'}</span><span id="tpCsvSource" role="status">${esc(tpCsvSource(state))}${preview?.valid?` · ${esc(sc?.name || state.scenario)}`:''}</span></summary><div class="tp-source-content">
      <div class="tp-inputs tp-import-scenario"><label>Сценарий<select id="tpScenario" onchange="tpChange('scenario',this.value)"${disabled}>${S.scenarios.map(s=>`<option value="${esc(s.key)}"${s.key===state.scenario?' selected':''}>${esc(s.name)}</option>`).join('')}</select></label>
</div>
      <div class="tp-csv-file"><div class="tp-import-visual" aria-label="Одна строка таблицы — один запуск на телефоне"><svg viewBox="0 0 128 72" aria-hidden="true"><rect x="2" y="10" width="64" height="50" rx="6"/><path d="M2 25h64M2 42h64M24 10v50"/><path class="tp-import-arrow" d="M74 35h15m-5-5 5 5-5 5"/><rect x="99" y="3" width="26" height="66" rx="6"/><path d="M107 10h10m-9 51h8"/></svg><span><b>Разные данные для каждого телефона</b><small>Например: телефон 01 → текст А, телефон 02 → текст Б.</small></span></div><div class="tp-csv-picker"><button type="button" onclick="$('tpCsvFile').click()"${disabled}>${state.csvFileName?'Заменить CSV':'Выбрать CSV'}</button><input id="tpCsvFile" type="file" accept=".csv,text/csv,.tsv" aria-label="Таблица CSV" onchange="tpFile(this.files[0])"${disabled} hidden></div><p class="tp-readiness-meta">После выбора файла покажем строки. Запуск начнётся только после вашего подтверждения.</p></div>
      <details class="tp-paste"${state.delimiter!==',' || (state.csv && (!state.csvFileName || state.csvFileEdited))?' open':''}><summary>Формат и ввод вручную</summary><label>Разделитель<select onchange="tpChange('delimiter',this.value)"${disabled}><option value=","${state.delimiter===','?' selected':''}>Запятая</option><option value=";"${state.delimiter===';'?' selected':''}>Точка с запятой</option><option value="&#9;"${state.delimiter==='\t'?' selected':''}>Табуляция</option></select></label><label class="tp-paste-label">Текст таблицы<textarea id="tpCsv" rows="5" maxlength="1048576" spellcheck="false" placeholder="${esc(sample)}" oninput="tpChange('csv',this.value,false)"${disabled}>${esc(state.csv)}</textarea></label>      <details class="tp-help" ontoggle="if(this.open)tpDeviceDirectory(this)"><summary>Как подготовить таблицу</summary><p>Первая строка — названия колонок. Укажите serial телефона и параметры сценария. ID аккаунта необязателен: он проверяет текущую привязку, но не переключает вход в приложении. Пароли и ключи не добавляйте.</p><p>До 200 заданий.${state.assetsSupported?' Для файла укажите точное имя с расширением, например clip.mp4; загрузите его в разделе «Файлы для заданий» и выберите для колонки «Файл → параметр».':''}</p><section class="tp-directory"></section></details></details>

      ${preview?.headers?.length ? `<section class="tp-mapping"><h4>Назначение колонок</h4>${preview.headers.map((header,i)=>`<label>${esc(header)}<select data-column="${esc(header)}" onchange="tpMap(this.dataset.column,this.value)"${disabled}><option value="">Не использовать</option>${fields.map(f=>`<option value="${esc(f.value)}"${state.mapping[header]===f.value?' selected':''}>${esc(f.label)}</option>`).join('')}</select></label>`).join('')}</section>` : ''}
      </div></details>`;
    const launchOptions = preview?.valid?`<div class="tp-launch-options"><label>Порядок запуска<select onchange="tpRollout(this.value)"${disabled}><option value="all"${state.rollout_mode!=='waves'?' selected':''}>Проба → все оставшиеся</option><option value="waves"${state.rollout_mode==='waves'?' selected':''}>Поэтапно: 1 → 5 → остаток</option></select><span class="tp-readiness-meta">Каждый этап — вручную. Продолжение — после этапа без ошибок и вмешательства.</span></label>
      ${state.rollout_mode==='waves'?`<div class="tp-wave-choice"><label class="tp-readiness-consent"><input id="tpWaveSelection" type="checkbox" onchange="tpWaveSelection(this.checked)"${state.wave_selection==='representative'?' checked':''}${disabled} aria-describedby="tpWaveOrderHelp"><span>Подобрать разные измеренные окружения для первой волны</span></label><p id="tpWaveOrderHelp" class="tp-readiness-meta">${state.wave_selection==='representative'?'Строки могут запускаться раньше их места в CSV. Для зависимых заданий оставьте порядок CSV. Выбранная проба не меняется.':'По умолчанию первые пять оставшихся строк идут в порядке CSV.'}</p></div>`:''}</div>`:'';
    state.root.innerHTML = `${!state.grid && typeof tpDraftResumeLink==='function'?tpDraftResumeLink():''}
      <p id="tpError" class="tp-error" role="alert"${state.error?'':' hidden'}>${esc(state.error)}</p>
      ${state.remainderReport?tpRemainderReportHtml(state):''}
      ${preview?.valid?source:''}
      <div id="tpPreview" tabindex="-1" aria-label="Результат проверки таблицы">${preview ? tpPreviewHtml(preview,state,launchOptions) : ''}</div>
      ${!preview?.valid?source:''}
      ${tpAssetsHtml(state,sc)}`;
    $('mActs').innerHTML = `<button id="tpPreviewButton"${preview?.valid?'':' class="primary"'} onclick="tpPreview()"${!state.csv.trim()?' hidden':''}${state.busy || !state.csv.trim() || (state.grid && (!state.grid.rows.length || tpDraftSchemaIssue(state)))?' disabled':''}>Проверить таблицу</button>${preview?.valid?tpLaunchButton(state,'accept','Запустить пробу','tpAccept'):''}`;
}
// Uploaded bytes are immutable. Selection belongs to this dialog; filenames
// must be unique here, and the server is authoritative for matching/validation.
function tpFileParams(scenario) {
    return Object.entries(scenario?.params || {}).filter(([name,value])=>{
        const spec=value && typeof value==='object'?value:{default:value};
        const words=[name,spec.type,spec.label,spec.help].filter(Boolean).join(' ');
        const sensitive=spec.secret || spec.sensitive || spec.private || spec.persist===false
            || /password|passwd|passphrase|secret|token|credential|api.?key|private.?key|cookie|session|auth|login|account|otp|парол|секрет|токен|ключ|аккаунт|логин|авторизац|(?:^|[\s_-])(?:pin|code|key|pass)(?:$|[\s_-])/i.test(words);
        const stringType=spec.type?['string','text','str'].includes(spec.type):spec.default==null || typeof spec.default==='string';
        return stringType && !sensitive && !spec.options;
    });
}
function tpAssetSize(size) {
    return size>=1048576?`${(size/1048576).toLocaleString('ru-RU',{maximumFractionDigits:1})} МБ`:
        size>=1024?`${Math.ceil(size/1024)} КБ`:`${size} Б`;
}
function tpAssetValid(asset) {
    return asset && typeof asset.id==='string' && typeof asset.name==='string' && asset.name.length>0
        && Number.isFinite(asset.size) && asset.size>0 && typeof asset.sha256==='string';
}
function tpInvalidateAssets(state) {
    if(typeof tpDraftAssignmentClear==='function')tpDraftAssignmentClear(state);
    state.seq++;state.preview=null;state.trial='';state.readiness=null;state.commands={};state.error='';state.wavePlan=null;
}
async function tpLoadAssets(state=TP) {
    if(!state || state.pending || state.assetLoading || state.busy)return;
    state.assetLoading=true;state.assetError='';tpRender();
    try {
        const items=await api('/api/task-assets');
        if(!tpCurrent(state))return;
        if(!Array.isArray(items))throw Error('Не удалось прочитать список файлов. Повторите запрос.');
        state.assetCatalog=items.filter(tpAssetValid);state.assetsSupported=true;
    }catch(e){
        if(tpCurrent(state)){
            if(e.status===404){state.assetsSupported=false;state.assetError='';}
            else state.assetError=e.message;
        }
    }finally {if(tpCurrent(state)){
        state.assetLoading=false;
        if(state.assetAssignment && typeof tpDraftAssignmentCurrent==='function' && !tpDraftAssignmentCurrent(state,state.assetAssignment.token))tpDraftAssignmentClear(state);
        if(!state.busy && !state.package && !state.pending){if(state.grid)tpDraftPaint(state);else tpRender();}
    }}
}
function tpAssetsToggle(element) {
    if(TP && tpCurrent(TP) && element===$('tpAssetsOptions'))TP.assetsOpen=element.open;
}
function tpAssetsHtml(state,scenario) {
    if(state.remainder_source)return '';
    if(state.assetsSupported===false)return '';
    const expanded=state.assetsOpen || state.assets.length || state.uploadProgress || state.assetError;
    return `<details id="tpAssetsOptions" class="tp-assets-options"${expanded?' open':''} ontoggle="tpAssetsToggle(this)"><summary id="tpAssetsHeading">Файлы для заданий <span class="tp-readiness-meta">${state.assets.length?`Выбрано: ${state.assets.length}`:'Необязательно'}</span></summary>${tpAssetsContent(state,scenario)}</details>`;
}
function tpViewSourceScenario() {
    if (!TP || !tpCurrent(TP) || TP.busy || TP.pending || TP.uploadProgress || TP.assetLoading) return;
    const key = TP.scenario;
    if (!S.scenarios.some(s => s.key === key)) return toast('Сценарий больше недоступен.', 'bad');
    closeModal();
    showView('scen');
    pickScenario(key);
}
function tpAssetsContent(state,scenario) {
    if(state.assetsSupported===false)return '';
    const disabled=state.busy?' disabled':'';
    if(state.assetsSupported!==true)return `<section class="tp-assets" aria-labelledby="tpAssetsHeading">${state.assetLoading?'<p role="status">Проверяю доступность загрузки файлов…</p>':`<p class="tp-error" role="alert">${esc(state.assetError)}</p><button type="button" onclick="tpLoadAssets()"${disabled}>Повторить проверку файлов</button>`}</section>`;
    const params=tpFileParams(scenario);
    return `<section class="tp-assets" aria-labelledby="tpAssetsHeading" aria-busy="${!!state.uploadProgress}">
      ${params.length ? `<p class="tp-note-text">${state.grid?'Добавьте файлы и выберите нужный в каждой строке таблицы.':'Добавьте файлы и укажите их точные имена в CSV.'}</p>` : ''}
      ${params.length?`<label class="tp-file">Добавить файлы<input type="file" multiple onchange="tpUploadAssets(this.files)"${disabled} aria-describedby="tpAssetsHelp"></label><p id="tpAssetsHelp" class="tp-readiness-meta">До 128 МБ на файл · до 200 файлов · всего 1 ГБ. На телефон отправим при запуске задания.</p>`:'<p class="tp-note">В сценарии нет подходящего текстового параметра. Для загрузки файла добавьте параметр пути в сценарий.</p><button class="sm" type="button" onclick="tpViewSourceScenario()">Открыть сценарий</button>'}
      ${state.uploadProgress?`<p role="status">${esc(state.uploadProgress)}</p>`:''}
      ${state.assetError?`<p class="tp-error" role="alert">${esc(state.assetError)}</p>`:''}
      ${state.assets.length?`<ul class="tp-asset-list">${state.assets.map(a=>`<li><div><strong>${esc(a.name)}</strong><small>${esc(tpAssetSize(a.size))} · На ферме · в этом запуске не передан</small></div><button type="button" class="sm" data-asset="${esc(a.id)}" onclick="tpRemoveAsset(this.dataset.asset)" aria-label="Убрать из запуска ${esc(a.name)}"${disabled}>Убрать</button></li>`).join('')}</ul>`:''}
      ${params.length?`<details id="tpAssetLibrary" class="tp-asset-library"${state.assetLibraryOpen?' open':''} ontoggle="if(this === $('tpAssetLibrary'))TP.assetLibraryOpen=this.open"><summary>Выбрать ранее загруженные файлы · ${state.assetCatalog.length}</summary><button type="button" class="sm" onclick="tpLoadAssets()"${state.busy || state.assetLoading?' disabled':''}>Обновить список</button>${state.assetCatalog.length?`<ul class="tp-asset-list">${state.assetCatalog.map(a=>{const chosen=state.assets.some(x=>x.id===a.id),duplicate=state.assets.some(x=>x.name===a.name);return `<li><div><strong>${esc(a.name)}</strong><small>${esc(tpAssetSize(a.size))} · SHA-256 ${esc(a.sha256.slice(0,12))}</small></div><button type="button" class="sm" data-asset="${esc(a.id)}" onclick="tpSelectAsset(this.dataset.asset)" aria-label="Добавить ${esc(a.name)}"${state.busy || duplicate?' disabled':''}>${chosen?'Выбран':duplicate?'Имя уже выбрано':'Добавить'}</button></li>`;}).join('')}</ul>`:'<p class="tp-readiness-meta">Ранее загруженных файлов пока нет.</p>'}</details><p class="tp-readiness-meta">${state.grid?'В заголовке нужного столбца выберите «Файл».':'В назначении колонок выберите «Файл → параметр».'} Один файл можно использовать в нескольких строках. Передача файла ничего не публикует.</p>`:''}
      </section>`;
}
function tpSelectAsset(id) {
    const state=TP;if(!state || state.busy || state.pending)return;
    const asset=state.assetCatalog.find(a=>a.id===id);if(!asset)return;
    if(state.assets.some(a=>a.name===asset.name)){state.assetError='Файл с таким именем уже выбран. Уберите его перед заменой.';tpRender();return;}
    state.assets.push(asset);state.assetLibraryOpen=true;state.assetError='';tpInvalidateAssets(state);tpRender();
}
function tpRemoveAsset(id) {
    const state=TP;if(!state || state.busy || state.pending)return;
    state.assets=state.assets.filter(a=>a.id!==id);state.assetError='';tpInvalidateAssets(state);tpRender();
}
async function tpUploadAssets(fileList) {
    const state=TP,files=Array.from(fileList || []);
    if(!state || state.busy || state.pending || state.assetsSupported!==true || !files.length)return;
    const names=new Set(state.assets.map(a=>a.name));
    for(const file of files){
        if(names.has(file.name)){state.assetError=`Имя «${file.name}» повторяется. Переименуйте файл или уберите уже выбранный.`;tpRender();return;}
        names.add(file.name);
        if(!file.size || file.size>134217728){state.assetError=`«${file.name}»: выберите непустой файл не больше 128 МБ.`;tpRender();return;}
    }
    if(state.assets.length+files.length>200 || [...state.assets,...files].reduce((total,f)=>total+f.size,0)>1073741824){state.assetError='Выберите не больше 200 файлов общим размером до 1 ГБ.';tpRender();return;}
    tpInvalidateAssets(state);state.busy=true;state.assetError='';
    let current='';
    try {
        for(let i=0;i<files.length;i++){
            if(!tpCurrent(state))return;
            const file=files[i];current=file.name;state.uploadProgress=`Загружаю ${i+1} из ${files.length}: ${file.name}`;tpRender();
            const asset=await api('/api/task-assets?name='+encodeURIComponent(file.name),{method:'POST',headers:{'Content-Type':'application/octet-stream'},body:file});
            if(!tpCurrent(state))return;
            if(!tpAssetValid(asset) || asset.name!==file.name || asset.size!==file.size)throw Error('Сервер не подтвердил файл. Обновите список загруженных файлов.');
            state.assets.push(asset);if(!state.assetCatalog.some(a=>a.id===asset.id))state.assetCatalog.push(asset);
        }
    }catch(e){if(tpCurrent(state))state.assetError=`«${current}»: ${e.message} Уже подтверждённые файлы сохранены. При потере связи обновите список: файл мог загрузиться.`;}
    finally {if(tpCurrent(state)){state.busy=false;state.uploadProgress='';tpRender();}}
}
function tpFailurePauseSet(value) {
    const state=TP;if(!state || !tpCurrent(state) || state.package || state.pending || state.busy)return;
    state.failure_pause=!!value;state.commands={};
}
function tpFailurePauseHtml(state) {
    return `<label class="tp-readiness-consent tp-series-policy"><input id="tpFailurePause" type="checkbox" onchange="tpFailurePauseSet(this.checked)"${state.failure_pause?' checked':''}${state.busy?' disabled':''} aria-describedby="tpFailurePauseHelp"><span>Приостанавливать после 3 одинаковых ошибок подряд</span></label><p id="tpFailurePauseHelp" class="tp-readiness-meta">Только ещё не начатые задания этой серии на том же телефоне. Продолжение — вручную.</p>`;
}
function tpSeriesScopeKey(scope) {
    return scope && ['package_id','batch','serial','bundle_revision'].every(key=>typeof scope[key]==='string' && scope[key].length>0 && scope[key].length<=256)
        ? JSON.stringify(['package_id','batch','serial','bundle_revision'].map(key=>scope[key])) : '';
}
function tpSeriesPendingValid(item) {
    const p=item.payload;
    return !!tpSeriesScopeKey(p?.scope) && p.scope.package_id===item.package_id
        && typeof p.manifest_revision==='string' && !!p.manifest_revision
        && Number.isSafeInteger(p.expected_generation) && p.expected_generation>=0;
}
function tpSeriesScopes(state) {
    const pkg=state.package;
    if(!pkg || pkg.cancelled || pkg.failure_pause?.version!==1 || pkg.failure_pause?.same_failure_limit!==3 || !Array.isArray(pkg.series))return [];
    const scopes=pkg.series.filter(s=>s?.state==='paused' && tpSeriesScopeKey(s.scope) && s.scope.package_id===pkg.package_id
        && Number.isSafeInteger(s.generation) && s.generation>=0 && Number.isSafeInteger(s.parked_count) && s.parked_count>0);
    return scopes.filter(s=>scopes.filter(other=>tpSeriesScopeKey(other.scope)===tpSeriesScopeKey(s.scope)).length===1);
}
function tpSeriesSelected(state) {
    const scopes=tpSeriesScopes(state),selected=scopes.find(s=>tpSeriesScopeKey(s.scope)===state.seriesScopeKey) || scopes[0];
    if(!selected)return null;
    return {...selected,scope:Object.fromEntries(['package_id','batch','serial','bundle_revision'].map(key=>[key,selected.scope[key]])),owner:state,manifest_revision:state.package.manifest_revision};
}
function tpSeriesChoose(key) {
    const state=TP;if(!state || state.busy || state.pending || !tpCurrent(state))return;
    if(!tpSeriesScopes(state).some(s=>tpSeriesScopeKey(s.scope)===key))return;
    state.seriesScopeKey=key;state.error='';tpRender();$('tpSeriesScope')?.focus();
}
function tpSeriesHtml(state,selected) {
    if(!selected)return '';
    const scopes=tpSeriesScopes(state);
    const repeated=selected.reason==='repeat_failure' && selected.confirmed_failure_count>=3;
    const title=repeated?'Ошибка повторилась 3 раза':'Продолжение приостановлено';
    const reason=selected.reason==='restart'?'После перезапуска требуется ваше решение.':!repeated?'Остаток сохранён; автоматически задания не продолжатся.':'';
    return `<section class="tp-series-pause" aria-labelledby="tpSeriesTitle"><h4 id="tpSeriesTitle">${title}</h4>
      ${scopes.length>1?`<label>Серия<select id="tpSeriesScope" onchange="tpSeriesChoose(this.value)"${state.busy?' disabled':''}>${scopes.map((s,i)=>`<option value="${esc(tpSeriesScopeKey(s.scope))}"${tpSeriesScopeKey(s.scope)===tpSeriesScopeKey(selected.scope)?' selected':''}>${esc(s.device_name || s.scope.serial)} · серия ${i+1} · ${s.parked_count} заданий</option>`).join('')}</select></label>`:`<p>${esc(selected.device_name || selected.scope.serial)}</p>`}
      <p role="status">${selected.parked_count} заданий ещё не начинались.</p>${reason?`<p class="tp-readiness-meta">${reason}</p>`:''}
      ${selected.last_job_id?`<button type="button" class="sm ghost" data-job="${esc(selected.last_job_id)}" onclick="tpOpenJob(this.dataset.job)"${state.busy?' disabled':''}>Посмотреть последний сбой</button>`:''}
      ${selected.blocked_reason?`<p class="tp-error" role="status">${esc(selected.blocked_reason)}</p>`:''}</section>`;
}
function tpSeriesReceiptValid(response,pending) {
    const p=pending.payload,ids=response?.job_ids;
    return response?.package_id===pending.package_id && response.manifest_revision===p.manifest_revision
        && tpSeriesScopeKey(response.scope)===tpSeriesScopeKey(p.scope) && response.generation===p.expected_generation
        && Array.isArray(ids) && ids.length>0 && ids.length<=10000 && new Set(ids).size===ids.length
        && ids.every(id=>typeof id==='string' && /^[A-Za-z0-9_-]{1,128}$/.test(id));
}
async function tpSeriesContinue(selected) {
    const state=TP;
    if(!selected || !state || selected.owner!==state || !tpCurrent(state) || state.busy || state.pending || state.cancelIntent)return;
    const current=tpSeriesSelected(state);
    if(!current || current.can_continue!==true || current.generation!==selected.generation
        || current.manifest_revision!==selected.manifest_revision || tpSeriesScopeKey(current.scope)!==tpSeriesScopeKey(selected.scope)) {
        state.error='Состояние серии изменилось. Обновите результат перед продолжением.';tpRender();return;
    }
    const pending={action:'series-continue',package_id:state.package.package_id,payload:{manifest_revision:current.manifest_revision,
        scope:current.scope,expected_generation:current.generation,command_id:crypto.randomUUID()}};
    try {tpPendingSave(pending);}catch(error){state.error=error.message;tpRender();return;}
    state.pending=pending;return tpSeriesSend(state,pending,true);
}
async function tpSeriesSend(state,pending,send=false) {
    if(!tpCurrent(state) || state.busy || state.pending!==pending || !tpSeriesPendingValid(pending))return;
    state.busy=true;state.error='';tpRender();let accepted=false;
    try {
        let response;
        if(send)response=await post(`/api/task-packages/${encodeURIComponent(pending.package_id)}/series-continue`,pending.payload);
        else {
            const receipt=await api(`/api/task-packages/${encodeURIComponent(pending.package_id)}/series-commands/${encodeURIComponent(pending.payload.command_id)}`);
            if(receipt?.status==='not_found')throw Error('Квитанция пока не найдена. Проверьте команду ещё раз. Повторную команду не отправляем.');
            if(receipt?.status!=='accepted')throw Error('Результат команды не подтверждён. Проверьте команду ещё раз.');
            response=receipt.response;
        }
        accepted=true;
        if(!tpSeriesReceiptValid(response,pending))throw Error('Квитанция не соответствует этой серии. Продолжение не подтверждено.');
        const pkg=await api(`/api/task-packages/${encodeURIComponent(pending.package_id)}`);
        if(pkg?.package_id!==pending.package_id || pkg.manifest_revision!==pending.payload.manifest_revision)
            throw Error('Текущее состояние пакета не подтверждено. Проверьте команду ещё раз.');
        tpPendingClear(pending);
        if(!tpCurrent(state))return;
        tpHydratePackage(state,pkg);state.pending=null;state.commands={};
    }catch(error){
        const rejected=send && !accepted && error.command_consumed===false;
        if(rejected)tpPendingClear(pending);
        if(tpCurrent(state)){if(rejected)state.pending=null;state.error=tpCommandErrorMessage(error);}
    }finally{if(tpCurrent(state)){state.busy=false;tpRender();}}
}
function tpPreviewPayload(state) {
    if(state.grid)tpDraftSync(state);
    return {scenario:state.scenario,csv:state.csv,delimiter:state.delimiter,mapping:state.mapping,
        ...(state.assets?.length?{assets:Object.fromEntries(state.assets.map(a=>[a.name,a.id]))}:{}),
        ...(state.remainder_source?{remainder_source:tpDraftCopy(state.remainder_source)}:{})};
}
function tpRowFiles(row,preview=false) {
    if(!row.files?.length)return '—';
    const deliveries=row.attempts?.at(-1)?.file_delivery || [];
    return `<ul class="tp-row-files">${row.files.map(file=>{
        const delivery=deliveries.find(d=>d.id===file.id && d.parameter===file.parameter);
        const verified=delivery?.status==='verified';
        const label=preview?'Не передан · при запуске строки':verified?'Доставка проверена':delivery?.status==='failed'?'Доставка не подтверждена':row.status==='preparing'?'Подготовка · доставка ещё не подтверждена':'Доставка не подтверждена';
        return `<li><strong>${esc(file.name)}</strong><small>${esc(tpAssetSize(file.size))} · ${esc(file.parameter)}</small><small class="${verified?'tp-delivered':delivery?.status==='failed'?'tp-error':''}">${label}${verified && delivery.reused?' · уже был на телефоне':''}</small>${delivery?.error?`<small class="tp-error">${esc(delivery.error)}</small>`:''}${file.remote_path?`<details data-tp-key="file:${esc(file.parameter || file.name)}"><summary>Путь на телефоне</summary><code>${esc(file.remote_path)}</code></details>`:''}</li>`;
    }).join('')}</ul>`;
}
function tpPreviewHtml(preview,state,launchOptions='') {
    const hasFiles=(preview.rows || []).some(row=>row.files?.length);
    return `${preview.errors?.length ? `<p class="tp-error">${esc(tpErrorText(preview.errors))}</p>`:''}
      ${preview.valid?tpWavePlanHtml(state):''}
      ${state.grid?'':`<div class="tp-table" tabindex="0" role="region" aria-label="Задания из таблицы"><table><caption>Задания · ${(preview.rows || []).length}</caption><thead><tr><th>Проба</th><th>Строка</th><th>Телефон</th>${hasFiles?'<th>Файл на телефон</th>':''}<th>Параметры</th><th>Проверка</th></tr></thead><tbody>${(preview.rows || []).map(row=>`<tr><td><input id="tpTrial-${esc(row.row_id)}" type="radio" name="tpTrial" aria-label="Проба: строка ${esc(row.line)}" value="${esc(row.row_id)}"${state.trial===row.row_id?' checked':''}${state.busy || row.errors?.length?' disabled':''} onchange="tpTrial(this.value)"></td><td>${esc(row.line)}</td><td>${esc(row.serial || '—')}</td>${hasFiles?`<td>${tpRowFiles(row,true)}</td>`:''}<td><code>${esc(JSON.stringify(row.params_preview || {}))}</code></td><td class="${row.errors?.length?'tp-error':''}">${esc(row.errors?.length?tpErrorText(row.errors):row.warnings?.length?row.warnings.join(' · '):'Данные корректны')}</td></tr>`).join('')}</tbody></table></div>`}
      ${preview.valid?launchOptions+tpFailurePauseHtml(state):''}
      ${preview.valid?`<p class="tp-note">Выберите строку для пробы и проверьте телефоны. Проверка ничего не запускает.</p>${tpReadinessHtml(state,'accept')}`:''}`;
}
function tpRollout(value) {
    if(!TP || TP.busy || TP.pending || !['all','waves'].includes(value))return;
    TP.rollout_mode=value;if(value!=='waves')TP.wave_selection='csv';TP.commands={};TP.wavePlan=null;tpRender();tpLoadWavePlan();
}
function tpTrial(value) {
    if(!TP || TP.busy || TP.pending || !TP.preview?.rows?.some(r=>r.row_id===value && !r.errors?.length))return;
    TP.trial=value;TP.commands={};TP.wavePlan=null;if(TP.grid)tpDraftPaint(TP);else tpRender();tpLoadWavePlan();
}
function tpWaveSelection(value) {
    if(!TP || TP.busy || TP.pending || TP.rollout_mode!=='waves')return;
    TP.wave_selection=value===true?'representative':'csv';TP.commands={};TP.wavePlan=null;tpRender();tpLoadWavePlan();
    $('tpWaveSelection')?.focus();
}
function tpWaveScope(state) {
    if(state.package || !state.preview?.valid || !state.trial || state.rollout_mode!=='waves')return null;
    const payload={preview_id:state.preview.preview_id,preview_revision:state.preview.preview_revision,
        trial_row_id:state.trial,rollout_mode:'waves',wave_size:5,wave_selection:state.wave_selection || 'csv'};
    return {payload,key:JSON.stringify(payload)};
}
function tpWavePlanFor(state) {
    const result=state.wavePlan;
    return tpCurrent(state) && result && !result.loading && !result.error && result.key===tpWaveScope(state)?.key?result.data:null;
}
function tpWaveBlocked(state) {
    return state.rollout_mode==='waves' && state.wave_selection==='representative' && !tpWavePlanFor(state);
}
async function tpLoadWavePlan(preserveView=false) {
    const state=TP;
    if(!state || state.busy || state.pending || !tpCurrent(state))return;
    const scope=tpWaveScope(state);if(!scope || (state.wavePlan?.key===scope.key && state.wavePlan.loading))return;
    const input=preserveView?tpPreviewInputKey(state):null;
    const render=()=>preserveView && typeof document!=='undefined'?tpAutoRender(state,false):tpRender();
    const result={key:scope.key,loading:true,error:'',data:null};state.wavePlan=result;render();
    const current=()=>tpCurrent(state) && state.wavePlan===result && scope.key===tpWaveScope(state)?.key
        && (!preserveView || input===tpPreviewInputKey(state));
    try {
        const data=await post('/api/task-packages/plan',scope.payload);
        if(!current())return;
        const ids=data?.first_wave_row_ids,rows=state.preview.rows || [];
        if(data?.wave_selection!==scope.payload.wave_selection || data.trial_row_id!==scope.payload.trial_row_id
            || !Array.isArray(ids) || ids.length!==Math.min(5,Math.max(0,rows.length-1)) || new Set(ids).size!==ids.length
            || ids.some(id=>id===state.trial || !rows.some(r=>r.row_id===id))
            || typeof data.plan_revision!=='string' || !data.plan_revision
            || !['known_total','known_selected','unknown_rows'].every(k=>Number.isInteger(data[k]) && data[k]>=0)
            || data.known_selected>data.known_total || data.known_selected>ids.length+1 || data.unknown_rows>rows.length
            || !Number.isFinite(data.observed_at))throw Error('Состав волны не подтверждён. Получите план заново.');
        result.data=data;
    }catch(e){if(current())result.error=e.message || 'Не удалось получить состав волны.';}
    finally {
        if(current()){result.loading=false;render();}
        else if(preserveView && tpCurrent(state) && state.wavePlan===result && !state.pending && !state.package && input!==tpPreviewInputKey(state)){
            tpDiscardChangedPreview(state);render();
        }
    }
}
function tpWavePlanHtml(state) {
    const pkg=state.package;
    if((pkg?.rollout_mode || state.rollout_mode)!=='waves')return '';
    const plan=pkg?pkg.wave_plan:tpWavePlanFor(state),result=state.wavePlan,rows=pkg?.rows || state.preview?.rows || [];
    if(!plan){
        if(pkg)return '';
        return `<section class="tp-wave-plan" aria-busy="${!!result?.loading}"><h4>Первая волна после пробы</h4>${result?.loading?'<p role="status" class="tp-readiness-meta">Подбираю строки по сохранённым измерениям…</p>':`<p class="tp-error" role="alert"${result?.error?'':' hidden'}>${esc(result?.error || '')}</p><button class="sm" onclick="tpLoadWavePlan()"${state.busy?' disabled':''}>Получить состав волны</button>`}</section>`;
    }
    const selected=(plan.first_wave_row_ids || []).map(id=>rows.find(r=>r.row_id===id)).filter(Boolean);
    const historical=!!pkg && selected.some(row=>tpTransferredTo(row) || row.attempts?.length || ['queued','preparing','running','executing','passed','failed','unknown','needs_review','blocked','held'].includes(row.status));
    const content=`<section class="tp-wave-plan"><h4>Первая волна после пробы · ${selected.length}</h4><p class="tp-readiness-meta">${plan.wave_selection==='representative'?'Разные измеренные окружения':'Порядок CSV'}</p>
      ${selected.length?`<ul class="tp-wave-rows">${selected.map(row=>`<li><span>Строка ${esc(row.line)}</span><strong>${esc(row.serial)}</strong></li>`).join('')}</ul>`:'<p class="tp-readiness-meta">После пробы не осталось строк.</p>'}
      <p class="tp-note-text">${plan.known_total===0?'Нет данных об окружении.':`Сочетания с учётом пробы: <strong>${esc(plan.known_selected)} из ${esc(plan.known_total)}</strong>.`} Без полного измерения: ${esc(plan.unknown_rows)} строк.</p>
      <p class="tp-readiness-meta">Сохранено в предпросмотре: ${esc(tpReadinessTime(Number.isFinite(plan.observed_at)?plan.observed_at*1000:null))}. Исторический снимок.</p>
      <details class="tp-wave-help"><summary>Как выбран состав</summary><p class="tp-readiness-meta">Сочетание — Android, версии приложений и их язык. Неизвестные строки не подтверждают покрытие. Снимок не описывает текущее состояние телефонов.</p>
      ${Number.isFinite(plan.observation_oldest_at)?`<p class="tp-readiness-meta">Самое раннее измерение выбранных строк: ${esc(tpReadinessTime(plan.observation_oldest_at*1000))}.</p>`:''}
      ${plan.warnings?.length?`<ul class="tp-wave-warnings">${plan.warnings.map(w=>`<li>${esc(w)}</li>`).join('')}</ul>`:''}</details></section>`;
    return historical?`<details class="tp-wave-history"><summary>Состав первой волны · строк: ${selected.length}</summary>${content}</details>`:content;
}
function tpDeviceDirectory(details) {
    const root=details.querySelector('.tp-directory');
    if(!root)return;
    const previous=root.querySelector('input')?.value||'';
    root.innerHTML=`<label>${esc(t('package.phone_search'))}<input type="search" autocomplete="off"></label>
        <div role="status"></div><ul></ul><button class="sm" type="button" hidden>${esc(t('package.phone_more'))}</button>`;
    const input=root.querySelector('input'),status=root.querySelector('[role=status]'),list=root.querySelector('ul'),more=root.querySelector('button');
    input.value=previous;
    function draw(limit=8){
        const words=input.value.trim().toLowerCase().split(/\s+/);
        const matches=S.devices.filter(d=>words.every(w=>[d.serial,d.name,d.group].join(' ').toLowerCase().includes(w)));
        const shown=matches.slice(0,limit);
        status.textContent=matches.length?t('package.phone_count',{n:shown.length,total:matches.length}):t('package.phone_none');
        list.innerHTML=shown.map(d=>`<li><span>${esc(d.name||d.group||'')}</span><code>${esc(d.serial)}</code></li>`).join('');
        more.hidden=shown.length===matches.length;
        more.onclick=()=>{draw(limit+8);if(more.hidden){status.tabIndex=-1;status.focus({preventScroll:true});}};
    }
    input.oninput=()=>draw();
    draw();
}

function tpSourceToggle(node) {
    if(!TP || node!==$('tpSourceOptions') || !tpCurrent(TP))return;
    TP.sourceOpen=node.open;
}
function tpCsvSource(state) {
    if(state.csvReading)return `Читаю: ${state.csvReading}`;
    if(state.csvFileName)return `${state.csvFileEdited?'Текст изменён после импорта':'Импортирован'}: ${state.csvFileName}`;
    return state.csv.trim()?'Используется введённый текст':'CSV ещё не выбран';
}
function tpChange(field,value,paint=true) {
    if (!TP || TP.busy || TP.pending) return;
    if(TP.remainder_source && ['scenario','delimiter'].includes(field))return;
    TP.remainderValidation=null;
    if(typeof tpDraftAssignmentClear==='function')tpDraftAssignmentClear(TP);
    if(field==='csv' && value!==TP.csv && TP.csvFileName)TP.csvFileEdited=true;
    TP[field]=value; TP.sourceOpen=true; TP.seq++; TP.preview=null; TP.trial=''; TP.commands={}; TP.readiness=null; TP.error=''; TP.wavePlan=null;
    if(field==='scenario' || field==='delimiter') TP.mapping={};
    if(paint) tpRender();
    else {
        if($('tpAccept')){$('tpAccept').disabled=true;$('tpAccept').hidden=true;}
        const launch=TP.root?.querySelector?.('.tp-launch-options');if(launch)launch.hidden=true;
        if($('tpPreview')) $('tpPreview').innerHTML='';
        if($('tpCsvSource')) $('tpCsvSource').textContent=tpCsvSource(TP);
        const check=$('tpPreviewButton');if(check){check.disabled=!TP.csv.trim();check.hidden=!TP.csv.trim();check.classList?.add('primary');}
    }
}
function tpMap(column,value) {
    if(!TP || TP.busy || TP.pending || TP.remainder_source)return;
    TP.mapping[column]=value; TP.seq++; TP.commands={}; TP.readiness=null; TP.trial=''; TP.wavePlan=null;
    if(TP.preview) TP.preview={...TP.preview,valid:false,rows:[]};
    tpRender();
}
async function tpFile(file) {
    if (!file || !TP || TP.busy || TP.pending) return;
    const state=TP;
    if(state.grid?.accountTargets || state.remainder_source) {
        state.error='Для другой таблицы начните отдельную подготовку. Здесь сохранены выбранные аккаунты и их телефоны.';
        tpRender();return;
    }
    // Invalidate the previous trial before reading a replacement file.
    tpChange('csv',state.csv,false);
    const seq=state.seq;
    if(file.size>1048576){state.error='Размер CSV — не больше 1 МБ.';tpRender();return;}
    state.busy=true;state.csvReading=file.name || 'CSV';tpRender();
    try {
        const text=await file.text();
        if(!tpCurrent(state)||seq!==state.seq)return;
        state.busy=false;state.csvReading='';state.mapping={};state.grid=null;tpChange('csv',text,false);
        state.csvFileName=file.name || 'CSV';state.csvFileEdited=false;tpRender();
        if(!text.trim()){state.error='Файл пуст. Выберите таблицу с заданиями.';tpRender();return;}
        // Preview and read-only preflight; accepting the trial still needs a click.
        await tpPreview();
    } catch(e){if(tpCurrent(state)&&seq===state.seq)state.error='Не удалось прочитать файл. Выберите файл ещё раз.';}
    finally {if(tpCurrent(state)&&seq===state.seq){state.busy=false;state.csvReading='';tpRender();}}
}
// A response belongs to the exact preparation that requested it, including
// inputs whose normal UI handlers invalidate seq. No serialization mutates it.
function tpPreviewInputKey(state) {
    return JSON.stringify([state.scenario,S.scenarios.find(s=>s.key===state.scenario)?.params,
        state.csv,state.delimiter,state.mapping,state.grid,state.assets,state.requirements,state.remainder_source,
        state.rollout_mode,state.wave_selection]);
}
function tpDiscardChangedPreview(state) {
    state.busy=false;state.preview=null;state.trial='';state.readiness=null;state.wavePlan=null;state.commands={};
    state.error='Данные изменились во время проверки. Проверьте таблицу заново.';
}
async function tpPreview() {
    const state=TP;
    if(!state || state.busy || state.pending || !tpCurrent(state) || !state.csv.trim())return;
    if(state.grid){
        const issue=tpDraftSchemaIssue(state);
        if(issue || !state.grid.rows.length){state.error=issue || 'Выберите телефоны в окне запуска.';tpRender();return;}
        tpDraftSync(state);
    }
    if(typeof tpDraftAssignmentClear==='function')tpDraftAssignmentClear(state);
    const seq=++state.seq; state.busy=true;state.error='';state.commands={};state.readiness=null;state.wavePlan=null;state.preview=null;state.remainderValidation=null;state.trial='';tpRender();
    let input=tpPreviewInputKey(state);
    const current=()=>tpCurrent(state) && seq===state.seq && input===tpPreviewInputKey(state) && !state.pending && !state.package;
    try {
        const data=await post('/api/task-packages/preview',tpPreviewPayload(state));
        if(!current())return;
        state.preview=data;
        // Only exact declared names are suggested; the server revalidates.
        if(!Object.keys(state.mapping).length && data.headers?.length){
            const params=S.scenarios.find(s=>s.key===state.scenario)?.params || {};
            for(const h of data.headers)state.mapping[h]=['serial','account_id'].includes(h)?h:Object.hasOwn(params,h)?'param:'+h:h.startsWith('param:')&&Object.hasOwn(params,h.slice(6))?h:'';
            input=tpPreviewInputKey(state);
            if(Object.values(state.mapping).some(Boolean)){
                const checked=await post('/api/task-packages/preview',tpPreviewPayload(state));
                if(!current())return;
                state.preview=checked;
            }
        }
        state.sourceOpen=!state.preview.valid;
        state.trial=state.preview.valid?state.preview.rows.find(r=>!r.errors?.length)?.row_id || '':'';
    } catch(e){if(current()){state.error=e.message;state.preview=null;state.trial='';}}
    finally {if(current()){
        state.busy=false;tpRender();
        // Only this explicit transition resets the source form's scroll position.
        if(state.preview?.valid && !state.error){
            $('mBody').scrollTop=0;
            (state.grid?$('tpDraftTable'):$('tpPreview'))?.focus({preventScroll:true});
            // Start the plan before readiness owns busy; either read may finish
            // first. Neither rendering nor this continuation can launch work.
            tpLoadWavePlan(true);
            if(current())await tpCheckReadiness('accept',false,false,true);
        }
    }else if(tpCurrent(state) && seq===state.seq && !state.pending && !state.package){
        tpDiscardChangedPreview(state);if(typeof document!=='undefined')tpAutoRender(state,false);else tpRender();
    }}
}
// Diagnostics describe observations only. Launch always needs a separate click;
// pending mutations bypass this read-only step to recover the original command.
// Accepted conditions are immutable. They remain diagnostic advice,
// while subsequent commands compare the same conditions after reopening.
function tpHydratePackage(state,pkg) {
    if(typeof tpDraftAssignmentClear==='function')tpDraftAssignmentClear(state);
    state.package=pkg;
    if(state.cancelIntent && !tpCancelIntentCurrent(state,state.cancelIntent))state.cancelIntent=null;
    const rules=pkg.requirements;
    state.requirements={min_api:rules?.min_api==null?'':String(rules.min_api),
        emulator_policy:rules?.emulator_policy || 'unspecified',
        apps:Array.isArray(rules?.apps)?rules.apps.map(app=>({...app})):[]};
}
function tpRequirements(state) {
    if(state.package)return {value:state.package.requirements || null,error:''};
    const draft=state.requirements || {min_api:'',emulator_policy:'unspecified',apps:[]};
    const min=String(draft.min_api ?? '').trim(),policy=draft.emulator_policy || 'unspecified';
    if(min && (!/^\d{1,3}$/.test(min) || Number(min)<1 || Number(min)>999))return {error:'Минимальный API: целое число от 1 до 999.'};
    if(!['unspecified','physical_only'].includes(policy))return {error:'Выберите ограничение для эмуляторов.'};
    if(!Array.isArray(draft.apps) || draft.apps.length>8)return {error:'Можно указать до 8 приложений.'};
    const apps=[],seen=new Set();
    for(const row of draft.apps){
        const name=String(row.package || '').trim(),version=String(row.version_code ?? '').trim();
        if(!name && !version)continue;
        if(name.length>200 || !/^[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z][A-Za-z0-9_]*)+$/.test(name))return {error:'Укажите package приложения, например com.example.app.'};
        if(!/^\d{1,24}$/.test(version))return {error:'Укажите точный versionCode: от 1 до 24 цифр.'};
        if(seen.has(name))return {error:'Приложение повторяется. Оставьте одну версию для каждого package.'};
        seen.add(name);apps.push({package:name,version_code:version.replace(/^0+(?=\d)/,'')});
    }
    apps.sort((a,b)=>a.package<b.package?-1:a.package>b.package?1:0);
    return {value:min || apps.length || policy!=='unspecified'?{schema:1,...(min?{min_api:Number(min)}:{}),apps,emulator_policy:policy}:null,error:''};
}
function tpAcceptedRequirementsHtml(state) {
    const pkg=state.package,rules=pkg.requirements;
    const parts=[...(rules?.min_api!=null?[`Android API ≥ ${rules.min_api}`]:[]),
        ...(rules?.apps || []).map(app=>`${app.package} · versionCode ${app.version_code}`),
        ...(rules?.emulator_policy==='physical_only'?['Только физические устройства']:rules?.emulator_policy==='allow'?['Эмуляторы разрешены']:[])];
    return `<details class="tp-requirements tp-requirements-accepted"><summary>Условия принятого запуска <span>${rules?'Сохранены':'Не заданы'}</span></summary>
      ${parts.length?`<ul class="tp-accepted-rules">${parts.map(part=>`<li>${esc(part)}</li>`).join('')}</ul>`:'<p class="tp-readiness-meta">При принятии запуска условия не были заданы.</p>'}
      <p class="tp-readiness-meta">Эти условия используются при следующих запусках и повторах. Изменить их можно в новом запуске. Расхождение не блокирует запуск.</p>
      ${pkg.requirements_revision?`<p class="tp-readiness-meta tp-requirements-revision">Версия условий: <code>${esc(pkg.requirements_revision)}</code></p>`:''}
      <button type="button" class="sm" onclick="tpOpen(TP.package.scenario)"${state.busy?' disabled':''}>Импортировать CSV</button></details>`;
}
function tpRequirementsHtml(state) {
    if(state.package)return tpAcceptedRequirementsHtml(state);
    const draft=state.requirements || {min_api:'',emulator_policy:'unspecified',apps:[]},validation=tpRequirements(state),disabled=state.busy?' disabled':'';
    return `<details id="tpRequirements" class="tp-requirements"${state.requirementsOpen?' open':''} ontoggle="if(this === $('tpRequirements'))TP.requirementsOpen=this.open"><summary>Условия проверки <span id="tpRequirementsSummary">${validation.error?'Проверьте поля':validation.value?'Заданы':'Не заданы'}</span></summary>
      <p class="tp-readiness-meta">Необязательно. Условия сохранятся с запуском для следующих запусков и повторов. После принятия изменить их можно в новом запуске. Расхождение не блокирует запуск.</p>
      <div class="tp-requirements-fields"><label for="tpRequirementsApi">Минимальный Android API<input id="tpRequirementsApi" type="text" inputmode="numeric" maxlength="3" placeholder="Например, 33" value="${esc(draft.min_api)}" oninput="tpRequirementsEdit('min_api',this.value)" aria-describedby="tpRequirementsError"${disabled}></label>
      <label for="tpRequirementsEmulator">Эмуляторы<select id="tpRequirementsEmulator" onchange="tpRequirementsEdit('emulator_policy',this.value)"${disabled}><option value="unspecified"${draft.emulator_policy!=='physical_only'?' selected':''}>Без ограничений</option><option value="physical_only"${draft.emulator_policy==='physical_only'?' selected':''}>Только физические устройства</option></select></label></div>
      <p class="tp-readiness-meta">Можно добавить до 8 приложений. Укажите ID и внутренний номер сборки, например 42.</p>
      <div class="tp-requirements-apps">${draft.apps.map((app,i)=>`<div class="tp-requirements-app"><label for="tpRequirementsPackage${i}">ID приложения ${i+1} (package)<input id="tpRequirementsPackage${i}" type="text" maxlength="200" spellcheck="false" autocomplete="off" placeholder="com.example.app" value="${esc(app.package)}" oninput="tpRequirementsEdit('package',this.value,${i})" aria-describedby="tpRequirementsError"${disabled}></label><label for="tpRequirementsVersion${i}">Номер сборки (versionCode)<input id="tpRequirementsVersion${i}" type="text" inputmode="numeric" maxlength="24" placeholder="42" value="${esc(app.version_code)}" oninput="tpRequirementsEdit('version_code',this.value,${i})" aria-describedby="tpRequirementsError"${disabled}></label><button type="button" class="sm" onclick="tpRequirementsRemove(${i})" aria-label="Убрать приложение ${i+1}"${disabled}>Убрать</button></div>`).join('')}</div>
      <button id="tpRequirementsAdd" type="button" class="sm" onclick="tpRequirementsAdd()"${state.busy || draft.apps.length>=8?' disabled':''}>Добавить приложение</button>
      <p id="tpRequirementsError" class="tp-error" role="status"${validation.error?'':' hidden'}>${esc(validation.error)}</p></details>`;
}
function tpRequirementsEdit(field,value,index) {
    const state=TP;if(!state || state.package || state.busy || state.pending || !tpCurrent(state))return;
    state.requirements ||= {min_api:'',emulator_policy:'unspecified',apps:[]};
    if(index!==undefined){if(!state.requirements.apps[index] || !['package','version_code'].includes(field))return;state.requirements.apps[index][field]=value;}
    else if(['min_api','emulator_policy'].includes(field))state.requirements[field]=value;
    else return;
    tpRequirementsInvalidate(state);
}
function tpRequirementsInvalidate(state) {
    if(typeof tpDraftAssignmentClear==='function')tpDraftAssignmentClear(state);
    state.seq++;state.readiness=null;state.commands={};
    const validation=tpRequirements(state),error=$('tpRequirementsError');
    if(error){error.textContent=validation.error;error.hidden=!validation.error;}
    const summary=$('tpRequirementsSummary');if(summary)summary.textContent=validation.error?'Проверьте поля':validation.value?'Заданы':'Не заданы';
    const results=$('tpReadinessResults');if(results)results.innerHTML='<p class="tp-readiness-meta" role="status">Условия изменены. Проверьте телефоны заново.</p>';
    // Replace only action buttons, keeping the edited field and caret intact.
    for(const button of $('mActs')?.querySelectorAll?.('[data-tp-launch]') || []){
        button.outerHTML=tpLaunchButton(state,button.dataset.tpLaunch,button.dataset.tpLabel,button.id);
    }
}
function tpRequirementsAdd() {
    const state=TP;if(!state || state.package || state.busy || state.pending)return;
    state.requirements ||= {min_api:'',emulator_policy:'unspecified',apps:[]};
    if(state.requirements.apps.length>=8)return;
    state.requirements.apps.push({package:'',version_code:''});state.requirementsOpen=true;
    tpRequirementsInvalidate(state);tpRender();$('tpRequirementsPackage'+(state.requirements.apps.length-1))?.focus();
}
function tpRequirementsRemove(index) {
    const state=TP;if(!state || state.package || state.busy || state.pending || !state.requirements?.apps[index])return;
    state.requirements.apps.splice(index,1);state.requirementsOpen=true;
    tpRequirementsInvalidate(state);tpRender();$('tpRequirementsAdd')?.focus();
}
function tpRequirementsStatus(device,configured=false) {
    const status=device.requirements_check?.status;
    return ['matched','mismatch','unknown','not_configured'].includes(status)?status:configured?'unknown':'not_configured';
}
function tpRequirementsReason(reason) {
    const labels={below_required_api:'API ниже заданного минимума',minimum_api_met:'Минимальный API соблюдён',api_unavailable:'API не удалось прочитать',
        version_unavailable:'Версию не удалось прочитать',version_differs:'Версия отличается',exact_version_matched:'Точная версия совпала',
        emulator_hints_found:'Найдены признаки эмулятора',physical_device_not_confirmed:'Тип устройства не подтверждён',emulators_allowed:'Эмуляторы разрешены',
        invalid_observation_time:'Время измерения неизвестно',stale_observation:'Измерение устарело',timeout:'Время проверки истекло',read_error:'Не удалось прочитать данные',offline:'Устройство не подключено'};
    return Object.hasOwn(labels,reason)?labels[reason]:String(reason).slice(0,256);
}
function tpRequirementsResult(device,configured=false) {
    const result=device.requirements_check,status=tpRequirementsStatus(device,configured);
    if(status==='not_configured')return '';
    const names={matched:'Условия совпали',mismatch:'Есть расхождения',unknown:'Не хватает данных',not_applicable:'Без ограничения'};
    const value=(item)=>item==null?'неизвестно':({physical_only:'только физические устройства',hints_found:'найдены признаки эмулятора',not_observed:'признаки не обнаружены — тип не подтверждён',unknown:'неизвестно',allow:'разрешены',unspecified:'без ограничений'})[item] || String(item).slice(0,500);
    const checks=Array.isArray(result?.checks)?result.checks.slice(0,10):[];
    return `<div class="tp-requirements-result tp-requirements-${status}"><strong>${names[status]}</strong>
      ${status==='matched'?'<details class="tp-requirements-matched-details"><summary>Что проверено</summary>':''}
      ${checks.map(check=>{
        const id=typeof check.id==='string'?check.id:'',label=id==='min_api'?'Минимальный API':id==='emulator_policy'?'Эмуляторы':id.startsWith('app:')?id.slice(4,204)+' · versionCode':'Условие';
        const checkStatus=Object.hasOwn(names,check.status)?check.status:'unknown';
        return `<div class="tp-requirements-check" data-tp-key="check:${esc(check.id || label)}"><p><b>${esc(label)}</b> · ${names[checkStatus]}</p><p>Ожидается: ${esc(value(check.expected))} → измерено: ${esc(value(check.observed))}</p>${typeof check.action==='string' && check.action?`<p>${esc(check.action.slice(0,500))}</p>`:''}<details><summary>Когда и как проверено</summary><p class="tp-readiness-meta">${esc(tpReadinessTime(check.observed_at))} · ${esc(typeof check.method==='string'?check.method.slice(0,256):'Способ неизвестен')}</p>${typeof check.reason==='string' && check.reason?`<p class="tp-readiness-meta">Причина: ${esc(tpRequirementsReason(check.reason))}</p>`:''}</details></div>`;
      }).join('')}
      ${!checks.length?'<p class="tp-readiness-meta">Сравнение условий не получено. Повторите проверку.</p>':''}
      ${typeof result?.requirements_revision==='string'?`<details class="tp-requirements-revision"><summary>Версия условий проверки</summary><code>${esc(result.requirements_revision.slice(0,128))}</code></details>`:''}${status==='matched'?'</details>':''}</div>`;
}
function tpRequirementsOverview(devices,configured) {
    if(!configured)return '<p class="tp-readiness-meta">Требования не заданы. Показаны измерения окружения.</p>';
    const counts=devices.reduce((all,device)=>{const status=tpRequirementsStatus(device,true);all[status]=(all[status] || 0)+1;return all;},{});
    return `<div class="tp-requirements-overview" role="status">${[['mismatch','Есть расхождения'],['unknown','Не хватает данных'],['matched','Условия совпали'],['not_configured','Требования не заданы']].filter(([status])=>counts[status]).map(([status,label])=>`<strong class="tp-requirements-${status}">${label}: ${counts[status]}</strong>`).join('')}</div>`;
}
function tpReadinessScope(state,action) {
    let rows, revision;
    if(action==='accept') {
        if(!state.preview?.valid || !state.trial)return null;
        rows=state.preview.rows || []; revision=state.preview.preview_revision;
    } else {
        const pkg=state.package;
        if(!pkg || (action==='start'?!pkg.can_start:action==='retry-failed'?!pkg.can_retry:true))return null;
        rows=(pkg.rows || []).filter(r=>action==='start'?r.status==='pending' && (pkg.rollout_mode!=='waves' || pkg.next_wave_row_ids?.includes(r.row_id)):r.retry_eligible);
        revision=pkg.package_id+':'+pkg.manifest_revision+':'+(pkg.requirements_revision || '')+':'+(pkg.next_wave_index || '')+':'+rows.map(r=>r.row_id).join(',');
    }
    const serials=[...new Set(rows.map(r=>r.serial).filter(s=>typeof s==='string' && s.length))];
    const requirements=tpRequirements(state);
    return serials.length && serials.length<=200?{serials,requirements:requirements.value,key:JSON.stringify([action,revision,serials,requirements.error?state.requirements:requirements.value])}:null;
}
function tpReadinessFor(state,action) {
    const result=state.readiness;
    if(!result || result.key!==tpReadinessScope(state,action)?.key)return null;
    // Expiry is checked on interaction, without a timer replacing focused UI.
    const elapsed=Date.now()-result.receivedAt,age=elapsed+(result.observationAgeMs || 0);
    return result.loading || (Number.isFinite(age) && elapsed>=0 && age>=0 && age<TP_READINESS_TTL_MS)?result:null;
}
function tpLaunchButton(state,action,label,id='') {
    const result=tpReadinessFor(state,action),ready=result && !result.loading;
    const blocked=state.busy || !!tpRequirements(state).error || !tpReadinessScope(state,action) || (action==='accept' && (tpWaveBlocked(state) || (!state.pending && state.grid?.accountTargets && !!tpDraftSchemaIssue(state)))) || (ready && result.hasErrors && !result.acknowledged);
    const title=result?.loading?'Проверяю телефоны…':!ready?(action==='accept'?'Проверить телефоны перед пробой':action==='start'?'Проверить телефоны перед запуском':'Проверить телефоны перед повтором'):label;
    return `<button data-tp-launch="${action}" data-tp-label="${esc(label)}"${id?` id="${id}"`:''} class="${action==='retry-failed'?'':'primary'}" onclick="tpPrepareCommand('${action}')"${blocked?' disabled':''}>${title}</button>`;
}
function tpReadinessAcknowledge(value) {
    if(!TP || TP.busy || TP.pending || !TP.readiness || !tpCurrent(TP))return;
    TP.readiness.acknowledged=value===true;tpRender();
    $('tpReadinessConsent')?.focus();
}
async function tpPrepareCommand(action) {
    const state=TP;
    if(!state || state.busy || state.cancelIntent || state.package?.cancelled || !tpCurrent(state))return;
    if(state.pending)return tpResume();
    if(action==='accept' && state.grid?.accountTargets) {
        const issue=tpDraftSchemaIssue(state);
        if(issue){state.error=issue;tpRender();return;}
    }
    if(tpRequirements(state).error || (action==='accept' && tpWaveBlocked(state)))return;
    if(!tpReadinessScope(state,action))return;
    const result=tpReadinessFor(state,action);
    if(!result)return tpCheckReadiness(action);
    if(result.loading || (result.hasErrors && !result.acknowledged))return;
    return tpCommand(action);
}
async function tpCheckReadiness(action,force=false,automatic=false,preserveView=false) {
    const state=TP;
    if(!state || state.busy || state.pending || !tpCurrent(state))return;
    const scope=tpReadinessScope(state,action);if(!scope || tpRequirements(state).error)return;
    if(state.package && !automatic)state.resultDetailsOpen=true;
    const seq=++state.seq,generation=state.auto?.generation;
    const input=preserveView?tpPreviewInputKey(state):null,preview=state.preview,trial=state.trial;
    const render=()=> (automatic || preserveView) && typeof document!=='undefined'?tpAutoRender(state,!preserveView):tpRender();
    const current=()=>tpCurrent(state) && seq===state.seq && scope.key===tpReadinessScope(state,action)?.key
        && (!preserveView || (input===tpPreviewInputKey(state) && preview===state.preview && trial===state.trial && !state.pending && !state.package))
        && (!automatic || (tpAutoVisible(state) && generation===state.auto?.generation && !state.auto.stopped));
    const result={...scope,action,loading:true,devices:[],error:'',hasErrors:false,acknowledged:false};
    state.readiness=result;state.busy=true;state.error='';render();
    const requestedAt=Date.now();
    try {
        const data=await post('/api/devices/readiness',{serials:scope.serials,force:force===true,...(scope.requirements?{requirements:scope.requirements}:{})});
        if(!current())return;
        result.receivedAt=Date.now();
        result.receipt_id=typeof data?.receipt_id==='string' && data.receipt_id.length<=128?data.receipt_id:null;
        result.receipt_saved=data?.receipt_saved===true;
        result.devices=scope.serials.map(serial=>{
            const item=data?.devices?.[serial];
            const valid=item && ['measured','partial','offline','error'].includes(item.status)
                && (!['measured','partial'].includes(item.status) || (item.report && typeof item.report==='object'));
            if(valid && ['measured','partial'].includes(item.status) && tpObservationAge(item)===null)
                return {status:'error',error:{message:'Время измерения неизвестно. Проверьте телефон заново.'},serial};
            return {...(valid?item:{status:'error',error:{message:'Нет результата проверки. Повторите проверку.'}}),serial};
        });
        result.observationAgeMs=Math.max(0,...result.devices.map(d=>['measured','partial'].includes(d.status)?tpReadinessResponseAge(d,data,requestedAt,result.receivedAt) || 0:0));
        result.hasErrors=result.devices.some(d=>['offline','error'].includes(d.status));
    } catch(e) {
        if(current()){result.error=e.message || 'Проверка недоступна. Повторите запрос.';result.hasErrors=true;}
    } finally {
        if(current()){if(result.receivedAt===undefined)result.receivedAt=Date.now();result.loading=false;state.busy=false;render();if(!automatic && !preserveView)$('tpReadinessHeading')?.focus();}
        else if(preserveView && tpCurrent(state) && seq===state.seq && state.readiness===result && !state.pending && !state.package){
            tpDiscardChangedPreview(state);render();
        }
    }
}
function tpObservationAge(item) {
    if(Object.hasOwn(item,'age_ms'))return Number.isFinite(item.age_ms) && item.age_ms>=0?item.age_ms:null;
    // Older servers expose only wall-clock observation time. Do not silently
    // replace missing/future timestamps with receipt time.
    const measured=Date.parse(item.checked_at),age=Date.now()-measured;
    return Number.isFinite(age) && age>=0?age:null;
}
function tpReadinessResponseAge(item,data,requestedAt,receivedAt) {
    const age=tpObservationAge(item);
    if(age===null || !Object.hasOwn(item,'age_ms'))return age;
    const elapsed=receivedAt-requestedAt;
    if(!Number.isFinite(elapsed) || elapsed<0)return Infinity;
    // age_ms already includes the server's batch wait. Add the remaining
    // round-trip time (including receipt persistence/transport), conservatively.
    // Legacy wall-clock ages above already include transport and must not double.
    const measured=Number.isFinite(data?.elapsed_ms) && data.elapsed_ms>=0?data.elapsed_ms:0;
    return age+Math.max(0,elapsed-measured);
}
function tpReadinessTime(value) {
    const date=new Date(value);
    return value && Number.isFinite(date.getTime())?date.toLocaleString('ru-RU'):'Время неизвестно';
}
function tpReadinessEvidenceLabel(id) {
    const labels={adb_uid:'UID ADB',adb_shell_root:'Root у ADB shell',su_present:'su в PATH',
        'os.release':'Android','os.sdk':'Уровень API','os.security_patch':'Обновление безопасности',
        'build.type':'Тип сборки','build.tags':'Метки сборки','build.debuggable':'Отладочная сборка',
        selinux:'SELinux',emulator:'Признаки эмулятора','boot.verified_boot':'Состояние загрузки',
        'boot.bootloader_locked':'Загрузчик заблокирован','settings.adb_enabled':'ADB по USB',
        'settings.development_settings_enabled':'Настройки разработчика',root_granted:'Root у приложения',
        play_integrity:'Play Integrity',server_acceptance:'Допуск сервером'};
    return Object.hasOwn(labels,id)?labels[id]:'Неизвестный сигнал';
}
function tpReadinessEvidenceIntegration(id) {
    return ['root_granted','play_integrity','server_acceptance'].includes(id);
}
function tpReadinessEvidenceValue(value,status='measured') {
    if(status!=='measured' || value==null || value==='unknown')return 'неизвестно';
    if(typeof value==='boolean')return value?'да':'нет';
    if(Array.isArray(value))return value.filter(v=>typeof v==='string').slice(0,8).join(', ') || 'нет';
    if(typeof value==='object') {
        if(value.status==='hints_found') {
            const labels={qemu_property:'свойство QEMU',emulator_hardware:'оборудование эмулятора',
                emulator_model:'модель эмулятора',emulator_manufacturer:'производитель эмулятора'};
            const hints=Array.isArray(value.hints)?[...new Set(value.hints.slice(0,16))]
                .filter(key=>typeof key==='string' && Object.hasOwn(labels,key)).map(key=>labels[key]):[];
            return hints.length?hints.join(', '):'есть признаки; основания неизвестны';
        }
        return value.status==='not_observed'?'не обнаружены':'неизвестно';
    }
    return ['string','number'].includes(typeof value)?String(value).slice(0,256):'неизвестно';
}
function tpReadinessEvidenceSignals(report) {
    return Array.isArray(report?.signals)?report.signals.filter(s=>s && typeof s.id==='string').slice(0,18):[];
}
function tpReadinessEvidenceChanges(device) {
    return Array.isArray(device.history?.changes)?device.history.changes.filter(c=>c && typeof c.signal_id==='string').slice(0,18):[];
}
function tpReadinessEvidenceStatus(device) {
    return ['measured','partial','offline','error'].includes(device.status)?device.status:'error';
}
function tpReadinessEvidenceUnknowns(device) {
    return tpReadinessEvidenceSignals(device.report).filter(s=>!tpReadinessEvidenceIntegration(s.id) &&
        (s.status!=='measured' || s.value==null || s.value==='unknown' || s.value?.status==='unknown'));
}
function tpReadinessEvidencePriority(device) {
    const status=tpReadinessEvidenceStatus(device);
    if(status==='error' || status==='offline')return 0;
    if(status==='partial' || tpReadinessEvidenceUnknowns(device).length)return 1;
    return tpReadinessEvidenceChanges(device).length?2:3;
}
function tpReadinessFacts(report) {
    if(!report)return '';
    const known=tpReadinessEvidenceValue;
    return `Android ${known(report.os?.release)}, API ${known(report.os?.sdk)} · Патч: ${known(report.os?.security_patch)}\nRoot ADB shell: ${known(report.adb_shell_root)} · su в PATH: ${known(report.su_present)}\nSELinux: ${known(report.selinux)} · Verified Boot: ${known(report.boot?.verified_boot)} · Загрузчик заблокирован: ${known(report.boot?.bootloader_locked)}`;
}
function tpReadinessEvidenceTechnical(report) {
    const signals=tpReadinessEvidenceSignals(report);
    const group=(integration)=>signals.filter(s=>tpReadinessEvidenceIntegration(s.id)===integration).map(s=>{
        const known=s.status==='measured' && !integration && s.value!=null && s.value!=='unknown' && s.value?.status!=='unknown';
        const confidence=known?({high:'высокая',medium:'средняя',none:'нет данных'}[s.confidence]):'нет данных';
        const method=typeof s.method==='string' && s.method!=='not_checked'?s.method.slice(0,256):'не проверено';
        return `<div class="tp-readiness-evidence-signal"><strong>${esc(tpReadinessEvidenceLabel(s.id))}: ${esc(tpReadinessEvidenceValue(s.value,known?'measured':'unknown'))}</strong><p class="tp-readiness-meta">Способ: ${esc(method)}. Уверенность: ${esc(typeof confidence==='string'?confidence:'неизвестно')}.</p>${typeof s.action==='string'?`<p class="tp-readiness-meta">${esc(s.action.slice(0,500))}</p>`:''}</div>`;
    }).join('');
    return `<details class="tp-readiness-evidence-technical"><summary>Измерения и способы проверки</summary><p class="tp-readiness-facts">${esc(tpReadinessFacts(report))}</p>
      ${signals.length?`<p class="tp-readiness-meta">Уверенность относится к измерению, а не к допуску приложением.</p><div class="tp-readiness-evidence-signals">${group(false)}</div>${signals.some(s=>tpReadinessEvidenceIntegration(s.id))?`<div class="tp-readiness-evidence-integration"><strong>Нужна проверка внутри приложения</strong><p class="tp-readiness-meta">Эти данные нельзя получить текущим измерением ADB shell.</p>${group(true)}</div>`:''}`:''}</details>`;
}
function tpReadinessEvidenceDevice(device,names,configured=false,label=device.serial,followup='') {
    const status=tpReadinessEvidenceStatus(device),unknowns=tpReadinessEvidenceUnknowns(device),changes=tpReadinessEvidenceChanges(device);
    return `<li data-tp-key="device:${esc(device.serial)}"><div class="tp-readiness-device"><strong>${esc(label)}</strong><span class="tp-readiness-status tp-readiness-${status}">${names[status]}</span></div>
      <p class="tp-readiness-meta">${esc(tpReadinessTime(device.checked_at))}${device.cached?' · Из кеша':''}</p>
      ${tpRequirementsResult(device,configured)}
      ${device.error || status==='error' || status==='offline'?`<p class="tp-error">${esc(device.error?.message || 'Данные недоступны. Повторите проверку.')}</p>`:''}
      ${unknowns.length?`<p class="tp-readiness-evidence-unknown">Не удалось измерить: ${esc(unknowns.map(s=>tpReadinessEvidenceLabel(s.id)).join(', '))}.</p>`:status==='partial'?'<p class="tp-readiness-evidence-unknown">Часть локальных данных недоступна.</p>':''}
      ${changes.length?`<div class="tp-readiness-evidence-changes"><p class="tp-readiness-meta">С прошлого измерения:</p>${changes.map(c=>`<p>${esc(tpReadinessEvidenceLabel(c.signal_id))}: ${esc(tpReadinessEvidenceValue(c.before,c.before_status))} → ${esc(tpReadinessEvidenceValue(c.after,c.after_status))}${c.before_status==='measured' && c.after_status!=='measured'?'<small>Потеря измерения — это не исчезновение признака.</small>':''}</p>`).join('')}</div>`:''}
      ${device.history?.saved===false && device.history.error_code==='storage_unavailable'?'<p class="tp-readiness-meta">Измерение получено, но историю сохранить не удалось.</p>':''}
      ${device.report?tpReadinessEvidenceTechnical(device.report):''}${followup}</li>`;
}
function tpReadinessHtml(state,action) {
    const scope=tpReadinessScope(state,action);if(!scope)return '';
    const result=tpReadinessFor(state,action);
    const names={measured:'Измерено',partial:'Часть данных',offline:'Не подключён',error:'Ошибка проверки'};
    const priority=d=>Math.min(tpReadinessEvidencePriority(d),scope.requirements && ['mismatch','unknown'].includes(tpRequirementsStatus(d,true))?1:3);
    const devices=Array.isArray(result?.devices)?[...result.devices].sort((a,b)=>priority(a)-priority(b)):[];
    const counts=devices.reduce((all,d)=>{const status=tpReadinessEvidenceStatus(d);all[status]=(all[status] || 0)+1;return all;},{});
    const incomplete=devices.some(d=>tpReadinessEvidencePriority(d)===1),attention=devices.some(d=>tpReadinessEvidencePriority(d)<3 || (scope.requirements && ['mismatch','unknown'].includes(tpRequirementsStatus(d,true))));
    return `<section class="tp-readiness" aria-labelledby="tpReadinessHeading" aria-busy="${!!result?.loading}">
      <div class="tp-readiness-head"><h4 id="tpReadinessHeading" tabindex="-1">Проверка телефонов · ${scope.serials.length}</h4>${result && !result.loading && (!state.package || attention || result.hasErrors)?`<button class="sm" onclick="tpCheckReadiness('${action}',true)"${state.busy?' disabled':''}>Проверить заново</button>`:''}</div>
      ${tpRequirementsHtml(state)}<div id="tpReadinessResults" class="tp-requirements-results">
      ${!result?'<p class="tp-readiness-meta">Снимок окружения выбранных телефонов перед запуском.</p>':result.loading?'<p role="status">Читаю окружение телефонов… Обычно до 20 секунд. Задания не запускаются.</p>':`
      ${result.error?`<p class="tp-error" role="alert">Проверка не завершена: ${esc(result.error)}</p>`:''}
      ${!result.error && result.receipt_saved===false?'<p class="tp-readiness-meta">Проверка получена, но сохранить её для истории запуска не удалось.</p>':''}
      ${devices.length?`${tpRequirementsOverview(devices,!!scope.requirements)}${scope.requirements?'':`<div class="tp-readiness-counts" role="status">${['error','offline','partial','measured'].filter(status=>counts[status]).map(status=>`<span class="tp-readiness-status tp-readiness-${status}">${names[status]}: ${counts[status]}</span>`).join('')}</div>`}
      ${incomplete?'<p class="tp-readiness-evidence-unknown">Данные получены частично: часть локальных полей недоступна. Это не означает отказ сервера.</p>':''}
      <details class="tp-readiness-details"${attention || result.hasErrors?' open':''}><summary>Результаты по телефонам${attention?' · требуют внимания':''}</summary><ul>${devices.map(d=>tpReadinessEvidenceDevice(d,names,!!scope.requirements,d.serial,scope.requirements && result.receipt_saved && typeof dfInlineHtml==='function'?dfInlineHtml(state,{receipt_id:result.receipt_id,serial:d.serial},d):'')).join('')}</ul></details>`:''}
      ${result.hasErrors?`<label class="tp-readiness-consent"><input id="tpReadinessConsent" type="checkbox" onchange="tpReadinessAcknowledge(this.checked)"${result.acknowledged?' checked':''}${state.busy?' disabled':''}><span>Продолжить без полной диагностики. Недоступные телефоны могут не запуститься.</span></label>`:`<p class="tp-readiness-meta">${incomplete?'Проверка завершена с неполными данными.':'Измерение завершено.'} Для запуска нажмите отдельную кнопку ниже.</p>`}`}
      </div><p class="tp-readiness-meta">${scope.requirements?'Сравниваем только выбранные условия. Допуск приложения, сервера и Play Integrity неизвестны.':'Это измерения ADB shell. Root приложения, Play Integrity и допуск сервером не проверены; неизвестное значение не означает отказ.'}</p></section>`;
}
function tpCanCancel(pkg) {
    return !!pkg && !pkg.cancelled && (pkg.rows || []).some(row=>!tpTransferredTo(row) && ['pending','queued','running','preparing','executing','held','parked'].includes(row.status));
}
function tpCancelIntentCurrent(state,intent) {
    return !!intent && state.cancelIntent===intent && intent.owner===state && intent.root===state.root
        && tpCurrent(state) && intent.package_id===state.package?.package_id
        && intent.manifest_revision===state.package?.manifest_revision && tpCanCancel(state.package);
}
function tpCancelDismiss(state,intent) {
    if(!tpCancelIntentCurrent(state,intent) || state.busy || state.pending)return;
    state.cancelIntent=null;tpRender();
    ($('tpCancelOpen') || $('tpPackageSummary'))?.focus({preventScroll:true});
}
async function tpCommand(action,cancelIntent=null) {
    const state=TP;
    if(!state || state.busy || !tpCurrent(state))return;
    if(action==='accept' && !state.pending && state.grid?.accountTargets) {
        const issue=tpDraftSchemaIssue(state);
        if(issue){state.error=issue;tpRender();return;}
    }
    if(action==='accept' && (!state.preview?.valid || !state.trial || tpWaveBlocked(state)))return;
    const pkg=state.package;
    if(action!=='accept' && !pkg)return;
    if(action==='cancel') {
        if(state.pending || !tpCanCancel(pkg))return;
        if(cancelIntent) {
            if(!tpCancelIntentCurrent(state,cancelIntent))return;
            // Consume before creating/persisting a command; stale clicks cannot resend.
            state.cancelIntent=null;
        } else {
            if(tpCancelIntentCurrent(state,state.cancelIntent))return;
            state.cancelIntent={owner:state,root:state.root,package_id:pkg.package_id,manifest_revision:pkg.manifest_revision};
            tpRender();$('tpCancelPrompt')?.scrollIntoView?.({block:'nearest'});$('tpCancelKeep')?.focus({preventScroll:true});return;
        }
    } else if(state.cancelIntent || pkg?.cancelled)return;
    const selection=state.rollout_mode==='waves'?(state.wave_selection || 'csv'):'csv';
    const key=action==='accept'?`accept:${state.preview.preview_revision}:${state.trial}:${state.rollout_mode}:${selection}:${!!state.failure_pause}`:`${action}:${pkg.manifest_revision}:${pkg.next_wave_index || ''}`;
    const rules=tpRequirements(state).value,receipt=action==='cancel'?null:tpReadinessFor(state,action)?.receipt_id;
    const command=state.commands[key] || (state.commands[key]=crypto.randomUUID());
    const payload=action==='accept'?{preview_id:state.preview.preview_id,preview_revision:state.preview.preview_revision,trial_row_id:state.trial,rollout_mode:state.rollout_mode || 'all',wave_size:5,wave_selection:selection,...(selection==='representative'?{plan_revision:tpWavePlanFor(state).plan_revision}:{}),command_id:command}:
        {manifest_revision:pkg.manifest_revision,command_id:command,...(action==='start' && pkg.rollout_mode==='waves'?{wave_index:pkg.next_wave_index}:{})};
    if(action==='accept' && rules)payload.requirements=JSON.parse(JSON.stringify(rules));
    if(action==='accept' && state.failure_pause)payload.failure_pause={version:1,same_failure_limit:3};
    if(receipt)payload.readiness_receipt_id=receipt;
    if(state.pending) return tpResume();
    const pending={action,package_id:pkg?.package_id || '',payload};
    try {tpPendingSave(pending);} catch(e){state.error=e.message;tpRender();return;}
    if(typeof tpDraftRememberCommand==='function')tpDraftRememberCommand(state,pending);
    state.pending=pending;
    const sending=tpSend(state,pending);
    if(action==='cancel')$('tpRecoveryHeading')?.focus({preventScroll:true});
    return sending;
}
function tpReviewOpen(rowId) {
    const state=TP,row=state?.package?.rows?.find(r=>r.row_id===rowId);
    if(!state || !tpCurrent(state) || state.busy || state.pending || !row?.can_reconcile)return;
    state.reviewError='';state.review={row_id:row.row_id,job_id:row.job_id || row.attempts?.at(-1)?.job_id,evidence:'',confirmed:false};
    tpRender();$('tpReviewEvidence')?.focus();
}
function tpReviewClose() {
    if(!TP || !tpCurrent(TP) || TP.busy)return;
    const id=TP.review?.row_id;TP.review=null;tpRender();
    if(id)tpInspectRow(id);
}
function tpReviewChange(field,value) {
    if(!TP?.review || !tpCurrent(TP) || TP.busy)return;
    if(field==='evidence')TP.review.evidence=String(value).slice(0,2000);
    if(field==='confirmed')TP.review.confirmed=value===true;
}
function tpReviewHtml(state) {
    const review=state.review,row=state.package?.rows?.find(r=>r.row_id===review?.row_id);
    if(!review || !row?.can_reconcile)return '';
    return `<section class="tp-review" aria-labelledby="tpReviewTitle"><h4 id="tpReviewTitle">Проверка результата · строка ${esc(row.line)}</h4>
      <p id="tpReviewHelp">Проверьте в нужном аккаунте, что вся задача строки выполнена. Например, найдите отправленное сообщение или публикацию. Эта строка повторно не запустится; оставшиеся строки запускаются отдельно. Не сохраняйте пароли и токены.</p>
      <label for="tpReviewEvidence">Что подтверждает выполнение?</label><textarea id="tpReviewEvidence" rows="3" required minlength="10" maxlength="2000" aria-describedby="tpReviewHelp tpReviewError" aria-invalid="${!!state.reviewError}" oninput="tpReviewChange('evidence',this.value)">${esc(review.evidence)}</textarea>
      <label class="tp-readiness-consent"><input type="checkbox" onchange="tpReviewChange('confirmed',this.checked)"${review.confirmed?' checked':''}><span>Я проверил весь результат этой строки во внешнем приложении.</span></label>
      <p id="tpReviewError" class="tp-error" role="alert"${state.reviewError?'':' hidden'}>${esc(state.reviewError || '')}</p>
      <div class="tp-review-actions"><button type="button" class="primary" onclick="tpReconcile()">Сохранить проверку</button><button type="button" onclick="tpReviewClose()">Назад к результатам</button></div>
      <p class="tp-readiness-meta">Это запись проверки человеком. Ферма не подтверждает внешний результат и не считает прерванный запуск чистой пробой.</p></section>`;
}
async function tpReconcile() {
    const state=TP,review=state?.review,pkg=state?.package;
    if(!state || !tpCurrent(state) || state.busy || state.pending || !review || !pkg)return;
    const row=pkg.rows?.find(r=>r.row_id===review.row_id);
    if(!row?.can_reconcile || (row.job_id || row.attempts?.at(-1)?.job_id)!==review.job_id)return;
    const evidence=review.evidence.trim();
    if(!review.confirmed || evidence.length<10 || evidence.length>2000){
        state.reviewError='Опишите проверенный результат (10–2000 символов) и подтвердите проверку всей строки.';tpRender();$('tpReviewEvidence')?.focus();return;
    }
    const pending={action:'reconcile',package_id:pkg.package_id,payload:{manifest_revision:pkg.manifest_revision,
        command_id:crypto.randomUUID(),row_id:review.row_id,job_id:review.job_id,confirmed_complete:true,evidence}};
    try{tpPendingSave(pending);}catch(e){state.reviewError=e.message;tpRender();return;}
    state.pending=pending;state.reviewError='';return tpSend(state,pending);
}
function tpRecoveryRender(state) {
    if(state.pending?.invalid){
        state.root.innerHTML='<p class="tp-error" role="alert">Сохранённая команда повреждена. Продолжение заблокировано: её результат нельзя надёжно проверить.</p>';
        $('mActs').innerHTML='';return;
    }
    state.root.innerHTML=`<div class="tp-intro"><div><h3 id="tpRecoveryHeading" tabindex="-1">${state.busy?'Проверяю команду…':'Проверим отправленную команду'}</h3><p>Запрос мог уже дойти до фермы. Сначала получим его результат, чтобы не повторить задание.</p></div></div><p class="tp-error" role="alert">${esc(state.error || '')}</p>`;
    $('mActs').innerHTML=`<button class="primary" onclick="tpResume()"${state.busy?' disabled':''}>Проверить команду</button>`;
}
async function tpResume() {
    if(!TP || TP.busy || !tpCurrent(TP) || !TP.pending || TP.pending.invalid)return;
    if(TP.pending.action==='series-continue')return tpSeriesSend(TP,TP.pending);
    return tpSend(TP,TP.pending);
}
async function tpSend(state,pending) {
    state.busy=true;state.error='';tpRender();
    let accepted=false;
    try {
        const url=pending.action==='accept'?'/api/task-packages':`/api/task-packages/${encodeURIComponent(pending.package_id)}/${pending.action}`;
        const data=await post(url,pending.payload);accepted=true;
        const result=await api(`/api/task-packages/${encodeURIComponent(data.package_id)}`);
        tpPendingClear(pending);
        if(typeof tpDraftAccepted==='function')tpDraftAccepted(state,pending);
        if(!tpCurrent(state))return;
        tpHydratePackage(state,result);state.pending=null;state.commands={};state.review=null;state.reviewError='';
    }catch(e){
        // A definitive validation rejection before acceptance is safe to edit.
        const rejected=!accepted && ((e.status>=400 && e.status<500 && e.status!==429) || tpCapacityRefusal(e));
        if(rejected)tpPendingClear(pending);
        if(tpCurrent(state)){if(rejected){state.pending=null;state.commands={};}state.error=tpCommandErrorMessage(e);}
    } finally {if(tpCurrent(state)){
        const restoreCancelFocus=pending.action==='cancel' && typeof document!=='undefined' && document.activeElement?.id==='tpRecoveryHeading';
        state.busy=false;tpRender();
        if(restoreCancelFocus)($('tpRecoveryHeading') || $('tpPackageSummary'))?.focus({preventScroll:true});
    }}
}

// Command evidence is frozen by the server; never recompute its age at render.
function tpHistoryReason(reason) {
    const reasons={not_provided:'Проверка не была приложена к команде.',receipt_unavailable:'Сохранённая проверка недоступна.',
        scope_mismatch:'Набор проверенных телефонов не соответствует команде.',requirements_mismatch:'Проверка выполнена с другими условиями.',
        storage_unavailable:'Сохранить проверку не удалось.',history_limit:'Достигнут предел сохранённой истории запуска.'};
    return Object.hasOwn(reasons,reason)?reasons[reason]:'Данные проверки недоступны.';
}
function tpHistoryAssessment(status) {
    const labels={matched:'Условия совпали',mismatch:'Есть расхождения',unknown:'Не хватает данных',not_configured:'Условия не заданы',not_applicable:'Без ограничения'};
    return Object.hasOwn(labels,status)?labels[status]:labels.unknown;
}
function tpHistorySummary(entry) {
    if(entry.status!=='recorded')return 'Проверка недоступна';
    const devices=Object.values(entry.devices || {}),counts={matched:0,mismatch:0,unknown:0,not_configured:0};
    for(const device of devices){
        const status=device?.requirements_check?.status,unavailable=!device || ['error','offline'].includes(device.status) || (device.observation_fresh===false && status==='not_configured');
        counts[!unavailable && Object.hasOwn(counts,status)?status:'unknown']++;
    }
    return [['mismatch','Расхождения'],['unknown','Не хватает данных'],['matched','Условия совпали'],['not_configured','Без условий']]
        .filter(([status])=>counts[status]).map(([status,label])=>`${label}: ${counts[status]}`).join(' · ') || 'Нет сохранённых измерений';
}
function tpHistoryDeviceHtml(serial,device,followup='') {
    device=device && typeof device==='object'?device:{};
    const check=device.requirements_check || {},source=device.source_requirements_check;
    const checks=Array.isArray(check.checks)?check.checks.filter(item=>item && typeof item==='object').slice(0,10):[];
    const age=value=>Number.isFinite(value) && value>=0?`${Math.ceil(value/1000).toLocaleString('ru-RU')} с`:'неизвестен';
    const value=item=>item==null || typeof item==='object'?'неизвестно':({physical_only:'только физические устройства',hints_found:'найдены признаки эмулятора',not_observed:'признаки не обнаружены — тип не подтверждён',unknown:'неизвестно',allow:'разрешены',unspecified:'без ограничений'})[item] || String(item).slice(0,500);
    const summary=device.status==='offline'?'Не подключён':device.status==='error'?'Ошибка проверки':device.observation_fresh===false && check.status==='not_configured'?'Измерение устарело или время неизвестно':tpHistoryAssessment(check.status);
    const changed=source && JSON.stringify(source)!==JSON.stringify(check);
    return `<details class="tp-history-device" data-tp-key="device:${esc(serial)}"><summary><strong>${esc(serial)}</strong><span>${esc(summary)}</span></summary>
      <p class="tp-readiness-meta">Измерено: ${esc(tpReadinessTime(device.checked_at))}. Возраст при команде: ${esc(age(device.age_ms))}.</p>
      ${changed?`<p class="tp-history-stale">Исходное сравнение: ${esc(tpHistoryAssessment(source.status))}. Возраст при получении проверки: ${esc(age(device.source_age_ms))}. На момент команды: ${esc(tpHistoryAssessment(check.status))}.</p>`:''}
      ${device.observation_fresh===false?'<p class="tp-history-stale">К моменту команды измерение устарело или его время неизвестно.</p>':''}
      ${device.error?.message?`<p class="tp-error">${esc(device.error.message)}</p>`:''}
      ${checks.length?`<ul class="tp-history-checks">${checks.map(item=>{
        const id=typeof item.id==='string'?item.id:'',label=id==='min_api'?'Минимальный API':id==='emulator_policy'?'Эмуляторы':id.startsWith('app:')?id.slice(4,204)+' · versionCode':'Условие';
        return `<li><strong>${esc(label)}</strong><span>${esc(tpHistoryAssessment(item.status))}</span><p>Ожидалось: ${esc(value(item.expected))} → измерено: ${esc(value(item.observed))}</p><p class="tp-readiness-meta">${esc(tpReadinessTime(item.observed_at))} · ${esc(typeof item.method==='string'?item.method.slice(0,256):'Способ неизвестен')}${item.reason?` · ${esc(tpRequirementsReason(item.reason))}`:''}</p></li>`;
      }).join('')}</ul>`:check.status==='not_configured'?'<p class="tp-readiness-meta">Условия не были заданы; сохранены доступные измерения окружения.</p>':'<p class="tp-readiness-meta">Сравнение условий не сохранилось. Результат неизвестен.</p>'}
      ${device.report?tpReadinessEvidenceTechnical(device.report):'<p class="tp-readiness-meta">Подробные измерения недоступны.</p>'}${followup}</details>`;
}
function tpReadinessHistoryHtml(pkg) {
    const history=Array.isArray(pkg.readiness_history)?pkg.readiness_history.filter(entry=>entry && typeof entry==='object'):[];
    const entries=[...history].sort((a,b)=>(Date.parse(b.decided_at)||0)-(Date.parse(a.decided_at)||0));
    const label=mode=>({accept:'Проба',start:'Запуск', 'retry-failed':'Повтор'})[mode] || 'Команда';
    const latest=entries[0];
    return `<details class="tp-readiness-history"><summary>История проверок${latest?`<span>Последняя: ${esc(label(latest.mode))} · ${esc(tpHistorySummary(latest))}</span>`:'<span>Нет сохранённых проверок</span>'}</summary>
      <p class="tp-readiness-meta">Исторические измерения перед командами. Они не описывают текущее состояние телефонов и не подтверждают допуск приложения, сервера или Play Integrity.</p>
      ${entries.length?entries.map(entry=>{
        const rows=(Array.isArray(entry.row_ids)?entry.row_ids:[]).map(id=>(pkg.rows || []).find(row=>row.row_id===id)).filter(Boolean);
        const serials=Array.isArray(entry.checked_serials)?entry.checked_serials:[];
        return `<details class="tp-history-command" data-tp-key="command:${esc(entry.command_id || [entry.mode,entry.decided_at,entry.receipt_id].join(':'))}"><summary><strong>${esc(label(entry.mode))}</strong><span>${esc(tpReadinessTime(entry.decided_at))} · ${esc(tpHistorySummary(entry))}</span></summary>
          ${entry.status!=='recorded'?`<p class="tp-history-stale">${esc(tpHistoryReason(entry.reason))} Результат неизвестен.</p>`:''}
          <p class="tp-readiness-meta">Строк в команде: ${rows.length} · Проверено телефонов: ${serials.length}</p>
          ${entry.mode==='accept' && entry.status==='recorded'?'<p class="tp-readiness-meta">Перед пробой проверены все телефоны таблицы. Команда запускает только выбранную строку.</p>':''}
          ${rows.length?`<div class="tp-history-rows">${rows.map(row=>`<button type="button" class="sm" data-row="${esc(row.row_id)}" onclick="tpInspectRow(this.dataset.row)">Строка ${esc(row.line)} · ${esc(row.serial)}</button>`).join('')}</div>`:''}
          <details class="tp-history-reference"><summary>Данные сохранённой проверки</summary><dl><dt>Проверено</dt><dd>${esc(tpReadinessTime(entry.checked_at))}</dd><dt>Команда</dt><dd>${esc(entry.command_id || 'Неизвестна')}</dd><dt>Проверка</dt><dd>${esc(entry.receipt_id || 'Не сохранена')}</dd><dt>Версия условий</dt><dd>${esc(entry.requirements_revision || 'Условия не заданы')}</dd><dt>Версия запуска</dt><dd>${esc(entry.manifest_revision || 'Неизвестна')}</dd></dl></details>
          ${entry.status==='recorded'?serials.map(serial=>tpHistoryDeviceHtml(serial,entry.devices?.[serial],typeof dfInlineHtml==='function'?dfInlineHtml(TP,{package_id:pkg.package_id,command_id:entry.command_id,serial},entry.devices?.[serial]):'')).join(''):''}</details>`;
      }).join(''):'<p class="tp-readiness-meta">К этому запуску не приложены проверки. Восстановить прежнее окружение по текущему состоянию телефонов нельзя.</p>'}</details>`;
}

// Result filters are presentation-only. Commands and readiness always use pkg.rows.
function tpTransferredTo(row) {
    return /^[a-f0-9]{32}$/.test(row?.transferred_to_package_id || '') && Array.isArray(row.attempts) && !row.attempts.length
        && ['pending','cancelled'].includes(row.status)?row.transferred_to_package_id:'';
}
function tpUnconfirmedResult(row) {
    const evidence = row.attempts?.at(-1)?.outcome_evidence ?? row.outcome_evidence;
    return row.status === 'passed' && ['not_observed', 'needs_review'].includes(evidence);
}
function tpNeedsAttention(row) {
    if(tpTransferredTo(row))return false;
    if(tpUnconfirmedResult(row))return true;
    return !(row.status==='passed' && row.attempts?.at(-1)?.clean_trial===true)
        && !['pending','queued','running','preparing','executing','cancelling'].includes(row.status);
}
function tpResultFilter(value) {
    const state=TP;
    if(!state?.package || !tpCurrent(state) || !['all','attention'].includes(value))return;
    state.resultFilter=value;tpRender();
    $('tpFilter-'+value)?.focus({preventScroll:true});
}
function tpExecutionSummary(pkg) {
    const summary=pkg.execution_summary;
    const count=value=>Number.isSafeInteger(value) && value>=0;
    if(!summary || summary.version!==1
        || !['total_rows','attempted_rows','clean_rows','first_pass_clean_rows','attention_rows','pending_rows','active_rows','unknown_rows','total_attempts','retry_attempts'].every(key=>count(summary[key]))
        || summary.total_rows!==(pkg.rows || []).length || summary.attempted_rows>summary.total_rows
        || summary.first_pass_clean_rows>summary.clean_rows || summary.clean_rows>summary.attempted_rows
        || summary.clean_rows+summary.attention_rows+summary.pending_rows+summary.active_rows!==summary.total_rows
        || summary.unknown_rows>summary.attention_rows || summary.total_attempts<summary.attempted_rows
        || summary.retry_attempts!==summary.total_attempts-summary.attempted_rows)return null;
    return summary;
}
function tpMeasuredDuration(seconds) {
    if(seconds>0 && seconds<1)return '< 1 с';
    const whole=Math.floor(seconds),hours=Math.floor(whole/3600),minutes=Math.floor(whole%3600/60),rest=whole%60;
    return [hours?`${hours.toLocaleString('ru-RU')} ч`:'',minutes?`${minutes} мин`:'',rest || !whole?`${rest} с`:''].filter(Boolean).join(' ');
}
function tpExecutionInsightsHtml(pkg) {
    const summary=tpExecutionSummary(pkg);
    function metric(key,field,format) {
        const item=summary?.[key],known=item?.known_attempts,total=item?.total_attempts,value=item?.[field];
        const valid=summary && Number.isSafeInteger(known) && known>=0 && total===summary.total_attempts && known<=total
            && (known===0?value===null:Number.isFinite(value) && value>=0 && (field!=='actions' || Number.isSafeInteger(value)));
        return valid?{value:known?format(value):'Нет измерений',coverage:`Измерено попыток: ${known} из ${total}`}:
            {value:'Нет данных',coverage:'Покрытие неизвестно'};
    }
    const timing=metric('timing','seconds',tpMeasuredDuration),assistance=metric('assistance','actions',value=>value.toLocaleString('ru-RU'));
    return `<dl class="tp-execution-insights" aria-label="Итоги выполнения запуска"><div><dt>С первой попытки</dt><dd>${summary?(summary.attempted_rows?`${summary.first_pass_clean_rows} из ${summary.attempted_rows}`:'Нет попыток'):'Нет данных'}</dd><dd class="tp-insight-coverage"><small>Без замечаний, из запускавшихся строк</small></dd></div>
      <div><dt>Время выполнения · сумма</dt><dd>${esc(timing.value)}</dd><dd class="tp-insight-coverage"><small>${esc(timing.coverage)}</small></dd></div>
      <div><dt>Действия оператора</dt><dd>${esc(assistance.value)}</dd><dd class="tp-insight-coverage"><small>${esc(assistance.coverage)}</small></dd></div></dl>`;
}

function tpResultDetailsToggle(element) {
    if(!TP || !tpCurrent(TP) || element!==$('tpResultDetails'))return;
    TP.resultDetailsOpen=element.open;
}
function tpRenderPackage(state) {
    if($('mTitle'))$('mTitle').textContent='Результат запуска';
    if(state.cancelIntent && !tpCancelIntentCurrent(state,state.cancelIntent))state.cancelIntent=null;
    tpAutoSync(state);
    const cancelIntent=state.cancelIntent;
    const pkg=state.package,rows=pkg.rows || [],disabled=state.busy?' disabled':'',hasFiles=rows.some(row=>row.files?.length);
    const attentionRows=rows.filter(tpNeedsAttention),attention=state.resultFilter==='attention';
    const renderedRows=attention?attentionRows:rows;
    const hasAccounts=rows.some(row=>String(row.account_id || row.account?.id || '').trim());
    const scenario=S.scenarios.find(s=>s.key===pkg.scenario)?.name || pkg.scenario || 'Результат запуска';
    const allClean=rows.length>0 && rows.every(r=>!tpUnconfirmedResult(r) && r.status==='passed' && r.attempts?.at(-1)?.clean_trial===true);
    const allSettled=rows.length>0 && rows.every(row=>tpTransferredTo(row) || (row.status==='passed' && row.attempts?.at(-1)?.clean_trial===true));
    const series=tpSeriesSelected(state);
    const counts={completed:0,active:0,parked:0,pending:0,failed:0,unknown:0,review:0,cancelled:0,reconciled:0,transferred:0};
    for(const row of rows){
        if(tpTransferredTo(row))counts.transferred++;
        else if(tpUnconfirmedResult(row))counts.review++;
        else if(row.status==='passed' && row.attempts?.at(-1)?.clean_trial===true)counts.completed++;
        else if(['queued','running','preparing','executing','cancelling'].includes(row.status))counts.active++;
        else if(row.status==='parked')counts.parked++;
        else if(row.status==='pending')counts.pending++;
        else if(row.status==='failed')counts.failed++;
        else if(row.status==='unknown' && row.resolution?.kind==='operator_confirmed_complete')counts.reconciled++;
        else if(row.status==='unknown')counts.unknown++;
        else if(row.status==='cancelled')counts.cancelled++;
        else counts.review++;
    }
    const unconfirmed=rows.filter(row=>!tpTransferredTo(row) && tpUnconfirmedResult(row)).length;
    const resultSummary=unconfirmed ? `Без подтверждения результата · ${unconfirmed} из ${rows.length-counts.transferred}` : allClean?`Все задания завершены · ${rows.length}`:counts.transferred===rows.length && rows.length?'Все задания переданы в новый запуск':`Без замечаний: ${counts.completed} из ${rows.length-counts.transferred}`;
    const resultCounts=[['active','В работе'],['parked','На паузе'],['pending','Не запускались'],['failed','Ошибки'],['unknown','Результат неизвестен'],['reconciled','Проверены человеком'],['review','Нужна проверка'],['cancelled','Отменены'],['transferred','Передано']]
        .filter(([key])=>counts[key]).map(([key,label])=>`<span>${label}: ${counts[key]}</span>`).join('');
    const finalRunning=!rows.some(r=>r.status==='pending' && !tpTransferredTo(r)) && rows.some(r=>['queued','running','preparing','executing'].includes(r.status));
    const problemRow=!pkg.cancelled && !pkg.can_start && rows.find(r=>!tpTransferredTo(r) && !r.resolution && (['failed','unknown','needs_review','blocked','cancelled'].includes(r.status)
        || (r.status==='passed' && r.attempts?.at(-1)?.clean_trial===false)));
    const stopping=rows.some(row=>['queued','running','preparing','executing','cancelling','held'].includes(row.status));
    const waveNote=allClean?`Все задания завершены · ${rows.length}`:pkg.cancelled?'Запуск остановлен.':pkg.wave_block_reason || (pkg.can_start?`Заданий на следующем этапе: ${pkg.next_wave_count}. Запуск — отдельной кнопкой.`:finalRunning?'Выполняется последняя волна.':'Проверьте результаты последней волны.');
    state.root.innerHTML=`<div class="tp-intro"><svg class="ic" aria-hidden="true"><use href="#i-sheet"/></svg><div><h3 id="tpPackageSummary" tabindex="-1">${esc(scenario)}</h3><p class="tp-result-summary">${esc(resultSummary)}</p>${resultCounts?`<p class="tp-result-counts">${resultCounts}</p>`:''}</div></div>
      ${pkg.cancelled?`<p id="tpCancelStatus" class="tp-note" role="status">${stopping?'Остановка запрошена. Продолжение запуска отключено.':'Запуск остановлен. Продолжить или повторить задания в нём нельзя.'}</p>`:''}
      ${tpSeriesHtml(state,series)}
      ${state.auto?.error?`<p class="tp-error" role="alert">${esc(state.auto.error)}</p>`:''}
      ${tpReviewHtml(state)}
      ${tpRemainderHtml(state)}
      <div class="tp-result-tools"><div class="tp-result-filters" role="group" aria-label="Показать строки"><button type="button" id="tpFilter-all" aria-pressed="${!attention}" onclick="tpResultFilter('all')">Все · ${rows.length}</button><button type="button" id="tpFilter-attention" aria-pressed="${attention}" onclick="tpResultFilter('attention')">Требуют внимания · ${attentionRows.length}</button></div>${tpExecutionSummary(pkg) && /^[a-f0-9]{32}$/.test(pkg.package_id || '')?`<a class="tp-result-download" href="/api/task-packages/${pkg.package_id}/results.csv" download aria-label="Скачать CSV всех строк запуска">Скачать CSV</a>`:''}</div>
      ${attention && !renderedRows.length?`<div class="tp-result-empty" role="status"><p>Нет строк, требующих внимания.</p><button type="button" onclick="tpResultFilter('all')">Показать все строки</button></div>`:''}
      ${renderedRows.length?`<div class="tp-table tp-results-table"><table role="table"><caption>Результат каждой строки</caption><thead role="rowgroup"><tr role="row"><th scope="col" role="columnheader">Строка</th><th scope="col" role="columnheader">Телефон</th>${hasFiles?'<th scope="col" role="columnheader">Доставка файлов</th>':''}${hasAccounts?'<th scope="col" role="columnheader">Аккаунт</th>':''}<th scope="col" role="columnheader">Состояние</th><th scope="col" role="columnheader">Результат</th></tr></thead><tbody role="rowgroup">${renderedRows.map(row=>{
        const last=row.attempts?.at(-1),job=row.job_id || last?.job_id;
        const successor=tpTransferredTo(row);
        const statusLabel=successor?'Передана в новый запуск':row.resolution?.kind==='operator_confirmed_complete'?'Проверено вами · повторяться не будет':row.status==='passed' && last?.clean_trial!==true?'Завершена · нужна проверка':tpStatus(row.status);
        const evidence=last?.outcome_evidence ?? row.outcome_evidence;
        const outcome=({execution_completed:'Сценарий завершён',not_observed:'Нет подтверждения результата',needs_review:'Нужна проверка результата'})[typeof evidence==='string'?evidence:''] || evidence?.label || '';
        return `<tr role="row" id="tpResult-${esc(row.row_id)}" tabindex="-1"><td role="cell"><span class="tp-result-label" aria-hidden="true">Строка</span>${esc(row.line)}${row.row_id===pkg.trial_row_id?' · проба':''}</td><td role="cell"><span class="tp-result-label" aria-hidden="true">Телефон</span>${esc(row.serial)}</td>${hasFiles?`<td role="cell"><span class="tp-result-label" aria-hidden="true">Доставка файлов</span>${tpRowFiles(row)}</td>`:''}${hasAccounts?`<td role="cell"><span class="tp-result-label" aria-hidden="true">Аккаунт</span>${esc(String(row.account_id || row.account?.id || '').trim() || '—')}</td>`:''}<td role="cell"><span class="tp-result-label" aria-hidden="true">Состояние</span>${esc(statusLabel)}${row.status==='unknown' && !row.resolution?'<small class="tp-unknown-result">Проверьте результат вручную. Эта строка не будет запущена повторно.</small>':''}${!row.resolution && (row.error || last?.error)?`<small class="tp-error">${esc(row.error || last.error)}</small>`:''}</td><td role="cell"><span class="tp-result-label" aria-hidden="true">Результат</span>${!row.resolution && outcome?`<small>${esc(outcome)}</small>`:''}${row.resolution?.kind==='operator_confirmed_complete'?`<details class="tp-review-evidence"><summary>Результат проверен человеком</summary><p>${esc(row.resolution.evidence)}</p><small>${esc(tpReadinessTime(row.resolution.reviewed_at))} · Исход прогона неизвестен; это не подтверждение фермы.</small>${row.error || last?.error?`<small>${esc(row.error || last.error)}</small>`:''}</details>`:''}${row.can_reconcile?`<button type="button" class="sm" data-row="${esc(row.row_id)}" onclick="tpReviewOpen(this.dataset.row)"${disabled}>Проверить результат</button>`:''}${successor?`<button type="button" class="sm" data-package="${esc(successor)}" onclick="tpShow(this.dataset.package)"${disabled}>Открыть новый запуск</button>`:job?(state.unavailableJobs?.has(job)?'<small role="status">Журнал запуска недоступен. Сохранённый результат — в этой строке.</small>':`<button class="sm" data-job="${esc(job)}" onclick="return tpOpenJob(this.dataset.job)"${disabled}>Открыть запуск</button>`):'—'}</td></tr>`;
    }).join('')}</tbody></table></div>`:''}
      ${pkg.rollout_mode==='waves' && !allSettled && !pkg.cancelled?(problemRow?`<div class="tp-note tp-wave-stopped" role="status"><strong>${problemRow.status==='failed'?'Волна остановлена: есть ошибка':'Волна остановлена: нужна проверка'}</strong><button class="sm" data-row="${esc(problemRow.row_id)}" onclick="tpInspectRow(this.dataset.row)">Посмотреть строку ${esc(problemRow.line)}</button></div>`:`<p class="tp-note">Поэтапный запуск: 1 → ${esc(pkg.wave_size)} → остаток. ${esc(waveNote)}</p>`):''}
      ${pkg.trial_review_required?'<p class="tp-note">Проба завершилась, но полнота выполнения не подтверждена или потребовалась помощь. Проверьте сценарий и создайте новый запуск.</p>':''}
      <details id="tpResultDetails" class="tp-result-details" data-tp-key="result-details"${state.resultDetailsOpen || tpReadinessFor(state,'start')?.hasErrors || tpReadinessFor(state,'retry-failed')?.hasErrors?' open':''} ontoggle="tpResultDetailsToggle(this)"><summary>Подробности${tpReadinessFor(state,'start')?.hasErrors || tpReadinessFor(state,'retry-failed')?.hasErrors?' · требуется проверка телефонов':''}</summary><div class="tp-result-details-content">
      ${tpExecutionInsightsHtml(pkg)}
      ${tpWavePlanHtml(state)}
      ${pkg.continuation_basis==='operator_review'?'<p class="tp-readiness-meta">После ручной проверки продолжение запустит только оставшиеся строки.</p>':''}
      ${pkg.snapshot_available===false && pkg.snapshot_state!=='completed'?`<p class="tp-note tp-snapshot tp-snapshot-unavailable" role="status"><strong>Продолжение недоступно.</strong> ${esc(pkg.snapshot_error || 'Исполняемая версия не сохранилась.')} Результаты доступны.</p>`:pkg.snapshot_state==='restorable'?`<p class="tp-note tp-snapshot" role="status"><strong>Принятая версия сохранена без изменений.</strong>${pkg.can_start || pkg.can_retry?' Продолжение — после проверки телефонов, отдельной кнопкой.':''}</p>`:''}
      ${pkg.can_start || pkg.can_retry?tpReadinessHtml(state,tpReadinessFor(state,'retry-failed')?'retry-failed':pkg.can_start?'start':'retry-failed'):tpAcceptedRequirementsHtml(state)}
      ${tpReadinessHistoryHtml(pkg)}
      </div></details>
      ${cancelIntent?`<section id="tpCancelPrompt" class="tp-cancel-prompt" aria-labelledby="tpCancelTitle"><h4 id="tpCancelTitle">Остановить запуск?</h4><p id="tpCancelHelp">Текущие задания получат команду остановки, незапущенные строки будут отменены. Продолжить или повторить задания в этом запуске будет нельзя. Уже выполненные действия не отменятся.</p></section>`:''}
      <p class="tp-error" role="alert"${state.error?'':' hidden'}>${esc(state.error)}</p>`;
    $('mActs').innerHTML=cancelIntent?`<button type="button" id="tpCancelKeep"${disabled}>Не останавливать</button><button type="button" id="tpCancelConfirm" class="danger" aria-describedby="tpCancelHelp"${disabled}>Остановить запуск</button>`:
        `${state.auto?.error?`<button onclick="tpRefresh()"${disabled}>Повторить обновление</button>`:''}${series?series.can_continue===true?`<button type="button" id="tpSeriesContinue" class="primary"${disabled}>Продолжить оставшиеся ${series.parked_count}</button>`:'':!pkg.cancelled && pkg.can_start?tpLaunchButton(state,'start',pkg.rollout_mode==='waves'?`${pkg.next_wave_index===1?'Запустить следующую волну':'Запустить остаток'} · ${pkg.next_wave_count}`:'Запустить оставшиеся строки'):''}${!series && !pkg.cancelled && pkg.can_retry?tpLaunchButton(state,'retry-failed','Повторить незапущенные с ошибкой'):''}${tpCanCancel(pkg)?`<button type="button" id="tpCancelOpen" class="danger" onclick="tpCommand('cancel')"${disabled}>${series?'Остановить весь пакет':'Остановить запуск'}</button>`:''}`;
    if($('tpSeriesContinue'))$('tpSeriesContinue').onclick=()=>tpSeriesContinue(series);
    // Bind this render's owner/intent, never resolve a stale button against a new TP.
    if(cancelIntent){
        if($('tpCancelKeep'))$('tpCancelKeep').onclick=()=>tpCancelDismiss(state,cancelIntent);
        if($('tpCancelConfirm'))$('tpCancelConfirm').onclick=()=>tpCommand('cancel',cancelIntent);
    }
}
// Package outcomes survive restarts; the detailed runner journal may not.
// Probe only the clicked job, before leaving the durable package history.
async function tpOpenJob(id) {
    const state=TP;
    if(!state?.package || state.busy || !tpCurrent(state) || state.unavailableJobs?.has(id))return;
    if(!(state.package.rows || []).some(row=>(row.job_id || row.attempts?.at(-1)?.job_id)===id))return;
    state.busy=true;state.error='';tpRender();
    let available=false;
    try {
        await api(`/api/jobs/${encodeURIComponent(id)}`);
        available=true;
    } catch(e) {
        if(tpCurrent(state)) {
            if(e.status===404){state.unavailableJobs ||= new Set();state.unavailableJobs.add(id);}
            else state.error=e.message || 'Не удалось открыть журнал запуска. Попробуйте ещё раз.';
        }
    } finally {
        if(tpCurrent(state)){state.busy=false;tpRender();}
    }
    if(available && tpCurrent(state)){closeModal();showRuns();pickJob(id);}
}
function tpInspectRow(id) {
    if(!TP || !tpCurrent(TP))return;
    const target=TP.package?.rows?.find(row=>row.row_id===id);
    if(target && TP.resultFilter==='attention' && !tpNeedsAttention(target)){TP.resultFilter='all';tpRender();}
    const row=$('tpResult-'+id);
    row?.scrollIntoView({block:'center',behavior:'instant'});row?.focus({preventScroll:true});
}
async function tpRefresh() {
    const state=TP;if(!state?.package || state.busy || !tpCurrent(state))return;
    tpAutoPause(state);
    if(state.auto){state.auto.error='';state.auto.deadline=Date.now()+15*60*1000;}
    state.error='';state.busy=true;tpRender();
    try {const data=await api(`/api/task-packages/${encodeURIComponent(state.package.package_id)}`);if(tpCurrent(state))tpHydratePackage(state,data);}
    catch(e){if(tpCurrent(state)){if(state.auto)state.auto.error=e.message;else state.error=e.message;}}
    finally {if(tpCurrent(state)){state.busy=false;tpRender();}}
}
async function tpShow(id,context='results') {
    tpOpen(null,{entry:'detail'});const state=TP;if(state.pending)return;state.busy=true;tpRender();
    let target='';
    try {
        const data=await api(`/api/task-packages/${encodeURIComponent(id)}`);if(!tpCurrent(state))return;
        tpHydratePackage(state,data);
        if(context==='attention') {
            const hasAttention=(data.rows || []).some(tpNeedsAttention);
            state.resultFilter=hasAttention?'attention':'all';
            // Snapshot/trial blockers can contain only untouched rows; keep those visible.
            if(!hasAttention)state.resultDetailsOpen=true;
            target=hasAttention?'attention':'details';
        }else if(context==='continuation') {
            target=data.can_start?'continuation':'details';
            if(!data.can_start)state.resultDetailsOpen=true;
        }
    }catch(e){if(tpCurrent(state))state.error=e.message;}
    finally {if(tpCurrent(state)){
        state.busy=false;tpRender();
        const focus=target==='attention'?$('tpFilter-attention'):target==='continuation'?$('mActs')?.querySelector('[data-tp-launch="start"]'):target==='details'?$('tpResultDetails')?.querySelector('summary'):null;
        focus?.focus();
    }}
}
async function tpList() {
    tpOpen(null,{entry:'list'});const state=TP;if(state.pending)return;state.busy=true;state.view='list';
    $('mTitle').textContent='Запуски с разными данными';
    state.root.innerHTML='<p role="status">Загружаем запуски…</p>';$('mActs').innerHTML='';
    try {
        const list=await api('/api/task-packages');if(!tpCurrent(state))return;
        if (!list.length) {
            state.packageList=[];state.packageListFilter='all';
            const resume=typeof tpDraftResumeLink==='function'?tpDraftResumeLink():'';
            state.root.innerHTML=`<div class="tp-history-empty-state"><section class="tp-history-empty" aria-labelledby="tpHistoryEmptyTitle" role="status"><img class="dialog-art" src="assets/illustrations/farm-ready.png" width="120" height="120" alt=""><div><h3 id="tpHistoryEmptyTitle">Запусков пока нет</h3><p>Выберите сценарий и телефоны, затем задайте данные для каждой строки.</p></div></section>${resume}</div>`;return;
        }
        state.packageList=list;state.packageListFilter='all';
        state.root.innerHTML=`${typeof tpDraftResumeLink==='function'?tpDraftResumeLink():''}<div id="tpPackageList">${tpPackageListMarkup(list,'all',S.scenarios)}</div>`;
    }catch(e){if(tpCurrent(state))state.root.innerHTML=`<p role="alert" class="tp-error">${esc(e.message)}</p><button onclick="tpList()">Повторить</button>`;}
    finally {if(tpCurrent(state) && state.view==='list'){state.busy=false;$('mActs').innerHTML='<button onclick="tpOpen()">Импортировать CSV</button><button class="primary" onclick="openRunDialog({dataMode:true})">Новый запуск</button>';}}
}

function tpRemainderScenario(value) {
    const state=TP;if(!state?.package || state.busy || state.pending || !tpCurrent(state))return;
    if(!S.scenarios.some(scenario=>scenario.key===value))return;
    state.remainderScenario=value;state.remainderReport=null;state.remainderOpen=true;state.error='';state.seq++;tpRender();$('tpRemainderScenario')?.focus({preventScroll:true});
}
function tpRemainderHtml(state) {
    const pkg=state.package;
    if(!pkg?.rows?.some(row=>Array.isArray(row.attempts) && !row.attempts.length && ['pending','cancelled'].includes(row.status) && !row.transferred_to_package_id)
        || !/^[a-f0-9]{32}$/.test(pkg.package_id || '') || !pkg.manifest_revision)return '';
    const selected=state.remainderScenario || pkg.scenario,disabled=state.busy || state.pending || state.cancelIntent;
    return `<details id="tpRemainderOptions" class="tp-remainder"${state.remainderOpen || state.remainderReport?' open':''} ontoggle="if(this === $('tpRemainderOptions'))TP.remainderOpen=this.open"><summary>Продолжить с исправленным сценарием</summary>
      <p>Подготовьте новый запуск для заданий, которые ещё ни разу не начинались. Выполненные задания и строки с неизвестным результатом пропустим.</p>
      <div class="tp-remainder-controls"><label for="tpRemainderScenario">Исправленный сценарий<select id="tpRemainderScenario" onchange="tpRemainderScenario(this.value)"${disabled?' disabled':''}>${!S.scenarios.some(s=>s.key===selected)?'<option value="">Выберите сценарий</option>':''}${S.scenarios.map(s=>`<option value="${esc(s.key)}"${s.key===selected?' selected':''}>${esc(s.name || s.key)}</option>`).join('')}</select></label>
      <button id="tpPrepareRemainder" type="button" onclick="tpPrepareRemainder()"${disabled || !S.scenarios.some(s=>s.key===selected)?' disabled':''}>${state.remainderPreparing?'Подготавливаю…':'Подготовить оставшиеся'}</button></div>
      <p class="tp-readiness-meta">Это подготовит таблицу. Ничего не запустится.</p>${state.remainderReport?tpRemainderReportHtml(state):''}</details>`;
}
function tpRemainderReportHtml(state) {
    const report=state.remainderReport,counts=report.counts,reasons={completed:'Уже завершены',unknown:'Результат неизвестен',attempted:'Уже были попытки',transferred:'Уже перенесены в другой запуск',unproven_zero_attempts:'Нет подтверждения, что задание не начиналось'};
    const grouped={};for(const row of report.excluded || []){const label=reasons[row.reason] || 'Нельзя безопасно перенести';grouped[label]=(grouped[label] || 0)+1;}
    const errors=state.remainderValidation?.errors || [];
    return `<section class="tp-remainder-report" aria-label="Итог подготовки"><p role="status"><strong>Подготовлено: ${counts.included}</strong> · Пропущено: ${counts.excluded}</p>${Object.keys(grouped).length?`<details><summary>Почему пропущены</summary><ul>${Object.entries(grouped).map(([label,count])=>`<li>${esc(label)}: ${count}</li>`).join('')}</ul></details>`:''}
      ${errors.length?`<p class="tp-error" role="alert">${esc(tpErrorText(errors))}</p>`:''}</section>`;
}
async function tpPrepareRemainder() {
    const state=TP,pkg=state?.package;
    if(!pkg || state.busy || state.pending || state.cancelIntent || !tpCurrent(state))return;
    const scenario=S.scenarios.find(s=>s.key===(state.remainderScenario || pkg.scenario));if(!scenario)return;
    tpAutoPause(state);
    const seq=++state.seq,current=()=>tpCurrent(state) && state.seq===seq && state.package===pkg;
    state.busy=true;state.remainderPreparing=true;state.remainderOpen=true;state.error='';state.remainderReport=null;tpRender();
    try {
        const response=await post(`/api/task-packages/${encodeURIComponent(pkg.package_id)}/prepare-remainder`,{scenario:scenario.key,manifest_revision:pkg.manifest_revision});
        if(!current())return;
        const {draft,counts,validation}=response || {};
        if(response?.launched!==false || !draft || draft.scenario!==scenario.key || !counts
            || !['total','included','excluded'].every(key=>Number.isSafeInteger(counts[key]) && counts[key]>=0)
            || counts.total!==counts.included+counts.excluded || !Array.isArray(draft.rows) || draft.rows.length!==counts.included
            || !Array.isArray(response.excluded) || response.excluded.length!==counts.excluded
            || draft.remainder_source?.package_id!==pkg.package_id || draft.remainder_source?.manifest_revision!==pkg.manifest_revision
            || JSON.stringify(draft.rows.map(row=>row.source_row_id))!==JSON.stringify(draft.remainder_source.row_ids))
            throw Error('Не удалось подтвердить состав оставшихся заданий. Обновите результат и повторите подготовку.');
        state.remainderReport=tpDraftCopy({counts,excluded:response.excluded});state.remainderValidation=tpDraftCopy(validation || {});
        if(!counts.included)return;
        const grid=tpDraftRemainderBuild(draft,scenario),assets=Object.entries(draft.assets || {}).map(([name,id])=>{
            const file=draft.rows.flatMap(row=>row.files || []).find(file=>file.id===id && file.name===name);
            if(!file)throw Error('Не удалось подтвердить исходные файлы. Обновите результат и повторите подготовку.');
            return {id,name,size:file.size,sha256:file.sha256};
        });
        tpAutoStop(state);state.auto=null;
        Object.assign(state,{package:null,view:'create',draftId:'draft-'+(++TP_DRAFT_SEQUENCE),draftAccepted:false,scenario:draft.scenario,grid,
            remainder_source:tpDraftCopy(draft.remainder_source),assets,preview:null,trial:'',commands:{},readiness:null,wavePlan:null,
            csvFileName:'',csvFileEdited:false,sourceOpen:true,draftNotice:'',rollout_mode:'all',wave_selection:'csv',
            requirements:{min_api:draft.requirements?.min_api==null?'':String(draft.requirements.min_api),apps:tpDraftCopy(draft.requirements?.apps || []),emulator_policy:draft.requirements?.emulator_policy || 'unspecified'}});
        tpDraftSync(state);$('mTitle').textContent='Подготовка оставшихся заданий';
    }catch(error){if(current())state.error=error.message;}
    finally {if(tpCurrent(state) && state.seq===seq){state.busy=false;state.remainderPreparing=false;tpRender();(state.package?$('tpPrepareRemainder'):$('tpDraftTable'))?.focus({preventScroll:true});}}
}
