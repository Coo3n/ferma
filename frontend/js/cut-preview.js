'use strict';

// The plan is authoritative. A missing or shorter clip never truncates the captions.
function cutSegments(rows) {
    let end=0;
    return rows.map((row,index)=>{
        const start=end;
        end+=row.seconds*1000;
        const line=row.line.trim().replace(/\s+/gu,' ');
        const needed=Math.ceil([...line].length/15);
        const cues=[];
        // Prefer whitespace boundaries. Keep at most two short lines on a phone.
        const words=line.split(' ').filter(Boolean);
        const lines=[];
        let part='';
        for(const word of words){
            if(part && [...part+' '+word].length>28){lines.push(part);part='';}
            part=part?part+' '+word:word;
        }
        if(part)lines.push(part);
        const count=Math.ceil(lines.length/2);
        for(let i=0;i<count;i++){
            const at=n=>start+Math.round((end-start)*n/count);
            cues.push({start:at(i),end:at(i+1),text:lines.slice(i*2,i*2+2).join('\n')});
        }
        return {start,end,index,shot:row.shot,line,needed,cues,fast:needed>row.seconds};
    });
}

function cutClock(ms,full=false){
    const sec=Math.floor(ms/1000);
    const two=n=>String(n).padStart(2,'0');
    const time=two(Math.floor(sec/60)%60)+':'+two(sec%60);
    return full?two(Math.floor(sec/3600))+':'+time+','+String(ms%1000).padStart(3,'0'):time;
}

function cutSrt(parts){
    return parts.flatMap(p=>p.cues).map((c,i)=>
        `${i+1}\r\n${cutClock(c.start,true)} --> ${cutClock(c.end,true)}\r\n${c.text.replace(/\n/g,'\r\n')}\r\n\r\n`
    ).join('');
}

function cutPreviewEntry(d){
    if(d.kind!=='video')return '';
    return `<button type="button" class="sm cut-entry" id="cutEntry" onclick="cutPreviewOpen()" ${d.board?.rows.length?'':'hidden'}>${recIcon('play')}${esc(t('cut.title'))}</button>`;
}
function cutPreviewRefresh(d){
    if($('cutEntry'))$('cutEntry').hidden=!d.board?.rows.length;
}

function cutPreviewOpen(){
    const d=STAGES.draft;
    if(STAGES.pending||d.kind!=='video'||!d.board?.rows.length)return;
    const parts=cutSegments(d.board.rows), total=parts.at(-1).end;
    const file=d.files[0], srt=cutSrt(parts);
    const slow=parts.filter(p=>p.fast);
    const prevScroll=$('mBody').scrollTop;
    document.querySelectorAll('#mBody video').forEach(v=>v.pause());
    $('mTitle').textContent=t('cut.title');
    modalSheet('wide','cut-sheet');
    $('mBody').innerHTML=`<div id="cutView">
      <div class="cut-screen">
        <div class="cut-stage">
          ${file?.url?'<video id="cutClip" playsinline muted preload="metadata"></video>':''}
          <small id="cutNum"></small><strong id="cutShot"></strong><span id="cutLine" dir="auto"></span>
        </div>
        <div class="cut-transport">
          <button type="button" id="cutPlay" class="icon"></button>
          <input type="range" min="0" max="${total}" step="1" value="0" id="cutSeek" aria-label="${esc(t('cut.seek'))}">
          <output id="cutTime"></output>
        </div>
      </div>
      <div class="cut-list">
        <p id="cutInfo" role="status"></p>
        ${slow.length?`<div class="cut-note">${recIcon('timer')}<div>${esc(t('cut.fast',{n:slow.length}))}<button type="button" class="sm" id="cutFit">${esc(t('cut.fit',{n:slow.reduce((sum,p)=>sum+p.needed-(p.end-p.start)/1000,0)}))}</button></div></div>`:''}
        <div class="cut-parts">${parts.map(p=>`<button type="button" data-part="${p.index}">
          <time>${cutClock(p.start)}</time><span>${esc(p.shot.trim()||p.line||t('cut.frame',{n:p.index+1}))}</span>
          ${p.fast?`<small>${esc(t('cut.need',{n:p.needed}))}</small>`:''}</button>`).join('')}</div>
        <button type="button" class="sm ghost" id="cutEdit">${recIcon('pencil')}${esc(t('cut.edit'))}</button>
      </div></div>`;
    $('mActs').innerHTML=`<button id="cutBack">${recIcon('back')}${esc(t('cut.back'))}</button>
      <button id="cutSave" class="primary" ${srt?'':'disabled'}>${recIcon('download')}${esc(t('cut.srt'))}</button>`;
    const root=$('cutView'), clip=$('cutClip'), play=$('cutPlay'), seek=$('cutSeek'), info=$('cutInfo');
    const buttons=[...root.querySelectorAll('[data-part]')];
    let current=-1, pos=0, timer=0, origin=0, ready=false;
    const alive=()=>root.isConnected&&$('modal').classList.contains('on')&&STAGES.draft===d;
    function draw(ms){
        pos=Math.min(total,Math.max(0,Math.round(ms)));
        const p=parts.find(v=>pos<v.end)||parts.at(-1);
        if(p.index!==current){
            if(current>=0)buttons[current].removeAttribute('aria-current');
            current=p.index;
            const btn=buttons[current];
            btn.setAttribute('aria-current','step');
            const list=btn.parentNode;
            if(btn.offsetTop<list.scrollTop || btn.offsetTop+btn.offsetHeight>list.scrollTop+list.clientHeight)
                list.scrollTop=Math.max(0,btn.offsetTop-list.clientHeight/3);
            $('cutNum').textContent=t('cut.frame',{n:current+1});
            $('cutShot').textContent=p.shot;
        }
        const cue=p.cues.find(c=>pos<c.end);
        $('cutLine').textContent=cue?.text||'';
        $('cutShot').hidden=ready && pos<clip.duration*1000;
        if(clip)clip.hidden=!$('cutShot').hidden;
        seek.value=pos;
        $('cutTime').textContent=cutClock(pos)+' / '+cutClock(total);
        seek.setAttribute('aria-valuetext',$('cutTime').textContent);
    }
    function stop(){
        clearInterval(timer); timer=0;
        clip?.pause();
        play.innerHTML=recIcon('play');
        play.setAttribute('aria-label',t('cut.play'));
    }
    function tick(){
        if(!alive()){stop();return;}
        const onFilm=ready && !clip.ended && pos<clip.duration*1000;
        const now=performance.now();
        if(onFilm)origin=now-clip.currentTime*1000;
        draw(now-origin);
        if(pos>=total)stop();
    }
    function start(){
        if(pos>=total)jump(0);
        origin=performance.now()-pos;
        play.innerHTML=recIcon('pause');
        play.setAttribute('aria-label',t('cut.pause'));
        timer=setInterval(tick,60);
        if(ready && pos<clip.duration*1000){
            const session=timer;
            clip.play().catch(()=>{if(alive()&&session===timer)noClip();});
        }
    }
    function jump(ms){
        stop();draw(ms);
        if(ready)clip.currentTime=Math.min(clip.duration,pos/1000);
    }
    function noClip(){
        if(!alive())return;
        ready=false;
        info.textContent=t('cut.unavailable');
        draw(pos);
    }
    info.textContent=t('cut.local');
    if(clip){
        clip.onerror=noClip;
        clip.onloadedmetadata=()=>{
            if(!alive())return;
            if(!Number.isFinite(clip.duration)||clip.duration<=0)return noClip();
            ready=true;
            const resume=!!timer;
            jump(pos);
            const delta=Math.round((total-clip.duration*1000)/100)/10;
            info.textContent=t('cut.muted')+' '+(delta>0?t('cut.short',{n:delta}):delta<0?t('cut.long',{n:-delta}):t('cut.equal'));
            if(resume)start();
        };
        clip.src=file.url;
    }
    play.onclick=()=>timer?stop():start();
    seek.oninput=()=>jump(Number(seek.value));
    buttons.forEach((b,i)=>b.onclick=()=>jump(parts[i].start));
    if($('cutFit'))$('cutFit').onclick=()=>{
        if(!alive() || STAGES.pending)return;
        stop();
        if(!confirm(t('cut.confirm')))return;
        for(const p of slow)d.board.rows[p.index].seconds=p.needed;
        storySave(d);
        back(false);
        cutPreviewOpen();
    };
    $('cutSave').onclick=()=>{
        if(!srt)return;
        const link=document.createElement('a');
        link.download=(file?.name?.replace(/\.[^.]+$/,'')||'story')+'.srt';
        link.href=URL.createObjectURL(new Blob([srt],{type:'text/plain;charset=utf-8'}));
        link.click();
        setTimeout(()=>URL.revokeObjectURL(link.href),30000);
    };
    function back(edit){
        stop();
        d.boardOpen=true;
        storyDraw();
        if(edit){
            const row=$('boardRows')?.children[current];
            const el=row?.querySelector(parts[current].fast?'input':'textarea');
            el?.focus();el?.scrollIntoView({block:'center'});
        }else{
            $('mBody').scrollTop=prevScroll;
            $('cutEntry')?.focus({preventScroll:true});
        }
    }
    $('cutBack').onclick=()=>back(false);
    $('cutEdit').onclick=()=>back(true);
    const watch=new MutationObserver(()=>{
        if(alive())return;
        watch.disconnect();stop();
        if(clip){clip.onerror=null;clip.onloadedmetadata=null;clip.removeAttribute('src');clip.load();}
    });
    watch.observe($('modal'),{attributes:true,attributeFilter:['class']});
    watch.observe($('mBody'),{childList:true});
    stop();openModal();draw(0);
}
