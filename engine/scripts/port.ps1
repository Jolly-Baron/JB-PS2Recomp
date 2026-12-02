# port.ps1 — native port pipeline, NO bash. FULL: [1/6]..[6/6], exit 0 on success.
# v5.1 fixes over the v5 draft: (A) Invoke-Native stdin truly optional (two call
# shapes, no phantom temp file); (B) no if-as-expression inside casts; (C) the .7z
# branch pipes raw image bytes through cmd /c, because Start-Process stdout
# redirection is text-encoded and would corrupt the iso.
# Native calls isolated via Start-Process: PS 5.1 with ErrorActionPreference=Stop
# turns native stderr into a terminating NativeCommandError and hides tracebacks.
[CmdletBinding()] param(
  [Parameter(Mandatory)][string]$Name,
  [Parameter(Mandatory)][string]$Source,
  [string]$Root = (Split-Path -Parent $PSScriptRoot),
  [string]$Python = '',
  [string[]]$Pnach = @(),
  [switch]$Widescreen,
  [int]$Frames = 3600,
  [int]$Rounds = 8,
  [switch]$NoExplore,
  [string[]]$Press = @(),
  [int]$Jobs = 0
)
$ErrorActionPreference = 'Stop'
if (-not $Python) { $Python = Join-Path (Split-Path -Parent $Root) 'runtime\python\python.exe' }
if (-not (Test-Path -LiteralPath $Python)) { throw "python runtime not found: $Python" }
$scripts = Join-Path $Root 'scripts'
$game    = Join-Path $Root "games\$Name"
$gdisc   = Join-Path $game 'disc'
$generated = Join-Path $Root "generated\$Name"
$native  = Join-Path $Root "build\native-$Name"
$toolsDir  = Join-Path $Root 'build\tools'
$pt        = Join-Path $Root 'tools\portable'
if ($Name -notmatch '^[A-Za-z0-9._-]+$' -or $Name.StartsWith('.')) { throw "game name '$Name': letters digits . _ - only, not starting with a dot" }
function Fwd($p){ "$p" -replace '\\','/' }
function Quote-Arg($s){ if ($s -match '[\s"]') { return '"' + ($s -replace '"','\"') + '"' } return $s }
function Invoke-Native($exe, [string[]]$argv, $outFile, $errFile, $inFile) {
  $argStr = (@($argv | ForEach-Object { Quote-Arg $_ }) -join ' ')
  if (-not $exe) { throw ('Invoke-Native: EMPTY executable; argv=' + $argStr) }
  if (-not (Test-Path -LiteralPath $exe)) { throw ('Invoke-Native: MISSING executable: ' + $exe + ' ; argv=' + $argStr) }
  if ($inFile) {
    $p = Start-Process -FilePath $exe -ArgumentList $argStr -NoNewWindow -Wait -PassThru `
          -RedirectStandardOutput $outFile -RedirectStandardError $errFile -RedirectStandardInput $inFile
  } else {
    $p = Start-Process -FilePath $exe -ArgumentList $argStr -NoNewWindow -Wait -PassThru `
          -RedirectStandardOutput $outFile -RedirectStandardError $errFile
  }
  return $p.ExitCode
}
$script:pyRc = 0
function Py([string[]]$a, $err) {
  $script:pyRc = 0
  $of = Join-Path $env:TEMP ('pyo_' + [guid]::NewGuid().ToString('N').Substring(0,8))
  $ef = $err; $tmpEf = $false
  if (-not $ef) { $ef = Join-Path $env:TEMP ('pye_' + [guid]::NewGuid().ToString('N').Substring(0,8)); $tmpEf = $true }
  $script:pyRc = Invoke-Native $Python $a $of $ef $null
  $lines = @()
  if (Test-Path -LiteralPath $of) { $lines = @(Get-Content -LiteralPath $of -EA SilentlyContinue) }
  Remove-Item -LiteralPath $of -Force -EA SilentlyContinue
  if ($tmpEf) { Remove-Item -LiteralPath $ef -Force -EA SilentlyContinue }
  return ,$lines
}
function Show-Tail($f, $n) { if (Test-Path -LiteralPath $f) { Get-Content -LiteralPath $f -Tail $n -EA SilentlyContinue | ForEach-Object { '    ' + $_ } } }
function Parse-Boot2($text) {
  $res = $null
  foreach ($line in ($text -split "`n")) {
    $l = $line
    if ($l.Length -ge 1 -and [int]$l[0] -eq 0xFEFF) { $l = $l.Substring(1) }
    $l = $l -replace '^[ \t]+',''
    if ($l.Length -lt 5) { continue }
    if ($l.Substring(0,5).ToLowerInvariant() -ne 'boot2') { continue }
    $l = $l.Substring(5)
    if ($l -notmatch '^[ \t]*=[ \t]*') { continue }
    $l = $l -replace '^[ \t]*=[ \t]*',''
    if ($l -match '^[ \t]*$') { continue }
    $l = $l -replace '[ \t].*$',''
    $res = $l; break
  }
  return $res
}

$savedPath=$env:PATH; $savedCxx=$env:CXX; $savedCxxf=$env:CXXFLAGS; $savedCc=$env:PS2_CCACHE
$savedDump=$env:PS2_DUMP; $savedGpu=$env:PS2_GPU_LOW_POWER; $savedVu0=$env:PS2_VU0_RECORD; $savedVu=$env:PS2_VU_RECORD
try {
  $env:PATH = ((@(
    (Join-Path $pt 'llvm-mingw\bin'),(Join-Path $pt 'cmake\bin'),(Join-Path $pt 'ninja'),
    (Join-Path $pt 'python'),($env:SystemRoot + '\System32')
  ) | Where-Object { Test-Path $_ }) -join ';')
  $env:CXX=''; $env:CXXFLAGS=''; $env:PS2_CCACHE='0'

  $eerec = Join-Path $toolsDir 'eerecomp.exe'; $vurec = Join-Path $toolsDir 'vurecomp.exe'
  if (-not (Test-Path $eerec) -or -not (Test-Path $vurec)) { & (Join-Path $scripts 'prepare.ps1') -Root $Root }
  elseif (Test-Path (Join-Path $toolsDir 'build.ninja')) {
    $rc = Invoke-Native (Join-Path $pt 'ninja\ninja.exe') @('-C',$toolsDir,'eerecomp','vurecomp') (Join-Path $toolsDir 'ninja-port.log') (Join-Path $toolsDir 'ninja-port.err') $null
    if ($rc) { Show-Tail (Join-Path $toolsDir 'ninja-port.log') 30; throw 'building the translator tools failed' }
  }

  foreach ($d in @($game,$gdisc,(Join-Path $game 'vu1'),(Join-Path $game 'vu0'),(Join-Path $game 'shots'),$generated)) {
    New-Item -ItemType Directory -Path $d -Force | Out-Null
  }

  Write-Host '== [1/6] disc'
  $iso = Join-Path $game 'disc.iso'
  if (Test-Path -LiteralPath $iso) { Write-Host 'already in place' }
  else {
    $ext = ([IO.Path]::GetExtension($Source)).ToLowerInvariant()
    $err = Join-Path $game 'disc.err'
    if ($ext -in '.zip','.bin','.cue','.img') {
      Py @('-I',(Join-Path $scripts 'disc.py'),'iso',(Fwd $Source),(Fwd $iso)) $err | Out-Null
      if ($script:pyRc) { Show-Tail $err 20; throw 'disc.py iso failed' }
    } elseif ($ext -eq '.chd') {
      Py @('-I',(Join-Path $scripts 'chd.py'),'iso',(Fwd $Source),(Fwd $iso)) $err | Out-Null
      if ($script:pyRc) { Remove-Item $iso,($iso+'.part') -EA SilentlyContinue; Show-Tail $err 20; throw 'chd.py iso failed' }
    } elseif ($ext -eq '.7z') {
      $sz = '7z'; if (-not (Get-Command 7z -EA SilentlyContinue)) { $sz = Join-Path ${env:PROGRAMFILES} '7-Zip\7z.exe' }
      if (-not (Test-Path $sz) -and -not (Get-Command $sz -EA SilentlyContinue)) { throw '7z not found: install 7-Zip' }
      # raw bytes: cmd /c, not Start-Process stdout (text-encoded)
      $cmdline = '/c "' + $sz + '" e -so -r "' + $Source + '" "*.iso" > "' + $iso + '" 2> "' + $err + '"'
      $pc = Start-Process cmd -ArgumentList $cmdline -NoNewWindow -Wait -PassThru
      if (-not (Test-Path $iso) -or (Get-Item $iso).Length -eq 0) {
        Remove-Item $iso -EA SilentlyContinue
        $unpack = Join-Path $game 'unpack'; Remove-Item $unpack -Recurse -EA SilentlyContinue; New-Item -ItemType Directory $unpack -Force | Out-Null
        Invoke-Native $sz @('e','-r','-y',("-o"+$unpack),$Source,'*.cue','*.bin','*.img') ($env:TEMP+'\jb7z.out') $err $null | Out-Null
        $image=''
        foreach ($e in 'cue','bin','img') { $f=@(Get-ChildItem $unpack -Recurse -File -Filter "*.$e" -EA SilentlyContinue | Select-Object -First 1); if ($f) { $image=$f[0].FullName; break } }
        if (-not $image) { Remove-Item $unpack -Recurse -EA SilentlyContinue; throw 'no .iso/.bin/.img inside the archive' }
        Py @('-I',(Join-Path $scripts 'disc.py'),'iso',(Fwd $image),(Fwd $iso)) $err | Out-Null
        $rc2=$script:pyRc; Remove-Item $unpack -Recurse -EA SilentlyContinue; if ($rc2) { throw 'disc.py iso failed' }
      }
    } else {
      $image = Join-Path (Split-Path -Parent $Source) (Split-Path -Leaf $Source)
      try { New-Item -ItemType HardLink -Path $iso -Target $image -EA Stop | Out-Null }
      catch { $iso = (Resolve-Path $image).Path }
    }
  }
  Py @('-I',(Join-Path $scripts 'disc.py'),'extract',(Fwd $iso),(Fwd $gdisc),'SYSTEM.CNF') (Join-Path $game 'extract.err') | Out-Null
  if ($script:pyRc) { Show-Tail (Join-Path $game 'extract.err') 20; throw 'extract SYSTEM.CNF failed' }
  $cnfTxt = (New-Object System.Text.UTF8Encoding($false,$false)).GetString([IO.File]::ReadAllBytes((Join-Path $gdisc 'SYSTEM.CNF')))
  $cnfTxt = ($cnfTxt -replace "`r`n","`n") -replace "`r","`n"
  $boot = Parse-Boot2 $cnfTxt
  if (-not $boot) { throw 'SYSTEM.CNF names no BOOT2 program' }
  $ci = $boot.IndexOf(':'); $program = $boot.Substring($ci+1)
  $program = $program -replace '^[\\/]+',''
  $semi = $program.IndexOf(';'); if ($semi -ge 0) { $program = $program.Substring(0,$semi) }
  if (-not $program) { throw 'SYSTEM.CNF names no BOOT2 program' }
  if ($program -match '[*?]' -or $program.Contains('/') -or $program.Contains('\') -or $program.Contains('[')) { throw "bad boot program '$program'" }
  Py @('-I',(Join-Path $scripts 'disc.py'),'extract',(Fwd $iso),(Fwd $gdisc),$program) (Join-Path $game 'extract2.err') | Out-Null
  if ($script:pyRc) { Show-Tail (Join-Path $game 'extract2.err') 20; throw "extract $program failed" }
  if (-not (Test-Path -LiteralPath (Join-Path $gdisc $program))) { throw "extract reported ok but $program is absent" }
  Write-Host "boots $boot"
  if ($env:PS2_PORT_STOP -eq 'disc') { exit 0 }
  $crc = (Py @('-I',(Join-Path $scripts 'pnach.py'),'crc',(Fwd (Join-Path $gdisc $program))) (Join-Path $game 'crc.err')) | Select-Object -Last 1
  if ($script:pyRc) { Show-Tail (Join-Path $game 'crc.err') 20; throw 'pnach.py crc failed' }
  Write-Host "Patch files for it end in _$crc.pnach"

  Write-Host '== [2/6] executable'
  $elf = Join-Path $gdisc $program
  $coreElf = Join-Path $game 'core.elf'
  if (Test-Path $coreElf) { $elf = $coreElf }
  else {
    $listing = Py @('-I',(Join-Path $scripts 'disc.py'),'list',(Fwd $iso)) (Join-Path $game 'list.err')
    if ($script:pyRc) { Show-Tail (Join-Path $game 'list.err') 20; throw 'disc.py list failed' }
    $gt4 = $false
    foreach ($ln in $listing) { $fld = ($ln -split '\s+'); if ($fld.Count -ge 4 -and $fld[3] -eq 'CORE.GT4') { $gt4=$true; break } }
    if ($gt4) {
      Py @('-I',(Join-Path $scripts 'disc.py'),'extract',(Fwd $iso),(Fwd $gdisc),'CORE.GT4') (Join-Path $game 'gt4e.err') | Out-Null
      if ($script:pyRc) { throw 'extract CORE.GT4 failed' }
      Py @('-I',(Join-Path $scripts 'gt4_core.py'),(Fwd (Join-Path $gdisc 'CORE.GT4')),(Fwd $coreElf)) (Join-Path $game 'gt4.err') | Out-Null
      if ($script:pyRc) { Show-Tail (Join-Path $game 'gt4.err') 20; throw 'gt4_core failed' }
      $elf = $coreElf
    }
  }
  Remove-Item (Join-Path $game 'patched'),(Join-Path $game 'patches.txt'),(Join-Path $game 'toggles.txt') -Recurse -EA SilentlyContinue
  $patchesArr=@(); $wideArr=@(); if ($Widescreen) { $wideArr=@('--widescreen') }
  if ($Pnach.Count -gt 0) {
    New-Item -ItemType Directory (Join-Path $game 'patched') -Force | Out-Null
    $patchedElf = Join-Path $game ('patched\' + (Split-Path -Leaf $elf))
    $applied = Py (@('-I',(Join-Path $scripts 'pnach.py'),'apply',(Fwd $elf),(Fwd $patchedElf),(Fwd (Join-Path $game 'patches.txt')),'--crc',$crc) + $Pnach) (Join-Path $game 'pnach.err')
    if ($script:pyRc) { Show-Tail (Join-Path $game 'pnach.err') 20; throw 'pnach.py apply failed' }
    $applied | ForEach-Object { Write-Host $_ }
    if (($applied -join "`n") -match '(?m)^applied .*16:9') { $wideArr=@('--widescreen') }
    $elf = $patchedElf
    $patchesArr = @('--patches',(Fwd (Join-Path $game 'patches.txt')))
  }
  Write-Host (($elf -replace [regex]::Escape($Root + '\'),'') -replace '\\','/')
  $togglesArr=@(); if (Test-Path (Join-Path $game 'toggles.txt')) { $togglesArr=@('--toggles',(Fwd (Join-Path $game 'toggles.txt'))) }
  $modulesArr=@()
  Remove-Item (Join-Path $game 'modules') -Recurse -EA SilentlyContinue
  Py @('-I',(Join-Path $scripts 'disc.py'),'modules',(Fwd $iso),(Fwd (Join-Path $game 'modules'))) (Join-Path $game 'modules.err') | Out-Null
  if (@(Get-ChildItem (Join-Path $game 'modules') -File -EA SilentlyContinue | Select-Object -First 1).Count) { $modulesArr=@('--modules',(Fwd (Join-Path $game 'modules'))) }
  $overlaysArr=@()
  $winList = Py @('-I',(Join-Path $scripts 'windows.py'),'list',(Fwd $elf)) (Join-Path $game 'winlist.err')
  if ($script:pyRc) { Show-Tail (Join-Path $game 'winlist.err') 20; throw 'windows.py list failed' }
  $winStr = (($winList | Where-Object { $_ -and $_.Trim() }) -join ' ')
  if ($winStr) {
    New-Item -ItemType Directory (Join-Path $game 'overlays') -Force | Out-Null
    $overlaysArr=@('--overlays',(Fwd (Join-Path $game 'overlays')))
    Write-Host "code windows the game rewrites: $winStr"
    Py @('-I',(Join-Path $scripts 'windows.py'),'trim',(Fwd (Join-Path $game 'overlays')),(Fwd (Join-Path $game 'entries.txt'))) (Join-Path $game 'wintrim.err') | Out-Null
  }

  # ---- cxx: compiler + game flags (cxx.sh with cxx_tools unset: AVX2 applies) ----
  # Tolerant cache reader: finds the compiler by "an existing path", the stamp by
  # "digits space digits", stdlib and probe by exact value. Positional indexing
  # broke when a writer dropped the leading (empty) CXX line; meaning-based
  # parsing survives 4-line, 5-line and bash-written caches alike.
  $cxxCache = Join-Path $Root 'build\cxx_flags'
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
  $cc = Read-CxxCache $cxxCache
  $cxxBin = $cc.bin; $cxxStdlib = $cc.stdlib
  if (-not $cxxBin -or $cc.probe -ne 'clang-vector') {
    & (Join-Path $scripts 'prepare.ps1') -Root $Root
    $cc = Read-CxxCache $cxxCache
    $cxxBin = $cc.bin; $cxxStdlib = $cc.stdlib
  }
  if (-not $cxxBin) { throw ('cxx compiler unresolved; cache=' + $cxxCache) }
  $cxxStamp = $cc.stamp
  if (-not $cxxStamp) { $i = Get-Item -LiteralPath $cxxBin; $cxxStamp = "$($i.Length) $([DateTimeOffset]::new($i.LastWriteTimeUtc).ToUnixTimeSeconds())" }
  Write-Host ('cxx: ' + $cxxBin + ' stdlib=[' + $cxxStdlib + ']')
  $cxxStamp = ''
  if (Test-Path $cxxBin) { $i=Get-Item $cxxBin; $cxxStamp = "$($i.Length) $([DateTimeOffset]::new($i.LastWriteTimeUtc).ToUnixTimeSeconds())" }
  $avxOn = $false; $avxMsg = ''
  switch ($env:PS2_AVX2) {
    '0' { $avxOn=$false; $avxMsg='avx2: off (PS2_AVX2=0)' }
    '1' { $avxOn=$true;  $avxMsg='avx2: on (PS2_AVX2=1): -mavx2 -ffp-contract=off' }
    default {
      $min = Join-Path $env:TEMP 'jb_empty_in'; Set-Content -LiteralPath $min -Value '' -Encoding ascii
      $mo = Join-Path $env:TEMP ('jbavx_' + [guid]::NewGuid().ToString('N').Substring(0,8))
      $me = Join-Path $env:TEMP ('jbavxe_' + [guid]::NewGuid().ToString('N').Substring(0,8))
      Invoke-Native $cxxBin @('-march=native','-dM','-E','-x','c++','-') $mo $me $min | Out-Null
      $has = $false
      if (Test-Path $mo) { $has = (@(Get-Content $mo) | Where-Object { $_ -eq '#define __AVX2__ 1' }).Count -gt 0 }
      Remove-Item $mo,$me -Force -EA SilentlyContinue
      if ($has) { $avxOn=$true;  $avxMsg='avx2: on (this PC has it): -mavx2 -ffp-contract=off, PS2_AVX2=0 turns it off' }
      if (-not $has) { $avxOn=$false; $avxMsg='avx2: off (this PC or compiler has none)' }
    }
  }
  Write-Host $avxMsg
  $cxxExtra = ''
  if ($avxOn) { $cxxExtra = '-mavx2 -ffp-contract=off' }
  $cxf = " $($env:CXXFLAGS) "
  if ($cxf -notmatch ' -ffp-contract' -and ($cxf -match ' -march=' -or $cxf -match ' -mfma' -or $cxf -match ' -mcpu=') -and -not $cxxExtra) { $cxxExtra = '-ffp-contract=off' }
  $cxxAll = ((@($env:CXXFLAGS, $cxxStdlib, $cxxExtra) | Where-Object { $_ -and $_.Trim() }) -join ' ') -replace '\s+',' '
  $cxxAll = $cxxAll.Trim()
  $cxxFlagsArr = @("-DCMAKE_CXX_COMPILER=$cxxBin", "-DCMAKE_CXX_FLAGS=$cxxAll")

  # ---- shared runtime (runtime.sh): one libps2runtime.a per compiler+flags ----
  $buildType = 'Release'
  $runtimeLib = ''
  $gpu = 0
  if (Test-Path (Join-Path $Root 'third_party\wgpu-native\lib\libwgpu_native.a')) { $gpu = 1 }
  $keyInput = "native $buildType gpu$gpu $($env:CXXFLAGS) $cxxStamp $(($cxxFlagsArr) -join ' ')"
  $key = ([BitConverter]::ToString([Security.Cryptography.SHA256]::Create().ComputeHash([Text.Encoding]::UTF8.GetBytes($keyInput))).Replace('-','')).Substring(0,8)
  # NOTE: bash keys this folder with cksum; here SHA256-first-8hex of the SAME
  # input. Folder NAME differs from bash's, CONTENT does not (same sources and
  # flags), so the linked ps2run is identical. Different name = separate cache.
  $rtDir = Join-Path $Root "build\runtime-native-$key"
  if ($env:PS2_SHARED_RUNTIME -ne '0') {
    $lock = "$rtDir.lock"
    $waited = $false
    while ($true) {
      try { New-Item -ItemType Directory -Path $lock -EA Stop | Out-Null; break }
      catch {
        if (-not $waited) { Write-Host 'runtime: another port run is building it, waiting'; $waited=$true }
        Start-Sleep -Seconds 1
      }
    }
    Set-Content -LiteralPath (Join-Path $lock 'pid') -Value $PID
    try {
      if (-not (Test-Path (Join-Path $rtDir 'build.ninja'))) {
        New-Item -ItemType Directory -Path $rtDir -Force | Out-Null
        $rc = Invoke-Native (Join-Path $pt 'cmake\bin\cmake.exe') (@('-S',$Root,'-B',$rtDir,'-G','Ninja',"-DCMAKE_BUILD_TYPE=$buildType") + $cxxFlagsArr) (Join-Path $rtDir 'cmake.log') (Join-Path $rtDir 'cmake.err') $null
        if ($rc) { Show-Tail (Join-Path $rtDir 'cmake.log') 30; throw 'runtime cmake failed' }
      }
      $njobs = @(); if ($Jobs -gt 0) { $njobs = @("-j$Jobs") }
      $rc = Invoke-Native (Join-Path $pt 'ninja\ninja.exe') (@('-C',$rtDir) + $njobs + @('ps2runtime')) (Join-Path $rtDir 'ninja.log') (Join-Path $rtDir 'ninja.err') $null
      if ($rc) { Show-Tail (Join-Path $rtDir 'ninja.log') 30; throw 'runtime ninja failed' }
      $built = (@(Get-Content (Join-Path $rtDir 'ninja.log') -EA SilentlyContinue) | Where-Object { $_ -match ' Building ' }).Count
      if ($built -gt 0) { Write-Host "runtime: built $built files in build\runtime-native-$key" }
    } finally {
      Remove-Item -LiteralPath $lock -Recurse -Force -EA SilentlyContinue
    }
    $runtimeLib = Join-Path $rtDir 'libps2runtime.a'
  }

  # ---- ps2_ninja (build_units.sh): survive compiler crashes via lowopt ladder ----
  # NOTE: PowerShell variable names are case-INsensitive. The local job-list
  # must NOT be named $jobs while the parameter is $Jobs: assigning @() to one
  # overwrote the other and [int]$Jobs became an array (op_Division crash).
  # Local is $jobArgs; parameter stays $Jobs.
  function Invoke-Ps2Ninja($dir, [string[]]$targets) {
    $log = Join-Path $dir 'ninja.log'
    $round = 0
    $jobArgs = @(); if ($Jobs -gt 0) { $jobArgs = @("-j$Jobs") }
    $keep = @()
    $base = [int]$Jobs
    if ($base -le 0) { $base = [int][Environment]::ProcessorCount }
    $half = [Math]::Max(2, [int]($base / 2))
    while ($true) {
      $rc = Invoke-Native (Join-Path $pt 'ninja\ninja.exe') (@('-C',$dir) + $jobArgs + $keep + $targets) $log (Join-Path $dir 'ninja.err') $null
      if ($rc -eq 0) { return 0 }
      $round++
      Show-Tail $log 14
      Copy-Item $log (Join-Path $dir "ninja-failed-$round.log") -Force -EA SilentlyContinue
      if ($env:PS2_LOWOPT -eq '0' -or $round -gt 10) { return $rc }
      $drc = Invoke-Native $Python @('-I',(Join-Path $scripts 'lowopt_decide.py'),$log,(Join-Path $dir 'lowopt.txt')) (Join-Path $dir 'lowopt.out') (Join-Path $dir 'lowopt.err') $null
      if ($drc -eq 0) { $jobArgs = @("-j$half"); $keep = @('-k','0') }
      else { return $rc }
    }
  }
  function Invoke-Translate {
    $elog = Join-Path $game 'eerecomp.log'; $eerr = Join-Path $game 'eerecomp.err'
    $targs = @((Fwd $elf),'--entries',(Fwd (Join-Path $game 'entries.txt')))
    $targs += $modulesArr; $targs += $overlaysArr; $targs += $togglesArr; $targs += @('--out',(Fwd $generated))
    $rc = Invoke-Native (Join-Path $toolsDir 'eerecomp.exe') $targs $elog $eerr $null
    if ($rc) { Show-Tail $elog 20; Show-Tail $eerr 20; throw 'eerecomp failed' }
    (Get-Content $elog -EA SilentlyContinue | Select-Object -Last 1) | ForEach-Object { Write-Host $_ }
  }

  function Invoke-BuildNative {
    $rlDisp = $runtimeLib
    if (-not $rlDisp) { $rlDisp = 'own runtime' }
    $config = "$(($cxxFlagsArr) -join ' ') $rlDisp"
    $cfgFile = Join-Path $native '.port-config'
    $cur = ''
    if (Test-Path $cfgFile) { $cur = (Get-Content $cfgFile -Raw -EA SilentlyContinue) }
    if (-not (Test-Path (Join-Path $native 'build.ninja')) -or ($cur -ne $config)) {
      New-Item -ItemType Directory -Path $native -Force | Out-Null
      $cargs = @('-S',$Root,'-B',$native,'-G','Ninja',"-DCMAKE_BUILD_TYPE=$buildType") + $cxxFlagsArr + @("-DPS2_GENERATED=$generated","-DPS2_RUNTIME_LIB=$runtimeLib")
      $rc = Invoke-Native (Join-Path $pt 'cmake\bin\cmake.exe') $cargs (Join-Path $native 'cmake.log') (Join-Path $native 'cmake.err') $null
      if ($rc) { Show-Tail (Join-Path $native 'cmake.err') 30; Show-Tail (Join-Path $native 'cmake.log') 30; throw 'game cmake failed' }
      Set-Content -LiteralPath $cfgFile -Value $config -Encoding ascii
    }
    $rc = Invoke-Ps2Ninja $native @('ps2run')
    if ($rc) { throw 'ps2run build failed' }
  }

  Write-Host '== [3/6] machine code to C++'
  New-Item -ItemType File (Join-Path $game 'entries.txt') -Force | Out-Null
  Invoke-Translate

  Write-Host '== [4/6] exploring'
  if (-not $NoExplore) {
    $presses = $Press
    if ($presses.Count -eq 0) {
      $presses = @('300:start')
      for ($f = 600; $f -lt $Frames; $f += 300) { $presses += ("$f" + ':cross') }
    }
    for ($round = 1; $round -le $Rounds; $round++) {
      Invoke-BuildNative
      Write-Host "[port] testing round $round of at most $Rounds"
      Remove-Item (Join-Path $game 'misses.txt'),(Join-Path $game 'explore.ps2'),(Join-Path $game 'explore_ram.bin') -Force -EA SilentlyContinue
      $env:PS2_DUMP = Join-Path $game 'explore_ram.bin'
      $env:PS2_GPU_LOW_POWER = '1'
      $env:PS2_VU0_RECORD = Join-Path $game 'vu0'
      $env:PS2_VU_RECORD = Join-Path $game 'vu1'
      $pargs = @((Fwd $elf),'--disc',(Fwd $iso),'--misses',(Fwd (Join-Path $game 'misses.txt')),'--memcard',(Fwd (Join-Path $game 'explore.ps2')))
      $pargs += $wideArr; $pargs += $patchesArr
      $pargs += @('--frames',"$Frames")
      foreach ($pr in $presses) { $pargs += @('--press',$pr) }
      $pargs += @('--frames-dir',(Fwd (Join-Path $game 'shots')),'--frame-every','300')
      $code = Invoke-Native (Join-Path $native 'ps2run.exe') $pargs (Join-Path $game 'explore.log') (Join-Path $game 'explore.err') $null
      if ($code -ne 0) { Write-Host "[port] ps2run exited with code $code" }
      $captured = 0
      if ($overlaysArr.Count -gt 0 -and (Test-Path (Join-Path $game 'explore_ram.bin'))) {
        $cap = Py @('-I',(Join-Path $scripts 'windows.py'),'capture',(Fwd $elf),(Fwd (Join-Path $game 'explore_ram.bin')),(Fwd (Join-Path $game 'overlays')),(Fwd (Join-Path $game 'misses.txt'))) (Join-Path $game 'cap.err')
        $captured = (@($cap | Where-Object { $_ -match '^captured' })).Count
      }
      $reason = ''
      if (Test-Path (Join-Path $game 'explore.log')) {
        $hit = @(Get-Content (Join-Path $game 'explore.log')) | Where-Object { $_ -match '^\[ee\] halted: ' } | Select-Object -First 1
        if ($hit) { $reason = $hit -replace '^\[ee\] halted: ','' }
      }
      $added = (Py @('-I',(Join-Path $scripts 'explore_entries.py'),(Fwd (Join-Path $game 'entries.txt')),(Fwd (Join-Path $game 'misses.txt'))) (Join-Path $game 'ee.err')) | Select-Object -Last 1
      $addedN = 0
      if ($added) { $addedN = [int]$added }
      $disp = $reason
      if (-not $disp) { $disp = 'ran to the end' }
      Write-Host "round ${round}: $disp, $addedN new entry points, $captured new window images"
      if ($addedN -le 0 -and $captured -le 0) { break }
      Invoke-Translate
    }
    Write-Host "frames of the last run are in games/$Name/shots, its log in games/$Name/explore.log"
  } else {
    Write-Host 'skipped'
  }

  Write-Host '== [5/6] vector unit programs'
  $vu1 = @(Get-ChildItem (Join-Path $game 'vu1') -Filter '*.bin' -File -EA SilentlyContinue)
  $vu0 = @(Get-ChildItem (Join-Path $game 'vu0') -Filter '*.bin' -File -EA SilentlyContinue)
  if ($vu1.Count -gt 0 -or $vu0.Count -gt 0) {
    $vlog = Join-Path $game 'vurecomp.log'
    $rc = Invoke-Native (Join-Path $toolsDir 'vurecomp.exe') @((Fwd (Join-Path $game 'vu1')),(Fwd $generated),'--vu0-dir',(Fwd (Join-Path $game 'vu0'))) $vlog (Join-Path $game 'vurecomp.err') $null
    if ($rc) { Show-Tail $vlog 20; throw 'vurecomp failed' }
    (Get-Content $vlog -EA SilentlyContinue | Select-Object -Last 1) | ForEach-Object { Write-Host $_ }
  } else {
    Remove-Item (Join-Path $generated 'vu1_*.cpp') -Force -EA SilentlyContinue
    Write-Host 'none recorded, the native runner interprets them and the page compiles them on the fly'
  }

  Write-Host '== [6/6] builds'
  Invoke-BuildNative
  if ($elf -eq (Join-Path $gdisc $program)) {
    Write-Host "Play it natively:  build\native-$Name\ps2run.exe --disc games\$Name\disc.iso --window --game-dir games\$Name"
  } else {
    Write-Host "Play it natively:  build\native-$Name\ps2run.exe $(($elf -replace [regex]::Escape($Root + '\'),'') -replace '\\','/') --disc games\$Name\disc.iso --window --game-dir games\$Name"
  }
  exit 0
} finally {
  $env:PATH=$savedPath
  if ($savedCxx) { $env:CXX=$savedCxx } else { Remove-Item Env:CXX -EA SilentlyContinue }
  if ($savedCxxf) { $env:CXXFLAGS=$savedCxxf } else { Remove-Item Env:CXXFLAGS -EA SilentlyContinue }
  if ($savedCc) { $env:PS2_CCACHE=$savedCc } else { Remove-Item Env:PS2_CCACHE -EA SilentlyContinue }
  if ($savedDump) { $env:PS2_DUMP=$savedDump } else { Remove-Item Env:PS2_DUMP -EA SilentlyContinue }
  if ($savedGpu) { $env:PS2_GPU_LOW_POWER=$savedGpu } else { Remove-Item Env:PS2_GPU_LOW_POWER -EA SilentlyContinue }
  if ($savedVu0) { $env:PS2_VU0_RECORD=$savedVu0 } else { Remove-Item Env:PS2_VU0_RECORD -EA SilentlyContinue }
  if ($savedVu) { $env:PS2_VU_RECORD=$savedVu } else { Remove-Item Env:PS2_VU_RECORD -EA SilentlyContinue }
}