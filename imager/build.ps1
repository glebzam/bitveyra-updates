# Builds BitVeyra-Imager.exe with the C# compiler of Windows itself.
# Do not ship a build made with Mono: Mono keeps some types in other assemblies (Stack<T>), and the app then fails on Windows.
param([string]$Out = "$PSScriptRoot\BitVeyra-Imager.exe")
$ErrorActionPreference = 'Stop'
$sources = @(Get-ChildItem "$PSScriptRoot\src\*.cs" | % FullName)
& "$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319\csc.exe" /nologo /codepage:65001 /target:winexe /platform:anycpu /optimize+ /warnaserror `
    "/out:$Out" "/win32manifest:$PSScriptRoot\app.manifest" "/resource:$PSScriptRoot\payload.tar.gz,payload.tar.gz" "/resource:$PSScriptRoot\bootstrap.sh,bootstrap.sh" `
    /r:System.dll,System.Core.dll,System.Drawing.dll,System.Windows.Forms.dll,System.Web.Extensions.dll $sources
if ($LASTEXITCODE) { throw 'compile' }
