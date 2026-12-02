# prepare.ps1 v2 — native toolchain prepare + translator build, NO bash.
# Native branch: toolchain prepare and translator build configuration.
# v2: tolerant cxx_flags cache reader (meaning-based, survives 4/5-line and
# bash-written caches) and a 5-line writer via [IO.File]::WriteAllLines, which
# keeps empty lines (Set-Content dropped the leading empty CXX line once).
[CmdletBinding()] param([string]$Root = (Split-Path -Parent $PSScriptRoot))
$ErrorActionPreference = 'Stop'
$build = Join-Path $Root 'build'
$tools = Join-Path $build 'tools'
$pt    = Join-Path $Root 'tools\portable'
$cxxCache = Join-Path $build 'cxx_flags'
$scripts = Join-Path $Root 'scripts'

function Get-Stamp($p){ $i=Get-Item -LiteralPath $p; "$($i.Length) $([DateTimeOffset]::new($i.LastWriteTimeUtc).ToUnixTimeSeconds())" }
function Read-CxxCache($path) {
  $o = @{ bin=''; stdlib=''; probe=''; stamp='' }
  if (Test-Path -LiteralPath $path) {
    foreach ($ln in @(Get-Content -LiteralPath $path)) {
      if ($ln -eq 'clang-vector') { $o.probe='clang-vector'; continue }
      if ($ln -eq '-stdlib=libc++') { $o.stdlib=$ln; continue }
      if ($ln -match '^\d+ \d+$') { $o.stamp=$ln; continue }
      if ((-not $o.bin) -and $ln -and (Test-Path -LiteralPath $ln)) { $o.bin=$ln }
    }
  }
  return $o
}

$savedPath=$env:PATH; $savedCxx=$env:CXX; $savedCxxf=$env:CXXFLAGS; $savedCc=$env:PS2_CCACHE
try {
  $env:PATH = ((@(
    (Join-Path $pt 'llvm-mingw\bin'),
    (Join-Path $pt 'cmake\bin'),
    (Join-Path $pt 'ninja'),
    (Join-Path $pt 'python'),
    ($env:SystemRoot + '\System32')
  ) | Where-Object { Test-Path $_ }) -join ';')
  $env:CXX = ''; $env:CXXFLAGS = ''; $env:PS2_CCACHE = '0'
  # third_party for the native runner (Windows branch).
  # Idempotent: each component fetches only when its probe file is absent, so a machine
  # that already carries third_party (the released zip) skips the network entirely.
  # wgpu-native and SDL2 are fatal if unfetchable; DXC is optional (FXC fallback).
  & (Join-Path $scripts 'fetch.ps1') -Root $Root

  $probeSrc = ((@(
    '#ifndef __clang__','#error not clang','#endif','#include <format>',
    'typedef int v4i __attribute__((vector_size(16)));','int main() {',
    '  v4i a = {1, 2, 3, 4};',
    '  return __builtin_reduce_or(__builtin_elementwise_min(a, a)) != 7 || std::format("{}", 1).size() != 1;',
    '}')) -join "`n") + "`n"

  $cc = Read-CxxCache $cxxCache
  $cxxBin=''; $cxxStdlib=''
  $reuse = ($cc.bin -and $cc.probe -eq 'clang-vector' -and (Test-Path -LiteralPath $cc.bin) -and ($cc.stamp -eq (Get-Stamp $cc.bin)))
  if ($reuse) {
    $cxxBin = $cc.bin; $cxxStdlib = $cc.stdlib
  } else {
    $pd = Join-Path $env:TEMP ('cxxprobe_' + [guid]::NewGuid().ToString('N').Substring(0,8))
    New-Item -ItemType Directory -Path $pd -Force | Out-Null
    $tCpp = Join-Path $pd 't.cpp'; $tExe = Join-Path $pd 't.exe'; $tErr = Join-Path $pd 'err.txt'
    [IO.File]::WriteAllText($tCpp, $probeSrc, (New-Object Text.UTF8Encoding $false))
    $cands = @()
    if ($env:CXX) { $cands += $env:CXX }
    $all = @(Get-Command 'clang++*' -ErrorAction SilentlyContinue)
    $ver = @($all | Where-Object { $_.Name -match '^clang\+\+-\d+' } |
             Sort-Object { [int]([regex]::Match($_.Name,'clang\+\+-(\d+)').Groups[1].Value) } -Descending |
             Select-Object -ExpandProperty Source -Unique)
    $cands += $ver; $cands += 'clang++'
    foreach ($c in $cands) {
      $cmd = Get-Command $c -ErrorAction SilentlyContinue
      if (-not $cmd) { continue }
      foreach ($std in @('', '-stdlib=libc++')) {
        $a = @('-std=c++20'); if ($std) { $a += $std }; $a += @($tCpp,'-o',$tExe)
        $eapS = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
        & $cmd.Source @a 2> $tErr | Out-Null
        $rc = $LASTEXITCODE
        $ErrorActionPreference = $eapS
        if ($rc -eq 0) {
          $r = (Get-Command $c).Source
          if (Test-Path -LiteralPath ($r + '.exe')) { $r = $r + '.exe' }
          $cxxBin = $r; $cxxStdlib = $std; break
        }
      }
      if ($cxxBin) { break }
    }
    Remove-Item -LiteralPath $pd -Recurse -Force -ErrorAction SilentlyContinue
    if (-not $cxxBin) { throw 'no clang C++ with <format> and the vector builtins (need llvm-mingw or set CXX)' }
    New-Item -ItemType Directory -Path $build -Force | Out-Null
    [IO.File]::WriteAllLines($cxxCache, @(([string]$env:CXX), $cxxBin, (Get-Stamp $cxxBin), ([string]$cxxStdlib), 'clang-vector'))
  }

  $parts = @($env:CXXFLAGS, $cxxStdlib, '') | Where-Object { $_ -and $_.Trim() }
  $cxxAll = ($parts -join ' ')
  $cmakeArgs = @('-S',$Root,'-B',$tools,'-G','Ninja','-DCMAKE_BUILD_TYPE=Release',
                 "-DCMAKE_CXX_COMPILER=$cxxBin","-DCMAKE_CXX_FLAGS=$cxxAll")
  New-Item -ItemType Directory -Path $tools -Force | Out-Null
  $cmakeExe = Join-Path $pt 'cmake\bin\cmake.exe'
  $eap1 = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
  & $cmakeExe @cmakeArgs > (Join-Path $tools 'cmake-prepare.log') 2>&1
  $rcC = $LASTEXITCODE
  & (Join-Path $pt 'ninja\ninja.exe') -C $tools eerecomp vurecomp > (Join-Path $tools 'ninja-prepare.log') 2>&1
  $rcN = $LASTEXITCODE
  $ErrorActionPreference = $eap1
  if ($rcC -ne 0) { Get-Content (Join-Path $tools 'cmake-prepare.log') -Tail 30; throw 'cmake configure build/tools failed' }
  if ($rcN -ne 0) { Get-Content (Join-Path $tools 'ninja-prepare.log') -Tail 30; throw 'build eerecomp/vurecomp failed' }
  Write-Host '== ready'
} finally {
  $env:PATH=$savedPath
  if ($savedCxx) { $env:CXX=$savedCxx } else { Remove-Item Env:CXX -EA SilentlyContinue }
  if ($savedCxxf) { $env:CXXFLAGS=$savedCxxf } else { Remove-Item Env:CXXFLAGS -EA SilentlyContinue }
  if ($savedCc) { $env:PS2_CCACHE=$savedCc } else { Remove-Item Env:PS2_CCACHE -EA SilentlyContinue }
}