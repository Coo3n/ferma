/* Снимки сравниваются внутри браузера, без отправки пользовательского файла.
   На выходе обычный шаг редактора. Здесь нет управления телефоном. */
function captureAvailable() {
    return !REC.on && !REC.teach && !REC.situationSession && !REC.situationRuleEdit
        && !REC.runOpen && !REC.runStarting && !REC.run?.active && !REC.insertAfter;
}

function captureGesture(a,b,seconds) {
    const duration = Math.max(.1, Math.min(5, Math.round(seconds*100)/100));
    if (Math.hypot(a.x-b.x,a.y-b.y) >= .025)
        return {kind:'swipe',args:{x1:a.x,y1:a.y,x2:b.x,y2:b.y,duration}};
    return duration >= .65 ? {kind:'long_tap',args:{...a,duration}} : {kind:'tap',args:{...a}};
}

function captureSignature(image,rect=[0,0,1,1]) {
    const [x,y,r,b] = rect;
    const w = image.naturalWidth || image.width, h = image.naturalHeight || image.height;
    const canvas = document.createElement('canvas');
    canvas.width = canvas.height = 32;
    const ctx = canvas.getContext('2d',{willReadFrequently:true});
    ctx.drawImage(image,w*x,h*y,w*(r-x),h*(b-y),0,0,32,32);
    const pixels = ctx.getImageData(0,0,32,32).data;
    const rgb = [];
    for (let i=0;i<pixels.length;i+=4) rgb.push(pixels[i],pixels[i+1],pixels[i+2]);
    return {rgb,aspect:w*(r-x)/(h*(b-y))};
}

function captureContrast({rgb}) {
    let contrast=0;
    for (let c=0;c<3;c++) {
        let low=255, high=0;
        for (let i=c;i<rgb.length;i+=3) { low=Math.min(low,rgb[i]); high=Math.max(high,rgb[i]); }
        contrast=Math.max(contrast,high-low);
    }
    return contrast;
}

function captureSimilarity(a,b) {
    if (!a.rgb.length || a.rgb.length!==b.rgb.length || !(a.aspect>0 && b.aspect>0)) return 0;
    let diff=0, energy=0;
    for (let i=0;i<a.rgb.length;i++){
        diff+=Math.abs(a.rgb[i]-b.rgb[i]);
        if (i>=3) energy+=Math.abs((a.rgb[i]-a.rgb[i-3])-(b.rgb[i]-b.rgb[i-3]));
    }
    const error=(2.8*diff+1.6*energy)/(255*a.rgb.length)+.32*Math.abs(Math.log(a.aspect/b.aspect));
    return Math.max(0,Math.round(100*(1-error)));
}

function captureRank(query,signatures) {
    if (captureContrast(query)<12) return [];
    return signatures.map((sig,i)=>({i,score:captureSimilarity(query,sig)}))
        .filter(item=>item.score>=70).sort((a,b)=>b.score-a.score);
}

// The screenshot is a local picker. Never convert a missed target to a raw tap.
function captureAt(nodes,x,y) {
    return nodes.flatMap(({bounds:[l,t,r,b]},i)=>x>=l && x<=r && y>=t && y<=b ? [{i,area:(r-l)*(b-t)}] : [])
        .sort((a,b)=>a.area-b.area);
}
function captureThumbnail(image,[l,t,r,b]) {
    const w=image.naturalWidth,h=image.naturalHeight;
    if (image.hidden || !w || !h) return null;
    const canvas=document.createElement('canvas');
    canvas.width=112;
    canvas.height=80;
    canvas.setAttribute('aria-hidden','true');
    const ctx=canvas.getContext('2d');
    if (!ctx) return null;
    const sw=w*(r-l),sh=h*(b-t),scale=Math.min(112/sw,80/sh);
    ctx.drawImage(image,w*l,h*t,sw,sh,(112-sw*scale)/2,(80-sh*scale)/2,sw*scale,sh*scale);
    return canvas;
}

function captureOpen(recording=null, initial='photo') {
    if (!captureAvailable()) return;
    const serial=S.active, edit=REC.edit, request=REC.editRequest, steps=REC.steps;
    const version=steps.map(s=>s.uid).join(',');
    const demo=window.FARM_LAB_DEMO===true;
    const recent=typeof PULT!=='undefined' && PULT.latestVideo?.serial===serial ? PULT.latestVideo : null;
    let url, loadId=0, photoId=0, dump, nodes=[], selected, marks=[], mode, chosen=null;
    const state=()=>captureAvailable() && serial===S.active && edit===REC.edit
        && request===REC.editRequest && steps===REC.steps && version===steps.map(s=>s.uid).join(',');
    const root=document.createElement('div');
    root.className='capture';
    root.innerHTML=`<div class="seg" role="group" aria-label="Источник шагов">
      <button id="capFind">Найти элемент</button><button id="capClip">Разобрать видео</button></div>
      <section id="capPhoto">
        <p>Выберите элемент на снимке или в списке.</p>
        <button id="capExpand" class="ghost sm" aria-controls="capPreview" aria-expanded="false" hidden>Показать снимок</button>
        <div class="cap-grid">
          <div class="cap-stage" id="capPreview"><div class="cap-frame"><img id="capScreen" alt="Снимок экрана" hidden><span id="capBox" hidden></span></div></div>
          <div class="cap-side">
            <input id="capQuery" type="search" placeholder="Надпись или ID" aria-label="Надпись или ID">
            <div class="cap-row"><input type="file" id="capImage" accept="image/png,image/jpeg,image/webp" hidden>
            <button class="sm" id="capChoose">${recIcon('camera')} Фрагмент фото</button>
            ${demo?'<button class="sm ghost" id="capExample">Пример фото</button>':''}</div>
            <div id="capRef" hidden><img alt="Образец"><button class="sm ghost">Сбросить</button></div>
            <small id="capHint" role="status"></small><div class="cap-list" id="capMatches"></div>
            <button class="sm ghost" id="capRefresh">Обновить снимок</button>
          </div>
        </div>
      </section>
      <section id="capVideo" hidden>
        <input type="file" id="capMovie" accept="video/*" hidden>
        <div id="capFiles">
          <div class="cap-import">
            <svg viewBox="0 0 164 84" width="164" height="84" aria-hidden="true">
              <rect x="8" y="3" width="48" height="78" rx="9" fill="#a5efcf"/>
              <rect x="12" y="7" width="40" height="70" rx="6" fill="#194747"/>
              <path d="M24 22L41 31 24 40Z" fill="#9eeace"/>
              <rect x="17" y="52" width="30" height="10" rx="4" fill="#55cda2"/>
              <circle cx="39" cy="57" r="9" fill="#fff9" stroke="white" stroke-width="2"/>
              <path d="M64 42H85M79 36L85 42 79 48" stroke="#83cfae" stroke-width="3" stroke-linecap="round" fill="none"/>
              ${['#a2dbff','#ffcc7b','#8de7bb'].map((color,i)=>`<g transform="translate(95 ${9+i*24})">
                 <rect width="63" height="18" rx="5" fill="${color}"/>
                 <circle cx="10" cy="9" r="4" fill="#234457"/>
                 <path d="M21 9H${[51,41,46][i]}" stroke="#234457" stroke-width="3" stroke-linecap="round"/>
              </g>`).join('')}
            </svg>
            <div><strong>${esc(t('capture.preview_title'))}</strong><p>${esc(t('capture.intro'))}</p></div>
          </div>
          <div class="cap-row"><button id="capFile" class="primary">${recIcon('play')} Выбрать видео</button>
          ${demo||recent?`<select id="capDemo" aria-label="${esc(recent?t('capture.choose'):t('capture.example'))}">
            <option value="">${esc(recent?t('capture.choose'):t('capture.example'))}</option>
            ${recent?`<option value="recent">${esc(t('capture.use_last'))}</option>`:''}
            ${demo?`<option value="clip">${esc(t('capture.clip'))}</option>
            <option value="album">${esc(t('capture.album'))}</option>
            <option value="channel">${esc(t('capture.channel'))}</option>`:''}
          </select>`:''}</div>
        </div>
        <div class="cap-grid" id="capTimeline" hidden>
          <div class="cap-film">
            <div class="cap-stage"><div class="cap-frame"><video playsinline muted id="capPlayer" tabindex="0" role="button" aria-label="Отметить касание на кадре"></video><span id="capPoint" hidden></span></div></div>
            <input type="range" min="0" step="0.01" value="0" id="capSeek" aria-label="Позиция видео">
            <div class="cap-row"><button id="capPlay" class="sm">Смотреть</button><small id="capTime"></small></div>
          </div>
          <div class="cap-side">
            <div id="capProgress" role="status"></div>
            <div id="capAI" hidden>
              <details><summary id="capCount"></summary><div id="capFrames"></div></details>
              <select id="capSource" hidden aria-label="${esc(t('capture.source'))}"></select>
              <small id="capTarget"></small><small id="capPrivacy"></small>
              <button id="capAnalyze">${esc(t('capture.model'))}</button>
            </div>
            <small id="capLong" hidden>${esc(t('capture.long'))}</small>
            <div class="cap-list" id="capMarks"></div>
            <label id="capPartial" hidden><input type="checkbox" id="capReviewed"> ${esc(t('capture.reviewed'))}</label>
            <details class="cap-help"><summary>${esc(t('capture.manual'))}</summary><small>${esc(t('capture.tips'))}</small>
            <button class="sm ghost" id="capReplace" title="${esc(t('capture.new'))}">${esc(t('capture.sample_label'))}</button></details>
          </div>
        </div>
      </section><div role="alert" id="capError"></div>`;
    $('mTitle').textContent='С экрана телефона';
    $('mBody').replaceChildren(root);
    $('mActs').innerHTML='<button class="sm ghost" id="capBack">Назад</button><span class="sp"></span><button class="primary" id="capApply" disabled>Добавить шаг</button>';
    modalSheet('wide','capture-sheet');
    openModal();
    const modal=$('modal'), video=$('capPlayer'), screen=$('capScreen'), go=$('capApply');
    let scan, generation=0, working=false, target, samples=[], example=false;
    const alive=()=>modal.classList.contains('on') && root.isConnected;
    const watch=new MutationObserver(()=>{
        if (alive()) return;
        watch.disconnect();
        scan?.abort();
        video.pause();
        video.removeAttribute('src');
        video.load();
        if (url) URL.revokeObjectURL(url);
    });
    watch.observe(modal,{attributes:true,attributeFilter:['class']});
    watch.observe($('mBody'),{childList:true});
    const error=message=>{if(alive()) $('capError').textContent=message;};
    function sync(){
        const count=marks.filter(m=>!m.uncertain).length;
        go.hidden=mode==='video'&&!marks.length;
        const blocked=marks.some(m=>m.uncertain)||(!$('capPartial').hidden&&!$('capReviewed').checked);
        go.disabled=mode==='photo'?!selected:!count||working||blocked;
        go.textContent=mode==='photo'?'Добавить шаг':t('capture.transfer',{count});
        $('capAnalyze').disabled=working;
        $('capSource').disabled=working;
        const assistant=mode==='video'&&!$('capAI').hidden;
        $('capAnalyze').classList.add('primary');
        go.classList.toggle('primary',!assistant);
        if(assistant||marks.length&&marks.every(m=>m.auto&&!m.title)&&mode==='video')go.textContent=t('capture.raw',{count});
        if(mode==='video'&&blocked)go.textContent=t('capture.disabled');
        $('capVideo').setAttribute('aria-busy',String(working));
    }
    function choose(tab){
        mode=tab;
        video.pause();
        error('');
        $('capPhoto').hidden=tab!=='photo';
        $('capVideo').hidden=tab==='photo';
        for(const [id,on] of [['capFind',tab==='photo'],['capClip',tab!=='photo']]){
            $(id).classList.toggle('on',on);
            $(id).setAttribute('aria-pressed',String(on));
        }
        sync();
    }
    $('capFind').onclick=()=>choose('photo');
    $('capClip').onclick=()=>choose('video');
    // A direct import doesn't have a step picker to return to.
    $('capBack').hidden=initial==='video';
    $('capBack').onclick=()=>recLibOpen();
    function pick(i){
        selected=nodes[i];
        const [x,y,r,b]=selected.bounds;
        Object.assign($('capBox').style,{left:x*100+'%',top:y*100+'%',width:(r-x)*100+'%',height:(b-y)*100+'%'});
        $('capBox').hidden=screen.hidden;
        for (const button of $('capMatches').children) button.setAttribute('aria-pressed',String(+button.dataset.index===i));
        sync();
    }
    const expand=$('capExpand');
    expand.onclick=()=>{
        const visible=$('capPreview').classList.toggle('expanded');
        expand.setAttribute('aria-expanded',String(visible));
        expand.textContent=visible?'Скрыть снимок':'Показать снимок';
    };
    screen.onclick=event=>{
        if (!alive() || !dump || screen.hidden || mode!=='photo') return;
        const rect=screen.getBoundingClientRect();
        const hits=captureAt(nodes,(event.clientX-rect.left)/rect.width,(event.clientY-rect.top)/rect.height);
        $('capQuery').value='';
        resetPhoto(hits);
        if (hits.length===1) pick(hits[0].i);
    };
    function results(hits=null){
        selected=null;
        sync();
        $('capBox').hidden=true;
        const list=$('capMatches'), hint=$('capHint'), q=$('capQuery').value.trim();
        list.replaceChildren();
        if (!dump) return;
        let found;
        list.scrollTop=0;
        if (hits) {
            const first=new Set(hits.map(hit=>hit.i));
            found=hits.concat(nodes.flatMap((_,i)=>first.has(i)?[]:[{i}]));
            hint.textContent=hits.length>1 ? 'Здесь несколько элементов. Уточните в списке.' :
                hits.length ? 'Проверьте выделенный элемент.' : 'Здесь нет кнопки. Выберите элемент в списке.';
        } else if (chosen) {
            if(captureContrast(chosen)<12) { hint.textContent='Мало деталей. Вырежьте всю кнопку вместе с надписью.'; return; }
            found=captureRank(chosen,nodes.slice(0,500).map(n=>captureSignature(screen,n.bounds)));
            const close=found.length>1 && found[0].score-found[1].score<=5;
            const prompt=close?'Похожие элементы. Сверьте подсветку на снимке.':'Сходство по форме и цвету. Выберите элемент.';
            hint.textContent=(found.length?prompt:'Совпадений нет. Вырежьте кнопку целиком или введите текст.')+(nodes.length>500?' Сравнили первые 500 элементов.':'');
        } else {
            found=q?repairCandidates(nodes,q,dump.nodes):nodes.map((_,i)=>({i}));
            hint.textContent=found.length?'Найдено · '+found.length:nodes.length?'Ничего не найдено. Измените запрос или обновите снимок.':'Нет элементов для нажатия. Смените экран или разберите видео.';
        }
        let count=0;
        function more(){
            for(const {i,label,score} of found.slice(count,count+30)){
                const n=nodes[i], btn=document.createElement('button');
                btn.type='button';
                btn.dataset.index=i;
                btn.setAttribute('aria-pressed','false');
                const title=label||recNodeLabel(n)||'Элемент '+(i+1);
                const id=(n.resourceId||'').split('/').pop();
                const where=n.bounds[1]<.33?'сверху':n.bounds[1]<.66?'в центре':'снизу';
                btn.innerHTML=`<span>${esc(title)}<small>${id?esc(id)+' · ':''}${where}</small></span>${score!=null?'<b>'+score+'%</b>':''}`;
                const thumb=captureThumbnail(screen,n.bounds);
                if (thumb) btn.prepend(thumb);
                btn.onclick=()=>pick(i);
                list.append(btn);
            }
            count+=30;
            if(count<found.length){
                const btn=document.createElement('button');
                btn.textContent='Показать ещё';
                btn.onclick=()=>{btn.remove();more();};
                list.append(btn);
            }
        }
        more();
    }
    function resetPhoto(hits=null){
        photoId++;
        chosen=null;
        $('capRef').hidden=true;
        $('capRef').querySelector('img').removeAttribute('src');
        results(hits);
    }
    async function inspect(){
        const id=++loadId;
        dump=null;
        nodes=[];
        screen.hidden=true;
        expand.hidden=true;
        $('capChoose').disabled=true;
        if(demo) $('capExample').disabled=true;
        resetPhoto();
        const hint=$('capHint');
        hint.textContent='Получаем снимок…';
        if(!serial){hint.textContent='Для поиска сначала выберите телефон в редакторе.';return;}
        try{
            const data=await api('/api/devices/'+encodeURIComponent(serial)+'/inspect');
            if(!alive() || loadId!==id) return;
            if(data.screenshot){
                screen.src=data.screenshot;
                await screen.decode();
                if(!alive() || loadId!==id) return;
                screen.hidden=false;
                expand.hidden=false;
                $('capChoose').disabled=false;
            }
            dump=data;
            nodes=repairNodes(data).filter(n=>repairUsable(n)&&n.enabled!==false&&n.bounds[2]>n.bounds[0]&&n.bounds[3]>n.bounds[1]);
            if(demo) $('capExample').disabled=screen.hidden||!nodes.length;
            results();
        }catch(e){if(alive()&&loadId===id)hint.textContent='Не получили снимок. Обновите его или выберите другой телефон.';}
    }
    $('capRefresh').onclick=inspect;
    $('capQuery').oninput=()=>resetPhoto();
    $('capRef').querySelector('button').onclick=()=>resetPhoto();
    $('capChoose').onclick=()=>$('capImage').click();
    async function compare(file){
        if(!file) return;
        resetPhoto();
        const id=photoId;
        $('capMatches').replaceChildren();
        $('capHint').textContent='Сравниваем фрагмент…';
        const img=new Image(), src=URL.createObjectURL(file);
        try{
            if(!['image/png','image/jpeg','image/webp'].includes(file.type) || file.size>12000000) throw Error();
            img.src=src;
            await img.decode();
            if(!alive()||photoId!==id) return;
            if(img.naturalWidth*img.naturalHeight>24000000) throw Error();
            chosen=captureSignature(img);
            $('capQuery').value='';
            $('capRef').querySelector('img').replaceWith(img);
            img.alt='Образец';
            $('capRef').hidden=false;
            if(window.innerWidth<=580) $('capHint').scrollIntoView({block:'center'});
            results();
        }catch(e){if(alive()&&photoId===id) $('capHint').textContent='Выберите фрагмент PNG, JPEG или WebP до 12 МБ и 24 Мп.';}
        finally{URL.revokeObjectURL(src);}
    }
    $('capImage').onchange=e=>{compare(e.target.files[0]);e.target.value='';};
    if(demo) $('capExample').onclick=()=>{
        const [x,y,r,b]=(nodes.find(n=>n.text==='Сиреневый')||nodes[0]).bounds;
        const canvas=document.createElement('canvas'), w=screen.naturalWidth,h=screen.naturalHeight;
        canvas.width=Math.round((r-x)*w); canvas.height=Math.round((b-y)*h);
        canvas.getContext('2d').drawImage(screen,x*w,y*h,(r-x)*w,(b-y)*h,0,0,canvas.width,canvas.height);
        const id=photoId;
        canvas.toBlob(file=>{if(alive()&&photoId===id)compare(file);});
    };

    function showMark(mark){
        const point=$('capPoint');
        point.hidden=!mark;
        if(mark){point.style.left=mark.at.x*100+'%';point.style.top=mark.at.y*100+'%';}
    }
    const time=t=>t.toFixed(2).replace('.',',')+' с';
    const info=message=>{$('capProgress').textContent=message;};
    function reviewStatus(){
        const count=new Set(marks.map(m=>m.title).filter(Boolean)).size;
        info(t('capture.ready',{n:marks.length,count})
            +(marks.some(m=>m.uncertain)?' '+t('capture.review'):'')
            +(!$('capPartial').hidden&&!$('capReviewed').checked?' '+t('capture.partial'):''));
    }
    function manualEdit(){
        if(!$('capAI').hidden){
            $('capAI').hidden=true;
            info(t('capture.touched'));
        }else info('');
    }
    function renderMarks(){
        const list=$('capMarks');
        list.replaceChildren();
        marks.sort((a,b)=>a.t-b.t);
        for(const mark of marks){
            const row=document.createElement('div');
            const title=mark.element||{swipe:'Свайп',long_tap:'Удержание',tap:'Касание'}[mark.step.kind];
            row.innerHTML=`<button type="button"><span>${esc(title)}<small>${time(mark.t)}${mark.title?' · '+esc(mark.title):''}</small></span></button>
              <button aria-label="Удалить отметку ${time(mark.t)}">${recIcon('x')}</button>`;
            row.firstElementChild.onclick=()=>{video.pause();video.currentTime=mark.t;showMark(mark);};
            row.lastElementChild.disabled=working;
            row.lastElementChild.onclick=()=>{
                const position=marks.indexOf(mark), top=list.scrollTop;
                manualEdit();error('');
                marks=marks.filter(m=>m!==mark);
                showMark(null);
                renderMarks();
                if (marks.some(m=>m.review || m.title)) reviewStatus();
                list.scrollTop=top;
                const next=list.children[Math.min(position,marks.length-1)];
                (next?.firstElementChild || $('capPlay')).focus({preventScroll:true});
            };
            if(mark.review){
                const include=document.createElement('label');
                include.innerHTML=`<input type="checkbox" ${mark.uncertain?'':'checked'}> ${esc(t('capture.include'))}`;
                include.firstChild.onchange=e=>{mark.uncertain=!e.target.checked;reviewStatus();sync();};
                row.append(include);
            }
            list.append(row);
        }
        sync();
    }
    $('capReviewed').onchange=()=>{reviewStatus();sync();};
    function resetMovie(){
        $('capPartial').hidden=true;
        $('capReviewed').checked=false;
        generation++;
        scan?.abort();
        working=false;
        target=null;
        samples=[];
        marks=[];
        error('');
        info('');
        showMark(null);
        video.pause();
        if(url)URL.revokeObjectURL(url);
        url=null;
        video.removeAttribute('src');
        $('capTimeline').hidden=$('capAI').hidden=true;
        $('capFiles').hidden=false;
        $('capFrames').replaceChildren();
        $('capAI').querySelector('details').open=false;
        $('capVideo').querySelector('.cap-help').open=false;
        renderMarks();
    }
    async function analyze(){
        const seq=generation;
        const owns=()=>alive()&&seq===generation;
        scan=new AbortController();
        working=true;
        sync();
        info(t('capture.choosing',{n:0}));
        $('capLong').hidden=video.duration<=24;
        try{
            const data=await videoScan(url,scan.signal,n=>{if(owns())info(t('capture.choosing',{n}));});
            if(!owns())return;
            samples=data.frames;
            marks=data.events;
            info(marks.length?t('capture.local',{count:marks.length}):t('capture.unseen'));
            renderMarks();
            if(marks.length>12){
                info(t('capture.limit'));
                return;
            }
            const [cfg,local]=await Promise.all([
                api('/api/vlm').catch(()=>null),
                marks.length?api('/api/ai/video-local').catch(()=>null):null
            ]);
            if(!owns())return;
            const options=[];
            if(local?.available)options.push({name:t('capture.vision'),target:{local:true}});
            if(cfg?.enabled&&cfg.model&&cfg.url&&cfg.vision!=='no'&&(!demo||example)){
                options.push({name:cfg.model+' · '+new URL(cfg.url).host,target:{url:cfg.url,model:cfg.model}});
            }
            if(!options.length){
                info($('capProgress').textContent+' '+(demo&&!example?t('capture.fallback'):t('capture.no_model')));
                return;
            }
            const picker=$('capSource');
            picker.replaceChildren(...options.map((opt,i)=>new Option(opt.name,String(i))));
            picker.hidden=options.length<2;
            $('capTarget').hidden=!picker.hidden;
            picker.onchange=()=>{
                const opt=options[+picker.value];
                target=opt.target;
                $('capTarget').textContent=opt.name;
                $('capPrivacy').textContent=target.local?t('capture.locinfo'):t('capture.warning');
                $('capAnalyze').textContent=target.local?t('capture.native'):t('capture.model');
                const preview=videoInputs(samples,target.local);
                $('capCount').textContent=t('capture.privacy',{count:preview.length});
                $('capFrames').innerHTML=preview.map((f,i)=>`<img src="${f.image}" alt="${esc(t('capture.snap',{n:i+1}))}">`).join('');
            };
            picker.onchange();
            $('capAI').hidden=false;
        }catch(e){if(owns())info(t('capture.decode'));}
        finally{if(owns()){working=false;renderMarks();}}
    }
    $('capAnalyze').onclick=async()=>{
        if(working||!state()||!target||!samples.length)return;
        const seq=generation;
        const owns=()=>alive()&&seq===generation;
        error('');
        working=true;
        video.pause();
        renderMarks();
        info(t('capture.running'));
        try{
            const result=await videoRead(samples,target);
            if(!owns())return;
            if(!state())throw Error('Телефон или сценарий изменился.');
            if(!result.length){info(t('capture.none'));return;}
            for(const m of result)m.review=m.uncertain;
            const partial=marks.some(m=>!result.some(r=>Math.abs(r.t-m.t)<.28));
            $('capPartial').hidden=!partial;
            $('capReviewed').checked=false;
            marks=result;
            $('capAI').hidden=true;
            reviewStatus();
            video.pause();video.currentTime=marks[0].t;showMark(marks[0]);
        }catch(e){if(owns()){info(t('capture.none'));error(e.message);}}
        finally{if(owns()){working=false;renderMarks();}}
    };
    function loadMovie(file,isExample=false){
        if(!file)return;
        resetMovie();
        example=isExample;
        url=URL.createObjectURL(file);
        video.src=url;
    }
    $('capReplace').onclick=resetMovie;
    $('capFile').onclick=()=>$('capMovie').click();
    $('capMovie').onchange=e=>{loadMovie(e.target.files[0]);e.target.value='';};
    async function readLatest(){
        if(!recent||!state()||PULT.latestVideo!==recent)return error(t('capture.record_unavailable'));
        const seq=++generation;
        try{
            const response=await fetch(recent.url,{cache:'no-store',redirect:'error'});
            if(!response.ok)throw Error();
            if(Number(response.headers.get('Content-Length'))>120*1024*1024){
                if(alive()&&seq===generation)error(t('capture.size'));
                return;
            }
            const file=await response.blob();
            if(alive()&&state()&&seq===generation)loadMovie(file);
        }catch(e){if(alive()&&seq===generation)error(t('capture.record_unavailable'));}
    }
    if(demo||recent) $('capDemo').onchange=async e=>{
        const key=e.target.value;
        if(!key)return;
        e.target.value='';
        if(key==='recent')return readLatest();
        const seq=++generation;
        try{
            const response=await fetch('/demo/story/'+key);
            if(!response.ok)throw Error();
            const file=await response.blob();
            if(alive()&&seq===generation)loadMovie(file,true);
        }catch(e){if(alive()&&seq===generation)error(t('capture.decode'));}
    };
    video.onerror=()=>{if(alive())error('Не удалось открыть запись. Попробуйте MP4 или WebM.');};
    const seek=$('capSeek');
    function clock(){
        seek.value=video.currentTime;
        $('capTime').textContent=time(video.currentTime)+' / '+time(video.duration);
    }
    video.onloadedmetadata=()=>{
        if(!alive())return;
        if(!Number.isFinite(video.duration)||!video.duration) return error('Не удалось определить длину записи.');
        seek.max=video.duration;
        clock();
        $('capFiles').hidden=true;
        $('capTimeline').hidden=false;
        analyze();
    };
    video.ontimeupdate=()=>{if(alive())clock();};
    video.onpause=()=>{if(alive())$('capPlay').textContent='Смотреть';};
    video.onplay=()=>{if(alive()){showMark(null);$('capPlay').textContent='Пауза';}};
    seek.oninput=()=>{video.pause();video.currentTime=+seek.value;showMark(null);};
    $('capPlay').onclick=()=>video.paused?video.play().catch(()=>error('Проверьте формат записи.')):video.pause();
    const position=e=>{
        const r=video.getBoundingClientRect();
        const norm=v=>Math.round(Math.min(.999,Math.max(.001,v))*1000)/1000;
        return {x:norm((e.clientX-r.left)/r.width),y:norm((e.clientY-r.top)/r.height)};
    };
    function mark(at,end,duration){
        if(working || !alive() || mode!=='video' || !video.paused || video.seeking || video.readyState<2) return;
        if(marks.length>=100)return error('Достигнут предел в 100 отметок.');
        const m={t:video.currentTime,at,step:captureGesture(at,end,duration)};
        manualEdit();
        marks.push(m);
        showMark(m);
        renderMarks();
    }
    let down;
    video.onpointerdown=e=>{
        if(!e.isPrimary||e.button!==0) return;
        if(!video.paused){video.pause();return;}
        video.setPointerCapture(e.pointerId);
        down={at:position(e),t:e.timeStamp};
    };
    video.onpointercancel=()=>{down=null;};
    video.onpointerup=e=>{
        if(!down||!e.isPrimary)return;
        mark(down.at,position(e),(e.timeStamp-down.t)/1000);
        down=null;
    };
    video.onkeydown=e=>{
        if(e.key==='Enter'||e.key===' '){e.preventDefault();video.pause();if(!e.repeat)mark({x:.5,y:.5},{x:.5,y:.5},0);}
    };
    go.onclick=()=>{
        if(!alive() || go.disabled)return;
        error('');
        if(!state())return error('Телефон или сценарий изменился. Откройте инструмент заново.');
        if(mode==='photo'){
            if(!selected || !nodes.includes(selected))return;
            const step=recBuildClickStep(selected,dump);
            closeModal();
            const added=recPush(step);
            recCropStep(added);
            if (typeof stepReveal==='function') stepReveal(added,true,true);
        }else{
            const batch=videoMaterialize(marks);
            if(!batch.length || working)return;
            closeModal();
            steps.push(...batch);
            REC.lastAt=Date.now();
            recRender();
            recSave();
            if (typeof stepReveal==='function') stepReveal(batch[0],true,true);
        }
    };
    const videoFirst=!!recording || initial==='video' || !serial;
    choose(videoFirst?'video':'photo');
    if(videoFirst)$('capClip').focus({preventScroll:true});
    if(recording && recording===recent)readLatest();
    if(!serial)$('capFind').hidden=true;
    else if(videoFirst)$('capFind').addEventListener('click',inspect,{once:true});
    else inspect();
}
