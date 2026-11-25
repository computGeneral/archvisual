'use strict';
// Loaded only by the approved one-case runner. Never launches a local browser.
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const crypto = require('node:crypto');
const {chromium} = require('playwright');
const output = process.env.HEAT_POINTER_RUN;
assert(output && path.isAbsolute(output), 'An owned run directory is required');
const identity = JSON.parse(fs.readFileSync(path.join(output, 'cdp-identity.json')));
const manifest = JSON.parse(fs.readFileSync(path.join(process.env.HEAT_MINMAX_PREPARATION, 'manifest.json')));
assert(identity.token && identity.remoteProfile && identity.browserPid > 0);
assert(/^ws:\/\/127\.0\.0\.1:19229\/devtools\/browser\/[a-zA-Z0-9-]+$/.test(identity.endpoint));
assert.equal(require('playwright/package.json').version, manifest.playwright.version);
const audit = {controller: process.execPath, playwright: require('playwright/package.json').version,
    sourceBytesChanged: false, served: [], errors: [], remote: identity};
const save = () => fs.writeFileSync(path.join(output, 'browser-adapter.json'), JSON.stringify(audit, null, 2));
chromium.launch = async function () {
    // Endpoint was matched to the freshly started supervisor and private profile.
    const browser = await chromium.connectOverCDP(identity.endpoint, {timeout: 10000});
    const cdp = await browser.newBrowserCDPSession();
    const close = browser.close.bind(browser);
    let closing = false;
    browser.close = async () => {
        if (closing) return;
        closing = true;
        try {save(); await cdp.send('Browser.close');}
        catch (error) {if (!/closed|disconnected/i.test(String(error))) throw error;}
        finally {await close();}
    };
    try {
        const system = await cdp.send('SystemInfo.getInfo');
        fs.writeFileSync(path.join(output, 'gpu.json'), JSON.stringify(system, null, 2));
        for (const feature of ['2d_canvas', 'gpu_compositing', 'rasterization'])
            assert(String(system.gpu.featureStatus[feature]).startsWith('enabled'), feature + ' must be hardware accelerated');
        assert(!system.gpu.devices.some(d => /SwiftShader|llvmpipe/i.test(d.deviceString || '')), 'Software GPU is not this Mac observation candidate');
        audit.browserVersion = await cdp.send('Browser.getVersion'); save();
        const newContext = browser.newContext.bind(browser);
        browser.newContext = async (...args) => {
            const context = await newContext(...args);
            await context.route(/\/static\/js\/(metric_heat(?:_canvas)?|echarts\.min)\.js(?:\?.*)?$/, async route => {
                try {
                    const response = await route.fetch(), bytes = await response.body();
                    const name = new URL(route.request().url()).pathname.split('/').pop();
                    const relative = 'dataviewer/static/js/' + name;
                    const sha256 = crypto.createHash('sha256').update(bytes).digest('hex');
                    audit.served.push({url: route.request().url(), relative, sha256});
                    assert.equal(sha256, manifest.sources[relative], 'HTTP source differs from frozen source: ' + relative);
                    save(); await route.fulfill({response}); // Same response bytes, no injected source.
                } catch (error) {audit.errors.push(String(error)); save(); await route.abort();}
            });
            const newPage = context.newPage.bind(context);
            context.newPage = async (...options) => {
                const page = await newPage(...options), goto = page.goto.bind(page);
                page.goto = async (...input) => {const r = await goto(...input); await page.bringToFront(); return r;};
                return page;
            };
            return context;
        };
        browser.newPage = async options => (await browser.newContext(options)).newPage();
        return browser;
    } catch (error) {audit.errors.push(String(error)); save(); await browser.close(); throw error;}
};
