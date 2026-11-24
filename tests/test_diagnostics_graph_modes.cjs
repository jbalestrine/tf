const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

function setup() {
  const elements = {};
  const context2d = {
    setTransform() {},
    clearRect() {},
    beginPath() {},
    moveTo() {},
    lineTo() {},
    stroke() {},
    arc() {},
    fill() {},
    fillText() {},
  };
  for (const id of [
    'graph-container', 'graph-svg', 'graph-3d-canvas', 'graph-3d-toggle',
    'graph-tooltip', 'graph-3d-zoom-level', 'graph-mode-context',
    'graph-depth-control', 'graph-depth-select', 'graph-focus-root',
    'gm-overview', 'gm-focus', 'gm-deep-dive',
    'zb-overview', 'zb-module', 'zb-detail',
  ]) {
    const classes = new Set();
    elements[id] = {
      style: {},
      attributes: {},
      value: '',
      hidden: false,
      classList: {
        toggle(name, force) {
          if (force) classes.add(name);
          else classes.delete(name);
        },
        contains(name) { return classes.has(name); },
      },
      setAttribute(name, value) { this.attributes[name] = value; },
      setPointerCapture() {},
      addEventListener() {},
      getContext() { return context2d; },
      getBoundingClientRect() { return {left: 0, top: 0}; },
    };
  }
  elements['graph-container'].clientWidth = 640;
  elements['graph-container'].clientHeight = 480;
  elements['graph-3d-canvas'].clientWidth = 640;
  elements['graph-3d-canvas'].clientHeight = 480;
  const document = {
    addEventListener() {},
    getElementById(id) { return elements[id] || null; },
  };
  const source = fs.readFileSync(path.join(__dirname, '..', 'templates', 'diagnostics.py'), 'utf8');
  const html = source.match(/DIAGNOSTICS_TEMPLATE = r"""([\s\S]*?)"""/)[1];
  const script = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)][0][1];
  const context = vm.createContext({document, window: {devicePixelRatio: 1, addEventListener() {}}});
  vm.runInContext(script, context);
  return {context, elements};
}

function fixture() {
  const fileTree = {
    name: 'masterchief',
    files: [{rel_path: 'main.py', name: 'main.py', ext: '.py', status: 'active'}],
    children: [{
      name: 'src',
      files: [
        {rel_path: 'app.py', name: 'app.py', ext: '.py', status: 'active'},
        {rel_path: 'leaf.py', name: 'leaf.py', ext: '.py', status: 'active'},
      ],
      children: [],
    }],
  };
  const graph = {
    nodes: [
      {id: 'file:main.py', label: 'main.py', type: 'file', file: 'main.py', status: 'active'},
      {id: 'file:app.py', label: 'app.py', type: 'file', file: 'app.py', status: 'active'},
      {id: 'file:leaf.py', label: 'leaf.py', type: 'file', file: 'leaf.py', status: 'active'},
      {id: 'route:home', label: '/home', type: 'route', file: 'main.py', status: 'active'},
    ],
    edges: [
      {source: 'file:main.py', target: 'file:app.py', type: 'imports', status: 'active'},
      {source: 'file:app.py', target: 'file:leaf.py', type: 'imports', status: 'active'},
      {source: 'file:main.py', target: 'route:home', type: 'defines', status: 'active'},
    ],
  };
  return {fileTree, graph};
}

test('Diagnostics modes focus and expand relationships without replacing overview', async () => {
  const {context, elements} = setup();
  const {fileTree, graph} = fixture();
  context.toggleGraph3D();
  context.fixtureTree = fileTree;
  context.fixtureGraph = graph;
  vm.runInContext('_data = {file_tree: fixtureTree}; buildGraph(fixtureGraph, fixtureTree)', context);

  context.setZoom('module');
  context.setGraphMode('focus');
  assert.equal(elements['gm-focus'].attributes['aria-pressed'], 'true');
  assert.equal(elements['graph-depth-select'].value, '1');
  let visible = vm.runInContext('_visibleNodes(_zoomLevel)', context);
  assert.deepEqual(visible.nodes.map(node => node.id).sort(), ['file:app.py', 'file:main.py', 'route:home'].sort());
  assert.equal(elements['graph-mode-context'].textContent, 'Focus: main.py · 1 hop');

  context.setGraphMode('deep-dive');
  context.setGraphDepth('2');
  visible = vm.runInContext('_visibleNodes(_zoomLevel)', context);
  assert.deepEqual(visible.nodes.map(node => node.id).sort(),
    ['file:app.py', 'file:leaf.py', 'file:main.py', 'route:home'].sort());

  await context.nodeClick({id: 'file:app.py'});
  assert.equal(vm.runInContext('_graph3dRootNodeId', context), 'file:app.py');
  assert.equal(elements['graph-mode-context'].textContent, 'Deep Dive: app.py · 2 hops');
  context.focusGraphRoot();
  assert.equal(vm.runInContext('_graph3dRootNodeId', context), 'file:main.py');

  context.setGraphMode('overview');
  assert.equal(vm.runInContext('_zoomLevel', context), 'module');
  assert.equal(elements['gm-overview'].attributes['aria-pressed'], 'true');
  assert.equal(elements['graph-depth-control'].hidden, true);
});
