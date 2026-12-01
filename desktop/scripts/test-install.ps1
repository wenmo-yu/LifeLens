param(
    [Parameter(Mandatory)][string]$Installer,
    [switch]$VerifyWebView
)

$ErrorActionPreference = 'Stop'
$install = Join-Path $env:RUNNER_TEMP ("careerlens-install-" + [guid]::NewGuid())
$data = Join-Path $env:RUNNER_TEMP ("careerlens-user-" + [guid]::NewGuid())
$pipe = "careerlens-ci-" + [guid]::NewGuid()
$base = 'http://127.0.0.1:8123'
if ($VerifyWebView) {
    $portProbe = [Net.Sockets.TcpListener]::new([Net.IPAddress]::Loopback, 0)
    $portProbe.Start()
    $webViewPort = $portProbe.LocalEndpoint.Port
    $portProbe.Stop()
}

function Install-CareerLens {
    $setup = Start-Process -FilePath $Installer -ArgumentList @('/S', "/D=$install") -PassThru -WindowStyle Hidden
    if (-not $setup.WaitForExit(180000)) { $setup.Kill(); throw 'NSIS installation timed out' }
    if ($setup.ExitCode -ne 0) { throw "NSIS installation failed ($($setup.ExitCode))" }
}

function Start-CareerLens {
    $exe = Join-Path $install 'careerlens-desktop.exe'
    if (-not (Test-Path -LiteralPath $exe -PathType Leaf)) { throw 'Installed host is missing' }
    $startup = [Diagnostics.ProcessStartInfo]::new($exe, '--autostart')
    $startup.UseShellExecute = $false
    $startup.WindowStyle = [Diagnostics.ProcessWindowStyle]::Hidden
    $startup.Environment['PATH'] = "$env:SystemRoot\System32;$env:SystemRoot"
    $startup.Environment.Remove('PYTHONHOME') | Out-Null
    $startup.Environment.Remove('PYTHONPATH') | Out-Null
    $startup.Environment['CAREERLENS_DESKTOP_DATA_DIR'] = $data
    $startup.Environment['CAREERLENS_DAEMON_PIPE'] = "\\.\pipe\$pipe"
    $startup.Environment['WEBVIEW2_USER_DATA_FOLDER'] = Join-Path $data 'webview-smoke'
    if ($VerifyWebView) {
        $startup.Environment['WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS'] =
            "--remote-debugging-address=127.0.0.1 --remote-debugging-port=$webViewPort"
    }
    return [Diagnostics.Process]::Start($startup)
}

function Wait-CareerLens($process) {
    $deadline = [DateTimeOffset]::UtcNow.AddSeconds(90)
    while ([DateTimeOffset]::UtcNow -lt $deadline) {
        if ($process.HasExited) { throw "Installed Host exited with $($process.ExitCode)" }
        try {
            $status = Invoke-RestMethod "$base/health/ready" -TimeoutSec 3
            if ($status.status -eq 'ok') {
                $sealed = [IO.File]::ReadAllBytes((Join-Path $data 'desktop-session.dpapi'))
                $decoded = [Security.Cryptography.ProtectedData]::Unprotect(
                    $sealed, $null, [Security.Cryptography.DataProtectionScope]::CurrentUser
                )
                $session = [Text.Encoding]::UTF8.GetString($decoded) | ConvertFrom-Json
                if (Test-Path -LiteralPath (Join-Path $data 'desktop-session.json')) {
                    throw 'The legacy plaintext desktop identity is still present'
                }
                $headers = @{ Authorization = 'Bearer ' + $session.token }
                $runtime = Invoke-RestMethod "$base/api/v1/runtime/status?user_id=demo-user" -Headers $headers -TimeoutSec 3
                if ($runtime.heartbeats.scheduler.healthy -and $runtime.heartbeats.worker.healthy) {
                    return $headers
                }
            }
        } catch {
            Start-Sleep -Milliseconds 250
        }
        Start-Sleep -Milliseconds 500
    }
    throw 'Installed API, Worker and scheduler did not become healthy'
}

function Wait-Run([string]$RunId, [hashtable]$Auth) {
    $deadline = [DateTimeOffset]::UtcNow.AddSeconds(60)
    do {
        $result = Invoke-RestMethod "$base/api/v1/runs/$($RunId)?user_id=demo-user" -Headers $Auth -TimeoutSec 5
        if ($result.status -eq 'succeeded') { return $result.result }
        if ($result.status -in @('failed','cancelled')) {
            throw "Installed run ended $($result.status) ($($result.error_code))"
        }
        Start-Sleep -Milliseconds 400
    } while ([DateTimeOffset]::UtcNow -lt $deadline)
    throw 'Installed run did not settle'
}

function Start-Workflow([hashtable]$Request, [hashtable]$Auth) {
    $Auth['Idempotency-Key'] = [guid]::NewGuid().ToString()
    $body = $Request | ConvertTo-Json -Depth 6 -Compress
    $run = Invoke-RestMethod "$base/api/v1/runs" -Method Post -Headers $Auth -ContentType 'application/json' -Body $body
    Wait-Run $run.id $Auth
}

function Stop-CareerLens($process) {
    $client = [IO.Pipes.NamedPipeClientStream]::new('.', $pipe, [IO.Pipes.PipeDirection]::InOut)
    try {
        $client.Connect(4000)
        $utf8 = [Text.UTF8Encoding]::new($false)
        $reader = [IO.StreamReader]::new($client, $utf8)
        $writer = [IO.StreamWriter]::new($client, $utf8)
        $writer.AutoFlush = $true
        $writer.WriteLine('{"command":"hello","params":{"protocol":1,"client":"installer-check"}}')
        $null = $reader.ReadLineAsync().WaitAsync([TimeSpan]::FromSeconds(8)).GetAwaiter().GetResult()
        $writer.WriteLine('{"command":"stop","params":{}}')
        $null = $reader.ReadLineAsync().WaitAsync([TimeSpan]::FromSeconds(8)).GetAwaiter().GetResult()
    } catch {
        Write-Warning 'Daemon control pipe did not acknowledge shutdown'
    } finally {
        $client.Dispose()
        if (-not $process.HasExited) { $process.Kill(); $process.WaitForExit() }
    }
    $deadline = [DateTimeOffset]::UtcNow.AddSeconds(15)
    while ([DateTimeOffset]::UtcNow -lt $deadline) {
        try { $null = Invoke-RestMethod "$base/health/live" -TimeoutSec 2 } catch { return }
        Start-Sleep -Milliseconds 400
    }
    throw 'Installed daemon is still serving after shutdown'
}

Install-CareerLens
$app = Start-CareerLens
try {
    $auth = Wait-CareerLens $app
    $anonymous = Invoke-WebRequest "$base/api/v1/agent/sessions?user_id=demo-user" -SkipHttpErrorCheck
    if ($anonymous.StatusCode -ne 401) { throw 'An installed private workspace accepted an anonymous request' }
    if ($VerifyWebView) {
        node (Join-Path $PSScriptRoot 'test-installed-ui.mjs') $webViewPort
        if ($LASTEXITCODE -ne 0) { throw 'Installed WebView test failed' }
    }
    $session = Invoke-RestMethod "$base/api/v1/agent/sessions" -Method Post -Headers $auth -ContentType 'application/json' -Body '{"user_id":"demo-user","title":"Installer smoke"}'
    $auth['Idempotency-Key'] = [guid]::NewGuid().ToString()
    $run = Invoke-RestMethod "$base/api/v1/agent/sessions/$($session.id)/runs" -Method Post -Headers $auth -ContentType 'application/json' -Body '{"user_id":"demo-user","text":"Find an item in this empty demo workspace."}'
    $agentResult = Wait-Run $run.id $auth
    $python = Join-Path $install 'runtime\python\python.exe'
    $database = Join-Path $data 'careerlens.sqlite3'
    $checkSlot = @'
import json
import sqlite3
import sys
with sqlite3.connect(sys.argv[1]) as db:
    row = db.execute(
        "select diagnostics from agent_runtime_slots where slot_id=?", (sys.argv[2],),
    ).fetchone()
    print(json.loads(row[0]).get("sandbox") if row else "")
'@
    $sandboxMode = & $python -E -c $checkSlot $database $agentResult.acknowledged.slot_id
    if ($LASTEXITCODE -ne 0 -or $sandboxMode -ne 'appcontainer') {
        throw 'Installed Agent did not run in AppContainer'
    }
    $evidenceBody = '{"user_id":"demo-user","content":"I used Python and SQL to analyze sales reports and check data quality."}'
    $evidence = Invoke-RestMethod "$base/api/v1/evidence/text" -Method Post -Headers $auth -ContentType 'application/json' -Body $evidenceBody
    if ($evidence.count -lt 1) { throw 'Installed evidence import failed' }
    $profile = Invoke-RestMethod "$base/api/v1/profiles/demo-user/rebuild" -Method Post -Headers $auth
    if ($profile.count -lt 1) { throw 'Installed profile rebuild failed' }
    $job = Start-Workflow @{
        user_id = 'demo-user'; operation = 'job_analysis'
        input = @{ title = 'Data analyst'; jd_text = 'Python and SQL for data quality and reporting.' }
    } $auth
    $report = Start-Workflow @{
        user_id = 'demo-user'; operation = 'report'; input = @{ job_analysis_id = $job.job_analysis_id }
    } $auth
    $markdown = Invoke-WebRequest "$base/api/v1/reports/$($report.report_id)/markdown" -Headers $auth
    if ($markdown.StatusCode -ne 200 -or -not $markdown.Content) { throw 'Report export failed' }
    $career = "$base/api/v1/career/demo-user"
    $projectId = [guid]::NewGuid().ToString()
    $dossier = @{
        expected_revision = 0
        basic_info = @{ name = '林澈'; headline = '数据分析' }
        entries = @(@{
            id = $projectId; section = 'project'; title = '销售数据质量检查'
            bullets = @('用 Python 和 SQL 核对 3 类销售记录。')
        })
    } | ConvertTo-Json -Depth 8
    Invoke-RestMethod "$career/dossier" -Method Put -Headers $auth -ContentType 'application/json; charset=utf-8' -Body $dossier | Out-Null
    $draftInput = @{ kind = 'resume'; analysis_id = $job.job_analysis_id } | ConvertTo-Json
    $draft = Invoke-RestMethod "$career/documents/draft" -Method Post -Headers $auth -ContentType 'application/json' -Body $draftInput
    $draft.content.sections[-1].lines += '在工作台补充的中文成果。'
    $documentBody = @{
        input = $draft.input; content = $draft.content
        dossier_revision = $draft.dossier_revision; deletion_epoch = $draft.deletion_epoch
        save_key = [guid]::NewGuid().ToString()
    } | ConvertTo-Json -Depth 12
    $document = Invoke-RestMethod "$career/documents" -Method Post -Headers $auth -ContentType 'application/json; charset=utf-8' -Body $documentBody
    $download = "$career/documents/$($document.id)/download"
    $docxPath = Join-Path $data 'installed-resume.docx'
    Invoke-WebRequest "${download}?format=docx" -Headers $auth -OutFile $docxPath
    $checkDocx = @'
import sys
from docx import Document
path = sys.argv[1]
document = Document(path)
assert any("在工作台补充的中文成果。" == p.text for p in document.paragraphs)
document.add_paragraph("本机编辑后可重新打开。")
document.save(path)
assert Document(path).paragraphs[-1].text == "本机编辑后可重新打开。"
'@
    & $python -E -X utf8 -c $checkDocx $docxPath
    if ($LASTEXITCODE -ne 0) { throw 'Installed DOCX edit and reopen failed' }
} finally {
    Stop-CareerLens $app
}

Install-CareerLens
$app = Start-CareerLens
try {
    $auth = Wait-CareerLens $app
    $retained = Invoke-RestMethod "$base/api/v1/agent/sessions/$($session.id)?user_id=demo-user" -Headers $auth -TimeoutSec 10
    if ($retained.title -ne 'Installer smoke') { throw 'Reinstallation lost the session' }
    $retainedResume = Invoke-RestMethod "${download}?format=md" -Headers $auth -TimeoutSec 10
    if ($retainedResume -notlike '*在工作台补充的中文成果。*') { throw 'Reinstallation lost the résumé' }
} finally {
    Stop-CareerLens $app
}

$uninstall = Join-Path $install 'uninstall.exe'
if (-not (Test-Path -LiteralPath $uninstall -PathType Leaf)) { throw 'NSIS uninstaller is missing' }
$removal = Start-Process -FilePath $uninstall -ArgumentList '/S' -PassThru -WindowStyle Hidden
if (-not $removal.WaitForExit(90000) -or $removal.ExitCode -ne 0) { throw 'Uninstall failed' }
if (-not (Test-Path -LiteralPath (Join-Path $data 'careerlens.sqlite3'))) { throw 'Uninstall removed user data' }
Write-Output 'Verified authenticated local services, Agent Run, report and resume exports, reinstall and uninstall.'
