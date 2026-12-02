"""Real gallery code on a fake phone: no ADB, accounts or network."""
import html
import json

import pytest

from farm.recorder import codegen, steps
from test_gallery_scenarios import GALLERY, load


def node(text='', desc='', y=200, cls='android.view.View', clickable=True):
    description = html.escape(desc, quote=True).replace('\n', '&#10;')
    return (f'<node text="{html.escape(text, quote=True)}" content-desc="{description}" '
            f'class="{cls}" package="org.telegram.messenger" clickable="{str(clickable).lower()}" '
            f'enabled="true" bounds="[100,{y}][900,{y+60}]"/>')


class Phone:
    size = (1000, 1000)
    def __init__(self, mode='ok', channel='@example_channel'):
        self.params = {'channel': channel, 'channels': channel, 'scrolls': 2, 'rounds': 1}
        self.mode, self.screen, self.actions = mode, 'list', []
        self.query = ''
        self.human = False
        self.reads = 0
    def check_cancel(self): pass
    def log(self, *a): pass
    def watch_popups(self): pass
    def humanize(self): self.human = True
    def unlock(self): pass
    def launch_app(self, *a): self.actions.append('launch')
    def wait_app(self, *a, **k): return True
    def current_app(self): return 'org.telegram.messenger' if self.screen != 'home' else 'launcher'
    def fail(self, message, **k): raise RuntimeError(message)
    def sleep(self, *a): pass
    def sleep_between(self, *a): pass
    def pause(self, *a): pass
    def loop(self, times=1, **k): return range(int(times))
    def dump_hierarchy(self):
        self.reads += 1
        if self.screen == 'list':
            body = node(desc='New message', y=850) + node(desc='Search', y=50)
        elif self.screen == 'channel':
            title = 'Wrong channel' if self.mode == 'wrong' else 'Example'
            subtitle = '100 members' if self.mode == 'group' else '100 subscribers'
            body = node(desc=f'{title}\n{subtitle}', y=40) + node(text='post', y=400)
        else:
            body = node(text=self.query, desc='Search', y=40, cls='android.widget.EditText')
            if self.mode != 'missing':
                body += node(text='Example, @example_channel', y=200)
                if self.mode == 'ambiguous':
                    body += node(text='Example, @example_channel', y=300)
        return '<hierarchy>' + body + '</hierarchy>'
    def type(self, value, **k): self.query = value; self.actions.append('type')
    def tap(self, x, y):
        self.actions.append('tap')
        if self.screen == 'list': self.screen = 'search'
        elif self.screen == 'search' and self.mode not in ('missing', 'unchanged'):
            self.screen = 'channel'
    def click_target(self, **k): self.tap(.5, .2)
    def key(self, name): self.back()
    def back(self):
        self.actions.append('back')
        self.screen = {'channel': 'search', 'search': 'list', 'list': 'home'}.get(self.screen, 'home')
    def swipe(self, *a): self.actions.append('swipe')
    def open_telegram_channel(self, channel):
        from farm.telegram_navigation import open_channel
        return open_channel(self, channel)


def run_template(key, phone):
    if key == 'telegram_channels':
        return load(key).run(phone)
    data = json.loads((GALLERY / 'telegram_one.recipe.json').read_text())
    source = codegen.render(steps.normalize_meta(data['meta']), steps.normalize_params(data['params']),
                            steps.normalize_steps(data['steps']))
    ns = {}
    exec(compile(source, '<telegram recipe>', 'exec'), ns)
    return ns['run'](phone)


@pytest.mark.parametrize('key', ['telegram_one', 'telegram_channels'])
@pytest.mark.parametrize('mode', ['missing', 'ambiguous', 'unchanged', 'wrong', 'group'])
def test_unconfirmed_target_never_scrolls(key, mode):
    phone = Phone(mode)
    with pytest.raises(RuntimeError, match='Канал не найден|несколько совпадений|Открытие нужного канала'):
        run_template(key, phone)
    assert 'swipe' not in phone.actions
    assert phone.screen != 'home'
    assert phone.reads <= 32


@pytest.mark.parametrize('key', ['telegram_one', 'telegram_channels'])
def test_verified_channel_stays_open_after_reading(key):
    phone = Phone()
    run_template(key, phone)
    assert phone.actions.index('type') < phone.actions.index('swipe')
    assert phone.screen == 'channel'
    assert 'back' not in phone.actions


def test_list_moves_between_channels_without_leaving_telegram():
    phone = Phone()
    phone.params['channels'] = '@example_channel\nExample'
    run_template('telegram_channels', phone)
    assert phone.actions.count('swipe') == 4
    assert phone.screen == 'channel'


def test_param_is_a_runtime_value_not_literal_selector():
    step = steps.normalize_step({'kind': 'telegram_channel', 'args': {'channel': ''}, 'param': 'channel'})
    source = codegen.render({'name': 'test'}, {'channel': {'label': 'Канал', 'default': ''}}, [step])
    assert 'ctx.open_telegram_channel(ctx.params["channel"])' in source
    for field in ('optional', 'retries'):
        with pytest.raises(steps.StepError):
            steps.normalize_step({**step, field: True if field == 'optional' else 1})


@pytest.mark.parametrize('channel', ['', '  ', '@bad user', 'https://t.me/example?text=send', 'tg://resolve?domain=x'])
def test_invalid_target_does_not_navigate(channel):
    from farm.telegram_navigation import open_channel
    phone = Phone(channel=channel)
    with pytest.raises(RuntimeError):
        open_channel(phone, channel)
    assert phone.actions == []


@pytest.mark.parametrize('channel', ['Example', '@EXAMPLE_CHANNEL', 'https://t.me/example_channel'])
def test_exact_name_username_and_plain_link(channel):
    phone = Phone(channel=channel)
    run_template('telegram_one', phone)
    assert phone.screen == 'channel'
    assert phone.actions.count('swipe') == 8


def test_foreign_app_and_unknown_initial_screen_do_not_tap():
    from farm.telegram_navigation import open_channel
    for initial in ('home', 'profile'):
        phone = Phone()
        phone.screen = initial
        if initial == 'profile':
            phone.dump_hierarchy = lambda: '<hierarchy>' + node(text='Unrecognized') + '</hierarchy>'
        with pytest.raises(RuntimeError):
            open_channel(phone, '@example_channel')
        assert phone.actions == []


@pytest.mark.parametrize('label', ['Another, @example_channel_extra', 'Another, text mentioning @example_channel',
                                 'Another, @example_channel · send something'])
def test_username_substring_or_message_mention_is_not_identity(label):
    from farm.telegram_navigation import _candidates
    from farm.ui.tree import parse
    nodes = parse('<hierarchy>' + node(text=label) + '</hierarchy>', 1000, 1000)
    assert _candidates(nodes, '@example_channel') == []


def test_late_ambiguous_result_prevents_result_tap():
    from farm.telegram_navigation import open_channel
    phone = Phone()
    read = phone.dump_hierarchy
    def changing():
        if phone.reads >= 3:
            phone.mode = 'ambiguous'
        return read()
    phone.dump_hierarchy = changing
    with pytest.raises(RuntimeError, match='несколько совпадений'):
        open_channel(phone, '@example_channel')
    assert phone.actions == ['tap', 'type']


def test_recorder_editable_value_and_preview_match_backend():
    import subprocess
    from _node import require_node
    from test_remaining_ui_state_js import HARNESS, JS
    script = HARNESS + r'''
const step={id:1,kind:'telegram_channel',args:{channel:'@example_channel'},param:null};
ctx.REC.steps=[step];ctx.recSave=()=>{};ctx.blockIsHead=()=>false;
assert(ctx.recLabel(step).includes('Telegram-канал'));
assert(ctx.recValueEditor(step).includes('@example_channel'));
assert.equal(ctx.recCode(step),'ctx.open_telegram_channel("@example_channel")');
ctx.recEditValue(1,'@changed');assert.equal(step.args.channel,'@changed');
step.param='channel';
assert.equal(ctx.recCode(step),'ctx.open_telegram_channel(ctx.params["channel"])');
assert(ctx.recValueEditor(step).includes('параметр'));
assert.equal(calls.length,0);console.log('DONE');
'''
    result = subprocess.run([require_node(), '-e', script, str(JS), json.dumps(['recorder.js'])],
                            capture_output=True, text=True, timeout=15)
    assert result.returncode == 0, result.stderr
    assert 'DONE' in result.stdout
