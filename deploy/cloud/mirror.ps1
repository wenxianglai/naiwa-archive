# 用独立进程运行，只拉取最近一份通过完整性检查的云端快照。
$ErrorActionPreference = 'Stop'
$restic = (Get-Command restic -CommandType Application -ErrorAction Stop).Source
foreach ($key in @('RESTIC_REPOSITORY', 'RESTIC_FROM_REPOSITORY', 'RESTIC_PASSWORD', 'RESTIC_FROM_PASSWORD', 'AWS_ACCESS_KEY_ID', 'AWS_SECRET_ACCESS_KEY')) {
    if ([string]::IsNullOrWhiteSpace([Environment]::GetEnvironmentVariable($key))) {
        throw "缺少环境变量 $key"
    }
}
if ($env:RESTIC_FROM_REPOSITORY -notmatch '^s3:https://' -or
    ![IO.Path]::IsPathFullyQualified($env:RESTIC_REPOSITORY) -or
    !(Test-Path -LiteralPath (Join-Path $env:RESTIC_REPOSITORY 'config') -PathType Leaf)) {
    throw '需要现有的本地仓库和远端 S3 仓库'
}
$env:AWS_DEFAULT_REGION = 'auto'
$tags = 'naiwa-production,naiwa-verified'
$env:RESTIC_PASSWORD, $localPassword = $env:RESTIC_FROM_PASSWORD, $env:RESTIC_PASSWORD
try {
    $raw = & $restic --repo $env:RESTIC_FROM_REPOSITORY snapshots --host naiwa-production --tag $tags --group-by host --latest 1 --json
    if ($LASTEXITCODE) { throw '无法列出远端快照' }
    $latest = @($raw | ConvertFrom-Json | ForEach-Object { $_.snapshots })
} finally {
    $env:RESTIC_PASSWORD = $localPassword
}
if ($latest.Count -ne 1 -or $latest[0].id -notmatch '^[0-9a-f]{64}$') { throw '无法确定唯一的最新已验证快照' }
$id = $latest[0].id
$original = $latest[0].original ?? $id
if ($original -notmatch '^[0-9a-f]{64}$') { throw '远端快照来源无效' }
& $restic copy $id --quiet
if ($LASTEXITCODE) { throw '快照复制失败' }
$raw = & $restic snapshots --host naiwa-production --tag $tags --json
if ($LASTEXITCODE) { throw '无法列出本地快照' }
$found = @($raw | ConvertFrom-Json | Where-Object { ($_.original ?? $_.id) -eq $original })
if (!$found.Count) { throw '本地快照核对失败' }
"$(Get-Date -Format o) copied $id"
