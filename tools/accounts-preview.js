/* Playwright browser_run_code fixture. All API requests are intercepted.
   No real account/phone data is read or written. */
async (page) => {
    await page.addInitScript(() => localStorage.setItem('farm.onb.off', 'true'));
    const names = ['marina.work', 'shop_moscow', 'alex.travel', 'studio.home', 'news_daily', 'brand.store'];
    const platforms = ['inst', 'vk', 'tiktok', 'inst', 'tg', 'vk'];
    const devices = Array.from({length: 8}, (_, i) => ({serial: `demo-${i}`, name: `Samsung ${String(i + 1).padStart(2, '0')}`,
        online: true, enabled: true, state: 'device', model: 'Galaxy A52', battery: 80, tags: [], group: '', warnings: [], accounts: []}));
    const items = Array.from({length: 48}, (_, i) => ({id: `preview-${i}`, login: names[i % 6] + (i >= 6 ? `_${i}` : ''),
        platform: platforms[i % 6], serial: i % 3 === 1 ? '' : devices[i % 8].serial,
        status: ['active', 'new', 'login', 'active', 'active', 'banned'][i % 6],
        has_password: true, proxy: i % 3 === 0 ? '192.168.1.20:8080' : '', note: i === 0 ? 'Основной аккаунт' : '', phone: ''}));
    page._accPreview = {items, devices, calls: [], errors: [], failSave: false};
    page.on('pageerror', error => page._accPreview.errors.push(error.message));
    await page.route('**/api/**', async route => {
        const state = page._accPreview;
        const req = route.request(), path = new URL(req.url()).pathname;
        const method = req.method();
        state.calls.push({path, method, body: req.postData()});
        const json = body => route.fulfill({json: body});
        if (path === '/api/accounts') return json(state.items);
        if (path === '/api/devices') return json(state.devices);
        if (path === '/api/status') return json({jobs: {}, deviations_unseen: 0, scrcpy: true});
        if (path === '/api/budget') return json({counters: {'account:preview-0': {'Лайки': 12, 'Подписки': 3}}});
        if (path === '/api/deviations') return json({deviations: [], unseen: 0});
        if (path.endsWith('/password')) return json({password: 'demo-password'});
        if (path === '/api/accounts/delete') {
            const ids = req.postDataJSON().ids;
            state.items = state.items.filter(a => !ids.includes(a.id));
            return json({deleted: ids.length});
        }
        if (path === '/api/accounts/unbind') {
            const ids = req.postDataJSON().ids;
            state.items.forEach(a => {if (ids.includes(a.id)) a.serial = '';});
            return json({unbound: ids.length});
        }
        if (path.startsWith('/api/accounts/') && method === 'PATCH') {
            if (state.failSave) return route.fulfill({status: 503, json: {detail: 'Нет связи. Повторите сохранение.'}});
            const item = state.items.find(a => a.id === path.split('/').pop());
            Object.assign(item, req.postDataJSON());
            return json(item);
        }
        if (path.startsWith('/api/accounts/') && method === 'DELETE') {
            state.items = state.items.filter(a => a.id !== path.split('/').pop());
            return json({ok: true});
        }
        return json([]);
    });
    await page.setViewportSize({width: 1728, height: 1000});
    await page.goto(`http://127.0.0.1:8777/?accounts-preview=${Date.now()}#accounts`);
    await page.locator('[data-open="preview-0"]').waitFor();
    await page.locator('[data-open="preview-0"]').click();
    await page.evaluate(() => document.fonts.ready);
    return {accounts: await page.locator('.acc-item').count(), errors: page._accPreview.errors};
}
