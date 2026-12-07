/* Explicit, same-origin editor context handoff; never executes or saves code. */
window.MasterChiefEchoDevelopment = {
    createPanel(title) {
        if (document.getElementById('echo-development-workspace')) {
            throw new Error('Close the existing development workspace first.');
        }
        const overlay = document.createElement('div');
        overlay.id = 'echo-development-workspace';
        overlay.setAttribute('role', 'dialog');
        overlay.setAttribute('aria-label', title);
        overlay.style.cssText = 'position:fixed;inset:20px;z-index:10000;background:#1a1a2e;display:flex;flex-direction:column;border:1px solid #9370db;';
        const close = document.createElement('button');
        close.type = 'button';
        close.textContent = 'Close and return to editor';
        const previousFocus = document.activeElement;
        const remove = () => {
            overlay.remove();
            if (previousFocus && typeof previousFocus.focus === 'function') previousFocus.focus();
        };
        close.onclick = remove;
        overlay.addEventListener('keydown', event => {
            if (event.key === 'Escape') remove();
        });
        overlay.append(close);
        document.body.appendChild(overlay);
        close.focus();
        return overlay;
    },
    open({path = '', source = '', goal = '', feedback = '', mode = 'repository', draftScope = 'file', onDraft = null} = {}) {
        if (typeof path !== 'string' || typeof source !== 'string' || typeof goal !== 'string' || typeof feedback !== 'string') {
            throw new Error('Echo development context must contain text.');
        }
        if (source.length > 6000 || goal.length > 2000 || path.length > 500 || feedback.length > 12000) {
            throw new Error('Select a smaller source excerpt (up to 6,000 characters) or shorten the request.');
        }
        const overlay = this.createPanel('Echo development workspace');
        const frame = document.createElement('iframe');
        frame.title = 'Echo Chat development workspace';
        frame.src = '/echo-chat';
        frame.style.cssText = 'flex:1;width:100%;border:0;background:#1a1a2e;';
        frame.addEventListener('load', () => {
            frame.contentWindow.postMessage({
                type: 'masterchief-echo-development',
                path, source, goal, feedback, mode, draftScope,
            }, window.location.origin);
        }, {once: true});
        if (typeof onDraft === 'function') {
            const receiveDraft = event => {
                if (event.origin !== window.location.origin || event.source !== frame.contentWindow) return;
                const data = event.data;
                if (!data || data.type !== 'masterchief-echo-editor-draft' || data.path !== path
                    || typeof data.code !== 'string' || data.code.length > 100000) return;
                onDraft(data.code);
            };
            window.addEventListener('message', receiveDraft);
            const close = overlay.querySelector('button');
            const remove = close.onclick;
            close.onclick = () => {
                window.removeEventListener('message', receiveDraft);
                remove();
            };
            overlay.addEventListener('keydown', event => {
                if (event.key === 'Escape') window.removeEventListener('message', receiveDraft);
            });
        }
        overlay.append(frame);
    },
    preview(html) {
        if (typeof html !== 'string' || html.length > 100000) {
            throw new Error('Preview requires HTML text up to 100,000 characters.');
        }
        const template = document.createElement('template');
        template.innerHTML = html;
        template.content.querySelectorAll('script,base,meta[http-equiv],iframe,object,embed').forEach(node => node.remove());
        template.content.querySelectorAll('a,area').forEach(node => node.replaceWith(...node.childNodes));
        const overlay = this.createPanel('Static candidate preview');
        const notice = document.createElement('p');
        notice.style.cssText = 'padding:8px;color:#fff;';
        notice.textContent = 'Static preview only: scripts, external resources, links, and form submissions are disabled. Nothing is saved or installed. Test dynamic behavior through the existing module controls.';
        const frame = document.createElement('iframe');
        frame.title = 'Static candidate preview';
        frame.setAttribute('sandbox', '');
        frame.setAttribute('referrerpolicy', 'no-referrer');
        frame.style.cssText = 'flex:1;width:100%;border:0;background:white;';
        frame.srcdoc = '<!doctype html><meta http-equiv="Content-Security-Policy" content="default-src \'none\'; script-src \'none\'; style-src \'unsafe-inline\'; img-src data:; form-action \'none\'; base-uri \'none\'; frame-src \'none\'">' + template.innerHTML;
        overlay.append(notice, frame);
    },
};
