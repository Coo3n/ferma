/* Scan a bounded sample on a detached video. The player never seeks during analysis. */
function videoWindowKey(image) {
    const canvas=document.createElement('canvas');
    canvas.width=16;
    canvas.height=24;
    const ctx=canvas.getContext('2d',{willReadFrequently:true});
    ctx.drawImage(image,0,0,16,24);
    const bytes=ctx.getImageData(0,0,16,24).data;
    let key='';
    for(let i=0;i<bytes.length;i+=4) key+=((bytes[i]*3+bytes[i+1]*6+bytes[i+2])/10>>4).toString(16);
    return key;
}

function videoWindowSimilarity(a,b) {
    if(!a||!b||a.length!==384||b.length!==384)return 0;
    let diff=0,features=0;
    for(let i=16;i<368;i++){
        const d=Math.abs(parseInt(a[i],16)-parseInt(b[i],16));
        diff+=d;
        features+=Number(d>1);
    }
    return Math.max(0,Math.round(100-100*(diff/352+features*2/352)));
}

// A compact new light spot against a stable background. Reject full-screen
// transitions and broad highlights. Suggestions are never executed here.
function videoTouch(prev,cur,w,h){
    if(!prev)return null;
    let x1=w,y1=h,x2=0,y2=0,n=0,change=0;
    for(let y=1;y<h-1;y++)for(let x=1;x<w-1;x++){
        const k=(y*w+x)*4;
        const d=cur[k]+cur[k+1]+cur[k+2]-prev[k]-prev[k+1]-prev[k+2];
        if(Math.abs(d)>100)change++;
        if(d>105 && Math.min(cur[k],cur[k+1],cur[k+2])>184){
            x1=Math.min(x,x1); y1=Math.min(y,y1); x2=Math.max(x,x2); y2=Math.max(y,y2); n++;
        }
    }
    const width=x2-x1+1,height=y2-y1+1;
    if(n<7 || change>w*h*.035 || Math.max(width,height)>Math.min(w,h)*.12 ||
        Math.min(width,height)<3 || width/height<.55 || width/height>1.8)return null;
    return {x:+((x1+x2+1)/(2*w)).toFixed(3),y:+((y1+y2+1)/(2*h)).toFixed(3)};
}

function videoSamples(frames,events,limit=12) {
    const keep=new Set();
    function spread(items,n) {
        const size=Math.min(n,items.length);
        for(let i=0;i<size;i++)keep.add(items[Math.round(i*(items.length-1)/Math.max(size-1,1))]);
    }
    spread(events.map(e=>e.index),limit);
    const all=frames.map((_,i)=>i);
    spread(all.filter(i=>!keep.has(i)),limit-keep.size);
    return [...keep].sort((a,b)=>a-b).map(i=>frames[i]);
}

function videoEvent(source,name,signal,request) {
    return new Promise((resolve,reject)=>{
        const timeout=setTimeout(fail,6000);
        function done(){
            clearTimeout(timeout);
            source.removeEventListener(name,ready);
            source.removeEventListener('error',fail);
            signal.removeEventListener('abort',fail);
        }
        function ready(){done();resolve();}
        function fail(){done();reject(new Error(t('capture.decode')));}
        if(signal.aborted)return fail();
        source.addEventListener(name,ready);
        source.addEventListener('error',fail);
        signal.addEventListener('abort',fail);
        try {request();}catch {fail();}
    });
}

async function videoScan(url,signal,progress,recordedDuration=0){
    const reader=document.createElement('video');
    reader.muted=true;
    reader.playsInline=true;
    reader.preload='auto';
    try{
        await videoEvent(reader,'loadeddata',signal,()=>{reader.src=url;});
        // Some MediaRecorder WebM files omit the duration from their header.
        const duration=Number.isFinite(reader.duration)&&reader.duration>0 ? reader.duration : recordedDuration;
        if(!Number.isFinite(duration)||duration<=0)throw Error(t('capture.decode'));
        const scale=Math.min(1,640/Math.max(reader.videoWidth,reader.videoHeight),360/Math.min(reader.videoWidth,reader.videoHeight));
        const frame=document.createElement('canvas'),probe=document.createElement('canvas');
        frame.width=Math.max(1,Math.round(reader.videoWidth*scale));
        frame.height=Math.max(1,Math.round(reader.videoHeight*scale));
        const w=probe.width=Math.max(1,Math.round(frame.width*.5)),h=probe.height=Math.max(1,Math.round(frame.height*.5));
        const real=frame.getContext('2d'),ctx=probe.getContext('2d',{willReadFrequently:true});
        const count=Math.max(1,Math.min(144,Math.ceil(duration*6)));
        const frames=[],events=[];
        let prev;
        for(let index=0;index<count;index++){
            const at=Math.round(index*duration/count*1000)/1000;
            if(index)await videoEvent(reader,'seeked',signal,()=>reader.currentTime=at);
            if(signal.aborted)throw Error();
            real.drawImage(reader,0,0,frame.width,frame.height);
            ctx.drawImage(frame,0,0,w,h);
            const current=ctx.getImageData(0,0,w,h).data;
            const spot=videoTouch(prev,current,w,h);
            if(spot && (!events.length||at-events.at(-1).t>.29)){
                events.push({t:at,index,at:spot,step:{kind:'tap',args:{...spot}},auto:true});
            }
            prev=current;
            const marked=events.at(-1)?.index===index;
            frames.push({t:at,image:frame.toDataURL('image/jpeg',.76),
                ...(marked?{...spot,before:frames.at(-1)?.image}:{})});
            if(index%6===0)progress(Math.round(100*index/count));
        }
        return {frames:videoSamples(frames,events),events};
    }finally{
        reader.removeAttribute('src');
        reader.load();
    }
}

function videoProposal(item,frame,image){
    const {x,y,x2,y2,kind,element,window:scene,confidence}=item;
    const coord=v=>Number.isFinite(v)&&v>=0&&v<=1;
    if(!frame || !coord(x)||!coord(y)||!['tap','long_tap','swipe'].includes(kind))throw Error(t('capture.reply'));
    const title=String(scene||'').trim().slice(0,95) || t('capture.window');
    const label=String(element||'').trim().slice(0,90);
    const duration=Math.min(5,Math.max(.1,Number(item.duration)||(kind==='swipe'?.35:.8)));
    const step={kind,args:{x,y},window_key:videoWindowKey(image)};
    if(kind==='swipe'){
        if(!coord(x2)||!coord(y2))throw Error(t('capture.reply'));
        step.args={x1:x,y1:y,x2,y2,duration};
    }else if(kind==='long_tap')step.args.duration=duration;
    else if(label){
        // The text is data, never code. Use the regular click resolver with a
        // small reference image and no blind coordinate fallback.
        const w=image.naturalWidth,h=image.naturalHeight;
        const [cx,cy,rw,rh]=item.label_box||[x,y,.32,.045];
        const left=Math.max(0,(cx-rw/2-.022)*w),top=Math.max(0,(cy-rh/2-.012)*h);
        const width=Math.min(w-left,w*(rw+.044)),height=Math.min(h-top,h*(rh+.024));
        step.kind='click';
        step.args={};
        step.selector={call:'click',args:'text='+JSON.stringify(label)};
        step.texts=[label];
        step.note='«'+label+'»';
        step.crop=recCropData(image,left,top,width,height,1);
    }
    return {step,title,element:label,at:{x,y},t:frame.t,auto:true,uncertain:confidence!=='high'||(kind==='tap'&&!label)};
}

function videoInputs(samples,local){
    return samples.filter(f=>!local||f.x!==undefined).map(({before,...f})=>
        local&&before ? {...f,image:before} : f);
}
async function videoRead(samples,target){
    const frames=videoInputs(samples,target.local);
    const {steps}=target.local ? await post('/api/ai/video-local',{consent:true,frames})
        : await post('/api/ai/video-steps',{...target,consent:true,frames});
    if(!Array.isArray(steps)||steps.length>100)throw Error(t('capture.reply'));
    const results=[];
    for(const item of steps){
        const frame=frames[item.frame];
        if(!frame)throw Error(t('capture.reply'));
        const image=new Image();
        image.src=frame.image;
        await image.decode();
        results.push(videoProposal(item,frame,image));
    }
    return results.sort((a,b)=>a.t-b.t);
}

function videoMaterialize(marks){
    let stage;
    if(marks.some(m=>m.uncertain))return [];
    return marks.map(m=>{
        if(!m.title)stage=null;
        else if(stage?.title!==m.title)stage={id:recStepUid(),title:m.title};
        return {...m.step,id:REC.nextId++,uid:recStepUid(),param:null,note:m.step.note||'',
            warn:m.step.kind==='click'?'':t('capture.check_position'),parent:null,...(stage?{stage:{...stage}}:{})};
    });
}

async function videoCompare(index,holder){
    const serial=S.active, group=stageUnits()[index];
    if(!serial||!group)return;
    const key=group.steps.find(s=>s.window_key)?.window_key;
    const owns=()=>holder.isConnected && $('modal').classList.contains('on') && S.active===serial &&
        stageUnits()[index]?.steps[0]===group.steps[0];
    holder.textContent=t('capture.comparing');
    try{
        const dump=await api('/api/devices/'+encodeURIComponent(serial)+'/inspect');
        if(!owns())return;
        const img=new Image();
        img.src=dump.screenshot;
        await img.decode();
        if(!owns())return;
        const score=videoWindowSimilarity(key,videoWindowKey(img));
        const labels=group.steps.map(s=>s.texts?.[0]).filter(Boolean);
        const nodes=repairNodes(dump);
        const matches=labels.filter(label=>repairCandidates(nodes,label,dump.nodes).filter(n=>n.exact).length===1);
        holder.textContent=t('capture.compared',{score,count:matches.length,total:labels.length});
    }catch{if(owns())holder.textContent=t('capture.no_screen');}
}
