"""The chooser identifies actual recipients and keeps the open selection stable."""
from test_bulk_async_ownership_js import run_bulk


def test_recipient_counts_do_not_hide_excluded_and_outside_phones():
    run_bulk(r'''
esc=String;
t=(k,v)=>k+JSON.stringify(v);
S.selected.add('B');
globalThis.FLEET={tiles:new Map([['A',{}]])};
const ready=bulkRecipientsHtml();
assert.equal((ready.match(/<summary>/g)||[]).length,1);
assert(ready.includes('Получатели · 2 · вне фильтра: 1'));
S.devices[1].busy_job='active';
const mixed=bulkRecipientsHtml();
assert(!mixed.includes('Получатели · 2'));
assert(mixed.includes('"ready":1') && mixed.includes('bulk.selection_busy'));
assert(mixed.includes('вне фильтра · занят · пропущен'));
assert(bulkRecipientsHtml('tags').includes('Все выбранные · 2 · вне фильтра: 1'));
assert.equal(calls.length,0);
''')


def test_bulk_refresh_preserves_list_position_and_focus():
    run_bulk(r'''
esc=String;
bulkLock=()=>{};
const recipients=node('bulkRecipients'), list={scrollTop:87};
let focus=0, renders=0;
recipients.open=true;
recipients.contains=()=>true;
recipients.querySelector=sel=>sel==='ul'?list:{focus:opts=>{assert(opts.preventScroll);focus++;}};
Object.defineProperty(recipients,'innerHTML',{set(){list.scrollTop=0;renders++}});
bulkSelectionUpdate();
bulkSelectionUpdate();
assert.equal(renders,1);assert.equal(focus,1);
S.selected.add('B');bulkSelectionUpdate();
assert.equal(renders,2);assert.equal(focus,2);
assert(recipients.open);assert.equal(list.scrollTop,87);
''')


def test_common_actions_open_forms_and_do_not_mix_in_immediate_commands():
    run_bulk(r'''
esc=String; openModal=()=>{}; modalSheet=()=>{}; bulkLock=()=>{};
S.selected.add('B'); S.scenarios=[{key:'test',name:'Example'}];
for(const id of ['mTitle','mBody','mActs']) node(id);
bulkMenu();
const html=node('mBody').innerHTML;
const common=html.split('id="bulkPane-common"')[1].split('</section>')[0];
assert(common.includes("bulkPanel('text')") && common.includes("bulkPanel('url')"));
assert(!/bulkAction\(|bulkReboot\(|bulkContactsClear\(/.test(common));
assert.equal((html.match(/data-tile="text"/g)||[]).length,1);
for(const category of ['common','screen','settings','saved']){
    assert(html.includes('id="bulkTab-'+category+'"'));
    assert(html.includes('<option value="'+category+'">'));
}
assert.equal(calls.length,0);
''')


def test_destructive_confirmation_is_bound_to_phones_and_consumed_once():
    run_bulk(r'''
for (const action of ['reboot','contacts']) {
    const b=node(action);
    assert.equal(bulkConfirmTargets(b,action,['A'],'Confirm'),false);
    assert.equal(bulkConfirmTargets(b,action,['B'],'Confirm'),false);
    assert.equal(bulkConfirmTargets(b,action,['B'],'Confirm'),true);
    assert.equal(bulkConfirmTargets(b,action,['B'],'Confirm'),false);
    bulkDisarmTargets(b);
    assert.equal(bulkConfirmTargets(b,action,['B'],'Confirm'),false);
}
assert.equal(calls.length,0);
''')


def test_reboot_and_contact_clear_recheck_selection_even_at_same_count():
    run_bulk(r'''
for(const handler of [bulkReboot,bulkContactsClear]) {
    calls.length=0;
    const event={currentTarget:node(handler.name)};
    S.selected=new Set(['A']);
    await handler(event);
    S.selected=new Set(['B']);
    await handler(event);
    assert.equal(calls.length,0);
    await handler(event);
    assert.equal(calls.length,1);
    assert.deepEqual(calls[0].payload.serials,['B']);
    await handler(event);
    assert.equal(calls.length,1);
}
''')
