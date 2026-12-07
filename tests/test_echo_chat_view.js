const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const template = fs.readFileSync(path.join(__dirname, '..', 'templates', 'echo_chat.html'), 'utf8');
const viewCode = template.slice(template.indexOf("const echoContainer="), template.indexOf("const echoPersonas="));
const pollCode = template.slice(template.indexOf('let lastModelPoll=0;'), template.indexOf('\nupdateStats();', template.indexOf('let lastModelPoll=0;')));

test('a custom Google model is selected only after an explicit valid ID', () => {
    const input = {value: 'bad/model'};
    const status = {};
    const selector = {value: 'local', options: [], appendChild(option) { this.options.push(option); }};
    const context = vm.createContext({
        document: {getElementById: id => id === 'echoGoogleCustom' ? input : status, createElement: () => ({})},
        echoProviderSelect: selector,
    });
    vm.runInContext(template.slice(template.indexOf('function selectCustomGoogleModel()'), template.indexOf('async function fetchGoogleSessions()')), context);
    context.selectCustomGoogleModel();
    assert.equal(selector.value, 'local');
    input.value = 'gemini-future-preview';
    context.selectCustomGoogleModel();
    assert.equal(selector.value, 'google:gemini-future-preview');
    assert.match(status.textContent, /billing/i);
});

test('Google session controls restore the selected style and conversation', async () => {
    const select = {
        value: '', options: [],
        replaceChildren() { this.options = []; },
        appendChild(option) { this.options.push(option); },
    };
    const style = {value: 'standard'};
    const status = {};
    const messages = [];
    const container = {replaceChildren() { messages.length = 0; }};
    const elements = {echoGoogleSessions: select, echoGoogleStyle: style, echoGoogleStatus: status, chatMessages: container};
    const context = vm.createContext({
        document: {getElementById: id => elements[id], createElement: () => ({})},
        sessionId: 'original', URLSearchParams, Math, Date,
        addUserMessage(text) { messages.push(['user', text]); },
        addEchoMessage(text) { messages.push(['assistant', text]); },
        fetch: async url => ({
            ok: true,
            json: async () => url.startsWith('/api/echo/google/sessions')
                ? {ok: true, sessions: [{session_id: 's1', style: 'enhanced', title: 'Hello'}]}
                : {ok: true, history: [{role: 'user', content: 'Hello'}, {role: 'assistant', content: 'Hi'}]},
        }),
    });
    vm.runInContext(template.slice(template.indexOf('async function fetchGoogleSessions()'), template.indexOf('\nfunction fetchModels()')), context);
    await context.fetchGoogleSessions();
    assert.equal(select.options[1].value, 's1|enhanced');
    select.value = select.options[1].value;
    await context.resumeGoogleSession();
    assert.equal(context.sessionId, 's1');
    assert.equal(style.value, 'enhanced');
    assert.deepEqual(messages, [['user', 'Hello'], ['assistant', 'Hi']]);
    assert.match(status.textContent, /restored/i);
});

test('proposal card shows the diff and offers explicit testing links only after approval', async () => {
    const requests = [];
    function element(tag) {
        return {
            tag, children: [], listeners: {}, removed: false,
            setAttribute(name, value) { this[name] = value; },
            appendChild(child) { this.children.push(child); },
            append(...children) { this.children.push(...children); },
            addEventListener(name, callback) { this.listeners[name] = callback; },
            querySelectorAll(tagName) { return this.children.filter(child => child.tag === tagName); },
            remove() { this.removed = true; },
        };
    }
    const context = vm.createContext({
        document: {createElement: element},
        sessionId: 'session',
        fetch: async (url, options) => {
            requests.push({url, body: JSON.parse(options.body)});
            return {ok: true, json: async () => ({ok: true, message: 'Applied; functional tests have not run.'})};
        },
    });
    const start = template.indexOf('function renderActionCard(');
    vm.runInContext(template.slice(start, template.indexOf('function addEchoMessage(', start)), context);
    const card = context.createFileProposalCard({
        type: 'file_change_proposal', proposal_id: 'p1', summary: 'Update',
        files: [{path: 'templates/echo_chat.html', is_new: false, content: 'full file', diff: '-old\n+new'}],
    });
    const file = card.children[2];
    assert.equal(file.children[1].children[1].textContent, '-old\n+new');
    assert.equal(file.children[2].children[1].textContent, 'full file');
    assert.equal(requests.length, 0);
    const actions = card.children[3];
    const status = card.children[4];
    await actions.children[0].listeners.click();
    assert.equal(requests[0].body.proposal_id, 'p1');
    assert.ok(actions.removed);
    assert.match(status.textContent, /tests have not run/);
    assert.match(status.children[0].textContent, /run appropriate checks explicitly/);
    assert.equal(status.children[0].children[0].href, '/masterchief_code_ui?open=templates%2Fecho_chat.html');
});

function setup(savedView, storageBlocked = false, savedCodeWorkspace = 'off') {
    const classes = new Set();
    const listeners = {};
    const makeButton = () => ({
        attributes: {},
        setAttribute(name, value) { this.attributes[name] = value; },
        addEventListener(name, callback) { this[name] = callback; },
    });
    const view = makeButton();
    const sidebar = makeButton();
    const codeToggle = makeButton();
    const codePanel = {};
    const codeContext = {};
    const input = {value: 'Unsent draft'};
    const elements = {
        echoViewToggle: view, echoSidebarToggle: sidebar,
        echoCodeWorkspaceToggle: codeToggle, echoCodeWorkspacePanel: codePanel,
        echoCodeContext: codeContext, chatInput: input,
    };
    const storage = {
        value: savedView,
        codeWorkspace: savedCodeWorkspace,
        getItem(key) {
            if (storageBlocked) throw Error('blocked');
            return key === 'echo_chat_view' ? this.value : this.codeWorkspace;
        },
        setItem(key, value) {
            if (storageBlocked) throw Error('blocked');
            if (key === 'echo_chat_view') this.value = value;
            else this.codeWorkspace = value;
        },
    };
    const context = vm.createContext({
        document: {
            hidden: false,
            querySelector: () => ({classList: {toggle(name, on) { on ? classes.add(name) : classes.delete(name); }}}),
            getElementById: id => {
                assert.ok(id in elements, 'Layout must not touch permission or session controls: ' + id);
                return elements[id];
            },
            addEventListener: (name, callback) => { listeners[name] = callback; },
        },
        localStorage: storage,
        console: {warn() {}},
        echoMode: 'agent', echoPersona: 'magi', sessionId: 'existing-session',
        fetch() { throw Error('Layout changes must not send requests'); },
    });
    vm.runInContext(viewCode, context);
    return {context, classes, view, sidebar, codeToggle, codePanel, codeContext, input, storage, listeners};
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
    ui.codeToggle.click();
    assert.ok(ui.classes.has('code-workspace'));
    ui.codeToggle.click();
    assert.ok(!ui.classes.has('code-workspace'));
});

test('code workspace restores conversation layout and retains drafts, identity, and permissions', () => {
    for (const conversationView of ['classic', 'enterprise']) {
        const ui = setup(conversationView);
        ui.codeToggle.click();
        assert.ok(ui.classes.has('code-workspace'));
        assert.ok(ui.classes.has('enterprise-view'));
        assert.equal(ui.codePanel.hidden, false);
        assert.equal(ui.view.disabled, true);
        assert.equal(ui.storage.value, conversationView);
        assert.equal(ui.storage.codeWorkspace, 'on');
        assert.ok(setup(conversationView, false, ui.storage.codeWorkspace).classes.has('code-workspace'));
        ui.sidebar.click();
        assert.ok(ui.classes.has('sidebar-collapsed'));
        ui.codeToggle.click();
        assert.equal(ui.codePanel.hidden, true);
        assert.equal(ui.view.disabled, false);
        assert.equal(ui.storage.codeWorkspace, 'off');
        assert.equal(ui.classes.has('enterprise-view'), conversationView === 'enterprise');
        assert.equal(ui.input.value, 'Unsent draft');
        assert.equal(ui.context.echoMode, 'agent');
        assert.equal(ui.context.echoPersona, 'magi');
        assert.equal(ui.context.sessionId, 'existing-session');
    }
});

test('accepted editor handoffs open code workspace without persisting or overwriting a prior draft', () => {
    const ui = setup('classic');
    const notes = [];
    ui.context.addEchoMessage = text => notes.push(text);
    ui.context.window = {
        parent: {}, location: {origin: 'http://localhost:8080'},
        addEventListener(name, callback) { ui.listeners[name] = callback; },
    };
    vm.runInContext(template.slice(template.indexOf('let echoEditorHandoff = null;'), template.indexOf('function toggleEchoHelp()')), ui.context);
    const event = {
        source: ui.context.window.parent, origin: 'http://localhost:8080',
        data: {type: 'masterchief-echo-development', path: 'candidate.py', source: 'assert True', goal: 'Explain this code', feedback: 'Exit 0', mode: 'repository'},
    };
    ui.listeners.message(event);
    assert.equal(ui.input.value, 'Unsent draft');
    assert.ok(!ui.classes.has('code-workspace'));
    assert.match(notes[0], /draft is already present/);
    ui.input.value = '';
    ui.listeners.message(event);
    assert.ok(ui.classes.has('code-workspace'));
    assert.equal(ui.storage.codeWorkspace, 'off');
    assert.match(ui.codeContext.textContent, /candidate\.py.*feedback attached/);
    assert.match(ui.input.value, /assert True/);
    assert.match(ui.input.value, /Exit 0/);
    assert.equal(ui.context.echoMode, 'agent');
    assert.equal(ui.context.sessionId, 'existing-session');
});

function setupMedia(savedCodeWorkspace = 'off') {
    const ui = setup('classic', false, savedCodeWorkspace);
    const timers = [];
    const players = [];
    const notes = [];
    const scripts = [];
    const mediaElements = {
        'yt-api-script': null,
        ytPlayerBar: {style: {}},
        ytBarTitle: {},
        ytBarPlayPause: {},
    };
    const getElement = ui.context.document.getElementById;
    ui.context.document.getElementById = id => id in mediaElements ? mediaElements[id] : getElement(id);
    ui.context.document.createElement = () => ({});
    ui.context.document.head = {appendChild(script) {
        scripts.push(script);
        mediaElements[script.id] = script;
    }};
    ui.context.window = {};
    ui.context.setTimeout = callback => timers.push(callback);
    ui.context.escapeHtml = text => text;
    ui.context.addEchoMessage = text => notes.push(text);
    ui.context.YT = {Player: function(id, options) {
        this.options = options;
        this.playCount = this.pauseCount = this.muteCount = this.unmuteCount = 0;
        this.playVideo = () => this.playCount++;
        this.pauseVideo = () => this.pauseCount++;
        this.mute = () => this.muteCount++;
        this.unMute = () => this.unmuteCount++;
        this.setVolume = () => {};
        players.push(this);
    }};
    vm.runInContext(template.slice(template.indexOf('// ---- YouTube Player ----'), template.indexOf('// ---- End YouTube Player ----')), ui.context);
    return {...ui, timers, players, notes, scripts};
}

test('opening Echo Chat does not start music or load the YouTube API', () => {
    const ui = setupMedia();
    assert.equal(ui.listeners.DOMContentLoaded, undefined);
    assert.equal(ui.timers.length, 0);
    assert.equal(ui.scripts.length, 0);
    vm.runInContext('_ytMakePlayer("one", "video", null); _ytMakePlayer("two", "video", null);', ui.context);
    assert.equal(ui.scripts.length, 1);
    assert.match(ui.scripts[0].src, /youtube\.com\/iframe_api$/);
    ui.context.window.onYouTubeIframeAPIReady();
    assert.equal(ui.players.length, 2);
});

test('code workspace blocks requested playback and queued player creation', () => {
    const saved = setupMedia('on');
    assert.equal(saved.players.length, 0);
    vm.runInContext('playYouTube("requested music");', saved.context);
    assert.match(saved.notes[0], /Music playback is paused in Code Workspace/);

    const queued = setupMedia();
    vm.runInContext('_ytMakePlayer("bar", "video", null);', queued.context);
    queued.codeToggle.click();
    queued.context.window.onYouTubeIframeAPIReady();
    assert.equal(queued.players.length, 0);
});

test('entering code workspace pauses all players and prevents late autoplay or unmute', () => {
    const ui = setupMedia();
    ui.context.window.onYouTubeIframeAPIReady();
    vm.runInContext('_ytMakePlayer("bar", "first", player => { _ytBarPlayer = player; }); _ytMakePlayer("chat", "second", null);', ui.context);
    const [bar, chat] = ui.players;
    bar.options.events.onReady({target: bar});
    assert.equal(bar.playCount, 1);
    ui.codeToggle.click();
    for (const player of ui.players) {
        assert.equal(player.pauseCount, 1);
        assert.equal(player.muteCount, 1);
    }
    chat.options.events.onReady({target: chat});
    assert.equal(chat.playCount, 0);
    ui.timers.shift()();
    assert.equal(bar.unmuteCount, 0);
    assert.equal(chat.unmuteCount, 0);
    const beforeStateChange = bar.pauseCount;
    bar.options.events.onStateChange({data: 1, target: bar});
    assert.ok(bar.pauseCount > beforeStateChange);
    vm.runInContext('ytTogglePlay();', ui.context);
    assert.equal(bar.playCount, 1);
    ui.codeToggle.click();
    assert.equal(bar.playCount, 1);
    assert.equal(chat.playCount, 0);
    assert.equal(ui.context.sessionId, 'existing-session');
    assert.equal(ui.input.value, 'Unsent draft');
    vm.runInContext('ytTogglePlay();', ui.context);
    assert.equal(bar.playCount, 2);
    assert.equal(bar.unmuteCount, 1);
});

test('a music search finishing after entering code workspace cannot start playback', async () => {
    const ui = setupMedia();
    let finishSearch;
    ui.context.fetch = () => new Promise(resolve => { finishSearch = resolve; });
    vm.runInContext('playYouTube("music", true);', ui.context);
    ui.codeToggle.click();
    finishSearch({json: () => ({videoId: 'video', title: 'Music'})});
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(ui.players.length, 0);
    assert.equal(ui.timers.length, 0);
});

test('chat progress tracks each request, elapsed time, unavailable status, and cleanup', async () => {
    const rows = [];
    const intervals = new Map();
    let nextTimer = 0;
    let now = 10000;
    let response = {ok: true, json: async () => ({stage: 'loading'})};
    const context = vm.createContext({
        document: {
            getElementById() { return {appendChild(row) { rows.push(row); }}; },
            createElement() { return {remove() { this.removed = true; }}; },
        },
        window: {crypto: {getRandomValues(bytes) { bytes.fill(rows.length); }}},
        Uint8Array, URLSearchParams, console,
        Date: {now: () => now},
        userId: 'local_profile',
        setInterval(fn, ms) { const id = ++nextTimer; intervals.set(id, {fn, ms}); return id; },
        clearInterval(id) { intervals.delete(id); },
        fetch: async () => response,
    });
    vm.runInContext(template.slice(template.indexOf('function startEchoChatProgress()'), template.indexOf('function sendMessage(')), context);
    const first = vm.runInContext('startEchoChatProgress()', context);
    const second = vm.runInContext('startEchoChatProgress()', context);
    assert.notEqual(first.requestId, second.requestId);
    await intervals.get(2).fn();
    assert.match(rows[0].textContent, /Loading the local model/);
    now += 600000;
    intervals.get(1).fn();
    assert.match(rows[0].textContent, /600s.*Still waiting/);
    response = {ok: false, json: async () => ({error: 'No active request found.'})};
    await intervals.get(4).fn();
    assert.match(rows[1].textContent, /Progress details unavailable/);
    first.stop();
    assert.equal(rows[0].removed, true);
    assert.equal(intervals.size, 2);
    second.stop();
    assert.equal(intervals.size, 0);
});

test('local timing details show reported metrics and omit unavailable model data', () => {
    const container = {children: [], appendChild(item) { this.children.push(item); }};
    const context = vm.createContext({
        sessionId: 'current',
        document: {
            getElementById: () => container,
            createElement: () => ({
                children: [], style: {},
                append(...items) { this.children.push(...items); },
            }),
        },
    });
    vm.runInContext(template.slice(
        template.indexOf('function appendEchoDiagnostics('),
        template.indexOf('function sendMessage('),
    ), context);
    const stats = {
        stage_seconds: {waiting: 2, generating: 5},
        model_attempts: [
            {estimated_prompt_tokens: 100, max_output_tokens: 512, prompt_tokens: 90,
                completion_tokens: 30, model_seconds: 4.5, finish_reason: 'length',
                prompt_eval_seconds: 0.5, decode_eval_seconds: 3},
            {estimated_prompt_tokens: 150, max_output_tokens: 512},
        ],
    };
    context.appendEchoDiagnostics(stats, 'other');
    assert.equal(container.children.length, 0);
    context.appendEchoDiagnostics(stats, 'current');
    const details = container.children[0];
    assert.equal(details.children[0].textContent, 'Local response timing');
    assert.match(details.children[1].textContent, /Waiting for worker: 2\.0s/);
    assert.match(details.children[1].textContent, /90 reported prompt tokens, 30 output tokens/);
    assert.match(details.children[1].textContent, /finish: length/);
    assert.match(details.children[1].textContent, /Native evaluation: prompt 0\.5s, decoding 3\.0s/);
    assert.match(details.children[1].textContent, /150 estimated prompt tokens, output tokens not reported/);
    assert.match(details.children[1].textContent, /model time not reported/);
});

for (const workspace of ['enterprise', 'code']) {
test(workspace + ' polling is slower, pauses when hidden, and refreshes on return', () => {
    const ui = setup(workspace === 'enterprise' ? 'enterprise' : 'classic', false, workspace === 'code' ? 'on' : 'off');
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
    if (workspace === 'enterprise') ui.view.click();
    else ui.codeToggle.click();
    now += 5000;
    tick();
    assert.equal(polls, 4);
});
}
