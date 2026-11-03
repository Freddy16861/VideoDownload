/* Shared presentation rules, also exercised by the offline UI tests. */
(function(root) {
    const tr=(key,fallback,vars)=>root.I18N?root.I18N.t(key,vars):fallback.replace(/\{(\w+)\}/g,(m,n)=>vars&&n in vars?vars[n]:m);
    const phases={waiting_resources:'等待临时存储资源…',waiting:'正在准备…',extracting:'正在解析视频…',downloading:'正在下载',
        processing:'正在处理音视频…',validating:'正在检查文件…',retrying:'连接中断，正在等待重试',
        switching_source:'正在切换备用线路',refreshing:'正在重新解析媒体地址'};
    function errorInfo(value) {
        if(value && typeof value==='object' && typeof value.message==='string') return value;
        return {message:typeof value==='string'?value:tr('err.unknown','操作失败'),action:'',code:'unknown',phase:'waiting'};
    }
    // Server-structured errors (they carry `retryable`) are translated by code; anything else keeps the server text.
    function message(info) {
        const e=errorInfo(info),I=root.I18N;
        if(I&&info&&typeof info==='object'&&'retryable' in info&&I.has('errcode.'+e.code+'.message')){
            let text=I.t('errcode.'+e.code+'.message');
            if(e.action&&I.has('errcode.'+e.code+'.action'))text+=I.t('errcode.sep')+I.t('errcode.'+e.code+'.action',e.vars||{});
            return text;
        }
        return e.message+(e.action?'。'+e.action:'');
    }
    function progress(p) {
        let text=phases[p?.phase]?tr('phase.'+p.phase,phases[p.phase]):tr('phase.default','正在处理…');
        if(['retrying','switching_source','refreshing'].includes(p?.phase))
            text+=tr('phase.retryIn',' · 约 {n} 秒后继续',{n:p.retry_in_seconds||0});
        return text;
    }
    function diagnostic(task,build,engine) {
        // Explicit allowlist: never include original URLs, headers or raw errors.
        return JSON.stringify({task_id:task.jobId||null,platform:task.platform||'unknown',
            mode:task.mode,quality:task.quality,code:task.errorInfo?.code||'unknown',
            phase:task.errorInfo?.phase||task.progress?.phase||'waiting',
            revision:build?.revision||'unknown',uncommitted:build?.dirty??null,engine},null,2);
    }
    const api={errorInfo,message,progress,diagnostic};
    if(typeof module!=='undefined'&&module.exports)module.exports=api;
    else root.DownloadUI=api;
})(typeof window==='undefined'?globalThis:window);
