import RFB from '@novnc/novnc';

const screen = document.getElementById('mc-ubuntu-screen');
const status = document.getElementById('mc-ubuntu-status');
const connect = document.getElementById('mc-ubuntu-connect');
const disconnect = document.getElementById('mc-ubuntu-disconnect');
const start = document.getElementById('mc-ubuntu-start');
const viewer = document.getElementById('mc-ubuntu-viewer');
const fullscreen = document.getElementById('mc-ubuntu-fullscreen');
const source = document.getElementById('mc-ubuntu-source');
const switchSource = document.getElementById('mc-ubuntu-switch');
const sourceStatus = document.getElementById('mc-ubuntu-source-status');
const customForm = document.getElementById('mc-ubuntu-custom-form');
const customConnect = document.getElementById('mc-ubuntu-custom-connect');
const customUsername = document.getElementById('mc-ubuntu-custom-username');
const customPassword = document.getElementById('mc-ubuntu-custom-password');
const credentialsDialog = document.getElementById('mc-ubuntu-credentials');
const usernameInput = document.getElementById('mc-ubuntu-username');
const passwordInput = document.getElementById('mc-ubuntu-password');
const targetInput = document.getElementById('mc-ubuntu-target');
let desktop = null;
let requestedDisconnect = false;
let activeConnectionLabel = 'Ubuntu desktop';

function updateFullscreenButton() {
    const active = document.fullscreenElement === viewer;
    fullscreen.textContent = active ? 'Exit full screen' : 'Full screen';
    fullscreen.setAttribute('aria-pressed', String(active));
}

if (!document.fullscreenEnabled || !viewer.requestFullscreen) {
    fullscreen.disabled = true;
    fullscreen.title = 'Full screen is unavailable in this browser or page.';
}
document.addEventListener('fullscreenchange', updateFullscreenButton);
fullscreen.addEventListener('click', async () => {
    try {
        if (document.fullscreenElement === viewer) {
            await document.exitFullscreen();
        } else {
            await viewer.requestFullscreen();
        }
    } catch (error) {
        status.textContent = `Unable to change full screen: ${error.message}`;
    }
});

async function requestJson(url, options) {
    const response = await fetch(url, options);
    const result = await response.json();
    if (!response.ok || !result.ok) throw new Error(result.error || `Request failed (${response.status}).`);
    return result;
}

async function refreshStatus() {
    try {
        const result = await requestJson('/api/ubuntu-desktop/status');
        if (result.state === 'running' && !desktop) {
            connect.click();
        } else if (!desktop) {
            status.textContent = `Ubuntu VM: ${result.state}. Select Start Ubuntu.`;
        }
    } catch (error) {
        status.textContent = error.message;
    }
}

async function refreshSource() {
    try {
        const result = await requestJson('/api/ubuntu-desktop/source');
        if (result.source === 'pypi' || result.source === 'github') source.value = result.source;
        const commit = result.github_commit ? ` GitHub commit: ${result.github_commit.slice(0, 12)}.` : '';
        sourceStatus.textContent = `Current Ubuntu app source: ${result.source}.${commit}`;
    } catch (error) {
        sourceStatus.textContent = error.message;
    }
}

switchSource.addEventListener('click', async () => {
    const selected = source.value;
    const name = selected === 'github' ? 'GitHub Masterchief4' : 'PyPI';
    if (!window.confirm(`Switch the Ubuntu app to ${name}? The app will restart. Its app data directory is separate, but the Ubuntu user and external resources are shared.`)) return;
    switchSource.disabled = true;
    sourceStatus.textContent = `Switching to ${name}...`;
    try {
        const result = await requestJson('/api/ubuntu-desktop/source', {
            method: 'POST', headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({source: selected, confirm: true}),
        });
        sourceStatus.textContent = result.message;
        await refreshSource();
    } catch (error) {
        sourceStatus.textContent = error.message;
    } finally {
        switchSource.disabled = false;
    }
});

start.addEventListener('click', async () => {
    start.disabled = true;
    try {
        const result = await requestJson('/api/ubuntu-desktop/start', {method: 'POST'});
        status.textContent = result.message;
    } catch (error) {
        status.textContent = error.message;
    } finally {
        start.disabled = false;
    }
});

connect.addEventListener('click', () => {
    connectToDesktop(`${location.protocol === 'https:' ? 'wss:' : 'ws:'}//${location.host}/api/ubuntu-desktop/socket`, 'Ubuntu desktop');
});

customForm.addEventListener('submit', event => {
    event.preventDefault();
    if (desktop || !customForm.reportValidity()) return;
    const formData = new FormData(customForm);
    const query = new URLSearchParams({
        host: formData.get('host').trim(),
        port: formData.get('port'),
    });
    const credentials = {};
    const username = formData.get('username').trim();
    const password = formData.get('password');
    if (username) credentials.username = username;
    if (password) credentials.password = password;
    const protocol = location.protocol === 'https:' ? 'wss:' : 'ws:';
    const label = `${query.get('host')}:${query.get('port')}`;
    connectToDesktop(`${protocol}//${location.host}/api/ubuntu-desktop/custom-socket?${query}`, label, credentials);
    customUsername.value = '';
    customPassword.value = '';
});

function requestCredentials(types, initialCredentials) {
    const fields = [
        ['username', usernameInput],
        ['password', passwordInput],
        ['target', targetInput],
    ];
    for (const [name, input] of fields) {
        const visible = types.includes(name);
        input.hidden = !visible;
        input.required = visible;
        document.getElementById(`mc-ubuntu-${name}-label`).hidden = !visible;
        input.value = initialCredentials[name] || '';
    }
    credentialsDialog.returnValue = 'cancel';
    return new Promise(resolve => {
        credentialsDialog.addEventListener('close', () => {
            const credentials = credentialsDialog.returnValue === 'connect'
                ? {username: usernameInput.value, password: passwordInput.value, target: targetInput.value}
                : null;
            usernameInput.value = '';
            passwordInput.value = '';
            targetInput.value = '';
            resolve(credentials);
        }, {once: true});
        credentialsDialog.showModal();
    });
}

function connectToDesktop(socketUrl, label, credentials = {}) {
    if (desktop) return;
    requestedDisconnect = false;
    let fallbackCredentials = {...credentials};
    activeConnectionLabel = label;
    status.textContent = `Connecting to ${label}...`;
    connect.disabled = true;
    customConnect.disabled = true;
    disconnect.disabled = false;
    desktop = new RFB(screen, socketUrl, {credentials: fallbackCredentials});
    desktop.scaleViewport = true;
    desktop.resizeSession = true;
    desktop.addEventListener('connect', () => {
        status.textContent = `Connected to ${activeConnectionLabel}. Click inside the desktop to use it.`;
    });
    desktop.addEventListener('credentialsrequired', async event => {
        const requestedCredentials = await requestCredentials(event.detail.types, fallbackCredentials);
        if (requestedCredentials && desktop) {
            fallbackCredentials = requestedCredentials;
            desktop.sendCredentials(requestedCredentials);
        } else if (desktop) {
            requestedDisconnect = true;
            desktop.disconnect();
        }
    });
    desktop.addEventListener('disconnect', () => {
        desktop = null;
        connect.disabled = false;
        customConnect.disabled = false;
        disconnect.disabled = true;
        status.textContent = requestedDisconnect
            ? `Disconnected from ${activeConnectionLabel}.`
            : `Connection to ${activeConnectionLabel} failed or ended. Check that the VNC server is reachable, then try again.`;
    });
    desktop.addEventListener('securityfailure', event => {
        status.textContent = `VNC security error: ${event.detail.reason || 'connection rejected'}`;
    });
}

disconnect.addEventListener('click', () => {
    if (desktop) {
        requestedDisconnect = true;
        desktop.disconnect();
    }
});

refreshStatus();
refreshSource();
