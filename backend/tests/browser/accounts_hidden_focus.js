// H2 regression: run via Playwright MCP browser_run_code_unsafe(filename=...).
// Uses an isolated context and the local audit API fixture; no live writes/storage.
async browserPage => {
    const context = await browserPage.context().browser().newContext({
        viewport: {width: 1280, height: 900}, storageState: {cookies: [], origins: []},
    });
    const page = await context.newPage();
    page.setDefaultTimeout(5000);
    const checks = [], requests = [];
    const check = (ok, name, detail) => checks.push({name, ok: !!ok, detail});
    const focus = () => page.evaluate(() => ({
        tag: document.activeElement.tagName, id: document.activeElement.id,
        html: document.activeElement.outerHTML.slice(0, 250),
    }));
    const reload = () => page.evaluate(() => loadAccounts());
    // Hold an actual GET at the API boundary, so the user can intentionally move
    // focus before its response causes the real loadAccounts/renderAccounts path.
    async function pendingReload() {
        let release, arrived;
        const held = new Promise(resolve => {release = resolve;});
        const requested = new Promise(resolve => {arrived = resolve;});
        const data = JSON.parse(JSON.stringify(page.audit.accounts));
        const handler = async route => {
            arrived();
            await held;
            await route.fulfill({json: data});
        };
        await page.route('**/api/accounts', handler);
        const done = reload();
        await requested;
        return async () => {
            release();
            await done;
            await page.unroute('**/api/accounts', handler);
        };
    }
    try {
        const fixture = await (await page.request.get('http://127.0.0.1:5176/artifacts/full-audit/browser-fixture.js')).text();
        await eval('(' + fixture + ')')(page);
        page.on('request', request => {
            if (request.url().includes('/api/') && !['GET', 'HEAD'].includes(request.method())) {
                requests.push({method: request.method(), path: new URL(request.url()).pathname, body: request.postData()});
            }
        });
        await page.locator('.navbtn[data-view="accounts"]').click();
        await page.locator('#accList [data-open="acc-0"]').click();
        const summary = page.locator('#accDetail .acc-extra > summary');
        await summary.click();
        await summary.press('Enter');
        await summary.press('Enter');
        page.audit.accounts[0].status = 'login';
        await reload();
        check(await summary.evaluate(el => document.activeElement === el), 'reload restores native summary focus', await focus());
        check(await page.locator('.acc-extra').evaluate(el => el.open), 'disclosure stays open');
        await page.keyboard.press('Tab');
        check(await page.locator('[data-edit="platform"]').evaluate(el => document.activeElement === el), 'next Tab enters disclosed fields', await focus());

        await page.locator('#accEdit-login').fill('dirty-h2-user');
        const remove = page.locator('.acc-extra-actions button.danger');
        await remove.click(); // First click only arms; replacement must restore the action, not its old armed state.
        page.audit.accounts[0].note = 'changed remotely';
        await reload();
        check(await remove.evaluate(el => document.activeElement === el), 'reload restores disclosed action focus', await focus());
        check(await page.locator('#accEdit-login').inputValue() === 'dirty-h2-user', 'action reload keeps dirty login');
        await remove.click();
        await remove.click();
        check(requests.some(r => r.method === 'DELETE' && r.path === '/api/accounts/acc-0'), 'restored action dispatches correct intercepted account request', requests);

        const login = page.locator('#accEdit-login');
        await login.click();
        await login.press('ControlOrMeta+a');
        await login.press('ArrowLeft');
        await login.press('ArrowRight');
        await login.press('Shift+ArrowRight');
        page.audit.accounts[0].status = 'active';
        await reload();
        check(await login.evaluate(el => document.activeElement === el && el.value === 'dirty-h2-user' && el.selectionStart === 1), 'field focus/caret and dirty value survive reload', await focus());

        page.audit.accounts[0].note = 'response after search focus';
        const finishSearch = await pendingReload();
        await page.locator('#accSearch').click();
        await finishSearch();
        check(await page.locator('#accSearch').evaluate(el => document.activeElement === el), 'late reload does not steal search focus', await focus());

        await summary.click();
        page.audit.accounts[1].note = 'response after another row opens';
        const finishRow = await pendingReload();
        await page.locator('#accList [data-open="acc-1"]').click();
        await finishRow();
        check(await page.locator('#accList [data-open="acc-1"]').evaluate(el => document.activeElement === el), 'late reload keeps intentional other-row focus', await focus());
        check(await page.locator('#accDetail').getAttribute('data-account') === 'acc-1', 'late reload does not reopen old account');

        await page.locator('#accList [data-open="acc-0"]').click();
        await page.setViewportSize({width: 390, height: 844});
        if (!await page.locator('.acc-extra').evaluate(el => el.open)) await summary.click();
        await summary.click();
        await summary.press('Enter');
        page.audit.accounts[0].note = 'mobile changed remotely';
        await reload();
        check(await summary.evaluate(el => document.activeElement === el), 'mobile reload restores disclosure focus', await focus());
        await remove.click();
        page.audit.accounts[0].status = 'login';
        await reload();
        check(await remove.evaluate(el => document.activeElement === el), 'mobile reload restores action focus', await focus());
        const hit = await remove.evaluate(el => {
            const r = el.getBoundingClientRect();
            return {rect: r.toJSON(), hit: el.contains(document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2))};
        });
        check(hit.hit, 'restored mobile action remains hit-testable in its scrolled panel', hit);
        await page.setViewportSize({width: 1280, height: 900});
        check(await login.inputValue() === 'dirty-h2-user', 'desktop-mobile-desktop retains dirty input');
    } finally {
        await context.close();
    }
    const failures = checks.filter(check => !check.ok);
    if (failures.length) throw Error(JSON.stringify({failures, checks, requests}));
    return {passed: checks.length, checks, requests};
}
