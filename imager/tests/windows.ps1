# Runs on a real Windows (GitHub Actions): real .NET Framework, real disk calls on a virtual disk, real Raspberry Pi OS image.
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = New-Object Text.UTF8Encoding $false
Set-Location (Split-Path $PSScriptRoot)
$out = "$PWD\test-results"; New-Item -ItemType Directory -Force $out | Out-Null
# The tests use the finished .exe that is given to people, not a separate build of its source.
$exe = "$PWD\BitVeyra-Imager.exe"
& .\build.ps1 -Out $exe
& "$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319\csc.exe" /nologo /codepage:65001 "/out:$PWD\t.exe" "/r:$exe" /r:System.Drawing.dll,System.Windows.Forms.dll,System.Web.Extensions.dll "$PWD\tests\Tests.cs"
if ($LASTEXITCODE) { throw 'compile' }
"exe $((Get-FileHash $exe).Hash)"
& .\t.exe types; if ($LASTEXITCODE) { throw 'types' }
Add-Type -AssemblyName System.Windows.Forms, System.Drawing
function Shot($name) {
    $b = [Windows.Forms.Screen]::PrimaryScreen.Bounds; $i = New-Object Drawing.Bitmap $b.Width, $b.Height
    [Drawing.Graphics]::FromImage($i).CopyFromScreen(0, 0, 0, 0, $i.Size); $i.Save("$out\$name.png")
}
Remove-Item "$out\*.png"
$p = Start-Process $exe -PassThru; Start-Sleep 7; "app running: $(!$p.HasExited)"; Shot 'app-no-card'; if (!$p.HasExited) { $p.Kill() }
& .\t.exe texts; if ($LASTEXITCODE) { throw 'texts' }
& .\t.exe pages $out 1; if ($LASTEXITCODE) { throw 'pages' }
New-Item -ItemType Directory -Force "$env:RUNNER_TEMP\big" | Out-Null
& .\t.exe pages "$env:RUNNER_TEMP\big" 1.5; if ($LASTEXITCODE) { throw 'pages 1.5' }
Copy-Item "$env:RUNNER_TEMP\big\de-3.png" "$out\de-3-dense.png"
$work = Join-Path $env:RUNNER_TEMP 'bv'; New-Item -ItemType Directory -Force $work | Out-Null
function Run-Diskpart($lines) { $f = "$work\dp.txt"; Set-Content $f $lines -Encoding ascii; $r = diskpart.exe /s $f; if ($LASTEXITCODE) { throw ($r -join "`n") } }
Run-Diskpart @("create vdisk file=$work\card.vhd maximum=8000 type=expandable", 'attach vdisk', 'create partition primary', 'format fs=ntfs label=old quick', 'assign letter=R')
Set-Content R:\old.txt old
& .\t.exe rules; if ($LASTEXITCODE) { throw 'rules' }
& .\t.exe vhd R:; if ($LASTEXITCODE) { throw 'vhd' }
& .\t.exe app $work; if ($LASTEXITCODE) { throw 'app' }
try { Run-Diskpart @("select vdisk file=$work\card.vhd", 'detach vdisk') } catch { "already detached by eject" }
Run-Diskpart @("select vdisk file=$work\card.vhd", 'attach vdisk')
Start-Sleep 5
$v = Get-Volume | ? FileSystemLabel -eq 'bootfs'
"bootfs: $($v.FileSystem) $($v.Size)"
if (!$v.DriveLetter) { $v | Get-Partition | Add-PartitionAccessPath -AssignDriveLetter; $v = Get-Volume | ? FileSystemLabel -eq 'bootfs' }
$r = "$($v.DriveLetter):"
if ((Get-FileHash "$r\network-config").Hash -ne (Get-FileHash "$work\net").Hash) { throw 'network-config differs' }
if ((Get-Content "$r\user-data" -Raw) -notmatch 'X-BitVeyra-Prepared: 1') { throw 'user-data' }
'ok settings on the card'
Copy-Item "$r\user-data" "$out\user-data"
chkdsk $r | Select-Object -Last 12
'--- files of the system image'; Get-ChildItem $r | % Name
'--- meta-data'; Get-Content "$r\meta-data"; '--- cmdline.txt'; Get-Content "$r\cmdline.txt"
'WINDOWS TEST PASSED'
