const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

function setup() {
  const elements = {};
  const context2d = {
    points: [],
    segments: 0,
    setTransform() {},
    clearRect() { this.points = []; this.segments = 0; },
    beginPath() {},
    moveTo() {},
    lineTo() { this.segments++; },
    stroke() {},
    arc(x, y, radius) { this.points.push({x, y, radius}); },
    fill() {},
    fillText() {},
  };
  for (const id of [
    'graph-container', 'graph-svg', 'graph-3d-canvas', 'graph-3d-toggle',
    'graph-tooltip', 'graph-3d-zoom-level', 'zb-overview', 'zb-module', 'zb-detail',
  ]) {
    const listeners = {};
    const classes = new Set();
    elements[id] = {
      style: {},
      attributes: {},
      handlers: listeners,
      clientWidth: 640,
      clientHeight: 480,
      classList: {
        toggle(name, force) {
          if (force) classes.add(name);
          else classes.delete(name);
        },
        contains(name) { return classes.has(name); },
      },
      addEventListener(name, callback) { listeners[name] = callback; },
      setAttribute(name, value) { this.attributes[name] = value; },
      setPointerCapture() {},
      getContext() { return context2d; },
      getBoundingClientRect() { return {left: 0, top: 0}; },
    };
  }
  const document = {
    addEventListener() {},
    getElementById(id) { return elements[id]; },
  };
  const source = fs.readFileSync(path.join(__dirname, '..', 'templates', 'diagnostics.py'), 'utf8');
  const html = source.match(/DIAGNOSTICS_TEMPLATE = r"""([\s\S]*?)"""/)[1];
  const script = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)][0][1];
  const context = vm.createContext({document, window: {devicePixelRatio: 1, addEventListener() {}}});
  vm.runInContext(script, context);
  context.setupGraphRotation();
  return {context, elements, context2d};
}

function fixture() {
  const fileTree = {
    name: 'masterchief',
    files: [],
    children: [{
      name: 'src',
      files: [
        {rel_path: 'main.py', name: 'main.py', ext: '.py', status: 'active'},
        {rel_path: 'app.py', name: 'app.py', ext: '.py', status: 'active'},
        {rel_path: 'leaf.py', name: 'leaf.py', ext: '.py', status: 'active'},
        {rel_path: 'README.md', name: 'README.md', ext: '.md', status: 'other'},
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
      {id: 'fn:home', label: 'home', type: 'function', file: 'main.py', status: 'active'},
      {id: 'fn:helper', label: 'helper', type: 'function', file: 'app.py', status: 'active'},
      {id: 'external:jsonify', label: 'jsonify', type: 'external', file: 'flask', status: 'active'},
    ],
    edges: [
      {source: 'file:main.py', target: 'file:app.py', type: 'imports', status: 'active'},
      {source: 'file:app.py', target: 'file:leaf.py', type: 'imports', status: 'active'},
      {source: 'route:home', target: 'fn:home', type: 'calls', status: 'active'},
      {source: 'fn:home', target: 'fn:helper', type: 'calls', status: 'active'},
      {source: 'fn:home', target: 'external:jsonify', type: 'calls', status: 'active'},
    ],
  };
  return {fileTree, graph};
}

test('3D Diagnostics centers main.py and keeps the Diagnostics graph interactive', () => {
  const {context, elements, context2d} = setup();
  const {fileTree, graph} = fixture();
  context.toggleGraph3D();
  context.fixtureTree = fileTree;
  vm.runInContext('_data = {file_tree: fixtureTree}', context);
  context.buildGraph(graph, fileTree);
  context.setZoom('detail');

  const nodes = vm.runInContext('_graph3dNodes', context);
  const edges = vm.runInContext('_graph3dEdges', context);
  const root = nodes.find(node => node.id === 'file:main.py');
  assert.deepEqual([root.x, root.y, root.z], [0, 0, 0]);
  assert.equal(root.connected, true);
  assert.equal(nodes.some(node => node.id === 'external:jsonify'), true);
  assert.equal(nodes.some(node => node.id === 'file:README.md'), false);
  assert.equal(nodes.length, graph.nodes.length);
  assert.ok(nodes.some(node => Math.abs(node.z) > 100));
  assert.ok(new Set(nodes.filter(node => node.connected).map(node =>
    Math.round(Math.hypot(node.x, node.y, node.z) / 10))).size > 2);
  assert.ok(edges.length > graph.edges.length);
  assert.equal(context2d.points.length, nodes.length);
  assert.equal(context2d.segments, edges.length);

  const initialPoints = context2d.points.map(point => ({...point}));
  elements['graph-3d-canvas'].handlers.pointerdown({
    button: 0, pointerId: 7, clientX: 320, clientY: 240, preventDefault() {},
  });
  elements['graph-3d-canvas'].handlers.pointermove({
    pointerId: 7, clientX: 350, clientY: 255,
  });
  assert.notDeepEqual(context2d.points, initialPoints);
  elements['graph-3d-canvas'].handlers.pointerup({pointerId: 7});

  elements['graph-3d-canvas'].handlers.pointerdown({
    button: 2, pointerId: 8, clientX: 320, clientY: 240, preventDefault() {},
  });
  elements['graph-3d-canvas'].handlers.pointermove({
    pointerId: 8, clientX: 370, clientY: 275,
  });
  elements['graph-3d-canvas'].handlers.pointerup({pointerId: 8});
  assert.equal(vm.runInContext('_graph3dPanX', context), 50);
  assert.equal(vm.runInContext('_graph3dPanY', context), 35);

  elements['graph-3d-canvas'].handlers.wheel({
    deltaY: -100, clientX: 320, clientY: 240, preventDefault() {},
  });
  assert.ok(vm.runInContext('_graph3dZoom', context) > 1);
  context.adjustGraph3DZoom(100);
  assert.equal(vm.runInContext('_graph3dZoom', context), 80);
  assert.equal(elements['graph-3d-zoom-level'].textContent, '8000%');
  context.resetGraphView();
  assert.equal(vm.runInContext('_graph3dZoom', context), 1);
  assert.equal(elements['graph-3d-zoom-level'].textContent, '100%');
});
