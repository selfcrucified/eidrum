# Authorized Wrangler session is required. Do not copy Cloudflare tokens into chat.
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Set-Location $PSScriptRoot
$identity = & npx.cmd --yes wrangler@4 whoami 2>&1 | Out-String
if($LASTEXITCODE -ne 0 -or $identity -match "not authenticated|not logged in|wrangler login"){throw 'Wrangler authentication required.'}
Write-Output 'Wrangler authenticated.'
& "$root\.venv\Scripts\python.exe" "$PSScriptRoot\prepare_keys.py"
if($LASTEXITCODE -ne 0){throw 'Failed to prepare keys.'}
$secretFile = Join-Path $root 'data\mobile-deploy-secrets.json'
try {
    & npx.cmd --yes wrangler@4 deploy
    if($LASTEXITCODE -ne 0){throw 'Worker deployment failed.'}
    & npx.cmd --yes wrangler@4 secret bulk $secretFile
    if($LASTEXITCODE -ne 0){throw 'Worker secrets failed.'}
} finally {
    if(Test-Path $secretFile){Remove-Item -LiteralPath $secretFile}
}
Write-Output 'Cloudflare deployment complete. Verify unauthorized API returns 401 before starting the host.'
