document.addEventListener('DOMContentLoaded', () => {
    const ui=window.DownloadUI;
    let build={},engine='unknown';
    const $ = id => document.getElementById(id);
    const defaults = { mode: 'video', quality: '1080', autoSave: true, autoParse: false, filenameStyle: 'title', theme: 'auto' };
    let prefs = { ...defaults };
    try { const saved = JSON.parse(localStorage.getItem('freddeazy.preferences') || '{}'); for (const key of Object.keys(defaults)) if (typeof saved[key] === typeof defaults[key]) prefs[key] = saved[key]; } catch {}
    let result = null, selected = null, parseController = null, parseVersion = 0, toastTimer, busy = false, autoFilename = null;
    const tasks = [];
    const modes = { video: '视频', audio: 'MP3 音频', mute: '静音视频' };
    const delay = ms => new Promise(resolve => setTimeout(resolve, ms));
    function notify(message) { $('toast').textContent = message; $('toast').hidden = false; clearTimeout(toastTimer); toastTimer = setTimeout(() => $('toast').hidden = true, 3500); }
    function bytes(value) { return value >= 1048576 ? `${(value / 1048576).toFixed(1)} MB` : `${(value / 1024).toFixed(0)} KB`; }
    function links(text) { return [...new Set((text.match(/https?:\/\/[^\s<>"`）)]+/gi) || []).map(link => link.replace(/[，。；！,;.!]+$/, '')))]; }
    function platform(url) {
        let host; try { host = new URL(url).hostname.toLowerCase(); } catch { return '自动识别平台'; }
        for (const [domains, name] of [[['xiaohongshu.com','xhslink.com','xhslink.cn'],'小红书'],[['douyin.com','iesdouyin.com'],'抖音'],[['bilibili.com','b23.tv'],'B站'],[['youtube.com','youtu.be'],'YouTube'],[['kuaishou.com','chenzhongtech.com'],'快手'],[['x.com','twitter.com'],'X'],[['instagram.com'],'Instagram'],[['tiktok.com'],'TikTok'],[['facebook.com','fb.watch'],'Facebook']]) if (domains.some(d => host === d || host.endsWith('.' + d))) return name;
        return '其他网站';
    }
    function persist() { try { localStorage.setItem('freddeazy.preferences', JSON.stringify(prefs)); } catch {} }
    function syncPrefs() {
        for (const id of ['quality','filenameStyle','theme']) { $(id).value = prefs[id]; if (!$(id).value) { prefs[id] = defaults[id]; $(id).value = prefs[id]; } }
        for (const id of ['autoSave','autoParse']) $(id).checked = prefs[id];
        if (!modes[prefs.mode]) prefs.mode = 'video';
        document.querySelector(`input[name=mode][value=${prefs.mode}]`).checked = true;
        $('quality').disabled = prefs.mode === 'audio'; document.documentElement.dataset.theme = prefs.theme;
        $('themeButton').setAttribute('aria-label', `切换主题，当前${{auto:'跟随系统',light:'浅色',dark:'深色'}[prefs.theme]}`);
    }
    syncPrefs();
    for (const id of ['quality','filenameStyle','theme','autoSave','autoParse']) $(id).addEventListener('change', () => { prefs[id] = $(id).type === 'checkbox' ? $(id).checked : $(id).value; persist(); syncPrefs(); if (result) renderResult(result); });
    document.querySelectorAll('input[name=mode]').forEach(input => input.addEventListener('change', () => { prefs.mode = input.value; persist(); syncPrefs(); if (result) renderResult(result); }));
    $('themeButton').addEventListener('click', () => { prefs.theme = ['auto','light','dark'][(['auto','light','dark'].indexOf(prefs.theme) + 1) % 3]; persist(); syncPrefs(); });
    function settings(open) { $('settingsPanel').hidden = !open; $('settingsButton').setAttribute('aria-expanded', String(open)); }
    $('settingsButton').addEventListener('click', () => settings($('settingsPanel').hidden)); $('closeSettings').addEventListener('click', () => settings(false));
    $('resetSettings').addEventListener('click', () => { prefs = {...defaults}; persist(); syncPrefs(); if(result) renderResult(result); notify('已恢复默认偏好'); });
    async function request(path, options = {}) {
        const response = await fetch(path, options); let data;
        try { data = await response.json(); } catch { throw new Error('服务没有返回有效结果，请稍后重试'); }
        if (response.status === 401) { location.assign('/login'); throw new Error('登录已过期，请重新登录'); }
        if (!response.ok) { const error=new Error(ui.message(data.detail||data.error));error.info=ui.errorInfo(data.detail||data.error);error.status=response.status;throw error; } return data;
    }
    const post = data => ({ method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data) });
    request('/api/health').then(data => {
        build=data.build||{};engine=data.engine_version||'unknown';
        $('serviceStatus').textContent = data.status === 'ok' ? '服务已连接' : '部分功能暂不可用';
        $('serviceStatus').classList.toggle('online',data.status==='ok');
        $('runtimeMode').textContent = {local:'本机',server:'服务器',desktop:'桌面'}[data.runtime_mode] || '本机';
        $('runtimeMode').title = data.runtime_mode === 'server' ? '下载在服务器执行' : '下载在本机执行';
        $('logoutButton').hidden = data.runtime_mode !== 'server';
    }).catch(() => { $('serviceStatus').textContent = '服务未连接'; });
    $('logoutButton').addEventListener('click', async () => {
        try { await request('/auth/session', {method:'DELETE'}); location.assign('/login'); }
        catch (error) { notify(error.message); }
    });
    function inputChanged() { const urls = links($('urlInput').value); $('platformName').textContent = urls.length > 1 ? '多链接下载' : platform(urls[0]); $('inputCount').textContent = urls.length > 1 ? `${urls.length} 个链接 · 将按顺序下载` : '支持完整分享链接'; if (!parseController) $('btnSubmit').textContent = urls.length > 1 ? `将 ${urls.length} 个链接加入队列 →` : '解析链接 →'; }
    $('urlInput').addEventListener('input',inputChanged);
    $('btnClear').addEventListener('click', () => { parseVersion++; parseController?.abort(); parseController = null; $('btnSubmit').disabled=false; $('urlInput').value=''; result=null; selected=null; $('resultCard').hidden=true; $('errorCard').hidden=true; inputChanged(); $('urlInput').focus(); });
    $('btnPaste').addEventListener('click', async () => { try { $('urlInput').value = await navigator.clipboard.readText(); inputChanged(); if(prefs.autoParse) await parseInput(); else $('urlInput').focus(); } catch { notify('请在输入框内使用 Ctrl / ⌘ + V 粘贴'); $('urlInput').focus(); } });
    $('urlInput').addEventListener('keydown',event => { if(event.key==='Enter'&&(event.ctrlKey||event.metaKey)){event.preventDefault();parseInput();} });
    $('btnSubmit').addEventListener('click',parseInput); $('retryParse').addEventListener('click',parseInput);
    function filename(data) { const title = (data.title || 'video').replace(/[\\/:*?"<>|]/g,'').trim(); return prefs.filenameStyle==='platform' ? `${data.platform_name || platform(data.original_url)}_${title}` : prefs.filenameStyle==='date' ? `${new Date().toLocaleDateString('sv-SE')}_${title}` : title; }
    async function parseInput() {
        const urls=links($('urlInput').value); if(!urls.length){notify('请粘贴完整的 http 或 https 链接');return;}
        if(urls.length>1){ for(const url of urls) enqueue({url,title:platform(url)+' 视频',mode:prefs.mode,quality:prefs.quality,autoSave:prefs.autoSave,needsParse:true,filenameStyle:prefs.filenameStyle}); notify(`已将 ${urls.length} 个链接加入队列`); return; }
        parseController?.abort(); const controller=new AbortController(); parseController=controller; const version=++parseVersion;
        $('btnSubmit').disabled=true; $('btnSubmit').textContent='正在解析…'; $('errorCard').hidden=true; $('resultCard').hidden=true;
        try { const data=await request('/api/parse',{...post({url:urls[0]}),signal:controller.signal}); if(version!==parseVersion)return; if(data.status!=='ok')throw Object.assign(new Error(ui.message(data.error_info||data.error)),{info:data.error_info}); result=data; autoFilename=null; $('filename').value=''; renderResult(data); }
        catch(error){if(error.name!=='AbortError'&&version===parseVersion){result=null;selected=null;$('errorMsg').textContent=error.message;$('errorCard').hidden=false;}}
        finally{if(version===parseVersion){parseController=null;$('btnSubmit').disabled=false;inputChanged();}}
    }
    function renderResult(data) {
        $('mediaTitle').textContent=data.title||'未命名视频'; $('resultPlatform').textContent=data.platform_name||platform(data.original_url); $('resultAuthor').textContent=data.author||'';
        $('mediaCover').src=data.cover||''; $('mediaCover').hidden=!data.cover; $('mediaCover').onerror=()=>{$('mediaCover').hidden=true;};
        $('mediaDuration').hidden=!data.duration; $('mediaDuration').textContent=data.duration?`${Math.floor(data.duration/60)}:${String(Math.floor(data.duration%60)).padStart(2,'0')}`:'';
        $('formatPills').replaceChildren(); const available=(data.formats||[]).filter(f=>!f.is_audio_only); const cap=prefs.quality==='max'?Infinity:Number(prefs.quality);
        const eligible=available.filter(f=>!f.quality||!/^\d+$/.test(f.quality)||Number(f.quality)<=cap).sort((a,b)=>Number(b.quality||0)-Number(a.quality||0)); selected=eligible[0]||null;
        for(const fmt of available){const button=document.createElement('button');button.className='format-pill';button.textContent=fmt.label;button.classList.toggle('active',fmt===selected);button.setAttribute('aria-pressed',String(fmt===selected));button.addEventListener('click',()=>{selected=fmt; $('formatPills').querySelectorAll('button').forEach(b=>{b.classList.toggle('active',b===button);b.setAttribute('aria-pressed',String(b===button));}); updateHint();});$('formatPills').append(button);}
        const nextName=filename(data).slice(0,180); if(!$('filename').value||$('filename').value===autoFilename) $('filename').value=nextName; autoFilename=nextName; $('btnDownload').disabled=!available.length;
        $('btnDownload').textContent=prefs.mode==='audio'?'保存 MP3 音频 ↓':prefs.mode==='mute'?'保存静音视频 ↓':'加入下载队列 ↓';
        updateHint(); $('galleryGrid').replaceChildren(); $('gallerySection').hidden=!(data.gallery||[]).length;
        for(const [index,item] of (data.gallery||[]).entries()){const a=document.createElement('a');a.href='/api/stream?'+new URLSearchParams({url:item.url,filename:item.filename||`image-${index+1}.jpg`});a.download=item.filename||`image-${index+1}.jpg`;a.setAttribute('aria-label',`保存第 ${index+1} 张图片`);const img=document.createElement('img');img.src=item.thumb||item.url;img.alt=`图片 ${index+1}`;a.append(img);$('galleryGrid').append(a);}
        $('resultCard').hidden=false;
    }
    function updateHint(){const q=selected?.quality; $('qualityHint').textContent=prefs.mode==='audio'?'从此视频提取声音，保存为 MP3。':selected?`当前可下载：${q&&/^\d+$/.test(q)?q+'P':selected.label}${prefs.mode==='mute'?' · 移除音轨':''}${result?.platform==='xiaohongshu'?'。以实际视频流为准。':''}`:'此画质上限内没有可用视频，请选择上面的实际可用格式。'; }
    $('btnCopyLink').addEventListener('click',async()=>{try{await navigator.clipboard.writeText(result.original_url);notify('已复制完整分享链接');}catch{notify('复制失败，请从输入框手动复制');}});
    $('btnDownload').addEventListener('click',()=>{if(!result)return;if(!selected&&prefs.mode!=='audio'){notify('请先选择一个可用格式');return;}enqueue({url:result.original_url,title:$('filename').value.trim()||filename(result),mode:prefs.mode,quality:prefs.mode==='audio'?'audio':selected?.quality&&/^\d+$/.test(selected.quality)?selected.quality:prefs.quality,autoSave:prefs.autoSave,needsParse:false});});
    function enqueue(options){if(tasks.filter(t=>!['ready','error','cancelled'].includes(t.status)).length>=20){notify('队列最多保留 20 个待处理任务');return;}if(tasks.some(t=>t.url===options.url&&t.mode===options.mode&&t.quality===options.quality&&['waiting','running','paused'].includes(t.status))){notify('此视频已在队列中');return;}tasks.push({...options,key:crypto.randomUUID(),status:'waiting',jobId:null,progress:null});renderQueue();pump();}
    async function save(task){
        try {
            const response=await fetch(task.downloadUrl,{headers:{Range:'bytes=0-0'}});
            if(response.status===401){location.assign('/login');throw new Error('登录已过期，请重新登录');}
            if(!response.ok){let data={};try{data=await response.json();}catch{}throw Object.assign(new Error(ui.message(data.detail||'文件暂时不可用，请重新下载')),{info:ui.errorInfo(data.detail)});}
            await response.body?.cancel();
            const a=document.createElement('a');a.href=task.downloadUrl;a.download=task.filename||'video.mp4';document.body.append(a);a.click();a.remove();notify('已交给浏览器保存，请查看下载列表');
        } catch(error) {task.status='error';task.error=error.message;task.errorInfo=error.info;renderQueue();}
    }

    function renderQueue(){
        const focused=document.activeElement?.dataset; const focusKey=focused?.taskKey, focusAction=focused?.taskAction; $('queueCount').textContent=tasks.length; $('queueEmpty').hidden=!!tasks.length; $('queueList').replaceChildren();
        for(const task of tasks){const row=document.createElement('article');row.className='queue-item'+(task.status==='error'?' failed':'');const title=document.createElement('h3');title.textContent=task.title;row.append(title);const meta=document.createElement('div');meta.className='queue-meta';meta.textContent=`${platform(task.url)} · ${modes[task.mode]}${task.mode==='audio'?'':` · ${task.quality==='max'?'最高可用':'上限 '+task.quality+'P'}`}`;row.append(meta);
            const status=document.createElement('div');status.className='queue-status';let message={waiting:'等待前面的任务完成',running:'正在准备…',ready:`文件已就绪 · ${bytes(task.bytes||0)}`,error:task.error,cancelled:'已取消',paused:'连接中断，点击继续以查询原任务'}[task.status];const p=task.progress;
            if(task.status==='running'&&p){message=ui.progress(p);if(p.phase==='downloading')message+=` · ${bytes(p.downloaded_bytes||0)}${p.total_bytes?' / '+bytes(p.total_bytes):''}`;}
            status.textContent=message;row.append(status);
            if(task.status==='running'){const track=document.createElement('div');track.className='progress-track';const fill=document.createElement('div');fill.className='progress-fill';const percentage=p?.phase==='downloading'?p.percentage:null;if(typeof percentage==='number'){fill.style.width=Math.min(100,Math.max(0,percentage))+'%';track.setAttribute('role','progressbar');track.setAttribute('aria-valuenow',percentage);track.setAttribute('aria-label','下载进度');}else fill.classList.add('indeterminate');track.append(fill);status.append(track);}
            const actions=document.createElement('div');actions.className='queue-actions';function action(label,handler){const b=document.createElement('button');b.className='quiet-button';b.textContent=label;b.dataset.taskKey=task.key;b.dataset.taskAction=label;b.addEventListener('click',handler);actions.append(b);}
            if(task.status==='ready')action('保存文件',()=>save(task));
            if(task.status==='error'||task.status==='cancelled')action('重新下载',()=>{task.status='waiting';task.jobId=null;task.progress=null;task.error=null;task.errorInfo=null;renderQueue();pump();});
            if(task.status==='error')action('复制诊断信息',async()=>{try{await navigator.clipboard.writeText(ui.diagnostic(task,build,engine));notify('诊断信息已复制');}catch{notify('复制失败，请检查浏览器剪贴板权限');}});
            if(task.status==='paused')action('继续查询',()=>{task.status='waiting';renderQueue();pump();});
            if(['waiting','running','paused'].includes(task.status))action('取消',()=>cancel(task));row.append(actions);$('queueList').append(row);
        }
        if(focusKey) [...$('queueList').querySelectorAll('button')].find(b=>b.dataset.taskKey===focusKey&&b.dataset.taskAction===focusAction)?.focus({preventScroll:true});
    }
    async function cancel(task){try{if(task.jobId)await request('/api/jobs/'+task.jobId,{method:'DELETE'});task.status='cancelled';renderQueue();pump();}catch(error){notify('取消未成功：'+error.message);}}
    async function pump(){if(busy||tasks.some(t=>t.status==='paused'))return;const task=tasks.find(t=>t.status==='waiting');if(!task)return;busy=true;task.status='running';renderQueue();
        try{
            if(!task.jobId){
                if(task.needsParse){const data=await request('/api/parse',post({url:task.url}));if(task.status==='cancelled')return;if(data.status!=='ok')throw Object.assign(new Error(ui.message(data.error_info||data.error)),{info:data.error_info});if(!(data.formats||[]).some(f=>!f.is_audio_only))throw new Error('此链接没有可下载视频');const old=prefs.filenameStyle;prefs.filenameStyle=task.filenameStyle;task.title=filename(data);prefs.filenameStyle=old;task.url=data.original_url||task.url;}
                if(task.status==='cancelled')return;
                const job=await request('/api/jobs',post({url:task.url,title:task.title.slice(0,180),quality:task.mode==='audio'?'audio':task.quality,is_audio:task.mode==='audio',mute:task.mode==='mute'}));task.jobId=job.id;if(task.status==='cancelled'){await request('/api/jobs/'+task.jobId,{method:'DELETE'});return;}
            }
            let failures=0;
            while(task.status==='running'){
                let job;try{job=await request('/api/jobs/'+task.jobId);failures=0;}catch(error){if(error.status===404)throw Object.assign(new Error('任务记录已过期，请重新下载'),{info:{code:'file_expired',phase:'waiting',message:'任务记录已过期',action:'重新下载'}});if(error.status===401)throw error;if(++failures<4){await delay(1500);continue;}task.status='paused';task.error=error.message;task.errorInfo=error.info;break;}
                if(task.status==='cancelled')break;
                task.progress=job.progress;task.platform=job.platform||task.platform;
                if(job.status==='ready'){task.status='ready';task.downloadUrl=job.download_url;task.filename=job.filename;task.bytes=job.bytes;if(task.autoSave)save(task);break;}
                if(job.status==='error')throw Object.assign(new Error(ui.message(job.error_info||job.error||'下载失败')),{info:job.error_info});if(job.status==='cancelled'){task.status='cancelled';break;}renderQueue();await delay(750);
            }
        }catch(error){if(task.status!=='cancelled'){task.status='error';task.error=error.message;task.errorInfo=error.info;}}
        finally{busy=false;renderQueue();pump();}
    }
    $('clearFinished').addEventListener('click',()=>{for(let i=tasks.length-1;i>=0;i--)if(['ready','error','cancelled'].includes(tasks[i].status))tasks.splice(i,1);renderQueue();});
    window.addEventListener('beforeunload',event=>{if(tasks.some(t=>['running','waiting','paused'].includes(t.status))){event.preventDefault();event.returnValue='';}});
    inputChanged();
});
