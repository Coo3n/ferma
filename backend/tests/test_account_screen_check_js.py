from test_mode_regressions_js import run_js


def test_picker_records_only_stable_identity_target_and_no_observed_login():
    run_js(['recorder.js', 'addstep.js'], r'''
const n={id:1,text:'unique-A',password:false,resourceId:'com.example.profile:id/login',package:'com.example.profile',bounds:[0,0,.5,.5]};
const dump={nodes:[n],screenshot:'private-screen'};
assert.equal(recAccountTarget(null,dump),null);
assert.equal(recAccountTarget({...n,password:true},dump),null);
assert.equal(recAccountTarget(n,{nodes:[n,{...n,id:2}]}),null);
assert.equal(recAccountTarget({...n,idObfuscated:true},dump),null);
assert.equal(recAccountTarget({...n,resourceId:'other.app:id/login'},dump),null);
const target=recAccountTarget(n,dump);
assert.deepEqual(target,{package:n.package,resource_id:n.resourceId});
REC.steps=[];recRender=()=>{};recSave=()=>{};recSync=()=>{};recBanner=()=>{};
recPush=x=>{x.id=7;REC.steps.push(x);return x};
VP={serial:'phone-a',node:n,dump,opts:{accountPlatform:'vk'}};
recAccountCommit();
const step=REC.steps[0];assert.equal(step.kind,'account_check');
assert.equal(step.args.platform,'vk');
assert(!JSON.stringify(step).includes('unique-A'));
assert(!JSON.stringify(step).includes('private-screen'));
blockIsHead=()=>false;
const code=recCode(step,0);
assert(code.includes('check_account_screen("vk"'));
assert(code.includes('step_id="1"'));
assert(!code.includes('unique-A'));
assert(recAccountEditor(step).includes('Серверную сессию'));
assert(!recAccountEditor(step).includes('skip'));
assert(addStepPlan({sel:0,depth:0,depthMax:3,phone:true}).groups.some(g=>g.items.some(i=>i.key==='account_check'&&!i.off)));
VP.serial='old-phone';recAccountCommit();assert.equal(REC.steps.length,1);
''', setup_code="const PLATFORM_NAMES={vk:'VK',tg:'Telegram'};")


def test_journal_shows_observation_and_boundary_without_credentials():
    run_js(['jobs.js'], r'''
const html=jobAccountChecksHtml({account_checks:[{result:'match',platform:'vk',account_id:'id-A',identity_revision:'r1',package:'com.example.profile',step_id:'2',scenario:'child',at:10,login:'must-not-render'}]});
assert(html.includes('Логин на экране совпал'));
assert(html.includes('серверную сессию'));
assert(html.includes('id-A'));
assert(!html.includes('must-not-render'));
assert(jobAccountChecksHtml({account_checks:[{result:'unknown'}]}).includes('Проверка не выполнена'));
assert(jobAccountChecksHtml({account_checks:[{result:'mismatch'}]}).includes('Логин не совпал'));
''')


def test_raw_picker_keeps_login_node_instead_of_clickable_parent_and_no_crop():
    run_js(['vpick.js'], r'''
const child={id:1,target:0,resourceId:'com.example:id/login',text:'unique-A',bounds:[0,0,.5,.5],selectors:[]};
const parent={id:0,target:0,resourceId:'com.example:id/profile',bounds:[0,0,1,1],selectors:[]};
VP.opts={rawNodes:true,noCrop:true,mode:'element'};VP.dump={nodes:[parent,child]};VP.list=[child];
node('vpImg').getBoundingClientRect=()=>({left:0,top:0,width:100,height:100});
recHit=()=>child;vpRender=()=>{};vpCrop=()=>{throw Error('private crop must not be made')};
vpPointer({clientX:25,clientY:25},false);
assert.equal(VP.node,child);
''')


def test_picker_edit_has_save_action_and_disclosed_scope():
    run_js(['recorder.js'], r'''
const step={id:3,kind:'account_check',args:{platform:'vk',package:'com.example.profile',resource_id:'com.example.profile:id/login'}};
REC.steps=[step];let opts;vpOpen=o=>opts=o;
recAccountNew(3);
const vp={opts,node:null,dump:null};
assert(opts.acts(vp).includes('Сохранить элемент'));
const side=opts.side(vp);
assert(side.includes('<details><summary>Что проверяем</summary>'));
assert(side.includes('На своём профиле выберите точный логин'));
assert(!side.includes('unique-A'));
''',setup_code="const PLATFORM_NAMES={vk:'VK'};")
