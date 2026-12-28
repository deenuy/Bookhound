<#
Starter setup for Windows 10 (2004 or later) and Windows 11.
Bookhound runs in the Linux that Windows offers (WSL 2), and you use it in your normal browser.
This script turns that Linux on when it is missing, puts Bookhound inside it, and runs setup.sh there.

  powershell -ExecutionPolicy Bypass -File setup.ps1 -Check    shows what is there and changes nothing
  powershell -ExecutionPolicy Bypass -File setup.ps1 -Demo     sets up, then starts a sample library without models
  powershell -ExecutionPolicy Bypass -File setup.ps1           sets up for your own library
  powershell -ExecutionPolicy Bypass -File setup.ps1 -Models   the same, and downloads the models (several GB)
#>
param([switch]$Check, [switch]$Demo, [switch]$Models, [string]$Distro = 'Ubuntu')
$ErrorActionPreference = 'Stop'
$repo = 'https://github.com/deenuy/Bookhound.git'

$build = [Environment]::OSVersion.Version.Build
if ($build -lt 19041) { Write-Host "Windows build $build is too old for WSL 2. Bookhound needs Windows 10 version 2004 or later."; exit 1 }

# wsl.exe writes UTF-16, which arrives here with empty characters between the letters.
function Get-Distros {
  if (-not (Get-Command wsl.exe -ErrorAction SilentlyContinue)) { return @() }
  try { $lines = & wsl.exe --list --quiet 2>$null } catch { return @() }
  if ($LASTEXITCODE -ne 0) { return @() }
  @($lines | ForEach-Object { ($_ -replace "`0", '').Trim() } | Where-Object { $_ })
}
$distros = @(Get-Distros)
$found = $distros | Where-Object { $_ -like "$Distro*" } | Select-Object -First 1

$memory = [math]::Round((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory / 1GB)
Write-Host "Bookhound setup on Windows build $build, $memory GB of memory"
if ($found) { Write-Host "  Linux        $found" } else { Write-Host "  Linux        $Distro is missing" }
if ($Check) { exit 0 }

if (-not $found) {
  Write-Host ''
  Write-Host "This turns on WSL and installs $Distro from Microsoft. Windows asks for administrator rights and may need a restart."
  if ((Read-Host 'Go on? [y/N]') -notmatch '^(y|yes)$') { Write-Host 'Nothing was installed.'; exit 1 }
  Start-Process wsl.exe -ArgumentList '--install', '-d', $Distro -Verb RunAs -Wait
  Write-Host ''
  Write-Host "Restart Windows if it asks for it. Open $Distro once from the Start menu and choose a user name and password."
  Write-Host 'Then run this script again.'
  exit 0
}

$options = @()
if ($Demo) { $options += '--demo' }
if ($Models) { $options += '--models' }
# Inside Linux's own disk, because the Windows disk is very slow from there. No double quotes, which older PowerShell would lose.
$steps = 'set -e; command -v git >/dev/null || { sudo apt-get update -q; sudo apt-get install -y -q git; }; ' +
  '[ -d ~/Bookhound ] || git clone ' + $repo + ' ~/Bookhound; cd ~/Bookhound; ./setup.sh ' + ($options -join ' ')
Write-Host ''
Write-Host "Setting up in $found, in the folder ~/Bookhound. Linux may ask for the password that you chose there."
& wsl.exe -d $found -- bash -lc $steps
if ($LASTEXITCODE -ne 0) { Write-Host 'The setup did not finish. The message above says why. It is safe to run it again.'; exit $LASTEXITCODE }
if (-not $Demo) {
  Write-Host ''
  Write-Host "To start it later: wsl -d $found -- bash -lc 'cd ~/Bookhound && make start'   and open http://localhost:3000"
  Write-Host 'Your Windows folders are under /mnt/c, for example /mnt/c/Users/you/Documents.'
}
