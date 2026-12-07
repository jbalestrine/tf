const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

function setup() {
  const elements = [];
  const handlers = new Set();
  const window = {
    location: {origin: 'http://localhost:8080'},
    addEventListener(name, callback) { if (name === 'message') handlers.add(callback); },
    removeEventListener(name, callback) { handlers.delete(callback); },
  };
  const document = {
    activeElement: {focus() {}},
    getElementById(id) { return elements.find(element => element.id === id && !element.removed); },
    createElement(tag) {
      const element = {
        tag, children: [], attributes: {}, handlers: {}, style: {}, removed: false,
        setAttribute(name, value) { this.attributes[name] = value; },
        addEventListener(name, callback) {
          const previous = this.handlers[name];
          this.handlers[name] = previous ? event => { previous(event); callback(event); } : callback;
        },
        append(...children) { this.children.push(...children); },
        remove() { this.removed = true; },
        focus() {},
        querySelector(tag) { return this.children.find(child => child.tag === tag); },
        contentWindow: {postMessage(data, origin) { element.sent = {data, origin}; }},
      };
      elements.push(element);
      return element;
    },
    body: {appendChild() {}},
  };
  vm.runInNewContext(fs.readFileSync(path.join(__dirname, '..', 'static', 'echo_development_bridge.js'), 'utf8'), {window, document});
  return {bridge: window.MasterChiefEchoDevelopment, elements, handlers};
}

test('editor context stays unsent until embedded chat loads and accepts drafts only from that frame', () => {
  const {bridge, elements, handlers} = setup();
  const drafts = [];
  bridge.open({path: 'Module demo / main.py', source: 'value = 1', goal: 'change it', feedback: 'assertion failed', mode: 'module-buffer', onDraft: code => drafts.push(code)});
  const frame = elements.find(element => element.tag === 'iframe');
  assert.equal(frame.sent, undefined);
  frame.handlers.load();
  assert.equal(frame.sent.data.feedback, 'assertion failed');
  assert.equal(frame.sent.origin, 'http://localhost:8080');
  const listener = [...handlers][0];
  const data = {type: 'masterchief-echo-editor-draft', path: 'Module demo / main.py', code: 'value = 2'};
  listener({origin: 'https://untrusted.example', source: frame.contentWindow, data});
  listener({origin: 'http://localhost:8080', source: {}, data});
  listener({origin: 'http://localhost:8080', source: frame.contentWindow, data: {...data, path: 'other.py'}});
  assert.deepEqual(drafts, []);
  listener({origin: 'http://localhost:8080', source: frame.contentWindow, data});
  assert.deepEqual(drafts, ['value = 2']);
  elements.find(element => element.tag === 'button').onclick();
  assert.equal(handlers.size, 0);
});

test('oversized source never creates a workspace and closing releases the draft handler', () => {
  const {bridge, elements, handlers} = setup();
  assert.throws(() => bridge.open({source: 'x'.repeat(6001)}), /smaller source/);
  assert.equal(elements.length, 0);
  bridge.open({source: 'small', onDraft() {}});
  assert.equal(handlers.size, 1);
  const panel = elements.find(element => element.id === 'echo-development-workspace');
  panel.handlers.keydown({key: 'Escape'});
  assert.equal(handlers.size, 0);
  assert.equal(panel.removed, true);
  bridge.open({source: 'next'});
});

test('execution feedback copies actual evidence with source mismatch and truncation markers', async () => {
  const ide = fs.readFileSync(path.join(__dirname, '..', 'web_ide.html'), 'utf8');
  const notices = [];
  const copies = [];
  const context = vm.createContext({
    state: {activeTab: 0, tabs: [{path: 'feature.py'}]},
    document: {getElementById() { return {value: 'edited buffer'}; }},
    navigator: {clipboard: {async writeText(text) { copies.push(text); }}},
    toast(message) { notices.push(message); },
  });
  vm.runInContext(ide.slice(ide.indexOf('let lastEchoExecution = null;'), ide.indexOf('function previewEditorUI()')), context);
  await vm.runInContext('copyEchoExecutionFeedback()', context);
  assert.equal(copies.length, 0);
  assert.match(notices[0], /no execution result/i);
  vm.runInContext(`lastEchoExecution = {
    path: 'feature.py', source: 'original buffer',
    evidence: {returncode: 1, stderr: 'x'.repeat(4100), source_sha256: 'test-hash'}
  };`, context);
  await vm.runInContext('copyEchoExecutionFeedback()', context);
  assert.match(copies[0], /not proof of functional coverage/);
  const evidence = JSON.parse(copies[0].slice(copies[0].indexOf('{')));
  assert.equal(evidence.returncode, 1);
  assert.equal(evidence.execution_file, 'feature.py');
  assert.equal(evidence.source_sha256, 'test-hash');
  assert.equal(evidence.stderr.length, 4000);
  assert.equal(evidence.output_truncated, true);
  assert.equal(evidence.current_editor_matches_executed_buffer, false);
  assert.equal(evidence.current_editor_is_executed_file, true);
  assert.match(notices[1], /secrets/);
});

async function setupChatRouting(chatResponse = {response: 'Reply'}, provider = 'local') {
  const template = fs.readFileSync(path.join(__dirname, '..', 'templates', 'echo_chat.html'), 'utf8');
  const requests = [];
  const messages = [];
  const progress = [];
  const input = {value: '', closest() { return {}; }};
  const context = vm.createContext({
    window: {MasterChiefAIBridge: {readPage() {
      if (provider !== 'local') throw Error('Google must not read page context');
      return {page: 'local'};
    }}},
    document: {getElementById(id) {
      if (id === 'chatInput') return input;
      if (id === 'session-messages') return {};
      if (id === 'echoProvider') return {value: provider};
      if (id === 'echoGoogleStyle') return {value: 'enhanced'};
      return null;
    }},
    Event, console,
    sessionId: 'test', userId: 'test', messageCount: 0,
    _voiceCommands: [],
    getEchoMode() { return 'chat'; },
    getEchoPersona() { return 'echo'; },
    escapeHtml(text) { return text; },
    renderVoiceCommands() {}, addEchoMessage(text) { messages.push(text); }, addUserMessage() {},
    startEchoChatProgress() {
      const state = {requestId: null, stopped: false, stop() { this.stopped = true; }};
      progress.push(state);
      return state;
    },
    showTyping() {}, hideTyping() {}, updateStats() {}, voiceTTSSpeak() {},
    executeEchoToolCalls() {}, fetchGoogleSessions() {},
    fetch(url, options) {
      if (url === '/api/echo/voice_commands') {
        return Promise.resolve({json: () => ({
          commands: [{id: 'help', phrase: 'help', label: 'Help', action: 'send_message', param: 'help'}],
        })});
      }
      requests.push(JSON.parse(options.body));
      return Promise.resolve({json: () => chatResponse});
    },
  });
  vm.runInContext(
    template.slice(template.indexOf('function sendMessage('), template.indexOf('// ============================================================', template.indexOf('function sendMessage('))) +
    template.slice(template.indexOf('class EchoActionManager'), template.indexOf('// ---- Built-in: Clear chat')) +
    template.slice(template.indexOf('function _loadVoiceCommandHandlers()'), template.indexOf('function toggleVoiceListening()')),
    context,
  );
  vm.runInContext('_loadVoiceCommandHandlers();', context);
  await new Promise(resolve => setImmediate(resolve));
  return {context, input, requests, messages, progress};
}

test('typed development requests containing shortcut phrases reach chat without fuzzy interception', async () => {
  const {context, input, requests} = await setupChatRouting();
  input.value = 'Help interpret test results or errors. Explain the intentional assertion failure.';
  vm.runInContext('sendMessage(new Event("submit", {cancelable: true}));', context);
  assert.equal(requests.length, 1);
  assert.equal(requests[0].message, 'Help interpret test results or errors. Explain the intentional assertion failure.');
  assert.equal(input.value, '');
});

test('Google chat sends explicit provider and no page summary or fuzzy shortcut', async () => {
  const {context, input, requests} = await setupChatRouting({ok: true, response: 'Reply'}, 'google:gemini-4-hydrogen');
  input.value = 'help me think this through';
  vm.runInContext('sendMessage(new Event("submit", {cancelable: true}));', context);
  assert.equal(requests.length, 1);
  assert.equal(requests[0].provider, 'google:gemini-4-hydrogen');
  assert.equal(requests[0].google_style, 'enhanced');
  assert.equal(requests[0].page_summary, null);
});

test('text and fuzzy voice send-message shortcuts submit once without recursively matching themselves', async () => {
  const {context, input, requests} = await setupChatRouting();
  input.value = 'help';
  vm.runInContext('sendMessage(new Event("submit", {cancelable: true}));', context);
  assert.equal(requests.length, 1);
  assert.equal(requests[0].message, 'help');
  assert.equal(input.value, '');
  assert.equal(vm.runInContext('echoActionManager.dispatch("please help", "voice")', context), true);
  assert.equal(requests.length, 2);
  assert.equal(requests[1].message, 'help');
  assert.equal(vm.runInContext('echoActionManager.dispatch("!help", "text")', context), false);
  assert.equal(requests.length, 2);
});

test('model timeout removes only its progress indicator and shows the timeout response', async () => {
  const timeoutMessage = 'The local model worker timed out while loading or generating.';
  const {context, input, messages, progress} = await setupChatRouting({response: timeoutMessage, source: 'model_unavailable'});
  input.value = 'Analyze this source';
  vm.runInContext('sendMessage(new Event("submit", {cancelable: true}));', context);
  assert.equal(progress[0].stopped, false);
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(progress[0].stopped, true);
  assert.ok(messages.includes(timeoutMessage));
});
