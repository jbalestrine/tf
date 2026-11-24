(function () {
  'use strict';

  const workspaceId = new URLSearchParams(window.location.search).get('workspace_id');
  const container = document.getElementById('project-workspace-context');
  if (!workspaceId || !container) return;

  const style = document.createElement('style');
  style.textContent = [
    '.mc-project-context{display:flex;align-items:center;justify-content:space-between;gap:12px;',
    'margin:10px 0;padding:10px 14px;border:1px solid #38bdf866;border-radius:9px;',
    'background:#0c3850;color:#d7f3ff;font:13px/1.45 Segoe UI,system-ui,sans-serif}',
    '.mc-project-context[hidden]{display:none}',
    '.mc-project-context-copy{min-width:0}',
    '.mc-project-context-copy strong{display:block;color:#fff}',
    '.mc-project-context-copy span{display:block;overflow-wrap:anywhere;opacity:.85}',
    '.mc-project-context a{flex:0 0 auto;color:#fff;font-weight:650;text-decoration:underline}',
    '.mc-project-context.error{border-color:#fb718566;background:#431d2a;color:#ffe4e9}',
    '@media(max-width:600px){.mc-project-context{align-items:flex-start;flex-direction:column}}',
  ].join('');
  document.head.appendChild(style);

  function showError(message) {
    container.hidden = false;
    container.className = 'mc-project-context error';
    const text = document.createElement('span');
    text.textContent = 'Workspace context unavailable: ' + message;
    container.replaceChildren(text);
  }

  fetch('/api/project-workspaces/' + encodeURIComponent(workspaceId))
    .then(async function (response) {
      let payload;
      try {
        payload = await response.json();
      } catch (error) {
        throw new Error('The server returned an unreadable response.');
      }
      if (!response.ok) throw new Error(payload.error || 'Request failed.');
      return payload.project;
    })
    .then(function (project) {
      if (!project) throw new Error('Project was not found.');
      container.hidden = false;
      container.className = 'mc-project-context';

      const copy = document.createElement('div');
      copy.className = 'mc-project-context-copy';
      const heading = document.createElement('strong');
      heading.textContent = 'Project workspace: ' + project.name;
      const details = document.createElement('span');
      details.textContent = [
        project.repo_path || 'Repository not set',
        project.framework,
        project.target,
      ].join(' · ');
      copy.append(heading, details);

      const link = document.createElement('a');
      link.href = '/project-workspace?workspace_id=' + encodeURIComponent(project.id);
      link.textContent = 'Return to Project Landing Zone';
      container.replaceChildren(copy, link);
    })
    .catch(function (error) {
      showError(error.message);
    });
})();
