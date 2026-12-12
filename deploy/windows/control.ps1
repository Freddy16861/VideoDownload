param(
    [ValidateSet('Start','Stop','Update','Rollback','Check')][string]$Action='Check',
    [switch]$NoBrowser
)
$ErrorActionPreference='Stop'
$managementRoot=Split-Path -Parent $PSScriptRoot
$settings=Get-Content -LiteralPath (Join-Path $PSScriptRoot 'config.json') -Raw -Encoding UTF8 | ConvertFrom-Json
$connectionRoot=[IO.Path]::GetFullPath((Join-Path $managementRoot $settings.connectionRoot))
$logRoot=Join-Path $managementRoot '.local-server'
New-Item -ItemType Directory -Path $logRoot -Force | Out-Null
$logFile=Join-Path $logRoot 'vps-control.log'
function Invoke-Vps([string]$Command) {
    $sshArgs=@('-o','BatchMode=yes','-o','StrictHostKeyChecking=yes','-o','ConnectTimeout=15',
        '-o','ServerAliveInterval=15','-o',"UserKnownHostsFile=$(Join-Path $connectionRoot 'oracle-known-hosts')",
        '-i',(Join-Path $connectionRoot $settings.keyFile),$settings.host)
    $savedPreference=$ErrorActionPreference
    try {
        $ErrorActionPreference='Continue'
        $output=& ssh.exe @sshArgs $Command 2>&1
        $code=$LASTEXITCODE
    } finally { $ErrorActionPreference=$savedPreference }
    $text=($output | ForEach-Object {$_.ToString()}) -join "`n"
    if($code -ne 0){throw "SSH 操作失败（$code）：$text"}
    return $text.Trim()
}
try {
    # Commands below deliberately have fixed project/service identities.
    if($settings.remoteRoot -ne '/home/ubuntu/freddeazy') {throw '配置的服务器身份不匹配。'}
    if(-not $settings.host -or $settings.host -match 'YOUR_SERVER_IP' -or -not $settings.keyFile){throw '请先按 config.example.json 在 config.json 填写 host 和 keyFile。'}
    if($settings.url -notmatch '^https://[a-z0-9.-]+/?$'){throw '尚未完成首次部署：请先确认域名并填写 .project-launcher/config.json 的 url。'}
    foreach($file in @('oracle-known-hosts',$settings.keyFile)){
        if(-not(Test-Path -LiteralPath (Join-Path $connectionRoot $file))){throw "缺少连接文件：$file"}
    }
    if($Action -eq 'Check'){
        Write-Host (Invoke-Vps 'python3 /home/ubuntu/freddeazy/bin/updater.py check')
        exit 0
    }
    if($Action -in @('Start','Stop')){
        $verb=$Action.ToLowerInvariant()
        Invoke-Vps "python3 /home/ubuntu/freddeazy/bin/updater.py $verb" | Out-Null
        if($Action -eq 'Stop'){Write-Host 'Freddeazy 已停止。';exit 0}
    } else {
        $runId=[guid]::NewGuid().ToString('N')
        $verb=$Action.ToLowerInvariant()
        Write-Host '正在启动 VPS 更新任务；关闭本机窗口不会取消服务器任务。'
        Invoke-Vps "systemd-run --user --unit=freddeazy-update --collect --property=Type=exec --property=RuntimeMaxSec=2400 --property=TimeoutStopSec=90 '--property=ExecStopPost=/usr/bin/python3 /home/ubuntu/freddeazy/bin/updater.py recover' /usr/bin/python3 -u /home/ubuntu/freddeazy/bin/updater.py $verb $runId" | Out-Null
        $deadline=(Get-Date).AddMinutes(42)
        $completed=$false
        while((Get-Date) -lt $deadline){
            Start-Sleep -Seconds 5
            $state=(Invoke-Vps 'if test -f /home/ubuntu/freddeazy/status.json; then cat /home/ubuntu/freddeazy/status.json; else echo "{}"; fi') | ConvertFrom-Json
            if($state.runId -eq $runId -and $state.state -in @('success','error')){$completed=$true;break}
            $active=Invoke-Vps 'systemctl --user is-active freddeazy-update.service || true'
            if($active -notin @('active','activating','deactivating')){throw "服务器更新进程已结束，请查看 /home/ubuntu/freddeazy/logs/$runId.log。"}
        }
        if(-not $completed){throw '等待超时，服务器任务可能仍在运行，请先检查状态。'}
        $details=Invoke-Vps "tail -n 80 /home/ubuntu/freddeazy/logs/$runId.log"
        Add-Content -LiteralPath $logFile -Encoding UTF8 -Value "$(Get-Date -Format o) $Action $runId`n$details"
        if($state.state -ne 'success'){throw "更新失败：$($state.message)"}
        Write-Host "VPS 版本：$($state.commit)"
    }
    $health=$null
    for($attempt=0;$attempt -lt 30;$attempt++){
        try {$health=Invoke-RestMethod -Uri ($settings.url.TrimEnd('/')+'/api/health') -TimeoutSec 5;if($health.status -eq 'ok'){break}}catch{}
        Start-Sleep -Seconds 1
    }
    if(-not $health -or $health.status -ne 'ok' -or $health.mode -ne 'public'){throw '公网健康检查未通过。'}
    if($Action -in @('Update','Rollback') -and $health.build.revision -ne $state.commit){throw '公网实际版本与部署版本不一致。'}
    Write-Host "操作成功，实际版本：$($health.build.revision)" -ForegroundColor Green
    if(-not $NoBrowser -and $env:PROJECT_LAUNCHER_NO_BROWSER -ne '1'){Start-Process $settings.url}
} catch {
    $message="操作未成功：$($_.Exception.Message)`n日志：$logFile"
    Add-Content -LiteralPath $logFile -Encoding UTF8 -Value $message
    Write-Host $message -ForegroundColor Red
    exit 1
}
