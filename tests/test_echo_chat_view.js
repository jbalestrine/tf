const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const template = fs.readFileSync(path.join(__dirname, '..', 'templates', 'echo_chat.html'), 'utf8');
const viewCode = template.slice(template.indexOf("const echoContainer="), template.indexOf("const echoPersonas="));
const pollCode = template.slice(template.indexOf('let lastModelPoll=0;'), template.indexOf('\nupdateStats();', template.indexOf('let lastModelPoll=0;')));

function setup(savedView, storageBlocked = false) {
    const classes = new Set();
    const listeners = {};
    const makeButton = () => ({
        attributes: {},
        setAttribute(name, value) { this.attributes[name] = value; },
        addEventListener(name, callback) { this[name] = callback; },
    });
    const view = makeButton();
    const sidebar = makeButton();
    const storage = {
        value: savedView,
        getItem() { if (storageBlocked) throw Error('blocked'); return this.value; },
        setItem(key, value) { if (storageBlocked) throw Error('blocked'); this.value = value; },
    };
    const context = vm.createContext({
        document: {
            hidden: false,
            querySelector: () => ({classList: {toggle(name, on) { on ? classes.add(name) : classes.delete(name); }}}),
            getElementById: id => id === 'echoViewToggle' ? view : sidebar,
            addEventListener: (name, callback) => { listeners[name] = callback; },
        },
        localStorage: storage,
        console: {warn() {}},
    });
    vm.runInContext(viewCode, context);
    return {context, classes, view, sidebar, storage, listeners};
}

test('switches views, collapses tools, and restores the saved selection', () => {
    const ui = setup(null);
    assert.equal(ui.view.attributes['aria-pressed'], 'false');
    ui.view.click();
    assert.equal(ui.storage.value, 'enterprise');
    assert.equal(ui.view.attributes['aria-pressed'], 'true');
    assert.ok(ui.classes.has('enterprise-view'));
    ui.sidebar.click();
    assert.ok(ui.classes.has('sidebar-collapsed'));
    assert.equal(ui.sidebar.attributes['aria-expanded'], 'false');
    assert.equal(ui.sidebar.textContent, 'Show tools');
    ui.view.click();
    assert.equal(ui.storage.value, 'classic');
    assert.ok(!ui.classes.has('sidebar-collapsed'));
    ui.view.click();
    assert.ok(ui.classes.has('sidebar-collapsed'));
    assert.ok(setup(ui.storage.value).classes.has('enterprise-view'));
});

test('view switching works when browser storage is unavailable', () => {
    const ui = setup(null, true);
    ui.view.click();
    assert.ok(ui.classes.has('enterprise-view'));
    assert.equal(ui.view.attributes['aria-pressed'], 'true');
});

test('enterprise polling is slower, pauses when hidden, and refreshes on return', () => {
    const ui = setup('enterprise');
    let now = 100000;
    let polls = 0;
    let tick;
    ui.context.Date = {now: () => now};
    ui.context.fetchModel = () => { polls++; };
    ui.context.setInterval = callback => { tick = callback; };
    vm.runInContext(pollCode, ui.context);
    assert.equal(polls, 1);
    now += 5000;
    tick();
    assert.equal(polls, 1);
    now += 25000;
    tick();
    assert.equal(polls, 2);
    ui.context.document.hidden = true;
    now += 30000;
    tick();
    assert.equal(polls, 2);
    ui.context.document.hidden = false;
    ui.listeners.visibilitychange();
    assert.equal(polls, 3);
    ui.view.click();
    now += 5000;
    tick();
    assert.equal(polls, 4);
});
