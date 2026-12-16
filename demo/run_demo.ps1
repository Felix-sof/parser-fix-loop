# Kayit icin demo akisi. Calistirma (repo kokunden):
#   powershell -ExecutionPolicy Bypass -File demo\run_demo.ps1
# Prova icin, Enter beklemeden:  ... -File demo\run_demo.ps1 -NoPause
# Canli siteye baglanmaz, model cagirmaz (kota harcamaz), GitHub'a yazmaz.
param([switch]$NoPause)

$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding $false
$env:PYTHONIOENCODING = "utf-8"
$env:PYTHONUTF8 = "1"
Set-Location (Join-Path $PSScriptRoot "..")

# --- Gizli bilgi kontrolu: adi KEY/TOKEN/SECRET/PASSWORD iceren her degisken ---------------
# Degerleri maskeleme icin saklanir, sonra bu pencerenin ortamindan silinir. Deger yazilmaz.
$secretValues = @()
foreach ($item in Get-ChildItem env: | Where-Object { $_.Name -match "KEY|TOKEN|SECRET|PASSWORD" }) {
    if ($item.Value.Length -ge 8) { $secretValues += $item.Value }
    Remove-Item "env:$($item.Name)"
}
$secretPattern = "AIza[\w-]{20,}|gh[pousr]_\w{20,}|github_pat_\w{20,}|sk-[\w-]{20,}|Bearer\s+[\w.-]{12,}"

function Show-Line([string]$line) {
    foreach ($value in $secretValues) { $line = $line.Replace($value, "***") }
    $line = $line -replace $secretPattern, "***"
    $color = "Gray"
    if ($line -match "^(KIRMIZI|FAILED|HATA)|FAIL$|^\s+- |^-") { $color = "Red" }
    elseif ($line -match "PASS|^SONUÇ: success|^\+") { $color = "Green" }
    elseif ($line -match "^KAYITLI") { $color = "Yellow" }
    Write-Host $line -ForegroundColor $color
}

function Invoke-Demo([string]$script, [string[]]$arguments) {
    & uv run --quiet python -u "demo/$script" @arguments | ForEach-Object { Show-Line $_ }
    if ($LASTEXITCODE -ne 0) {
        Write-Host "Demo durdu: $script $arguments" -ForegroundColor Red
        exit 1
    }
}

function Show-Title([string]$title) {
    if ($NoPause) { Write-Host "" } else { Clear-Host }
    Write-Host $title -ForegroundColor Cyan
    Write-Host ("-" * $title.Length) -ForegroundColor Cyan
}

function Wait-Enter {
    if (-not $NoPause) { Write-Host ""; [void](Read-Host "Enter") }
}

Show-Title "parser-fix-loop: bozulan parser'ı düzelten, kendini denetleyen döngü"
Write-Host "Gizli değişken kontrolü: $($secretValues.Count) değer gizlendi, hiçbiri ekrana yazılmaz."
Write-Host "Kayıtlı sayfa kullanılır. Canlı site yok, model çağrısı yok, GitHub'a yazma yok."
Wait-Enter

Show-Title "ADIM 1 — Site değişti, canary testi kırmızı"
Invoke-Demo "break_parser.py" @("--mode", "rename")
Invoke-Demo "steps.py" @("canary")
Wait-Enter

Show-Title "ADIM 2 — Önce modelsiz düzeltme, yetmezse LLM"
Invoke-Demo "steps.py" @("fix")
Wait-Enter
Invoke-Demo "steps.py" @("fallback")
Wait-Enter

Show-Title "ADIM 3 — Bağımsız doğrulama"
Invoke-Demo "steps.py" @("verify")
Wait-Enter

Show-Title "ADIM 4 — Diff guard kötü yamayı reddediyor"
Invoke-Demo "steps.py" @("guard")
Wait-Enter

Show-Title "ADIM 5 — Eval sonuçları"
Invoke-Demo "steps.py" @("evals")
Wait-Enter

Show-Title "ADIM 6 — Ledger: token ve maliyet"
Invoke-Demo "steps.py" @("ledger")
Wait-Enter

Show-Title "ADIM 7 — Son karar insanda"
Write-Host "Döngü doğrulanan düzeltmeyi PR olarak açar, asla merge etmez."
Write-Host "Tarayıcı: https://github.com/Felix-sof/parser-fix-loop/pull/5"
Wait-Enter

Invoke-Demo "restore_parser.py" @()
