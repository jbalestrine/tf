const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

function setup() {
  const elements = new Map();
  const count = {textContent: '0'};
  const header = {
    innerHTML: '',
    style: {},
    _textContent: '',
    get textContent() { return this._textContent; },
    set textContent(value) {
      this._textContent = value;
      elements.delete('sug-count');
    },
  };
  elements.set('sug-count', count);
  elements.set('insp-sug-header', header);
  elements.set('insp-sug-body', {style: {}, innerHTML: ''});
  const document = {
    addEventListener() {},
    getElementById(id) { return elements.get(id) || null; },
  };
  const source = fs.readFileSync(path.join(__dirname, '..', 'templates', 'diagnostics.py'), 'utf8');
  const html = source.match(/DIAGNOSTICS_TEMPLATE = r"""([\s\S]*?)"""/)[1];
  const script = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)][0][1];
  const context = vm.createContext({document, window: {devicePixelRatio: 1, addEventListener() {}}});
  vm.runInContext(script, context);
  return {context, elements, header};
}

test('inspector can load another file after a no-issues file removes the count node', () => {
  const {context, elements, header} = setup();
  vm.runInContext('_data = {issues: []}', context);
  context.loadSuggestions('first.py', {lines: 10});
  assert.equal(header.textContent, '✅ No issues in this file');
  assert.equal(elements.has('sug-count'), false);

  vm.runInContext('_data = {issues: [{file: "second.py", severity: "warning", message: "Warning", suggestion: "Review"}]}', context);
  assert.doesNotThrow(() => context.loadSuggestions('second.py', {lines: 10}));
  assert.match(header.innerHTML, /Suggestions/);
});
