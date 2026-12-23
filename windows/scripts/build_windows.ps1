param([string]$Version = "0.1.35", [string]$TestModel = "", [string]$TestAudio = "")
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root
if (!(Test-Path "Helpers/whisper-cli.exe")) { throw "Place whisper-cli.exe and its DLLs in windows/Helpers first" }
$VadModel = "Helpers/ggml-silero-v5.1.2.bin"
$VadHash = "29940d98d42b91fbd05ce489f3ecf7c72f0a42f027e4875919a28fb4c04ea2cf"
if (!(Test-Path $VadModel)) {
    Invoke-WebRequest -Uri "https://huggingface.co/ggml-org/whisper-vad/resolve/9ffd54a1e1ee413ddf265af9913beaf518d1639b/ggml-silero-v5.1.2.bin" -OutFile $VadModel
}
if ((Get-FileHash $VadModel -Algorithm SHA256).Hash.ToLower() -ne $VadHash) { throw "Voice detection model hash mismatch" }
$LlamaUrl = "https://github.com/ggml-org/llama.cpp/releases/download/b13355/llama-b13355-bin-win-cpu-x64.zip"
$LlamaSha = "63ccde3d7ab97c0d8e9dfcead4d800dfe32d4fdd23c761b6d66bf1f04f44ad7d"
$LlamaBytes = 27350080
$LlamaZip = Join-Path $env:TEMP "llama-b13355-bin-win-cpu-x64.zip"
$LlamaReady = $false
if (Test-Path $LlamaZip) {
    $LlamaItem = Get-Item $LlamaZip
    if ($LlamaItem.Length -eq $LlamaBytes -and (Get-FileHash $LlamaZip -Algorithm SHA256).Hash.ToLower() -eq $LlamaSha) {
        $LlamaReady = $true
    }
}
if (-not $LlamaReady) { Invoke-WebRequest -Uri $LlamaUrl -OutFile $LlamaZip }
if ((Get-Item $LlamaZip).Length -ne $LlamaBytes) { throw "llama.cpp zip size mismatch" }
if ((Get-FileHash $LlamaZip -Algorithm SHA256).Hash.ToLower() -ne $LlamaSha) { throw "llama.cpp zip hash mismatch" }
$LlamaStage = Join-Path $env:TEMP "ipta-llama-b13355"
if (Test-Path $LlamaStage) { Remove-Item -Recurse -Force $LlamaStage }
Expand-Archive -Path $LlamaZip -DestinationPath $LlamaStage -Force
$LlamaDest = Join-Path $Root "Helpers/llama"
New-Item -ItemType Directory -Force -Path $LlamaDest | Out-Null
Get-ChildItem $LlamaDest -File -ErrorAction SilentlyContinue | Remove-Item -Force
$WhisperDll = Join-Path $Root "Helpers/ggml.dll"
$WhisperHash = $null
if (Test-Path $WhisperDll) { $WhisperHash = (Get-FileHash $WhisperDll -Algorithm SHA256).Hash }
$LlamaNames = @(
    "llama-server.exe", "llama-server-impl.dll", "llama-common.dll", "llama.dll",
    "mtmd.dll", "ggml.dll", "ggml-base.dll", "libomp.dll"
)
$LlamaFiles = Get-ChildItem $LlamaStage -Recurse -File
foreach ($Name in $LlamaNames) {
    $Hit = $LlamaFiles | Where-Object { $_.Name -eq $Name } | Select-Object -First 1
    if (-not $Hit) { throw "llama.cpp archive missing $Name" }
    Copy-Item $Hit.FullName (Join-Path $LlamaDest $Name)
}
$CpuBackends = @($LlamaFiles | Where-Object { $_.Name -like "ggml-cpu-*.dll" })
if ($CpuBackends.Count -lt 1) { throw "llama.cpp archive missing CPU backends" }
foreach ($Cpu in $CpuBackends) { Copy-Item $Cpu.FullName (Join-Path $LlamaDest $Cpu.Name) }
if (Test-Path (Join-Path $Root "Helpers/llama-server.exe")) { throw "llama-server.exe must stay inside Helpers/llama" }
if ($WhisperHash -and (Get-FileHash $WhisperDll -Algorithm SHA256).Hash -ne $WhisperHash) { throw "whisper ggml.dll was replaced" }
if (-not (Test-Path (Join-Path $LlamaDest "llama-server.exe"))) { throw "llama-server.exe was not staged" }
$LlamaExe = Join-Path $LlamaDest "llama-server.exe"
# pwsh treats native stderr as a terminating error when ErrorActionPreference is Stop.
# llama-server --version writes its banner there and still exits 0.
$SavedNativePreference = $PSNativeCommandUseErrorActionPreference
$PSNativeCommandUseErrorActionPreference = $false
try {
    & $LlamaExe --version
    if ($LASTEXITCODE -ne 0) { throw "llama-server.exe --version failed: $LASTEXITCODE" }
} finally {
    $PSNativeCommandUseErrorActionPreference = $SavedNativePreference
}
python -m pip install -r requirements-windows.txt pyinstaller==6.22.3
if ($LASTEXITCODE -ne 0) { throw "Dependency install failed" }
$PyArgs = @(
    "-m", "PyInstaller", "--noconfirm", "--clean", "--onefile", "--windowed",
    "--name", "Ipta-$Version-windows", "--icon", "ipta.ico", "--add-data", "ipta.ico;.",
    "--additional-hooks-dir", "hooks",
    "--add-data", "../LICENSE;.", "--add-data", "../THIRD_PARTY_NOTICES.md;.", "--add-data", "../licenses;licenses"
)
Get-ChildItem (Join-Path $Root "Helpers") -File | ForEach-Object { $PyArgs += @("--add-binary", "$($_.FullName);Helpers") }
Get-ChildItem $LlamaDest -File | ForEach-Object { $PyArgs += @("--add-binary", "$($_.FullName);Helpers/llama") }
$PyArgs += "ipta_win/__main__.py"
python @PyArgs
if ($LASTEXITCODE -ne 0) { throw "Build failed" }
$Exe = Join-Path $Root "dist/Ipta-$Version-windows.exe"
python ../Scripts/check_notices.py --exe $Exe
if ($LASTEXITCODE -ne 0) { throw "Third-party notice check failed" }
$Report = Join-Path $Root "dist/selftest.txt"
$env:IPTA_SUPPORT_DIR = Join-Path $env:TEMP "ipta-package-selftest"
$TestArgs = @("--selftest-output", "`"$Report`"")
if ($TestModel -or $TestAudio) {
    if (!(Test-Path $TestModel) -or !(Test-Path $TestAudio)) { throw "Both test model and audio are required" }
    $TestArgs += @("--selftest-model", "`"$TestModel`"", "--selftest-audio", "`"$TestAudio`"")
}
$Test = Start-Process -FilePath $Exe -ArgumentList $TestArgs -Wait -PassThru
Get-Content $Report
if ($Test.ExitCode -ne 0) { throw "Packaged selftest failed: $($Test.ExitCode)" }
(Get-FileHash $Exe -Algorithm SHA256).Hash.ToLower() + "  " + (Split-Path $Exe -Leaf) | Set-Content "$Exe.sha256"
Copy-Item (Join-Path $Root "Windows-start-guide.html") (Join-Path $Root "dist/Windows-start-guide.html")
Copy-Item "../THIRD_PARTY_NOTICES.md" (Join-Path $Root "dist/THIRD_PARTY_NOTICES.md")
Write-Host $Exe
