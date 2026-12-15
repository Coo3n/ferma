'use strict';

/* Only structural IDs in this tab, scoped to a phone and app. Never store
   screenshots, visible content or selectors with user-provided text. */
const windowMemory = (() => {
    const known = [], ranks = new WeakMap();
    let next = 1;
    function observe(serial, dump) {
        if (dump && typeof dump === "object") ranks.delete(dump);
        const nodes = dump?.nodes;
        if (!serial || !Array.isArray(nodes) || !dump.width || !dump.height ||
            nodes.length > 5000 || nodes.some(n => !n || n.password)) return null;
        const marks = new Map(), packages = new Set();
        for (const n of nodes) {
            const id = n.resourceId;
            if (n.package && !['com.android.systemui','android'].includes(n.package)) packages.add(n.package);
            if (n.idObfuscated || typeof id !== 'string' || id.length>175 ||
                !/^[a-zA-Z][\w.]+:id\/[a-zA-Z_][\w.]*$/.test(id) || /^(android|com\.android\.systemui):/.test(id)) continue;
            const app = id.split(':')[0];
            packages.add(app);
            if (!Array.isArray(n.bounds)) continue;
            const [x,y,r,b] = n.bounds;
            if (![x,y,r,b].every(Number.isFinite) || x<0 || y<0 || r>1 || b>1 || r<=x || b<=y) continue;
            marks.set(id,marks.has(id)?null:[(x+r)/2,(y+b)/2,n.class]);
        }
        for (const [k,v] of marks) if (!v) marks.delete(k);
        if (packages.size!==1 || marks.size<3 || marks.size>180) return null;
        const pkg = [...packages][0];
        const candidates = [];
        for (const memory of known) {
            if (memory.serial!==serial || memory.pkg!==pkg) continue;
            const stable=[];
            for (const [k,[x,y,cls]] of marks) {
                const prev=memory.ref.get(k);
                if (prev && prev[2]===cls && Math.abs(prev[0]-x)<=.11 && Math.abs(prev[1]-y)<=.11) stable.push(k);
            }
            const score=stable.length/Math.max(memory.ref.size,marks.size);
            if (stable.length>=3 && score>=.72) candidates.push({memory,score,stable});
        }
        candidates.sort((a,b)=>b.score-a.score);
        if (candidates.length>1 && candidates[0].score-candidates[1].score<.12) return null;
        const match=candidates[0];
        const model=match?.memory || {serial,pkg,id:next++,ref:marks,seen:0,hits:new Map()};
        if (match) known.splice(known.indexOf(model),1);
        known.push(model);
        if (known.length>48) known.shift();
        model.seen++;
        for (const k of match?.stable || marks.keys()) model.hits.set(k,(model.hits.get(k)||0)+1);
        const reliable=new Set((match?.stable||[]).filter(k=>model.hits.get(k)/model.seen>=.85));
        ranks.set(dump,reliable);
        return {id:model.id, seen:model.seen, stable:reliable.size};
    }
    function rank(dump, selectors) {
        const reliable = ranks.get(dump);
        if (!reliable?.size) return selectors;
        const weight=s=>Number(reliable.has(/^resourceId=["']([^"']+)["']$/.exec(s)?.[1]));
        return selectors.slice().sort((a,b)=>weight(b)-weight(a));
    }
    function paint(serial,dump) {
        const el=document.getElementById('recWindowHint');
        if(!el)return;
        const result=dump?observe(serial,dump):null;
        el.hidden=!result;
        el.textContent=!result?'':result.seen>1?t('memory.known',result):t('memory.new',result);
    }
    return {observe,rank,paint};
})();
