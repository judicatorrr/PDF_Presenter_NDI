param(
    [string] $ReleasePath = "dist\PDF Presenter NDI",
    [switch] $SkipDefenderScan
)
$ErrorActionPreference = 'Stop'
$base = Split-Path -Parent $MyInvocation.MyCommand.Path
$target = Join-Path $base $ReleasePath
if (-not (Test-Path -LiteralPath $target)) {
    throw "Release path not found: $target"
}
$resolved = (Resolve-Path -LiteralPath $target).Path
$files = @(Get-ChildItem -LiteralPath $resolved -File -Recurse)
if ($files.Count -eq 0) { throw 'No files found in release path.' }
$hashOut = Join-Path $base 'SHA256SUMS.txt'
$files | ForEach-Object {
    $h = Get-FileHash -LiteralPath $_.FullName -Algorithm SHA256
    $relative = $_.FullName.Substring($resolved.Length).TrimStart('\')
    "{0}  {1}" -f $h.Hash, $relative
} | Set-Content -LiteralPath $hashOut -Encoding UTF8
Write-Host "SHA-256 manifest: $hashOut"
if (-not $SkipDefenderScan) {
    if (-not (Get-Command Start-MpScan -ErrorAction SilentlyContinue)) {
        Write-Warning 'Microsoft Defender scan cmdlet unavailable. Scan manually with your installed security product.'
    } else {
        Write-Host 'Starting Microsoft Defender custom scan...'
        Start-MpScan -ScanType CustomScan -ScanPath $resolved
        Write-Host 'Scan command completed. Inspect Windows Security > Protection history for detections.'
    }
}
Write-Host 'Do not publish if there is any unresolved detection.'
