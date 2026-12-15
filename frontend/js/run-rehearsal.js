'use strict';

window.runRehearsal = (() => {
    const valid = id => typeof id === 'string' && /^[a-f0-9]{6,32}$/.test(id);
    const kinds = {click:'Нажатие', wait:'Ожидание', expect:'Проверка', wait_gone:'Исчезновение', other:'Другой шаг'};
    const states = {private:'Закрытый экран', missing:'Нет дерева', photo:'Только фото', unbound:'Шаг неизвестен'};
    function button(job){
        if (!valid(job?.id) || !['failed','passed'].includes(job.status) || !job.finished_at) return '';
        return '<button type="button" class="sm run-rehearse" onclick="runRehearsal.open(\''+job.id+'\')">'+
            '<svg class="ic" aria-hidden="true"><use href="#i-layers"/></svg>Проверить шаги по снимкам</button>';
    }
    function cell(row,source,result){
        const label='Шаг '+(row.index+1);
        let value='Нет данных',style='muted';
        if(!row.supported)value='Вне проверки';
        else if(result!=null){
            const count=result.count;
            style=count===0?'empty':count===1?'single':'many';
            value=count===0?'Нет цели':count===1?'1 цель':count+' совп.';
            if(result.fallback)value+=' · запасная';
        }
        const same=source.index===row.index && source.state==='xml';
        return '<td data-label="'+label+'" class="rh-'+style+(same?' rh-origin':'')+'">'+
            (same?'<span class="rh-marker">Снимок сбоя</span>':'')+esc(value)+'</td>';
    }
    function overview(data,chosen){
        const source=data.sources[chosen];
        if(!source || source.state!=='xml'){
            return '<h3>Нет дерева для сравнения</h3><p>Нужен снимок с деревом элементов. По одной фотографии проверить поиск нельзя.</p>';
        }
        const groups=[[],[],[]];
        for(const row of data.rows){
            const r=row.results[chosen];
            if(r)groups[Math.min(r.count,2)].push(row.index+1);
        }
        const row=data.rows.find(r=>r.index===source.index);
        const own=row?.results[chosen];
        const peers=data.sources.map((s,i)=>s.index===source.index && s.state==='xml' && i!==chosen?row?.results[i]:null).filter(Boolean);
        const n=source.index+1;
        const title='Шаг '+n+' · ';
        let lead,note='',alert=false;
        if(!row){
            lead=title+'на другой странице';
            note='Откройте страницу со снимком сбоя, чтобы проверить этот шаг.';
        }else if(!own){
            lead=title+'поиск не проверяется';
            note='Сверьте этот шаг с журналом запуска.';
        }else if(row.kind==='wait_gone'){
            lead=title+(own.count?'цель ещё найдена':'цели нет');
            note=own.count?'Проверьте время ожидания исчезновения.':'При ожидании исчезновения это может быть нормальным результатом.';
            alert=!!own.count;
        }else if(own.count===0){
            lead=title+'цели нет в дереве';
            note='Сначала сверьте окно и условие поиска на этом шаге.';
            alert=true;
        }else if(own.count>1){
            lead=title+'совпадений — '+own.count;
            note='Сначала уточните условие поиска, чтобы осталась одна цель.';
            alert=true;
        }else if(own.fallback){
            lead=title+'1 цель по запасному условию';
            note='Сначала проверьте основной способ поиска.';
            alert=true;
        }else{
            lead=title+'найдена одна цель';
            note='Проверьте видимость элемента и результат действия в журнале.';
        }
        const changed=peers.filter(r=>r.count!==own?.count||r.fallback!==own?.fallback).length;
        const history=own && peers.length?
            'На том же шаге '+(changed?'результат поиска отличается · '+changed+' из '+peers.length:'поиск совпал на всех снимках ('+(peers.length+1)+')')+'.':
            own?'Других снимков этого шага нет.':'';
        const stat=(label,index)=>'<span>'+label+' · <b>'+groups[index].length+'</b></span>';
        return '<div class="rh-insight'+(alert?' rh-attention':'')+'"><h3>'+esc(lead)+'</h3><p>'+esc(note)+'</p>'+
            (history?'<small>'+esc(history)+'</small>':'')+'</div>'+
            '<div class="rh-counts" aria-label="Шаги на этом снимке и странице">'+
            stat('Одна цель',1)+stat('Нет цели',0)+stat('Несколько',2)+'</div>';
    }
    function render(data,chosen){
        const sources=data.sources;
        const label=(source,i)=>(i?'Ранее · '+i:'Выбранный')+' · '+(source.state==='xml'?'шаг '+(source.index+1):states[source.state]);
        const menu=sources.length>1?'<label class="rh-pick">Снимок для разбора<select>'+
            sources.map((s,i)=>'<option value="'+i+'"'+(chosen===i?' selected':'')+'>'+esc(label(s,i))+'</option>').join('')+
            '</select></label>':'';
        const headings=sources.map((source,i)=>{
            const desc=source.state==='xml'?'Сбой на шаге '+(source.index+1):states[source.state];
            return '<th scope="col" title="'+esc(source.id)+'">'+(i?'Ранее · '+i:'Этот запуск')+
                '<small>'+esc(desc)+'</small></th>';
        }).join('');
        const rows=data.rows.map(row=>'<tr><th scope="row">'+(row.index+1)+'. '+esc(kinds[row.kind])+'</th>'+
            row.results.map((r,i)=>cell(row,sources[i],r)).join('')+'</tr>').join('');
        return menu+'<div class="rh-top" role="status">'+overview(data,chosen)+'</div>'+
            '<div class="rh-grid" tabindex="0" role="region" aria-label="Шаги и сохранённые экраны"><table>'+
            '<thead><tr><th scope="col">Шаг</th>'+headings+'</tr></thead><tbody>'+rows+'</tbody></table></div>'+
            '<p class="rh-note">Сводка по шагам этой страницы на выбранном снимке. Отсутствие цели другого шага не означает ошибку. Совпадение не доказывает успешное действие.</p>';
    }
    function validate(d,id){
        return d?.basis==='saved_failure_matrix' && d.job_id===id && Array.isArray(d.sources) &&
            d.sources.length>0 && d.sources.length<=4 && d.sources[0].id===id && d.sources.every(s=>valid(s.id)&&
                (s.state==='xml'?Number.isInteger(s.index)&&s.index>=0&&s.index<d.total:Object.hasOwn(states,s.state))) &&
            Number.isInteger(d.offset)&&d.offset>=0 && Number.isInteger(d.total)&&d.total>d.offset &&
            Number.isInteger(d.page_size)&&d.page_size>0&&d.page_size<=10 && Array.isArray(d.rows)&&
            d.rows.length===Math.min(d.total-d.offset,d.page_size)&&d.rows.every((row,i)=>
                row.index===d.offset+i&&Object.hasOwn(kinds,row.kind)&&typeof row.supported==='boolean'&&
                Array.isArray(row.results)&&row.results.length===d.sources.length&&row.results.every((r,j)=>
                    row.supported&&d.sources[j].state==='xml'?r&&Number.isInteger(r.count)&&r.count>=0&&
                    typeof r.fallback==='boolean':r===null));
    }
    function open(id){
        if (!valid(id)) return;
        modalSheet('wide','rh-sheet');
        $('mTitle').textContent='Репетиция по снимкам';
        $('mBody').innerHTML='<section id="rhPanel"><p role="status">Сверяем сохранённые шаги…</p></section>';
        $('mActs').innerHTML='';
        const panel=$('rhPanel');
        const live=()=>panel.isConnected&&$('modal').classList.contains('on');
        openModal();
        let pending=false,focusSource=null;
        async function load(offset){
            if(pending||!live())return;
            pending=true;
            const footer=$('mActs');
            footer.querySelectorAll('button').forEach(button=>button.disabled=true);
            try {
                const data=await api('/api/jobs/'+id+'/rehearsal'+(offset==null?'':'?offset='+offset));
                if(!live())return;
                if(!validate(data,id))throw Error('Не удалось связать шаги с выбранным запуском.');
                let chosen=data.sources.findIndex(s=>s.id===focusSource);
                if(chosen<0)chosen=Math.max(0,data.sources.findIndex(s=>s.state==='xml'));
                panel.innerHTML=render(data,chosen);
                panel.className='rh-col-'+chosen+(data.sources.length===1?' rh-alone':'');
                const menu=panel.querySelector?.('.rh-pick select');
                if(menu)menu.onchange=()=>{
                    chosen=Number(menu.value);
                    focusSource=data.sources[chosen].id;
                    panel.className='rh-col-'+chosen;
                    panel.querySelector('.rh-top').innerHTML=overview(data,chosen);
                };
                footer.innerHTML='<small>Локально · без касаний телефона</small>';
                if(data.total>data.page_size){
                    footer.insertAdjacentHTML('beforeend','<div class="rh-pages"><button class="sm" type="button">Назад</button>'+
                        '<span role="status">'+(data.offset+1)+'–'+(data.offset+data.rows.length)+' из '+data.total+'</span>'+
                        '<button class="sm" type="button">Далее</button></div>');
                    const [prev,next]=footer.querySelectorAll('button');
                    prev.disabled=!data.offset;next.disabled=data.offset+data.rows.length>=data.total;
                    prev.onclick=()=>load(Math.max(0,data.offset-data.page_size));
                    next.onclick=()=>load(data.offset+data.page_size);
                    if(offset!=null)panel.querySelector('.rh-grid').focus({preventScroll:true});
                }
                $('mBody').scrollTop=0;
            } catch(error){
                if(!live())return;
                panel.innerHTML='<p role="alert">'+esc(error.message||'Не удалось загрузить сохранённые шаги.')+'</p>';
                footer.innerHTML='<button class="sm" type="button">Повторить проверку</button>';
                footer.querySelector('button').onclick=()=>load(offset);
            } finally {pending=false;}
        }
        return load();
    }
    return {button,open};
})();
