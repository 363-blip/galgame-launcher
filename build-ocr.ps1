$fw = "$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319"
$ref = @('Foundation','Graphics','Media','Data','Globalization','Storage','System') | ForEach-Object {"/r:$env:WINDIR\System32\WinMetadata\Windows.$_.winmd"}
& "$fw\csc.exe" /nologo /optimize+ /platform:x64 "/out:$PSScriptRoot\Dialogue.exe" "/r:$fw\System.Runtime.WindowsRuntime.dll" "/r:$fw\System.Runtime.dll" @ref "$PSScriptRoot\Dialogue.cs"
if ($LASTEXITCODE) {throw "Compilation failed"}
