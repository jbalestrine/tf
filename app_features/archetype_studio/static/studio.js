(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const svgNS = 'http://www.w3.org/2000/svg';
  const categories = {
    'Diagramming': [['Boundary', 'boundary', '▢'], ['Service', 'service', '▣'], ['Note', 'note', '▤'], ['Decision', 'decision', '◇'], ['External system', 'external', '↗'], ['User', 'user', '♙']],
    'Application architecture': [['Application component', 'component', '▣'], ['Integration', 'integration', '⇄'], ['Data store', 'data-store', '▤'], ['Workflow stage', 'workflow', '→']],
    'Compute and hosting': [['Linux App Service plan', 'app-service-plan', '▣'], ['Linux Web App', 'app-service', '▣'], ['Virtual machine', 'vm', '▥'], ['Virtual machine scale set', 'vm-scale-set', '▥'], ['App Service', 'app-service', '▣'], ['Azure Function', 'function', 'ƒ'], ['Container Apps', 'container-apps', '▦'], ['Kubernetes Service', 'aks', '▦'], ['Container Registry', 'registry', '▦'], ['Batch', 'batch', '▥']],
    'Networking': [['Virtual network', 'network', '◇'], ['Subnet', 'subnet', '▱'], ['VNet peering', 'peering', '⇄'], ['ExpressRoute', 'expressroute', '⇄'], ['VPN Gateway', 'vpn', '⇄'], ['Virtual WAN', 'vwan', '◇'], ['Load Balancer', 'load-balancer', '⇄'], ['Application Gateway', 'application-gateway', '⇄'], ['Front Door', 'front-door', '⇄'], ['Private Endpoint', 'private-endpoint', '◇'], ['Private DNS zone', 'private-dns-zone', '◇'], ['Private DNS VNet link', 'private-dns-link', '⇄'], ['NAT Gateway', 'nat', '⇄'], ['Network Security Group', 'nsg', '◇'], ['NSG rule', 'nsg-rule', '◇'], ['Azure Firewall', 'firewall', '▣'], ['Web Application Firewall', 'waf', '▣']],
    'Data and storage': [['SQL Database', 'sql-database', '◉'], ['SQL Managed Instance', 'sql-managed', '◉'], ['Cosmos DB', 'cosmos-db', '◉'], ['PostgreSQL', 'postgresql', '◉'], ['MySQL', 'mysql', '◉'], ['Redis cache', 'redis', '◉'], ['Storage account', 'storage', '▦'], ['Blob storage', 'blob', '▦'], ['File storage', 'file-storage', '▦'], ['Data Lake', 'data-lake', '▦'], ['Backup vault', 'backup', '▦']],
    'Integration and messaging': [['API Management', 'api-management', '⇄'], ['Service Bus', 'service-bus', '⇄'], ['Event Grid', 'event-grid', '⇄'], ['Event Hubs', 'event-hubs', '⇄'], ['Logic Apps', 'logic-apps', 'ƒ'], ['Data Factory', 'data-factory', '▣']],
    'Identity and security': [['Microsoft Entra ID', 'entra-id', '♙'], ['Managed identity', 'managed-identity', '♙'], ['Key Vault', 'key-vault', '◆'], ['Defender for Cloud', 'defender', '◆'], ['Microsoft Sentinel', 'sentinel', '◆'], ['DDoS Protection', 'ddos', '◆'], ['Private Link', 'private-link', '◇']],
    'Monitoring and operations': [['Azure Monitor', 'monitor', '◫'], ['Log Analytics', 'log-analytics', '▤'], ['Application Insights', 'application-insights', '◫'], ['Alerts', 'alerts', '◇'], ['Automation', 'automation', '⚙'], ['Recovery Services', 'recovery', '▦']],
    'Analytics and AI': [['Synapse Analytics', 'synapse', '▣'], ['Microsoft Fabric', 'fabric', '▣'], ['Azure Databricks', 'databricks', '▣'], ['Machine Learning', 'machine-learning', '✦'], ['Azure AI services', 'ai-services', '✦'], ['Azure AI Search', 'ai-search', '⌕']],
    'DevOps and governance': [['Source repository', 'repository', '▤'], ['CI/CD pipeline', 'pipeline', '⇢'], ['Terraform', 'terraform', '▣'], ['ARM / Bicep template', 'arm-bicep', '▤'], ['Subscription', 'subscription', '▢'], ['Management group', 'management-group', '▢'], ['Resource group', 'resource-group', '▢'], ['Azure Policy', 'policy', '◆'], ['Cost Management', 'cost-management', '◫']]
  };
  const shapeStyles = {
    boundary: {fill:'#eef5ff', opacity:'0.35', stroke:'#7ea2c8', dash:'7 5'},
    component: {fill:'#edf4ff', opacity:'1', stroke:'#7098c8', dash:'none'},
    integration: {fill:'#fff5e8', opacity:'1', stroke:'#d49b4f', dash:'none'},
    'data-store': {fill:'#eaf7f0', opacity:'1', stroke:'#69a987', dash:'none'},
    workflow: {fill:'#f2efff', opacity:'1', stroke:'#987acb', dash:'none'},
    default: {fill:'#ffffff', opacity:'1', stroke:'#cad9e9', dash:'none'}
  };
  let doc = {version: 1, title: 'Untitled architecture', purpose: 'architecture', nodes: [], edges: []};
  let savedSnapshot = JSON.stringify(doc);
  window.addEventListener('beforeunload', event => {
    if (JSON.stringify(doc) !== savedSnapshot) { event.preventDefault(); event.returnValue = ''; }
  });
  let selected = null, mode = 'select', modeBeforePresentation = 'select', connectFrom = null, drag = null;
  let view = {x: 40, y: 40, scale: 1};
  const uid = () => `n${Date.now().toString(36)}${Math.random().toString(36).slice(2, 9)}`;
  const status = text => { $('status').textContent = text; };
  function ask(message, value) {
    return new Promise(resolve => {
      const dialog = document.createElement('dialog'); dialog.className = 'studio-dialog';
      const form = document.createElement('form'); form.method = 'dialog';
      const heading = document.createElement('h2'); heading.textContent = message;
      form.append(heading);
      let input;
      if (value !== undefined) {
        input = document.createElement('input'); input.value = value; input.setAttribute('aria-label', message);
        form.append(input);
      }
      const buttons = document.createElement('div'); buttons.className = 'dialog-actions';
      const cancel = document.createElement('button'); cancel.value = 'cancel'; cancel.textContent = 'Cancel';
      const accept = document.createElement('button'); accept.value = 'accept'; accept.textContent = 'Continue'; accept.className = 'primary';
      buttons.append(cancel, accept); form.append(buttons); dialog.append(form); document.querySelector('.studio').append(dialog);
      dialog.addEventListener('close', () => {
        const answer = dialog.returnValue === 'accept' ? (input ? input.value : true) : (input ? null : false);
        dialog.remove(); resolve(answer);
      }, {once:true});
      dialog.showModal(); if (input) { input.focus(); input.select(); }
    });
  }
  function element(tag, attrs = {}, text) {
    const el = document.createElementNS(svgNS, tag);
    for (const [key, value] of Object.entries(attrs)) el.setAttribute(key, value);
    if (text !== undefined) el.textContent = text;
    return el;
  }
  function validate(value) {
    if (!value || value.version !== 1 || typeof value.title !== 'string' || value.title.length > 200 ||
        !Array.isArray(value.nodes) || value.nodes.length > 300 || !Array.isArray(value.edges) || value.edges.length > 600)
      throw new Error('Invalid or unsupported diagram document.');
    if (value.purpose == null) value.purpose = 'architecture';
    if (!['architecture', 'azure-resource-plan'].includes(value.purpose))
      throw new Error('Unsupported map purpose.');
    if (value.referenceImage != null &&
        (!value.referenceImage || typeof value.referenceImage !== 'object' ||
         typeof value.referenceImage.data !== 'string' ||
         !/^data:image\/(png|jpeg);base64,[A-Za-z0-9+/=]+$/.test(value.referenceImage.data) ||
         value.referenceImage.data.length > 2800000 ||
         !Number.isInteger(value.referenceImage.width) || value.referenceImage.width < 1 || value.referenceImage.width > 8192 ||
         !Number.isInteger(value.referenceImage.height) || value.referenceImage.height < 1 || value.referenceImage.height > 8192 ||
         value.referenceImage.width * value.referenceImage.height > 16000000 ||
         !Number.isInteger(value.referenceImage.opacity) || value.referenceImage.opacity < 10 || value.referenceImage.opacity > 80))
      throw new Error('Invalid diagram reference image.');
    const ids = new Set();
    for (const n of value.nodes) {
      if (!n || typeof n.id !== 'string' || ids.has(n.id) || !/^[a-zA-Z0-9_-]{1,80}$/.test(n.id) ||
          typeof n.label !== 'string' || n.label.length > 160 || typeof n.kind !== 'string' ||
          ![n.x,n.y,n.w,n.h].every(Number.isFinite) || Math.abs(n.x) > 9000 || Math.abs(n.y) > 9000 ||
          n.w < 60 || n.w > 2000 || n.h < 40 || n.h > 2000 ||
          (n.image != null && (typeof n.image !== 'string' || !/^data:image\/(svg\+xml|png);base64,[A-Za-z0-9+/=]+$/.test(n.image))))
        throw new Error('Invalid shape in diagram.');
      ids.add(n.id);
    }
    const edgeIds = new Set();
    for (const e of value.edges) {
      if (!e || typeof e.id !== 'string' || edgeIds.has(e.id) || !ids.has(e.from) || !ids.has(e.to) || e.from === e.to ||
          typeof e.label !== 'string' || e.label.length > 160 || typeof e.dashed !== 'boolean')
        throw new Error('Invalid connection in diagram.');
      edgeIds.add(e.id);
    }
    return value;
  }
  function renderPalette() {
    const palette = $('palette'); palette.replaceChildren();
    const query = $('search').value.toLowerCase();
    Object.entries(categories).forEach(([category, items]) => {
      const matching = items.filter(item => `${category} ${item[0]}`.toLowerCase().includes(query));
      if (!matching.length) return;
      const section = document.createElement('details');
      section.className = 'stencil-category';
      section.open = Boolean(query);
      const heading = document.createElement('summary');
      const title = document.createElement('span');
      title.textContent = category;
      const count = document.createElement('span');
      count.className = 'stencil-count';
      count.textContent = String(matching.length);
      heading.append(title, count);
      section.append(heading);
      matching.forEach(([label, kind, icon]) => {
        const button = document.createElement('button'); button.className = 'stencil'; button.type = 'button';
        const symbol = document.createElement('span'); symbol.className = 'stencil-icon'; symbol.textContent = icon;
        const name = document.createElement('span'); name.textContent = label;
        button.append(symbol, name); button.addEventListener('click', () => addNode(label, kind)); section.append(button);
      });
      palette.append(section);
    });
  }
  function addNode(label, kind, image = null) {
    if (doc.nodes.length >= 300) return status('The diagram has reached its 300-shape limit.');
    const rect = $('viewport').getBoundingClientRect();
    const node = {id: uid(), label, kind, x: (rect.width / 2 - view.x) / view.scale - 80,
      y: (rect.height / 2 - view.y) / view.scale - 40, w: 170, h: 90};
    if (kind === 'boundary') { node.w = 320; node.h = 220; }
    if (image) node.image = image;
    doc.nodes.push(node); selected = {type:'node', id:node.id}; render(); status('Shape added. Drag it to move; edit dimensions in Inspector.');
  }
  function buildMasterChiefDiagram() {
    const nodes=[], edges=[];
    let nodeIndex=0, edgeIndex=0;
    function addBoundary(label,x,y,w,h) {
      const node={id:`mc-hub-boundary-${++nodeIndex}`,label,kind:'boundary',x,y,w,h};
      nodes.push(node);
      return node;
    }
    function addNode(label,kind,x,y,w,h) {
      const node={id:`mc-hub-node-${++nodeIndex}`,label,kind,x,y,w,h};
      nodes.push(node);
      return node;
    }
    function addSpoke(label,kind,x,y,labels) {
      addBoundary(label,x,y,500,280);
      return labels.map((text,index) =>
        addNode(text,kind,x+15+(index%2)*235,y+42+Math.floor(index/2)*58,215,54)
      );
    }
    function connect(from,to,label='',dashed=false) {
      edges.push({id:`mc-hub-edge-${++edgeIndex}`,from:from.id,to:to.id,label,dashed});
    }

    addBoundary('MasterChief Enterprise Architecture · hub and spokes',20,20,1760,1100);
    const planning=addSpoke('Plan & Govern','component',650,70,[
      'Dashboard / Menu','Project Landing Zone','Manager Portal','Work Item Management'
    ]);
    const integrations=addSpoke('Connected Systems','integration',40,70,[
      'Git / GitHub','Azure APIs','Local / Remote Hosts','Identity Provider / Okta',
      'Model Runtimes / Files','Extensions / Marketplace','Notifications / External APIs'
    ]);
    const runtime=addSpoke('Runtime & Execution','component',40,365,[
      'MasterChief Web Runtime','Workspace / Dev Host','Build / Test Workers','Local Services',
      'Containers / Kubernetes','Azure Services','External Cloud / Host','Monitoring / Operations'
    ]);
    const data=addSpoke('Data & Artifacts','data-store',40,660,[
      'Project Workspaces / Repos','Backlog / Epics / Stories','Pipeline Definitions / Runs',
      'Archetypes / IaC Packages','Secrets / Flags / Audit','Models / Memory / Training',
      'Logs / Tests / Deploy Results'
    ]);
    const design=addSpoke('Design & Architecture','component',1260,70,[
      'Archetype Studio','Archetype / IaC Engine','IaC / ARM tools','Feature / Blueprint Loader'
    ]);
    const delivery=addSpoke('Build & Release','component',1260,365,[
      'Web IDE / Code UI','Pipeline Studio','Pipeline / Deployment Runner',
      'Deployment Center','Modules / Add-ons / Scripts'
    ]);
    const operations=addSpoke('Operate & Improve','component',1260,660,[
      'Diagnostics / Site Map','Cloud / Service Ops','Monitoring / Operations',
      'Echo Chat / Train / Memory','Identity / Secrets / Operations','Teams / Okta / Marketplace'
    ]);

    addBoundary('MasterChief shared platform core',730,400,360,170);
    const hub=addNode('MasterChief Platform Hub','component',760,435,300,100);
    hub.id='mc-platform-hub';
    for (const spoke of [planning[1],integrations[0],runtime[0],data[0],design[0],delivery[1],operations[0]]) {
      connect(hub,spoke,'',true);
    }
    connect(planning[1],planning[2]);
    connect(planning[2],planning[3]);
    connect(design[0],design[1]);
    connect(design[1],design[2]);
    connect(delivery[0],delivery[1]);
    connect(delivery[1],delivery[2]);
    connect(delivery[2],delivery[3]);
    connect(operations[0],operations[1]);
    connect(operations[1],operations[2]);

    addBoundary('End-to-end project storyline',50,970,1700,135);
    const journeyLabels=['Discover / Plan','Architecture','Model Archetype','Implement','Build / Validate','Deploy / Release','Operate / Improve'];
    const journey=journeyLabels.map((label,index) =>
      addNode(label,'workflow',75+index*238,1012,220,60)
    );
    for(let index=0;index<journey.length-1;index++) connect(journey[index],journey[index+1]);
    return {version:1,title:'MasterChief Hub-and-Spoke Overview',purpose:'architecture',nodes,edges};
  }
  function buildMasterChiefCapabilityDiagram() {
    const nodes=[], edges=[];
    let nodeIndex=0, edgeIndex=0;
    function addBoundary(label,y,w=1500,h=112,x=50) {
      nodes.push({id:`mc-boundary-${++nodeIndex}`,label,kind:'boundary',x,y,w,h});
    }
    function addRow(label,y,labels,kind='component') {
      addBoundary(label,y);
      const width=labels.length>7?160:185;
      const gap=(1500-30-labels.length*width)/(labels.length-1);
      return labels.map((text,index) => {
        const node={id:`mc-node-${++nodeIndex}`,label:text,kind,x:65+index*(width+gap),y:y+23,w:width,h:84};
        nodes.push(node);
        return node;
      });
    }
    function connect(from,to,label='') {
      edges.push({id:`mc-edge-${++edgeIndex}`,from:from.id,to:to.id,label,dashed:false});
    }

    addBoundary('MasterChief Enterprise Architecture - current capability map',20,1560,900,20);
    const experience=addRow('Core product journey',55,[
      'Dashboard / Menu','Project Landing Zone','Manager Portal','Archetype Studio',
      'Pipeline Studio','Deployment Center','Diagnostics / Site Map'
    ]);
    const surfaces=addRow('Additional application capabilities',177,[
      'Web IDE / Code UI','Cloud / Service Ops','Echo Chat / Train / Memory','SCM / GitHub',
      'Modules / Add-ons / Scripts','IaC / ARM tools','Teams / Okta / Marketplace'
    ]);
    const platform=addRow('Platform services',299,[
      'Flask Modular Shell','Feature / Blueprint Loader','Workspace / Project Context',
      'Work Item Management','Pipeline / Deployment Runner','Archetype / IaC Engine',
      'Echo AI / RAG Services','Identity / Secrets / Operations'
    ]);
    const integrations=addRow('Connected systems and execution adapters',421,[
      'Git / GitHub','Azure APIs','Local / Remote Hosts','Identity Provider / Okta',
      'Model Runtimes / Files','Extensions / Marketplace','Notifications / External APIs'
    ],'integration');
    const artifacts=addRow('Project data, configuration, and delivery artifacts',543,[
      'Project Workspaces / Repos','Backlog / Epics / Stories','Pipeline Definitions / Runs',
      'Archetypes / IaC Packages','Secrets / Flags / Audit','Models / Memory / Training',
      'Logs / Tests / Deploy Results'
    ],'data-store');
    const runtime=addRow('Runtime and deployment targets',665,[
      'MasterChief Web Runtime','Workspace / Dev Host','Build / Test Workers',
      'Local Services','Containers / Kubernetes','Azure Services','External Cloud / Host',
      'Monitoring / Operations'
    ]);
    const journey=addRow('End-to-end project storyline',787,[
      'Discover / Plan','Architecture','Model Archetype','Implement',
      'Build / Validate','Deploy / Release','Operate / Improve'
    ],'workflow');

    connect(experience[0],platform[0]);
    connect(experience[1],platform[2]);
    connect(experience[2],platform[3]);
    connect(experience[3],platform[5]);
    connect(experience[4],platform[4]);
    connect(experience[5],platform[4]);
    connect(experience[6],platform[0]);
    connect(surfaces[0],platform[0]);
    connect(surfaces[1],platform[7]);
    connect(surfaces[2],platform[6]);
    connect(surfaces[3],platform[2]);
    connect(surfaces[4],platform[1]);
    connect(surfaces[5],platform[5]);
    connect(surfaces[6],platform[7]);
    connect(platform[1],integrations[5]);
    connect(platform[2],integrations[0]);
    connect(platform[3],integrations[0]);
    connect(platform[4],integrations[0]);
    connect(platform[4],integrations[1]);
    connect(platform[4],integrations[2]);
    connect(platform[5],integrations[1]);
    connect(platform[6],integrations[4]);
    connect(platform[7],integrations[3]);
    connect(platform[7],integrations[6]);
    connect(platform[2],artifacts[0]);
    connect(platform[3],artifacts[1]);
    connect(platform[4],artifacts[2]);
    connect(platform[5],artifacts[3]);
    connect(platform[6],artifacts[5]);
    connect(platform[7],artifacts[4]);
    connect(platform[7],artifacts[6]);
    connect(integrations[0],runtime[2]);
    connect(integrations[1],runtime[5]);
    connect(integrations[2],runtime[1]);
    connect(integrations[2],runtime[6]);
    connect(integrations[3],runtime[0]);
    connect(integrations[4],runtime[0]);
    connect(integrations[5],runtime[0]);
    connect(integrations[6],runtime[7]);
    for(let index=0;index<journey.length-1;index++) connect(journey[index],journey[index+1]);
    return {version:1,title:'MasterChief Detailed Capability Map',purpose:'architecture',nodes,edges};
  }
  function buildAzureResourcePlan() {
    const nodes = [
      {id:'rg-plan',label:'Resource group / ARM target',kind:'resource-group',x:40,y:40,w:280,h:90,
        iac:{name:'rg-architecture-plan',location:'eastus'}},
      {id:'vnet-plan',label:'Application virtual network',kind:'network',x:420,y:40,w:280,h:90,
        iac:{name:'vnet-architecture-plan',location:'eastus',resource_group:'rg-plan',address:'10.20.0.0/16'}},
      {id:'subnet-plan',label:'Application subnet',kind:'subnet',x:800,y:40,w:280,h:90,
        iac:{name:'snet-app',vnet:'vnet-plan',address:'10.20.1.0/24'}},
      {id:'plan-linux',label:'Linux App Service plan',kind:'app-service-plan',x:420,y:240,w:280,h:90,
        iac:{name:'asp-architecture-plan',location:'eastus',resource_group:'rg-plan',sku:'B1'}},
      {id:'web-app-plan',label:'Linux Web App',kind:'app-service',x:800,y:240,w:280,h:90,
        iac:{name:'web-architecture-plan',location:'eastus',resource_group:'rg-plan',plan:'plan-linux',runtime:'PYTHON|3.12'}},
      {id:'law-plan',label:'Log Analytics workspace',kind:'log-analytics',x:420,y:440,w:280,h:90,
        iac:{name:'law-architecture-plan',location:'eastus',resource_group:'rg-plan',retention_days:'30'}},
      {id:'appinsights-plan',label:'Application Insights',kind:'application-insights',x:800,y:440,w:280,h:90,
        iac:{name:'appi-architecture-plan',location:'eastus',resource_group:'rg-plan',workspace:'law-plan'}},
    ];
    const edges = [
      {id:'edge-vnet-subnet',from:'vnet-plan',to:'subnet-plan',label:'Contains',dashed:false},
      {id:'edge-plan-app',from:'plan-linux',to:'web-app-plan',label:'Hosts',dashed:false},
      {id:'edge-law-insights',from:'law-plan',to:'appinsights-plan',label:'Workspace',dashed:false},
    ];
    return {version:1,title:'Azure Resource Plan Starter',purpose:'azure-resource-plan',nodes,edges};
  }
  function render() {
    $('map-purpose').value = doc.purpose || 'architecture';
    $('scene').setAttribute('transform', `translate(${view.x} ${view.y}) scale(${view.scale})`);
    $('zoom-label').textContent = `${Math.round(view.scale * 100)}%`;
    const referenceLayer = $('reference-image');
    referenceLayer.replaceChildren();
    if (doc.referenceImage) {
      referenceLayer.append(element('image', {
        href: doc.referenceImage.data, x: 0, y: 0,
        width: doc.referenceImage.width, height: doc.referenceImage.height,
        opacity: doc.referenceImage.opacity / 100, preserveAspectRatio: 'xMinYMin meet',
        'pointer-events': 'none',
      }));
    }
    $('reference-opacity').disabled = !doc.referenceImage;
    $('reference-opacity').value = doc.referenceImage?.opacity || 35;
    $('clear-reference').disabled = !doc.referenceImage;
    const edgeLayer = $('edges'), nodeLayer = $('nodes'); edgeLayer.replaceChildren(); nodeLayer.replaceChildren();
    const nodes = new Map(doc.nodes.map(n => [n.id, n]));
    for (const e of doc.edges) {
      const a = nodes.get(e.from), b = nodes.get(e.to); if (!a || !b) continue;
      const x1 = a.x+a.w/2, y1 = a.y+a.h/2, x2 = b.x+b.w/2, y2 = b.y+b.h/2;
      const group = element('g', {class: `edge${selected?.type === 'edge' && selected.id === e.id ? ' selected' : ''}`});
      const attrs = {x1,y1,x2,y2};
      group.append(element('line', {...attrs, class:'edge-hit'}));
      group.append(element('line', {...attrs, class:'edge-line', stroke:'#527596', 'stroke-width':2, 'stroke-dasharray':e.dashed?'7 5':'none', 'marker-end':'url(#arrow)'}));
      if (e.label) group.append(element('text', {x:(x1+x2)/2, y:(y1+y2)/2-7, 'text-anchor':'middle', fill:'#344c68', 'font-size':12}, e.label));
      group.addEventListener('pointerdown', event => { event.stopPropagation(); selected={type:'edge',id:e.id}; render(); });
      edgeLayer.append(group);
    }
    // Boundaries are drawn behind other nodes so their interiors do not hide services.
    for (const n of [...doc.nodes].sort((a,b) => (a.kind === 'boundary' ? -1 : 0) - (b.kind === 'boundary' ? -1 : 0))) {
      const group = element('g', {class:`node${n.id === 'mc-platform-hub' ? ' platform-hub' : ''}${selected?.type === 'node' && selected.id === n.id ? ' selected' : ''}`, transform:`translate(${n.x} ${n.y})`});
      const style=shapeStyles[n.kind] || shapeStyles.default;
      group.append(element('rect', {class:'node-box', width:n.w, height:n.h, rx:n.kind === 'boundary'?12:10,
        fill:style.fill, 'fill-opacity':style.opacity, stroke:style.stroke, 'stroke-width':1.5,
        'stroke-dasharray':style.dash}));
      if (n.image) group.append(element('image', {href:n.image, x:12, y:10, width:48, height:48, preserveAspectRatio:'xMidYMid meet'}));
      const labelX = n.image ? 69 : 14;
      group.append(element('text', {x:labelX, y:n.image?30:28, fill:'#243c59', 'font-size':14, 'font-weight':600}, n.label));
      group.append(element('text', {x:labelX, y:n.image?48:48, fill:'#7890aa', 'font-size':10}, n.id === 'mc-platform-hub' ? 'PLATFORM HUB' : n.kind.toUpperCase()));
      group.addEventListener('pointerdown', event => startNode(event,n));
      nodeLayer.append(group);
    }
    updateInspector();
  }
  function updateInspector() {
    const n = selected?.type === 'node' && doc.nodes.find(item => item.id === selected.id);
    const e = selected?.type === 'edge' && doc.edges.find(item => item.id === selected.id);
    $('empty').hidden = Boolean(n || e); $('node-editor').hidden = !n; $('edge-editor').hidden = !e;
    if (n) { $('label').value=n.label; $('width').value=n.w; $('height').value=n.h; renderIacFields(n); }
    if (e) { $('edge-label').value=e.label; $('edge-dashed').checked=e.dashed; }
  }
  const iacFields = {
    'resource-group': [['name','Azure name'],['location','Region code']],
    network: [['name','Azure name'],['location','Region code'],['resource_group','Resource group','resource-group'],['address','Address CIDR']],
    subnet: [['name','Azure name'],['vnet','Parent VNet','network'],['address','Subnet CIDR'],['nsg','Network security group (optional)','nsg']],
    'app-service-plan': [['name','Azure name'],['location','Region code'],['resource_group','Resource group','resource-group'],['sku','Linux plan SKU','app-plan-sku']],
    'app-service': [['name','Azure name'],['location','Region code'],['resource_group','Resource group','resource-group'],['plan','App Service plan','app-service-plan'],['runtime','Linux runtime','app-runtime']],
    'api-management': [['name','Azure name'],['location','Region code'],['resource_group','Resource group','resource-group'],['sku','API Management SKU','api-sku'],['publisher_name','Publisher name'],['publisher_email','Publisher email']],
    'log-analytics': [['name','Azure name'],['location','Region code'],['resource_group','Resource group','resource-group'],['retention_days','Retention days','retention']],
    'application-insights': [['name','Azure name'],['location','Region code'],['resource_group','Resource group','resource-group'],['workspace','Log Analytics workspace','log-analytics']],
    peering: [['name','Peering name'],['source','Source VNet','network'],['target','Target VNet','network']],
    nsg: [['name','Azure name'],['location','Region code'],['resource_group','Resource group','resource-group']],
    'nsg-rule': [['name','Rule name'],['nsg','Network security group','nsg'],['priority','Priority (100–4096)'],['direction','Direction','direction'],['access','Access','access'],['protocol','Protocol','protocol'],['source_port','Source port or range'],['destination_port','Destination port or range'],['source_address','Source IP, CIDR or service tag'],['destination_address','Destination IP, CIDR or service tag']],
    'private-dns-zone': [['name','Storage private DNS zone','dns-zone'],['resource_group','Resource group','resource-group']],
    'private-dns-link': [['name','Link name'],['zone','Private DNS zone','private-dns-zone'],['vnet','Client VNet','network']],
    'private-endpoint': [['name','Endpoint name'],['location','Region code'],['resource_group','Resource group','resource-group'],['subnet','Endpoint subnet','subnet'],['storage','Storage account','storage'],['subresource','Storage subresource','subresource'],['zone','Matching private DNS zone','private-dns-zone']],
    storage: [['name','Azure name'],['location','Region code'],['resource_group','Resource group','resource-group'],['sku','Redundancy SKU','sku']]
  };
  function renderIacFields(n) {
    const root=$('iac-fields'); root.replaceChildren();
    const fields=iacFields[n.kind]; if(!fields) return;
    const title=document.createElement('h3'); title.textContent='IaC configuration'; root.append(title);
    for (const [key,label,ref] of fields) {
      const wrapper=document.createElement('label'); wrapper.textContent=label;
      const control=document.createElement(ref?'select':'input');
      control.setAttribute('aria-label',label);
      if (ref) {
        const blank=document.createElement('option'); blank.value=''; blank.textContent='Select…'; control.append(blank);
        const lists = {
          sku:['Standard_LRS','Standard_ZRS','Standard_GRS','Standard_RAGRS','Standard_GZRS','Standard_RAGZRS'],
          direction:['Inbound','Outbound'], access:['Allow','Deny'], protocol:['Tcp','Udp','Icmp','Esp','Ah','*'],
          subresource:['blob','file','queue','table','dfs'],
          'dns-zone':['blob','file','queue','table','dfs'].map(type=>`privatelink.${type}.core.windows.net`),
          'app-plan-sku':['B1','B2','S1','P1v3','P2v3'],
          'app-runtime':['PYTHON|3.12','NODE|22-lts','DOTNETCORE|8.0'],
          'api-sku':['Developer_1','Basic_1','Standard_1','Premium_1','Consumption_0'],
          retention:['30','90','180','365']
        };
        const options=lists[ref] ? lists[ref].map(value=>({id:value,label:value})) : doc.nodes.filter(item=>item.kind===ref);
        for(const item of options) { const opt=document.createElement('option'); opt.value=item.id; opt.textContent=item.label; control.append(opt); }
      } else {
        control.placeholder=key==='location'?'eastus':key==='address'?'10.0.0.0/16':'Required';
      }
      control.value=n.iac?.[key] || '';
      control.addEventListener('change',()=> { n.iac=n.iac || {}; n.iac[key]=control.value.trim(); });
      wrapper.append(control); root.append(wrapper);
    }
  }
  function startNode(event, n) {
    if (mode === 'pan') return;
    event.stopPropagation();
    if (mode === 'connect') {
      if (!connectFrom) { connectFrom=n.id; status(`Selected ${n.label}. Click another shape to connect.`); }
      else if (connectFrom !== n.id) {
        if (doc.edges.length >= 600) return status('The diagram has reached its 600-connection limit.');
        doc.edges.push({id:uid(), from:connectFrom, to:n.id, label:'', dashed:false});
        connectFrom=null; status('Connection added. Select the line to edit its label or style.'); render();
      } else status('Choose a different destination shape.');
      return;
    }
    selected={type:'node',id:n.id}; drag={type:'node',id:n.id, x:event.clientX, y:event.clientY, ox:n.x, oy:n.y};
    $('board').setPointerCapture(event.pointerId); render();
  }
  $('board').addEventListener('pointerdown', e => {
    if (mode === 'pan') { drag={type:'pan',x:e.clientX,y:e.clientY,ox:view.x,oy:view.y}; $('board').setPointerCapture(e.pointerId); }
    else { selected=null; connectFrom=null; render(); }
  });
  $('board').addEventListener('pointermove', e => {
    if (!drag) return;
    if (drag.type === 'pan') { view.x=drag.ox+e.clientX-drag.x; view.y=drag.oy+e.clientY-drag.y; }
    else {
      const n=doc.nodes.find(item => item.id === drag.id);
      if (n) { n.x=Math.max(-9000,Math.min(9000,drag.ox+(e.clientX-drag.x)/view.scale)); n.y=Math.max(-9000,Math.min(9000,drag.oy+(e.clientY-drag.y)/view.scale)); }
    }
    render();
  });
  $('board').addEventListener('pointerup', () => { drag=null; });
  $('board').addEventListener('pointercancel', () => { drag=null; });
  function zoom(factor, x, y) {
    const scale=Math.max(.2,Math.min(3,view.scale*factor));
    view.x=x-(x-view.x)*scale/view.scale; view.y=y-(y-view.y)*scale/view.scale; view.scale=scale; render();
  }
  function fitToDiagram() {
    const bounds = doc.nodes.map(node => ({x:node.x,y:node.y,w:node.w,h:node.h}));
    if (doc.referenceImage) bounds.push({x:0,y:0,w:doc.referenceImage.width,h:doc.referenceImage.height});
    if (!bounds.length) { view={x:40,y:40,scale:1}; render(); return; }
    const viewport=$('viewport'), padding=48;
    const minX=Math.min(...bounds.map(item=>item.x));
    const minY=Math.min(...bounds.map(item=>item.y));
    const maxX=Math.max(...bounds.map(item=>item.x+item.w));
    const maxY=Math.max(...bounds.map(item=>item.y+item.h));
    const width=Math.max(1,maxX-minX), height=Math.max(1,maxY-minY);
    const scale=Math.max(.2,Math.min(3,(viewport.clientWidth-padding*2)/width,(viewport.clientHeight-padding*2)/height));
    view={scale,x:(viewport.clientWidth-width*scale)/2-minX*scale,y:(viewport.clientHeight-height*scale)/2-minY*scale};
    render();
  }
  $('viewport').addEventListener('wheel', e => { e.preventDefault(); const r=$('viewport').getBoundingClientRect(); zoom(e.deltaY<0?1.1:1/1.1,e.clientX-r.left,e.clientY-r.top); }, {passive:false});
  for (const name of ['select','connect','pan']) $(name).addEventListener('click', () => {
    mode=name; connectFrom=null;
    for (const item of ['select','connect','pan']) $(item).classList.toggle('active',item===name);
    status(name==='connect'?'Click a source shape, then a destination.':name==='pan'?'Drag the canvas to pan.':'Select and drag shapes.');
  });
  function togglePresentation() {
    const root=document.querySelector('.studio'), entering=!root.classList.contains('presentation-mode');
    if(entering){modeBeforePresentation=mode;root.classList.add('presentation-mode');mode='pan';}
    else{root.classList.remove('presentation-mode');mode=modeBeforePresentation;}
    $('presentation').textContent=entering?'Exit presentation':'Presentation view';
    for(const item of ['select','connect','pan']) $(item).classList.toggle('active',item===mode);
    status(entering?'Presentation view: drag to pan; press Escape to return to editing.':'Editing view restored.');
    requestAnimationFrame(fitToDiagram);
  }
  $('presentation').onclick=togglePresentation;
  document.addEventListener('keydown',event=>{
    if(event.key==='Escape'&&document.querySelector('.studio').classList.contains('presentation-mode')) togglePresentation();
  });
  $('zoom-in').onclick=() => zoom(1.2,$('viewport').clientWidth/2,$('viewport').clientHeight/2);
  $('zoom-out').onclick=() => zoom(1/1.2,$('viewport').clientWidth/2,$('viewport').clientHeight/2);
  $('fit').onclick=fitToDiagram;
  function currentNode() { return doc.nodes.find(n => n.id===selected?.id); }
  function currentEdge() { return doc.edges.find(e => e.id===selected?.id); }
  $('label').oninput=e => { const n=currentNode(); if(n) { n.label=e.target.value; render(); $('label').focus(); } };
  for (const [input,key,min] of [['width','w',60],['height','h',40]]) $(input).onchange=e => {
    const n=currentNode(), value=Number(e.target.value);
    if (n && Number.isFinite(value) && value>=min && value<=2000) n[key]=value;
    else status(`Enter a value between ${min} and 2000.`);
    render();
  };
  $('edge-label').onchange=e => { const edge=currentEdge(); if(edge) edge.label=e.target.value; render(); };
  $('edge-dashed').onchange=e => { const edge=currentEdge(); if(edge) edge.dashed=e.target.checked; render(); };
  $('delete').onclick=async () => { const n=currentNode(); if(!n || !await ask('Delete this shape and its connections?')) return; doc.nodes=doc.nodes.filter(x=>x.id!==n.id); doc.edges=doc.edges.filter(e=>e.from!==n.id&&e.to!==n.id); selected=null; render(); };
  $('delete-edge').onclick=async () => { const e=currentEdge(); if(!e || !await ask('Delete this connection?')) return; doc.edges=doc.edges.filter(x=>x.id!==e.id); selected=null; render(); };
  $('search').oninput=renderPalette;
  async function loadMasterChiefTemplate(builder,prompt,message) {
    if ((doc.nodes.length || doc.edges.length || doc.referenceImage) && !await ask(prompt)) return;
    doc=builder();
    selected=null; connectFrom=null;
    if(!document.querySelector('.studio').classList.contains('presentation-mode')) togglePresentation();
    fitToDiagram();
    status(`${message} Press Escape or Exit presentation to edit, save, or export it.`);
  }
  $('masterchief-template').onclick=() => loadMasterChiefTemplate(
    buildMasterChiefDiagram,
    'Replace the current diagram with the MasterChief hub-and-spoke overview?',
    'MasterChief hub-and-spoke overview loaded.'
  );
  $('masterchief-capability-template').onclick=() => loadMasterChiefTemplate(
    buildMasterChiefCapabilityDiagram,
    'Replace the current diagram with the detailed MasterChief capability map?',
    'Detailed MasterChief capability map loaded.'
  );
  $('template').onclick=async () => {
    if ((doc.nodes.length || doc.edges.length || doc.referenceImage) && !await ask('Replace the current diagram with the hub-and-spoke template?')) return;
    const hub={id:uid(),label:'Hub virtual network',kind:'network',x:80,y:200,w:240,h:120};
    const one={id:uid(),label:'Application spoke',kind:'network',x:500,y:80,w:240,h:120};
    const two={id:uid(),label:'Data spoke',kind:'network',x:500,y:320,w:240,h:120};
    doc={version:1,title:'Hub and spoke',purpose:'architecture',nodes:[hub,one,two],edges:[one,two].map(n=>({id:uid(),from:hub.id,to:n.id,label:'VNet peering',dashed:true}))};
    selected=null; fitToDiagram(); status('Hub-and-spoke starter loaded. Customize the shapes and connections.');
  };
  $('azure-plan-template').onclick=async () => {
    if ((doc.nodes.length || doc.edges.length || doc.referenceImage) && !await ask('Replace the current diagram with the Azure resource plan starter?')) return;
    doc=buildAzureResourcePlan(); selected=null; connectFrom=null; fitToDiagram();
    status('Azure resource plan starter loaded. Review names, region, resource group and SKU before export.');
  };
  $('map-purpose').onchange=e => {
    doc.purpose=e.target.value;
    status(doc.purpose==='azure-resource-plan'
      ? 'Azure resource plan selected. Only explicitly configured supported Azure resources are exportable.'
      : 'Architecture map selected. IaC export is disabled until Azure resource plan is explicitly selected.');
  };
  $('download').onclick=() => {
    const blob=new Blob([JSON.stringify(doc,null,2)],{type:'application/json'}), url=URL.createObjectURL(blob);
    const a=document.createElement('a'),filename=(doc.title||'architecture').replace(/[^A-Za-z0-9_-]+/g,'-').replace(/^-|-$/g,'')||'architecture';
    a.href=url;a.download=`${filename}.json`;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
  };
  $('download-svg').onclick=() => {
    const bounds=doc.nodes.map(node=>({x:node.x,y:node.y,w:node.w,h:node.h}));
    if(doc.referenceImage)bounds.push({x:0,y:0,w:doc.referenceImage.width,h:doc.referenceImage.height});
    if(!bounds.length) return status('Add or load a diagram before exporting SVG.');
    const minX=Math.min(...bounds.map(item=>item.x)), minY=Math.min(...bounds.map(item=>item.y));
    const maxX=Math.max(...bounds.map(item=>item.x+item.w)), maxY=Math.max(...bounds.map(item=>item.y+item.h));
    const margin=40, width=Math.ceil(maxX-minX+margin*2), height=Math.ceil(maxY-minY+margin*2);
    const svg=element('svg',{xmlns:svgNS,width,height,viewBox:`${minX-margin} ${minY-margin} ${width} ${height}`,role:'img'});
    const title=element('title',{},doc.title);
    const defs=element('defs');
    const marker=element('marker',{id:'export-arrow',markerWidth:10,markerHeight:8,refX:9,refY:4,orient:'auto'});
    marker.append(element('path',{d:'M0 0 L10 4 L0 8 Z',fill:'#527596'}));
    defs.append(marker);svg.append(title,defs);
    svg.append(element('rect',{x:minX-margin,y:minY-margin,width,height,fill:'#ffffff'}));
    if(doc.referenceImage)svg.append(element('image',{href:doc.referenceImage.data,x:0,y:0,
      width:doc.referenceImage.width,height:doc.referenceImage.height,opacity:doc.referenceImage.opacity/100,
      preserveAspectRatio:'xMinYMin meet'}));
    const byId=new Map(doc.nodes.map(node=>[node.id,node]));
    for(const edge of doc.edges){
      const from=byId.get(edge.from),to=byId.get(edge.to);if(!from||!to)continue;
      const x1=from.x+from.w/2,y1=from.y+from.h/2,x2=to.x+to.w/2,y2=to.y+to.h/2;
      svg.append(element('line',{x1,y1,x2,y2,stroke:'#527596','stroke-width':2,
        'stroke-dasharray':edge.dashed?'7 5':'none','marker-end':'url(#export-arrow)'}));
      if(edge.label)svg.append(element('text',{x:(x1+x2)/2,y:(y1+y2)/2-7,'text-anchor':'middle',fill:'#344c68','font-size':12},edge.label));
    }
    const ordered=[...doc.nodes].sort((a,b)=>(a.kind==='boundary'?-1:0)-(b.kind==='boundary'?-1:0));
    for(const node of ordered){
      const style=shapeStyles[node.kind]||shapeStyles.default;
      const group=element('g',{transform:`translate(${node.x} ${node.y})`});
      group.append(element('rect',{width:node.w,height:node.h,rx:node.kind==='boundary'?12:10,
        fill:style.fill,'fill-opacity':style.opacity,stroke:style.stroke,'stroke-width':1.5,'stroke-dasharray':style.dash}));
      if(node.image)group.append(element('image',{href:node.image,x:12,y:10,width:48,height:48,preserveAspectRatio:'xMidYMid meet'}));
      const labelX=node.image?69:14;
      group.append(element('text',{x:labelX,y:node.image?30:28,fill:'#243c59','font-size':14,'font-weight':600},node.label));
      group.append(element('text',{x:labelX,y:48,fill:'#7890aa','font-size':10},node.kind.toUpperCase()));
      svg.append(group);
    }
    const blob=new Blob([new XMLSerializer().serializeToString(svg)],{type:'image/svg+xml'});
    const url=URL.createObjectURL(blob),anchor=document.createElement('a');
    const filename=(doc.title||'architecture').replace(/[^A-Za-z0-9_-]+/g,'-').replace(/^-|-$/g,'')||'architecture';
    anchor.href=url;anchor.download=`${filename}.svg`;anchor.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
    status('Scalable SVG downloaded. Open it in Visio for a presentation-ready vector diagram; save JSON to keep editing in Studio.');
  };
  $('open').onchange=async e => {
    const file=e.target.files[0]; if(!file) return;
    try { if(file.size>4*1024*1024) throw Error('File exceeds the 4 MB limit.'); const parsed=validate(JSON.parse(await file.text()));
      if ((doc.nodes.length || doc.edges.length || doc.referenceImage) && !await ask('Replace the current diagram?')) return;
    doc=parsed; savedSnapshot=JSON.stringify(doc); selected=null; fitToDiagram(); status('Diagram opened from your computer.');
    } catch(err) { status(`Open failed: ${err.message}`); } finally { e.target.value=''; }
  };
  $('icon-file').onchange=e => {
    const file=e.target.files[0]; if(!file) return;
    if(file.size>500000 || !/\.(svg|png)$/i.test(file.name)) { status('Choose an SVG or PNG smaller than 500 KB.'); e.target.value=''; return; }
    const reader=new FileReader(); reader.onerror=()=>status('Could not read the selected icon.');
    reader.onload=()=> { const data=String(reader.result).replace(/^data:[^;]+;/, `data:image/${/\.svg$/i.test(file.name)?'svg+xml':'png'};`);
      addNode(file.name.replace(/\.(svg|png)$/i,''),'imported',data); };
    reader.readAsDataURL(file); e.target.value='';
  };
  $('reference-file').onchange=e => {
    const file=e.target.files[0]; if(!file) return;
    if(file.size>2*1024*1024 || !['image/png','image/jpeg'].includes(file.type)) {
      status('Choose a PNG or JPEG diagram image smaller than 2 MB.'); e.target.value=''; return;
    }
    const reader=new FileReader();
    reader.onerror=()=>status('Could not read the selected reference image.');
    reader.onload=()=>{
      const image=new Image();
      image.onerror=()=>status('The selected file is not a readable PNG or JPEG image.');
      image.onload=()=>{
        if(image.naturalWidth<1||image.naturalHeight<1||image.naturalWidth>8192||image.naturalHeight>8192||
           image.naturalWidth*image.naturalHeight>16000000) {
          status('The image dimensions exceed the 16-megapixel tracing limit.'); return;
        }
        doc.referenceImage={data:String(reader.result),width:image.naturalWidth,height:image.naturalHeight,
          opacity:Number($('reference-opacity').value)};
        selected=null; fitToDiagram(); status('Reference image added. It is a tracing aid only; no resources were inferred.');
      };
      image.src=String(reader.result);
    };
    reader.readAsDataURL(file); e.target.value='';
  };
  $('reference-opacity').oninput=e=>{
    if(doc.referenceImage){doc.referenceImage.opacity=Number(e.target.value);render();}
  };
  $('clear-reference').onclick=()=>{
    if(doc.referenceImage){delete doc.referenceImage;fitToDiagram();status('Reference image removed.');}
  };
  async function api(url, options) {
    const response=await fetch(url,options), body=await response.json();
    if(!response.ok || !body.ok) throw Error(body.error || 'Request failed.'); return body;
  }
  async function checkIac() {
    $('iac-download').disabled=true;
    if(doc.purpose!=='azure-resource-plan'){
      $('iac-report').textContent='This is an architecture map. Select “Azure resource plan” as the map purpose before reviewing infrastructure output.';
      return;
    }
    if(!doc.nodes.some(node=>Object.prototype.hasOwnProperty.call(iacFields,node.kind))){
      $('iac-report').textContent='Add and configure supported Azure resource stencils before requesting an infrastructure export.';
      return;
    }
    $('iac-report').textContent='Checking diagram...';
    try {
      const result=await api('/ext/archetype_studio/api/iac/preview', {
        method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({diagram:doc,mode:$('iac-mode').value,target:$('iac-target').value})
      });
      const report=result.report;
      const target=$('iac-target').value;
      if(target==='arm'&&!report.arm_template){
        $('iac-report').textContent='The running server does not have the ARM exporter loaded yet. Restart MasterChief, then reopen this review.';
        return;
      }
      const details=report.resources.map(item=>`${item.label} (${item.type})\n${JSON.stringify(item.configuration,null,2)}`).join('\n\n') || 'No supported resources ready.';
      const problems=report.issues.map(item=>`${item.label || 'Diagram'}: ${item.messages.join(' ')}`).join('\n') || 'None';
      const output=target==='arm'?report.arm_template.template:report.terraform;
      $('iac-report').textContent=`${target.toUpperCase()} EXPORT ${report.can_export?'AVAILABLE':'BLOCKED'}\n\nCONFIGURATION\n${details}\n\nOMISSIONS / BLOCKERS\n${problems}\n\nIMPORTANT\n${report.warnings.join('\n')}\n\nGENERATED ${target==='arm'?'ARM TEMPLATE':'TERRAFORM JSON'}\n${output?JSON.stringify(output,null,2):'Output is unavailable until ARM scope and resource checks pass.'}`;
      $('iac-download').disabled=!report.can_export;
    } catch(err) { $('iac-report').textContent=`Validation failed: ${err.message}`; }
  }
  $('iac-preview').onclick=() => { $('iac-dialog').showModal(); checkIac(); };
  $('iac-check').onclick=checkIac;
  $('iac-mode').onchange=checkIac;
  $('iac-target').onchange=checkIac;
  $('iac-close').onclick=()=>$('iac-dialog').close();
  $('iac-download').onclick=async () => {
    try {
      $('iac-download').disabled=true;
      const response=await fetch('/ext/archetype_studio/api/iac/export', {
        method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({diagram:doc,mode:$('iac-mode').value,target:$('iac-target').value})
      });
      if(!response.ok) { const data=await response.json(); throw Error(data.error||'Export failed.'); }
      const url=URL.createObjectURL(await response.blob()), a=document.createElement('a');
      a.href=url; a.download=`archetype-${$('iac-mode').value}-${$('iac-target').value}.zip`; a.click(); setTimeout(()=>URL.revokeObjectURL(url),1000);
      status('IaC package downloaded. Review its report and plan before deployment.');
      $('iac-download').disabled=false;
    } catch(err) { $('iac-report').textContent=`Export failed: ${err.message}`; $('iac-download').disabled=false; }
  };
  $('save').onclick=async () => {
    const name=await ask('Server diagram name (letters, numbers, spaces, hyphens, underscores)',doc.title);
    if(name===null) return;
    if(!/^[A-Za-z0-9][A-Za-z0-9 _-]{0,79}$/.test(name)) return status('Invalid diagram name.');
    try {
      const payload={...doc,title:name}, body=JSON.stringify(payload);
      if(new Blob([body]).size>4*1024*1024) throw Error('Diagram exceeds the 4 MB limit.');
      const endpoint=`/ext/archetype_studio/api/diagrams/${encodeURIComponent(name)}`;
      const options={method:'PUT',headers:{'Content-Type':'application/json'},body};
      let response=await fetch(endpoint,options);
      if(response.status===409 && await ask('A diagram with this name exists. Replace it?')) response=await fetch(endpoint+'?overwrite=1',options);
      const result=await response.json(); if(!response.ok) throw Error(result.error||'Save failed.');
      doc.title=name; savedSnapshot=JSON.stringify(doc); status(`Saved "${name}" on the server.`);
    } catch(err) { status(`Save failed: ${err.message}`); }
  };
  $('load').onclick=async () => {
    try { const result=await api('/ext/archetype_studio/api/diagrams');
      if(!result.diagrams.length) return status('No server diagrams have been saved.');
      const name=await ask(`Available diagrams: ${result.diagrams.join(', ')}. Enter a name to open:`,result.diagrams[0]);
      if(name===null) return;
      const response=await api(`/ext/archetype_studio/api/diagrams/${encodeURIComponent(name)}`);
      const parsed=validate(response.diagram);
      if ((doc.nodes.length || doc.edges.length || doc.referenceImage) && !await ask('Replace the current diagram?')) return;
      doc=parsed; savedSnapshot=JSON.stringify(doc); selected=null; fitToDiagram(); status(`Opened "${name}" from the server.`);
    } catch(err) { status(`Open failed: ${err.message}`); }
  };
  renderPalette(); render();

  // Auto-load diagram if specified via URL or sessionStorage
  const urlParam = new URLSearchParams(window.location.search).get('diagram');
  const pendingDiagramStr = sessionStorage.getItem('archetype_studio_pending_diagram');
  if (pendingDiagramStr) {
    try {
      const parsed = validate(JSON.parse(pendingDiagramStr));
      doc = parsed;
      savedSnapshot = JSON.stringify(doc);
      selected = null;
      fitToDiagram();
      status(`Loaded "${doc.title}" architecture from Azure Studio.`);
    } catch (e) {
      console.warn('Pending diagram load error:', e);
    }
  } else if (urlParam) {
    (async () => {
      try {
        const response = await api(`/ext/archetype_studio/api/diagrams/${encodeURIComponent(urlParam)}`);
        const parsed = validate(response.diagram);
        doc = parsed;
        savedSnapshot = JSON.stringify(doc);
        selected = null;
        fitToDiagram();
        status(`Opened "${urlParam}" from the server.`);
      } catch (e) {
        status(`Could not auto-load "${urlParam}": ${e.message}`);
      }
    })();
  }
})();
