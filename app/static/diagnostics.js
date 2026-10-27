/* Reports stay on this computer. No third-party requests or uploads. */
(() => {
    const originalFetch = window.fetch.bind(window), seen = new Set(), pending = [];
    let active = false, reporting = false;
    function showNext() {
        if (active || !pending.length || !document.body) return;
        active = true;
        const t = (key, vars) => window.I18N ? I18N.t(key, vars) : key, id = pending.shift(), dialog = document.createElement('dialog');
        dialog.setAttribute('aria-label', t('diag.title'));
        dialog.style.cssText = 'max-width:480px;padding:24px;border:1px solid #888;border-radius:12px;color:CanvasText;background:Canvas';
        const title = document.createElement('h2'); title.textContent = t('diag.title');
        const text = document.createElement('p'); text.textContent = t('diag.text');
        const name = document.createElement('p'); name.textContent = t('diag.file', {name: 'error-' + id + '.json'}); name.style.overflowWrap = 'anywhere'; name.dir = 'auto';
        const open = document.createElement('button'); open.textContent = t('diag.open');
        const download = document.createElement('a'); download.textContent = t('diag.download'); download.href = '/api/diagnostics/' + id; download.download = 'error-' + id + '.json'; download.style.margin = '0 16px';
        const close = document.createElement('button'); close.textContent = t('diag.close');
        open.onclick = async () => {
            open.disabled = true;
            try {
                const response = await originalFetch('/api/diagnostics/' + id + '/open-folder', {method:'POST'});
                if (!response.ok) throw new Error();
                dialog.close();
            } catch { text.textContent = t('diag.openFail'); open.disabled = false; }
        };
        close.onclick = () => dialog.close();
        dialog.addEventListener('close', () => { dialog.remove(); active = false; showNext(); });
        dialog.dir = document.documentElement.dir; dialog.append(title, text, name, open, download, close); document.body.append(dialog); dialog.showModal();
    }
    function reportReady(id) {
        if (!/^[0-9a-f]{32}$/.test(id || '') || seen.has(id)) return;
        seen.add(id); pending.push(id); showNext();
    }
    async function browserError(message, stack = '') {
        if (reporting) return;
        reporting = true;
        try {
            const response = await originalFetch('/api/diagnostics/frontend', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({message:String(message).slice(0,3000),stack:String(stack).slice(0,3000)})});
            if (response.ok) reportReady((await response.json()).report_id);
        } catch {} finally { reporting = false; }
    }
    window.fetch = async (...args) => {
        const response = await originalFetch(...args);
        const url = typeof args[0] === 'string' ? args[0] : args[0]?.url;
        if (typeof url === 'string' && url.startsWith('/api/') && !url.startsWith('/api/diagnostics/')) {
            response.clone().json().then(data => {
                const id = data.report_id || data.error_info?.report_id || data.detail?.report_id;
                if (id) reportReady(id);
                else if (response.status >= 500) browserError('本地 API 返回错误：' + response.status);
            }).catch(() => {});
        }
        return response;
    };
    window.addEventListener('error', event => { if (event.message) browserError(event.message, event.error?.stack || ''); });
    window.addEventListener('unhandledrejection', event => browserError(event.reason?.message || '网页发生未处理异常', event.reason?.stack || ''));
    async function checkReports() {
        try {
            const response = await originalFetch('/api/diagnostics/recent');
            if (response.ok) for (const id of (await response.json()).report_ids || []) reportReady(id);
        } catch {}
    }
    document.addEventListener('DOMContentLoaded', () => { showNext(); checkReports(); setInterval(checkReports, 5000); });
})();
