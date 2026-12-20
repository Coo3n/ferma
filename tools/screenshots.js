/* Скриншоты для документации (docs/images/*.png) на подставных данных.

   Телефоны не нужны: ответы API подменяются здесь же — 40 телефонов в
   разных состояниях, запуски, проблемы, аккаунты, расписание. Экраны
   телефонов — нейтральные картинки из docs/images/screens.

   Запуск из корня проекта без сервера фермы:
       npm i --no-save playwright
       npx playwright install chromium
       node tools/screenshots.js [путь-к-playwright]
*/
const path = require('path');
const fs = require('fs');
const { chromium } = require(process.argv[2] || 'playwright');

const ROOT = path.resolve(__dirname, '..', 'docs');
const OUT = path.join(ROOT, 'images');
const SCREENS = path.join(OUT, 'screens');
const BASE = 'https://farm.test/';

function fakeData() {
  const now = Date.now() / 1000;
  const groups = ['Студия', 'Студия', 'Обзоры', 'Каталог', ''];
  const devs = Array.from({ length: 40 }, (_, i) => {
    const off = i === 15 || i === 23;
    const unauth = i === 31;
    return {
      serial: 'R58N' + (1000 + i), state: unauth ? 'unauthorized' : off ? 'offline' : 'device',
      label: 'Pixel ' + (i + 1), name: 'Pixel ' + (i + 1), group: groups[i % 5],
      tags: i % 6 === 0 ? ['основной'] : i % 9 === 0 ? ['новый'] : [],
      model: 'Pixel 8', brand: 'google', android: '14', sdk: '34', width: 1080, height: 2400,
      battery: off ? null : (i === 12 ? 9 : 35 + (i * 7) % 60), temperature: off ? null : (i === 18 ? 44 : 30 + i % 6),
      charging: i % 4 === 0 ? 'usb' : '', busy_job: (i % 3 === 0 && !off && !unauth) ? 'j' + i : null,
      enabled: true, last_seen: now, first_seen: 0, error: '', online: !off && !unauth,
      available: !off && !unauth && i % 3 !== 0, u2: true, network: i > 35, transport: i > 35 ? 'tcp' : 'usb',
      warnings: i === 12 ? ['заряд 9%'] : i === 18 ? ['перегрев 44°C'] : unauth ? ['нет доступа'] : [],
      accounts: i % 5 === 1 ? [{ platform: 'vk', status: i === 11 ? 'banned' : i === 16 ? 'login' : 'ok' }] : [],
    };
  });
  const jobs = [];
  devs.forEach((d, i) => {
    if (!d.busy_job) return;
    jobs.push({ id: d.busy_job, scenario_key: 'feed', scenario_name: 'Проверка ленты', serial: d.serial,
      device_name: d.name, status: i === 3 ? 'held' : 'running', held_kind: i === 3 ? 'lost' : '',
      held_obstacle: i === 3 ? 'obstacle_lost_01.json' : '',
      held_reason: i === 3 ? 'экран не меняется, хотя листаю: [Оцените приложение, Позже]' : '',
      held_at: now - 40, created_at: now - 60, started_at: now - 46, duration: 46, artifacts: [],
      params: {}, batch: 'b1', step_index: 2, step_total: 6, step_label: 'Свайп вверх' });
  });
  for (let i = 0; i < 12; i++) {
    jobs.push({ id: 'old' + i, scenario_key: 'search', scenario_name: 'Поиск по каталогу',
      serial: devs[i].serial, device_name: devs[i].name, status: i % 5 === 0 ? 'failed' : 'passed',
      error: i % 5 === 0 ? 'StepFailed: сбился с пути: впереди com.android.launcher' : '',
      created_at: now - 7200 - i * 60, finished_at: now - 7000, duration: 610, artifacts: [], params: {}, batch: 'b0' });
  }
  const deviations = [
    { id: 'd1', kind: 'hold', title: 'запуск ждёт решения: экран не меняется, хотя листаю: [Оцените приложение, Позже]',
      detail: '«Проверка ленты» на Pixel 4 сбился с пути и ждёт. Покажите, как быть на этом экране, — ферма запомнит и продолжит.',
      job_id: 'j3', scenario_key: 'feed', scenario_name: 'Проверка ленты', obstacle_file: 'obstacle_lost_01.json',
      shot: 'hold_1.jpg', step_index: -1, at: now - 40, last_at: now - 40, hits: 1, seen: false, devices: ['Pixel 4'] },
    { id: 'd2', kind: 'lost', title: 'сбился с пути: Включить уведомления, Не сейчас',
      detail: 'Приложение показало окно, которого сценарий не ждал. Покажите, как быть, — дальше ферма справится сама.',
      job_id: 'old1', scenario_key: 'search', scenario_name: 'Поиск по каталогу', obstacle_file: 'obstacle_lost_01.json',
      shot: '', step_index: -1, at: now - 5000, last_at: now - 4000, hits: 6, seen: false, devices: ['Pixel 2', 'Pixel 6', 'Pixel 9'] },
    { id: 'd3', kind: 'escape', title: 'незнакомый экран обошли вслепую: Оцените нас, Позже',
      detail: 'Сценарий доехал, но выход подобран перебором.', job_id: 'old2', scenario_key: 'search',
      scenario_name: 'Поиск по каталогу', obstacle_file: 'obstacle_escaped_01.json', shot: '', step_index: -1,
      at: now - 9000, last_at: now - 8000, hits: 3, seen: true, devices: ['Pixel 3'] },
  ];
  const accounts = Array.from({ length: 16 }, (_, i) => ({ platform: ['vk', 'inst', 'tiktok', 'tg'][i % 4],
    login: `atlas.${['north','daily','travel','studio'][i % 4]}_${i + 1}`, phone: '', proxy: '', note: '',
    serial: i < 8 ? devs[i * 5 + 1].serial : '', status: i === 2 ? 'banned' : i === 5 ? 'login' : i < 8 ? 'active' : 'new',
    id: 'acc' + i, updated: now, has_password: true }));
  const schedules = [
    { id: 's1', name: 'Утренняя проверка', scenario: 'feed', params: {}, target: { kind: 'group', value: 'Студия' },
      days: [0, 1, 2, 3, 4], window: { from: '09:00', to: '12:00' }, runs_per_day: 2, enabled: true,
      scenario_name: 'Проверка ленты', scenario_missing: false, next_at: now + 3600 },
    { id: 's3', name: 'Проверка выдачи', scenario: 'search', params: {}, target: { kind: 'group', value: 'Каталог' },
      days: [0, 2, 4], window: { from: '13:00', to: '15:00' }, runs_per_day: 1, enabled: true,
      scenario_name: 'Поиск по каталогу', scenario_missing: false, next_at: now + 16200 },
    { id: 's2', name: 'Вечерний обзор', scenario: 'review', params: {}, target: { kind: 'all', value: null },
      days: [5, 6], window: { from: '19:00', to: '22:00' }, runs_per_day: 1, enabled: false,
      scenario_name: 'Вечерний обзор', scenario_missing: false, next_at: null }];
  const preflight = serials => ({ counts: { ready: serials.length }, devices: Object.fromEntries(serials.map(s => [s, { status: 'ready' }])) });
  const st = (id, kind, args, extra = {}) => ({ id, kind, args, param: null, note: '', ...extra });
  const steps = [
    st(1, 'launch_app', { package: 'com.atlas.app' }),
    st(2, 'click', {}, { selector: { call: 'click', args: 'text="Новости"' },
      alts: [{ call: 'click', args: 'text="Новости"', matches: 1 },
             { call: 'click', args: 'resourceId="com.atlas.app:id/tab_news"', matches: 1 }], retries: 2 }),
    st(3, 'swipe', { x1: 0.5, y1: 0.8, x2: 0.5, y2: 0.25 }),
    st(4, 'sleep', { seconds: 3 }),
    st(5, 'click', {}, { selector: { call: 'click', args: 'description="Подробнее"' }, optional: true }),
    st(6, 'key', { name: 'back' }),
  ];
  const scenarios = [
    ['feed', 'Проверка ленты', 'Открыть новости и проверить прокрутку ленты.'],
    ['search', 'Поиск по каталогу', 'Найти товар и открыть карточку из выдачи.'],
    ['review', 'Вечерний обзор', 'Проверить новые сообщения и вернуться на главный экран.'],
    ['profile', 'Проверка профиля', 'Открыть профиль и проверить имя аккаунта.'],
  ].map(([key, name, description]) => ({ key, name, description, editable: key === 'feed', params: [], error: '' }));
  return { steps, devs, jobs, deviations, accounts, schedules, preflight, scenarios };
}

(async () => {
  fs.mkdirSync(OUT, { recursive: true });
  const D = fakeData();
  const screen = serial => {
    const n = Number(serial.slice(-2)) % 8;
    return fs.readFileSync(path.join(SCREENS, `s${[0, 1, 2, 4, 5, 7, 6, 3][n]}.jpg`));
  };
  const b = await chromium.launch(process.env.CHROMIUM ? { executablePath: process.env.CHROMIUM } : {});
  const p = await b.newPage({ viewport: { width: 1440, height: 588 }, deviceScaleFactor: 1.5 });
  p.setDefaultTimeout(6000);
  const json = (r, body) => r.fulfill({ json: body });
  // Берём файлы прямо из frontend. Запросы никогда не уходят в работающую ферму.
  const frontend = path.resolve(__dirname, '..', 'frontend');
  const errors = [];
  p.on('pageerror', e => errors.push(e));
  await p.route('**/*', r => {
    const url = new URL(r.request().url());
    if (url.origin !== new URL(BASE).origin) return r.abort();
    if (url.pathname.startsWith('/api/')) return json(r, []);
    const file = path.resolve(frontend, '.' + (url.pathname === '/' ? '/index.html' : url.pathname));
    if (!file.startsWith(frontend + path.sep) || !fs.existsSync(file)) return r.abort();
    return r.fulfill({ path: file });
  });
  await p.route('**/api/recorder/recipe/feed', r => json(r, {steps: D.steps, params: {}}));
  await p.route('**/api/devices/*/apps', r => json(r, [{package: 'com.atlas.app', label: 'Atlas'}]));
  await p.route('**/api/devices/readiness', r => json(r, {
    devices: Object.fromEntries(r.request().postDataJSON().serials.map(s =>
      [s, {status: 'measured', age_ms: 0, report: {issues: []}}])),
  }));
  await p.route('**/api/scenarios', r => json(r, D.scenarios));
  await p.route('**/api/devices/*/inspect', r => json(r, {
    screenshot: screen('R58N1002').toString('base64'), width: 1080, height: 2400,
    nodes: [{ id: 0, text: 'Новости', clickable: true, bounds: [0.39, 0.055, 0.61, 0.09] }],
  }));
  await p.route('**/api/devices', r => json(r, D.devs));
  await p.route(/\/api\/devices\/[A-Z0-9]+\/(thumb|frame|stream)/, r =>
    r.fulfill({ body: screen(r.request().url().split('/')[5]), contentType: 'image/jpeg' }));
  await p.route(/\/api\/devices\/[A-Z0-9]+\/packages/, r => json(r, ['com.atlas.app', 'com.instagram.android',
    'org.telegram.messenger', 'com.zhiliaoapp.musically', 'com.android.chrome']));
  await p.route(/\/api\/devices\/[A-Z0-9]+\/record$/, r => json(r, { recording: false }));
  await p.route(/\/api\/devices\/[A-Z0-9]+$/, r => json(r, { ...D.devs.find(d => d.serial === r.request().url().split('/').pop()), current_app: 'com.atlas.app' }));
  await p.route(/\/api\/jobs(\?.*)?$/, r => json(r, D.jobs));
  await p.route(/\/api\/jobs\/[a-z0-9]+\/artifacts\//, r => r.fulfill({ body: screen('R58N1003'), contentType: 'image/jpeg' }));
  await p.route(/\/api\/jobs\/[a-z0-9]+$/, r => {
    const j = D.jobs.find(x => x.id === r.request().url().split('/').pop()) || D.jobs[0];
    json(r, { ...j, log: ['→ Проверка ленты', 'открываю приложение', 'листаю ленту', j.held_reason ? 'жду решения человека: ' + j.held_reason : 'готово'],
      timeline: [{ i: 0, label: 'Открыть приложение', status: 'ok', secs: 3 },
        { i: 1, label: 'Нажать «Новости»', status: 'ok', secs: 1 },
        { i: 2, label: 'Свайп вверх', status: j.held_reason ? 'held' : 'running', secs: 2 }] });
  });
  await p.route(/\/api\/deviations(\?.*)?$/, r => json(r, { deviations: D.deviations, unseen: 2 }));
  await p.route('**/api/accounts', r => json(r, D.accounts));
  await p.route('**/api/schedules', r => json(r, D.schedules));
  await p.route('**/api/run/preflight', r => json(r, D.preflight(JSON.parse(r.request().postData()).serials)));
  await p.route('**/api/jobs/reports', r => json(r, [{scenario_key: 'feed', scenario: 'Проверка ленты'}]));
  await p.route('**/api/queue-forecast/preview', r => json(r, {
    minimum_samples: 3,
    devices: r.request().postDataJSON().serials.map(serial =>
      ({serial, waiting_seconds: 0, seconds: 18, sample_count: 7})),
  }));
  await p.route('**/api/status', r => json(r, { jobs: { held: 1, running: D.jobs.filter(j => j.status === 'running').length }, deviations_unseen: 2, scrcpy: true }));

  const shot = async (name, marker, fn) => {
    if (fn) await p.evaluate(fn, D.steps);
    await p.locator(marker).first().waitFor({ state: 'visible' });
    await p.evaluate(() => document.fonts.ready);
    await p.waitForTimeout(600); // Дождаться обновления превью и счётчиков.
    const modal = await p.locator('#modal.on').isVisible();
    if (modal !== ['bulk-actions', 'run-dialog'].includes(name)) throw new Error(name + ': проверьте открытый диалог');
    if (errors.length) throw errors[0];
    await p.screenshot({path: path.join(OUT, name + '.png'), animations: 'disabled'});
    console.log('  ' + name + '.png');
  };
  await p.goto(BASE + '#fleet');
  await p.locator('#fleet .tile').first().waitFor();
  await p.waitForFunction(() => S.jobs.some(job => job.status === 'held'));
  await shot('fleet', '#fleet .tile img', () => setDensity('m'));
  await p.setViewportSize({width: 1440, height: 662});
  await shot('fleet-selected', '#runbar', () => {
    ['R58N1001', 'R58N1002', 'R58N1004', 'R58N1005'].forEach(s => S.selected.add(s));
    renderFleet();
    renderRunbar();
  });
  await p.setViewportSize({width: 1260, height: 800});
  await shot('bulk-actions', '#modal.on #mTitle', () => bulkMenu());
  await p.evaluate(() => { closeModal(); openRunDialog({ scenario: 'feed' }); });
  await p.locator('#rdFlowNext').click();
  await p.mouse.move(0, 0);
  await shot('run-dialog', '#rdEstimate summary');
  await shot('pult', '#pultApps button', () => {
    closeModal();
    S.selected.clear();
    renderRunbar();
    openDevice('R58N1002');
  });
  await shot('builder', '#recSteps .rs.open', steps => {
    recBegin();
    REC.steps = steps;
    REC.nextId = steps.length + 1;
    REC.open = 2;
    recRender();
  });
  await shot('scenarios', '#view-scen .sc-steps li', () => {
    recPause();
    REC.builder = false;
    showView('scen');
    pickScenario('feed');
  });
  await shot('runs', '#view-jobs :text("Показать, что делать")', () => { showView('jobs'); pickJob('j3'); });
  await shot('problems', '#view-deviations :text("Ждёт решения")', () => showView('deviations'));
  await p.setViewportSize({width: 1260, height: 666});
  await shot('schedule', '#schList :text("Утренняя проверка")', () => showView('schedule'));
  await p.setViewportSize({width: 1260, height: 800});
  await shot('accounts', '#accList :text("atlas.north_1")', () => showView('accounts'));

  const logo = await p.locator('header .mark').first().innerHTML();
  await p.route('**/screens/*.jpg', r => r.fulfill({ path: path.join(SCREENS, path.basename(r.request().url())) }));
  for (const [file, name, width, height] of [
    ['cover', 'cover', 1280, 448], ['tokens', 'design-tokens', 1156, 590],
  ]) {
    await p.route(`**/__${file}.html`, r => r.fulfill({
      path: path.join(__dirname, file + '.html'), contentType: 'text/html; charset=utf-8',
    }));
    await p.setViewportSize({width, height});
    await p.goto(BASE + '__' + file + '.html');
    if (file === 'cover') await p.locator('.logo').evaluate((el, svg) => { el.innerHTML = svg; }, logo);
    await p.evaluate(async () => {
      await document.fonts.ready;
      await Promise.all([...document.images].map(img => img.decode()));
    });
    await p.screenshot({path: path.join(OUT, name + '.png'), fullPage: true});
    console.log('  ' + name + '.png');
  }
  await b.close();
})();
