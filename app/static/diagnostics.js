/* Reports stay on this computer. No third-party requests or uploads. */
(() => {
    const originalFetch = window.fetch.bind(window), seen = new Set(), pending = [];
    let active = false, reporting = false;
    function showNext() {
        if (active || !pending.length || !document.body) return;
        active = true;
        const id = pending.shift(), dialog = document.createElement('dialog');
        dialog.setAttribute('aria-label', '错误报告已保存');
        dialog.style.cssText = 'max-width:480px;padding:24px;border:1px solid #888;border-radius:12px;color:CanvasText;background:Canvas';
        const title = document.createElement('h2'); title.textContent = '错误报告已保存';
        const text = document.createElement('p'); text.textContent = '已自动生成本地错误报告，未上传。是否打开报告所在文件夹？可以把报告文件发给开发者排查。';
        const name = document.createElement('p'); name.textContent = '文件：error-' + id + '.json'; name.style.overflowWrap = 'anywhere';
        const open = document.createElement('button'); open.textContent = '打开所在文件夹';
        const download = document.createElement('a'); download.textContent = '下载报告文件'; download.href = '/api/diagnostics/' + id; download.download = 'error-' + id + '.json'; download.style.margin = '0 16px';
        const close = document.createElement('button'); close.textContent = '暂不打开';
        open.onclick = async () => {
            open.disabled = true;
            try {
                const response = await originalFetch('/api/diagnostics/' + id + '/open-folder', {method:'POST'});
                if (!response.ok) throw new Error();
                dialog.close();
            } catch { text.textContent = '无法打开文件夹。请点击“下载报告文件”保存报告，或到软件数据目录的 error_reports 文件夹查找。'; open.disabled = false; }
        };
        close.onclick = () => dialog.close();
        dialog.addEventListener('close', () => { dialog.remove(); active = false; showNext(); });
        dialog.append(title, text, name, open, download, close); document.body.append(dialog); dialog.showModal();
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
