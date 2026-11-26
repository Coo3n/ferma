async original => {
  const context = await original.context().browser().newContext();
  const page = await context.newPage();
  const checks = [];
  function expect(ok, message) { if (!ok) throw new Error(message); checks.push(message); }
  try {
    const fixture = await (await original.request.get('http://127.0.0.1:5176/artifacts/full-audit/browser-fixture.js')).text();
    await eval('(' + fixture + ')')(page);
    await page.reload();
    await page.waitForFunction(() => window.S?.devicesLoaded);
    await page.evaluate(() => stopPolling());
    await page.getByRole('button', {name: /^Запуски/}).first().click();
    await page.locator('#jobList .rg-head').first().click();
    const summary = page.locator('#rg-audit-batch details.runs-more > summary');
    await summary.click();
    page.audit.jobs[1].step_index = 2;
    await page.evaluate(() => pollJobs());
    expect(await summary.evaluate(el => document.activeElement === el), 'changed job poll retains disclosure focus');
    expect(await summary.evaluate(el => el.parentElement.open), 'changed job poll retains disclosure openness');
    await page.keyboard.press('Tab');
    expect(await page.evaluate(() => document.activeElement.getAttribute('onclick') === "showRuns('audit-batch')"),
      'Tab after poll enters disclosed batch action');

    // A newly arriving batch must not transfer the focused menu to that batch.
    await summary.focus();
    page.audit.jobs.unshift(...['job-new-a', 'job-new-b'].map(id =>
      ({...page.audit.jobs[1], id, batch:'new-batch', created_at:Date.now()/1000 + 30})));
    await page.evaluate(() => { RUNS_OPEN.add('new-batch'); return pollJobs(); });
    expect(await summary.evaluate(el => document.activeElement === el), 'new batch does not steal disclosure focus');
    expect(await page.locator('#rg-new-batch details').evaluate(el => !el.open), 'new batch does not inherit another open menu');

    const synthetic = await page.evaluate(() => {
      const root = document.createElement('div');
      document.body.appendChild(root);
      const html = (reverse = false) => (reverse ? ['b', 'a'] : ['a', 'b']).map(id =>
        `<div data-id="${id}"><details class="more"><summary>First</summary><button>One</button></details>` +
        `<details class="more"><summary>Second</summary><button>Two</button></details></div>`).join('');
      root.innerHTML = html();
      const second = root.querySelector('[data-id="b"]').querySelectorAll('summary')[1];
      second.parentElement.open = true;
      second.focus();
      keepUi(root, () => { root.innerHTML = html(true); });
      const result = {
        sameRow: document.activeElement.closest('[data-id]')?.dataset.id === 'b',
        sameDisclosure: document.activeElement === root.querySelector('[data-id="b"]').querySelectorAll('summary')[1],
        open: root.querySelector('[data-id="b"]').querySelectorAll('details')[1].open,
      };
      const outside = document.createElement('input');
      document.body.appendChild(outside); outside.focus();
      keepUi(root, () => { root.innerHTML = html(); });
      result.outside = document.activeElement === outside;
      root.remove(); outside.remove();
      return result;
    });
    for (const [key, ok] of Object.entries(synthetic)) expect(ok, 'real DOM disclosure identity: ' + key);
    page.audit.scenarios[0].recorded = true;
    await page.locator('.navbtn[data-view="scen"]').click();
    await page.evaluate(() => loadScenarios());
    const scenarioMenu = page.locator('#scParams .sc-secondary > summary');
    await scenarioMenu.click();
    page.audit.scenarios[0].passed = 1;
    await page.evaluate(() => loadScenarios());
    expect(await scenarioMenu.evaluate(el => document.activeElement === el && el.parentElement.open),
      'changed scenario poll retains disclosure focus and openness');
    await page.keyboard.press('Tab');
    expect(await page.evaluate(() => document.activeElement.getAttribute('onclick') === "scToSchedule('audit_recipe')"),
      'Tab after scenario reload enters disclosed action');
    return {checks};
  } finally { await context.close(); }
}
