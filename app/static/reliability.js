/* Shared presentation rules, also exercised by the offline UI tests. */
(function(root) {
    const phases={waiting_resources:'等待临时存储资源…',waiting:'正在准备…',extracting:'正在解析视频…',downloading:'正在下载',
        processing:'正在处理音视频…',validating:'正在检查文件…',retrying:'连接中断，正在等待重试',
        switching_source:'正在切换备用线路',refreshing:'正在重新解析媒体地址'};
    function errorInfo(value) {
        if(value && typeof value==='object' && typeof value.message==='string') return value;
        return {message:typeof value==='string'?value:'操作失败',action:'',code:'unknown',phase:'waiting'};
    }
    function message(info) { const e=errorInfo(info);return e.message+(e.action?'。'+e.action:''); }
    function progress(p) {
        let text=phases[p?.phase]||'正在处理…';
        if(['retrying','switching_source','refreshing'].includes(p?.phase))
            text+=` · 约 ${p.retry_in_seconds||0} 秒后继续`;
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
