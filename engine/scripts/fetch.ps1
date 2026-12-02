# fetch.ps1 — third_party for the NATIVE runner, no bash. Mirrors the former scripts/fetch_lib.sh
# + renderer, library and compiler fetch helpers, plus the setup dispatch.
# (Windows branch). Pinned versions and SHA-256 are copied from those bodies verbatim;
# a future bump is a one-line edit here, exactly as ${1:-pinned} was there.
# Deliberate deviations from bash (correct, not hacky):
#   Expand-Archive instead of unzip/tar.exe (PowerShell-native, Unicode-safe; bash used
#     tar only because MinGit has no unzip).
#   curl -sS (silence the progress meter in captured logs; retry/stall flags unchanged).
#   flatten derived from WHERE the probe file lands, not from a hardcoded wrapper name
#     (archive layout can vary; flatten to the probe path after extraction).
[CmdletBinding()] param(
  [string]$Root = (Split-Path -Parent $PSScriptRoot),
  [string]$WgpuVersion = '', [string]$WgpuSha = '',
  [string]$Sdl2Version = '', [string]$Sdl2Sha = '',
  [string]$DxcVersion = '', [string]$DxcFile = '', [string]$DxcSha = ''
)
$ErrorActionPreference = 'Stop'
$here      = (Resolve-Path -LiteralPath $Root).Path
$downloads = Join-Path $here 'downloads'
$tp        = Join-Path $here 'third_party'

function Get-ShaLower($p){ (Get-FileHash -LiteralPath $p -Algorithm SHA256).Hash.ToLower() }

$curlExe = $null
$cc = Get-Command curl.exe -EA SilentlyContinue
if ($cc) { $curlExe = $cc.Source }
if (-not $curlExe) { throw 'curl.exe not found (Windows 10 1803+ ships it in System32)' }
# PS 5.1 turns native stderr into a terminating error under EAP=Stop; guard the --help probe.
$eapSave = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
$helpOut = ''
try { $helpOut = ((& $curlExe --help all 2>&1) -join "`n") } catch { $helpOut = '' }
if (-not $helpOut) { try { $helpOut = ((& $curlExe --help 2>&1) -join "`n") } catch { $helpOut = '' } }
$ErrorActionPreference = $eapSave
$retryAll = $false
if ($helpOut -match '--retry-all-errors') { $retryAll = $true }

function Invoke-Download($label, $dir, $out, $url, $expectSha) {
  $name = ($url -split '/')[-1]
  $hand = Join-Path $downloads $name
  if (Test-Path -LiteralPath $hand) {
    $hs = Get-ShaLower $hand
    if ($hs -eq $expectSha) {
      New-Item -ItemType Directory -Path $dir -Force | Out-Null
      Copy-Item -LiteralPath $hand -Destination (Join-Path $dir $out) -Force
      Write-Host "$label : using the file saved by hand : $hand"
      return $true
    }
    Write-Host "$label : ignoring $hand (sha $hs != expected); downloading" -ForegroundColor Yellow
  }
  New-Item -ItemType Directory -Path $dir -Force | Out-Null
  $dest = Join-Path $dir $out
  $a = @('-sS','-fL','--retry','5','--retry-delay','5','--connect-timeout','30','--speed-limit','1000','--speed-time','60')
  if ($retryAll) { $a += '--retry-all-errors' }
  $a += @('-o', $out, $url)
  # run inside $dir with a plain -o name: the same ANSI-codepage workaround bash used.
  $p = Start-Process -FilePath $curlExe -ArgumentList $a -WorkingDirectory $dir -NoNewWindow -Wait -PassThru
  if ($p.ExitCode -ne 0 -or -not (Test-Path -LiteralPath $dest)) {
    Remove-Item -LiteralPath $dest -Force -EA SilentlyContinue
    Write-Host "$label : download failed : $url" -ForegroundColor Red
    Write-Host "  to get it by hand : open the link, save as $name, put it into $downloads, then run again (Try again)."
    return $false
  }
  $got = Get-ShaLower $dest
  if ($got -ne $expectSha) {
    Remove-Item -LiteralPath $dest -Force -EA SilentlyContinue
    Write-Host "$label : wrong SHA-256 $got (expected $expectSha)" -ForegroundColor Red
    return $false
  }
  Write-Host "$label : verified SHA-256 $got"
  return $true
}

function Expand-Zip($zip, $dest) { Expand-Archive -LiteralPath $zip -DestinationPath $dest -Force }

function Flatten-ToProbe($root, $probeRel) {
  # probeRel like 'lib/libwgpu_native.a'. No-op when it already sits at $root\probeRel.
  # Otherwise locate the probe anywhere under $root and lift the wrapper that holds it.
  $direct = Join-Path $root ($probeRel -replace '/','\')
  if (Test-Path -LiteralPath $direct) { return }
  $leaf = Split-Path -Leaf ($probeRel -replace '/','\')
  $hit = @(Get-ChildItem -LiteralPath $root -Recurse -File -Filter $leaf -EA SilentlyContinue | Select-Object -First 1)
  if (-not $hit) { throw "flatten : $leaf not found under $root" }
  $probeDir = Split-Path -Parent $hit[0].FullName     # .../lib
  $wrapper  = Split-Path -Parent $probeDir            # the dir whose children become the new root
  if ($wrapper -eq $root) { return }
  Get-ChildItem -LiteralPath $wrapper -Force | ForEach-Object { Move-Item -LiteralPath $_.FullName -Destination $root -Force }
  $cur = $wrapper
  while ($cur -and $cur -ne $root -and (Test-Path -LiteralPath $cur)) {
    if (@(Get-ChildItem -LiteralPath $cur -Force -EA SilentlyContinue).Count -eq 0) {
      Remove-Item -LiteralPath $cur -Force -EA SilentlyContinue
      $cur = Split-Path -Parent $cur
    }
    if ($cur -and $cur -ne $root -and (Test-Path -LiteralPath $cur) -and @(Get-ChildItem -LiteralPath $cur -Force -EA SilentlyContinue).Count -gt 0) { break }
  }
}

function Fetch-Wgpu {
  $ver = $WgpuVersion; if (-not $ver) { $ver = 'v29.0.1.1' }
  $sha = $WgpuSha
  if (-not $sha -and $ver -eq 'v29.0.1.1') { $sha = 'd471e3614733c1d4ddd61bfd19868356477d0d37bf531bf8c6cb64a7f579bd2a' }
  if (-not $sha) { throw "renderer library : no SHA-256 known for $ver : pass -WgpuSha" }
  $target = Join-Path $tp 'wgpu-native'
  if ((Test-Path -LiteralPath (Join-Path $target 'lib\libwgpu_native.a')) -and (Test-Path -LiteralPath (Join-Path $target 'include\webgpu\webgpu.h'))) {
    Write-Host 'renderer library : already present, offline skip'
    return $true
  }
  $url = "https://github.com/gfx-rs/wgpu-native/releases/download/$ver/wgpu-windows-x86_64-gnu-release.zip"
  if (-not (Invoke-Download 'wgpu-native' $target 'wgpu.zip' $url $sha)) { return $false }
  Expand-Zip (Join-Path $target 'wgpu.zip') $target
  Remove-Item -LiteralPath (Join-Path $target 'wgpu.zip') -Force -EA SilentlyContinue
  Flatten-ToProbe $target 'lib/libwgpu_native.a'
  Write-Host "renderer library $ver in $target"
  return $true
}

function Fetch-Sdl2 {
  $ver = $Sdl2Version; if (-not $ver) { $ver = '2.32.10' }
  $sha = $Sdl2Sha
  if (-not $sha -and $ver -eq '2.32.10') { $sha = 'f15cff5fca62ec9381a016ef1d42a95c638cd72d2f226ba5781c76fe43dbd1ac' }
  if (-not $sha) { throw "window library : no SHA-256 known for $ver : pass -Sdl2Sha" }
  $target = Join-Path $tp 'sdl2'
  if (Test-Path -LiteralPath (Join-Path $target 'lib\libSDL2.dll.a')) {
    Write-Host 'window library : already present, offline skip'
    return $true
  }
  $url = "https://github.com/libsdl-org/SDL/releases/download/release-$ver/SDL2-devel-$ver-mingw.zip"
  if (-not (Invoke-Download 'SDL2' $target 'sdl2.zip' $url $sha)) { return $false }
  Expand-Zip (Join-Path $target 'sdl2.zip') $target
  Remove-Item -LiteralPath (Join-Path $target 'sdl2.zip') -Force -EA SilentlyContinue
  Flatten-ToProbe $target 'lib/libSDL2.dll.a'
  Write-Host "window library $ver in $target"
  return $true
}

function Fetch-Dxc {
  $ver = $DxcVersion; if (-not $ver) { $ver = 'v1.9.2609' }
  $file = $DxcFile; if (-not $file) { $file = 'dxc_2026_09_29.zip' }
  $sha = $DxcSha
  if (-not $sha -and $ver -eq 'v1.9.2609' -and $file -eq 'dxc_2026_09_29.zip') { $sha = 'ad31b1fc8443175d204f77a611fdb3ef2ec42759bdc2f1167368de24a4a7e7f1' }
  if (-not $sha) { throw "shader compiler : no SHA-256 known for $ver/$file : pass -DxcSha" }
  $target = Join-Path $tp 'dxc'
  if ((Test-Path -LiteralPath (Join-Path $target 'dxcompiler.dll')) -and (Test-Path -LiteralPath (Join-Path $target 'dxil.dll'))) {
    Write-Host 'shader compiler : already present, offline skip'
    return $true
  }
  $url = "https://github.com/microsoft/DirectXShaderCompiler/releases/download/$ver/$file"
  if (-not (Invoke-Download 'dxc' $target 'dxc.zip' $url $sha)) { return $false }
  $unp = Join-Path $target 'unpacked'
  Remove-Item -LiteralPath $unp -Recurse -Force -EA SilentlyContinue
  New-Item -ItemType Directory -Path $unp -Force | Out-Null
  Expand-Zip (Join-Path $target 'dxc.zip') $unp
  Remove-Item -LiteralPath (Join-Path $target 'dxc.zip') -Force -EA SilentlyContinue
  foreach ($f in 'dxcompiler.dll','dxil.dll') {
    $src = @(Get-ChildItem -LiteralPath $unp -Recurse -File -Filter $f -EA SilentlyContinue | Where-Object { $_.FullName -match 'x64' } | Select-Object -First 1)
    if (-not $src) { Write-Host "shader compiler : $f not found in the download" -ForegroundColor Red; return $false }
    Copy-Item -LiteralPath $src[0].FullName -Destination (Join-Path $target $f) -Force
  }
  $lic = @(Get-ChildItem -LiteralPath $unp -Recurse -File -EA SilentlyContinue | Where-Object { $_.Name -match '^LICEN[CS]E.*\.txt$' } | Select-Object -First 1)
  if ($lic) { Copy-Item -LiteralPath $lic[0].FullName -Destination (Join-Path $tp 'dxc' | Join-Path -ChildPath $lic[0].Name) -Force }
  Remove-Item -LiteralPath $unp -Recurse -Force -EA SilentlyContinue
  Write-Host "Shader compiler $ver in $target"
  return $true
}

# dispatch: renderer fatal, library fatal, compiler optional.
$wgpuProbe = Join-Path $tp 'wgpu-native\lib\libwgpu_native.a'
if (-not (Test-Path -LiteralPath $wgpuProbe)) {
  Write-Host '== fetching renderer library for the native runner'
  if (-not (Fetch-Wgpu)) { throw 'renderer library fetch failed' }
}
$sdlProbe = Join-Path $tp 'sdl2\lib\libSDL2.dll.a'
if (-not (Test-Path -LiteralPath $sdlProbe)) {
  Write-Host '== fetching SDL2 for the native runner'
  if (-not (Fetch-Sdl2)) { throw 'SDL2 fetch failed' }
}
$dxcProbe = Join-Path $tp 'dxc\dxcompiler.dll'
if (-not (Test-Path -LiteralPath $dxcProbe)) {
  Write-Host '== fetching the DXC shader compiler for the native runner'
  if (-not (Fetch-Dxc)) { Write-Host 'DXC not available : Direct3D 12 will use FXC' -ForegroundColor Yellow }
}
Write-Host 'third_party ready'