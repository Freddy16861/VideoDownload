document.addEventListener('DOMContentLoaded', () => {
    const ui=window.DownloadUI;
    let build={},engine='unknown',publicPolicy=null;
    const $ = id => document.getElementById(id);
    const defaults = { mode: 'video', quality: '1080', autoSave: true, autoParse: false, filenameStyle: 'title', theme: 'auto' };
    let prefs = { ...defaults };
    try { const saved = JSON.parse(localStorage.getItem('freddeazy.preferences') || '{}'); for (const key of Object.keys(defaults)) if (typeof saved[key] === typeof defaults[key]) prefs[key] = saved[key]; } catch {}
    let result = null, selected = null, parseController = null, parseVersion = 0, toastTimer, busy = false, autoFilename = null;
    const tasks = [];
    const t = (key, vars) => I18N.t(key, vars), modes = { video: 1, audio: 1, mute: 1 };
    const modeLabel = mode => t('mode.label.' + mode);
    // Client-side errors keep their i18n key so a shown message follows a language switch.
    const fail = (key, vars) => Object.assign(new Error(t(key, vars)), { key });
    let health = null, errorState = null;
    const delay = ms => new Promise(resolve => setTimeout(resolve, ms));
    function notify(message) { $('toast').textContent = message; $('toast').hidden = false; clearTimeout(toastTimer); toastTimer = setTimeout(() => $('toast').hidden = true, 3500); }
    function bytes(value) { return value >= 1048576 ? `${(value / 1048576).toFixed(1)} MB` : `${(value / 1024).toFixed(0)} KB`; }
    function links(text) { return [...new Set((text.match(/https?:\/\/[^\s<>"`）)]+/gi) || []).map(link => link.replace(/[，。；！,;.!]+$/, '')))]; }
    function resultPlatform(data) {
        const id = data.platform;
        if (!id) return platform(data.original_url);
        if (id === 'generic' || id === 'unknown') return t('platform.other');
        return I18N.has('platform.' + id) ? t('platform.' + id) : (data.platform_name || platform(data.original_url));
    }
    function platform(url) {
        let host; try { host = new URL(url).hostname.toLowerCase(); } catch { return t('platform.auto'); }
        for (const [domains, name] of [[['xiaohongshu.com','xhslink.com','xhslink.cn'],'platform.xiaohongshu'],[['douyin.com','iesdouyin.com'],'platform.douyin'],[['bilibili.com','b23.tv'],'platform.bilibili'],[['youtube.com','youtu.be'],'YouTube'],[['kuaishou.com','chenzhongtech.com'],'platform.kuaishou'],[['x.com','twitter.com'],'X'],[['instagram.com'],'Instagram'],[['tiktok.com'],'TikTok'],[['facebook.com','fb.watch'],'Facebook']]) if (domains.some(d => host === d || host.endsWith('.' + d))) return name.startsWith('platform.') ? t(name) : name;
        return t('platform.other');
    }
    function persist() { try { localStorage.setItem('freddeazy.preferences', JSON.stringify(prefs)); } catch {} }
    function syncPrefs() {
        for (const id of ['quality','filenameStyle','theme']) { $(id).value = prefs[id]; if (!$(id).value) { prefs[id] = defaults[id]; $(id).value = prefs[id]; } }
        for (const id of ['autoSave','autoParse']) $(id).checked = prefs[id];
        if (!modes[prefs.mode]) prefs.mode = 'video';
        document.querySelector(`input[name=mode][value=${prefs.mode}]`).checked = true;
        $('quality').disabled = prefs.mode === 'audio'; document.documentElement.dataset.theme = prefs.theme;
        $('themeButton').setAttribute('aria-label', t('theme.current', { theme: t('theme.' + prefs.theme) }));
    }
    syncPrefs();
    for (const id of ['quality','filenameStyle','theme','autoSave','autoParse']) $(id).addEventListener('change', () => { prefs[id] = $(id).type === 'checkbox' ? $(id).checked : $(id).value; persist(); syncPrefs(); if (result) renderResult(result); });
    document.querySelectorAll('input[name=mode]').forEach(input => input.addEventListener('change', () => { prefs.mode = input.value; persist(); syncPrefs(); if (result) renderResult(result); }));
    $('themeButton').addEventListener('click', () => { prefs.theme = ['auto','light','dark'][(['auto','light','dark'].indexOf(prefs.theme) + 1) % 3]; persist(); syncPrefs(); });
    function settings(open) { $('settingsPanel').hidden = !open; $('settingsButton').setAttribute('aria-expanded', String(open)); }
    $('settingsButton').addEventListener('click', () => settings($('settingsPanel').hidden)); $('closeSettings').addEventListener('click', () => settings(false));
    $('resetSettings').addEventListener('click', () => { prefs = {...defaults}; persist(); syncPrefs(); if(result) renderResult(result); notify(t('settings.resetDone')); });
    async function request(path, options = {}) {
        const response = await fetch(path, options); let data;
        try { data = await response.json(); } catch { throw fail('err.noResponse'); }
        if (response.status === 401) { location.assign('/login'); throw fail('err.expired'); }
        if (!response.ok) { const error=new Error(ui.message(data.detail||data.error));error.info=ui.errorInfo(data.detail||data.error);error.status=response.status;throw error; } return data;
    }
    const post = data => ({ method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data) });
    request('/api/health').then(data => {
        build=data.build||{};engine=data.engine_version||'unknown';
        health={ok:data.status==='ok',mode:data.runtime_mode};renderHealth();
        $('logoutButton').hidden = data.runtime_mode !== 'server' || data.mode === 'public';
        if(data.mode==='public')request('/api/public-policy').then(policy=>{publicPolicy=policy;renderPublicPolicy();}).catch(()=>{});
    }).catch(() => { health={down:true};renderHealth(); });
    function renderPublicPolicy(){
        const note=$('publicPolicy');if(!note||!publicPolicy?.public)return;
        note.hidden=false;
        note.textContent=t('public.policy',{gb:publicPolicy.max_file_bytes/1e9,count:publicPolicy.daily_downloads,minutes:publicPolicy.retention_seconds/60,hours:publicPolicy.cleanup_interval_seconds/3600});
    }
    function renderHealth() {
        if (!health) return;
        $('serviceStatus').textContent = health.down ? t('svc.down') : health.ok ? t('svc.ok') : t('svc.degraded');
        $('serviceStatus').classList.toggle('online',!!health.ok);
        if (health.down) return;
        $('runtimeMode').textContent = t('runtime.' + (['local','server','desktop'].includes(health.mode) ? health.mode : 'local'));
        $('runtimeMode').title = t(health.mode === 'server' ? 'runtime.tip.server' : 'runtime.tip.local');
    }
    $('logoutButton').addEventListener('click', async () => {
        try { await request('/auth/session', {method:'DELETE'}); location.assign('/login'); }
        catch (error) { notify(error.message); }
    });
    function inputChanged() { const urls = links($('urlInput').value); $('platformName').textContent = urls.length > 1 ? t('platform.multi') : platform(urls[0]); $('inputCount').textContent = urls.length > 1 ? t('input.multi', { count: urls.length }) : t('input.hint'); if (!parseController) $('submitLabel').textContent = urls.length > 1 ? t('btn.parseMulti', { count: urls.length }) : t('btn.parse'); }
    $('urlInput').addEventListener('input',inputChanged);
    $('btnClear').addEventListener('click', () => { parseVersion++; parseController?.abort(); parseController = null; $('btnSubmit').disabled=false; $('urlInput').value=''; result=null; selected=null; $('resultCard').hidden=true; $('errorCard').hidden=true; inputChanged(); $('urlInput').focus(); });
    $('btnPaste').addEventListener('click', async () => { try { $('urlInput').value = await navigator.clipboard.readText(); inputChanged(); if(prefs.autoParse) await parseInput(); else $('urlInput').focus(); } catch { notify(t('toast.pasteFail')); $('urlInput').focus(); } });
    $('urlInput').addEventListener('keydown',event => { if(event.key==='Enter'&&(event.ctrlKey||event.metaKey)){event.preventDefault();parseInput();} });
    $('btnSubmit').addEventListener('click',parseInput); $('retryParse').addEventListener('click',parseInput);
    function filename(data) { const title = (data.title || 'video').replace(/[\\/:*?"<>|]/g,'').trim(); return prefs.filenameStyle==='platform' ? `${resultPlatform(data)}_${title}` : prefs.filenameStyle==='date' ? `${new Date().toLocaleDateString('sv-SE')}_${title}` : title; }
    async function parseInput() {
        const urls=links($('urlInput').value); if(!urls.length){notify(t('toast.noLink'));return;}
        if(urls.length>1){ for(const url of urls) enqueue({url,title:t('task.defaultTitle',{platform:platform(url)}),mode:prefs.mode,quality:prefs.quality,autoSave:prefs.autoSave,needsParse:true,filenameStyle:prefs.filenameStyle}); notify(t('toast.queued',{count:urls.length})); return; }
        parseController?.abort(); const controller=new AbortController(); parseController=controller; const version=++parseVersion;
        $('btnSubmit').disabled=true; $('submitLabel').textContent=t('btn.parsing'); $('errorCard').hidden=true; $('resultCard').hidden=true;
        try { const data=await request('/api/parse',{...post({url:urls[0]}),signal:controller.signal}); if(version!==parseVersion)return; if(data.status!=='ok')throw Object.assign(new Error(ui.message(data.error_info||data.error)),{info:data.error_info}); result=data; autoFilename=null; $('filename').value=''; renderResult(data); }
        catch(error){if(error.name!=='AbortError'&&version===parseVersion){result=null;selected=null;errorState={key:error.key,message:error.message,info:error.info};renderError();$('errorCard').hidden=false;}}
        finally{if(version===parseVersion){parseController=null;$('btnSubmit').disabled=false;inputChanged();}}
    }
    function errorText(source) { return source.key ? t(source.key) : source.info?.code ? ui.message(source.info) : (source.message ?? source.error); }
    function renderError() { if (errorState) $('errorMsg').textContent = errorText(errorState); }
    function relabelResult() {
        if (!result) return;
        $('mediaTitle').textContent=result.title||t('result.untitled'); $('mediaCover').alt=t('result.cover');
        $('resultPlatform').textContent=resultPlatform(result);
        $('btnDownload').textContent=prefs.mode==='audio'?t('btn.saveMp3'):prefs.mode==='mute'?t('btn.saveMute'):t('btn.queue');
        $('galleryGrid').querySelectorAll('a').forEach((a,i)=>{a.setAttribute('aria-label',t('gallery.save',{n:i+1}));a.firstChild.alt=t('gallery.alt',{n:i+1});});
        updateHint();
    }
    function renderResult(data) {
        $('mediaTitle').textContent=data.title||t('result.untitled'); $('resultPlatform').textContent=resultPlatform(data); $('resultAuthor').textContent=data.author||'';
        $('mediaCover').src=data.cover||''; $('mediaCover').hidden=!data.cover; $('mediaCover').onerror=()=>{$('mediaCover').hidden=true;};
        $('mediaDuration').hidden=!data.duration; $('mediaDuration').textContent=data.duration?`${Math.floor(data.duration/60)}:${String(Math.floor(data.duration%60)).padStart(2,'0')}`:'';
        $('formatPills').replaceChildren(); const available=(data.formats||[]).filter(f=>!f.is_audio_only); const cap=prefs.quality==='max'?Infinity:Number(prefs.quality);
        const eligible=available.filter(f=>!f.quality||!/^\d+$/.test(f.quality)||Number(f.quality)<=cap).sort((a,b)=>Number(b.quality||0)-Number(a.quality||0)); selected=eligible[0]||null;
        for(const fmt of available){const button=document.createElement('button');button.className='format-pill';button.textContent=fmt.label;button.classList.toggle('active',fmt===selected);button.setAttribute('aria-pressed',String(fmt===selected));button.addEventListener('click',()=>{selected=fmt; $('formatPills').querySelectorAll('button').forEach(b=>{b.classList.toggle('active',b===button);b.setAttribute('aria-pressed',String(b===button));}); updateHint();});$('formatPills').append(button);}
        const nextName=filename(data).slice(0,180); if(!$('filename').value||$('filename').value===autoFilename) $('filename').value=nextName; autoFilename=nextName; $('btnDownload').disabled=!available.length;
        updateHint(); $('galleryGrid').replaceChildren(); $('gallerySection').hidden=!(data.gallery||[]).length;
        for(const [index,item] of (data.gallery||[]).entries()){const a=document.createElement('a');a.href='/api/stream?'+new URLSearchParams({url:item.url,filename:item.filename||`image-${index+1}.jpg`});a.download=item.filename||`image-${index+1}.jpg`;a.setAttribute('aria-label',t('gallery.save',{n:index+1}));const img=document.createElement('img');img.src=item.thumb||item.url;img.alt=t('gallery.alt',{n:index+1});a.append(img);$('galleryGrid').append(a);}
        relabelResult(); $('resultCard').hidden=false;
    }
    function updateHint(){const q=selected?.quality; $('qualityHint').textContent=prefs.mode==='audio'?t('hint.audio'):selected?t('hint.current',{quality:q&&/^\d+$/.test(q)?q+'P':selected.label})+(prefs.mode==='mute'?t('hint.mute'):'')+(result?.platform==='xiaohongshu'?t('hint.xhs'):''):t('hint.none'); }
    $('btnCopyLink').addEventListener('click',async()=>{try{await navigator.clipboard.writeText(result.original_url);notify(t('toast.copied'));}catch{notify(t('toast.copyFail'));}});
    $('btnDownload').addEventListener('click',()=>{if(!result)return;if(!selected&&prefs.mode!=='audio'){notify(t('toast.pickFormat'));return;}enqueue({url:result.original_url,title:$('filename').value.trim()||filename(result),mode:prefs.mode,quality:prefs.mode==='audio'?'audio':selected?.quality&&/^\d+$/.test(selected.quality)?selected.quality:prefs.quality,autoSave:prefs.autoSave,needsParse:false});});
    function enqueue(options){if(tasks.filter(t=>!['ready','error','cancelled'].includes(t.status)).length>=20){notify(t('toast.queueFull'));return;}if(tasks.some(t=>t.url===options.url&&t.mode===options.mode&&t.quality===options.quality&&['waiting','running','paused'].includes(t.status))){notify(t('toast.duplicate'));return;}tasks.push({...options,key:crypto.randomUUID(),status:'waiting',jobId:null,progress:null});renderQueue();pump();}
    async function save(task){
        try {
            const response=await fetch(task.downloadUrl,{headers:{Range:'bytes=0-0'}});
            if(response.status===401){location.assign('/login');throw fail('err.expired');}
            if(!response.ok){let data={};try{data=await response.json();}catch{}throw Object.assign(data.detail?new Error(ui.message(data.detail)):fail('err.fileUnavailable'),{info:ui.errorInfo(data.detail)});}
            await response.body?.cancel();
            const a=document.createElement('a');a.href=task.downloadUrl;a.download=task.filename||'video.mp4';document.body.append(a);a.click();a.remove();notify(t('toast.saved'));
        } catch(error) {task.status='error';task.error=error.message;task.errorKey=error.key;task.errorInfo=error.info;renderQueue();}
    }

    function renderQueue(){
        const focused=document.activeElement?.dataset; const focusKey=focused?.taskKey, focusAction=focused?.taskAction; $('queueCount').textContent=tasks.length; $('queueEmpty').hidden=!!tasks.length; $('queueList').replaceChildren();
        for(const task of tasks){const row=document.createElement('article');row.className='queue-item'+(task.status==='error'?' failed':'');const title=document.createElement('h3');title.textContent=task.title;row.append(title);const meta=document.createElement('div');meta.className='queue-meta';meta.textContent=`${platform(task.url)} · ${modeLabel(task.mode)}${task.mode==='audio'?'':` · ${task.quality==='max'?t('quality.max'):t('quality.cap',{q:task.quality})}`}`;row.append(meta);
            const status=document.createElement('div');status.className='queue-status';let message={waiting:t('q.waiting'),running:t('q.running'),ready:t('q.ready',{size:bytes(task.bytes||0)}),error:errorText({key:task.errorKey,info:task.errorInfo,message:task.error}),cancelled:t('q.cancelled'),paused:t('q.paused')}[task.status];const p=task.progress;
            if(task.status==='running'&&p){message=ui.progress(p);if(p.phase==='downloading')message+=` · ${bytes(p.downloaded_bytes||0)}${p.total_bytes?' / '+bytes(p.total_bytes):''}`;}
            status.textContent=message;row.append(status);
            if(task.status==='running'){const track=document.createElement('div');track.className='progress-track';const fill=document.createElement('div');fill.className='progress-fill';const percentage=p?.phase==='downloading'?p.percentage:null;if(typeof percentage==='number'){fill.style.width=Math.min(100,Math.max(0,percentage))+'%';track.setAttribute('role','progressbar');track.setAttribute('aria-valuenow',percentage);track.setAttribute('aria-label',t('q.progress'));}else fill.classList.add('indeterminate');track.append(fill);status.append(track);}
            const actions=document.createElement('div');actions.className='queue-actions';function action(id,handler){const b=document.createElement('button');b.className='quiet-button';b.textContent=t('act.'+id);b.dataset.taskKey=task.key;b.dataset.taskAction=id;b.addEventListener('click',handler);actions.append(b);}
            if(task.status==='ready')action('save',()=>save(task));
            if(task.status==='error'||task.status==='cancelled')action('redownload',()=>{task.status='waiting';task.jobId=null;task.progress=null;task.error=null;task.errorKey=null;task.errorInfo=null;renderQueue();pump();});
            if(task.status==='error')action('copyDiag',async()=>{try{await navigator.clipboard.writeText(ui.diagnostic(task,build,engine));notify(t('toast.diagCopied'));}catch{notify(t('toast.diagCopyFail'));}});
            if(task.status==='paused')action('resume',()=>{task.status='waiting';renderQueue();pump();});
            if(['waiting','running','paused'].includes(task.status))action('cancel',()=>cancel(task));row.append(actions);$('queueList').append(row);
        }
        if(focusKey) [...$('queueList').querySelectorAll('button')].find(b=>b.dataset.taskKey===focusKey&&b.dataset.taskAction===focusAction)?.focus({preventScroll:true});
    }
    async function cancel(task){try{if(task.jobId)await request('/api/jobs/'+task.jobId,{method:'DELETE'});task.status='cancelled';renderQueue();pump();}catch(error){notify(t('toast.cancelFail',{message:error.message}));}}
    async function pump(){if(busy||tasks.some(t=>t.status==='paused'))return;const task=tasks.find(t=>t.status==='waiting');if(!task)return;busy=true;task.status='running';renderQueue();
        try{
            if(!task.jobId){
                if(task.needsParse){const data=await request('/api/parse',post({url:task.url}));if(task.status==='cancelled')return;if(data.status!=='ok')throw Object.assign(new Error(ui.message(data.error_info||data.error)),{info:data.error_info});if(!(data.formats||[]).some(f=>!f.is_audio_only))throw fail('err.noVideo');const old=prefs.filenameStyle;prefs.filenameStyle=task.filenameStyle;task.title=filename(data);prefs.filenameStyle=old;task.url=data.original_url||task.url;}
                if(task.status==='cancelled')return;
                const job=await request('/api/jobs',post({url:task.url,title:task.title.slice(0,180),quality:task.mode==='audio'?'audio':task.quality,is_audio:task.mode==='audio',mute:task.mode==='mute'}));task.jobId=job.id;if(task.status==='cancelled'){await request('/api/jobs/'+task.jobId,{method:'DELETE'});return;}
            }
            let failures=0;
            while(task.status==='running'){
                let job;try{job=await request('/api/jobs/'+task.jobId);failures=0;}catch(error){if(error.status===404)throw Object.assign(fail('err.jobExpired'),{info:{code:'file_expired',phase:'waiting',message:'任务记录已过期',action:'重新下载'}});if(error.status===401)throw error;if(++failures<4){await delay(1500);continue;}task.status='paused';task.error=error.message;task.errorKey=error.key;task.errorInfo=error.info;break;}
                if(task.status==='cancelled')break;
                task.progress=job.progress;task.platform=job.platform||task.platform;
                if(job.status==='ready'){task.status='ready';task.downloadUrl=job.download_url;task.filename=job.filename;task.bytes=job.bytes;if(task.autoSave)save(task);break;}
                if(job.status==='error')throw Object.assign(new Error(ui.message(job.error_info||job.error||t('err.failed'))),{info:job.error_info});if(job.status==='cancelled'){task.status='cancelled';break;}renderQueue();await delay(750);
            }
        }catch(error){if(task.status!=='cancelled'){task.status='error';task.error=error.message;task.errorKey=error.key;task.errorInfo=error.info;}}
        finally{busy=false;renderQueue();pump();}
    }
    $('clearFinished').addEventListener('click',()=>{for(let i=tasks.length-1;i>=0;i--)if(['ready','error','cancelled'].includes(tasks[i].status))tasks.splice(i,1);renderQueue();});
    window.addEventListener('beforeunload',event=>{if(tasks.some(t=>['running','waiting','paused'].includes(t.status))){event.preventDefault();event.returnValue='';}});
    inputChanged();
    I18N.onLanguageChange(() => { syncPrefs(); renderHealth(); renderPublicPolicy(); inputChanged(); renderError(); relabelResult(); renderQueue(); });
    I18N.applyTranslations(document); syncPrefs(); inputChanged(); relabelResult();
});
