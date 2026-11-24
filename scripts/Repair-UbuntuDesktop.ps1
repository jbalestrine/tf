$ErrorActionPreference = 'Stop'

function Invoke-Native {
    param([string]$File, [string[]]$Arguments)

    $previous = $ErrorActionPreference
    try {
        $ErrorActionPreference = 'Continue'
        $output = @(& $File @Arguments 2>&1)
        $code = $LASTEXITCODE
    }
    finally {
        $ErrorActionPreference = $previous
    }
    $text = @($output | ForEach-Object { $_.ToString() })
    if ($code -ne 0) {
        throw "$File failed (exit $code):`n$($text -join "`n")"
    }
    return $text
}

try {
    $vm = 'MasterChief Ubuntu Test'
    $vbox = Join-Path $env:ProgramFiles 'Oracle\VirtualBox\VBoxManage.exe'
    $credentials = Join-Path $env:LOCALAPPDATA 'MasterChief\ubuntu-test'
    $transfer = Join-Path ([Environment]::GetFolderPath('Desktop')) 'Masterchief-VM-Transfer'
    $key = Join-Path $credentials 'ubuntu-test-ed25519'
    $knownHosts = Join-Path $credentials 'ubuntu-known-hosts'

    if (-not (Test-Path -LiteralPath $vbox -PathType Leaf)) {
        throw 'VirtualBox was not found in Program Files. Install it before running this repair.'
    }
    if (-not (Get-Command ssh.exe -ErrorAction SilentlyContinue)) {
        throw 'Windows OpenSSH Client is not installed or is not on PATH.'
    }

    $info = @(Invoke-Native $vbox @('showvminfo', $vm, '--machinereadable'))
    if ($info -notcontains 'VMState="running"') {
        throw 'Start MasterChief Ubuntu Test in VirtualBox, wait for Ubuntu to boot, then run this repair again.'
    }
    if ($info -notcontains 'nic1="nat"') {
        throw 'The first VM network adapter is not NAT. Its configuration was not changed.'
    }

    foreach ($name in @('ubuntu-test-ed25519', 'ubuntu-known-hosts')) {
        $destination = Join-Path $credentials $name
        if (-not (Test-Path -LiteralPath $destination -PathType Leaf)) {
            $source = Join-Path $transfer $name
            if (-not (Test-Path -LiteralPath $source -PathType Leaf)) {
                throw "Missing $name in both $credentials and $transfer."
            }
            New-Item -ItemType Directory -Path $credentials -Force | Out-Null
            Copy-Item -LiteralPath $source -Destination $destination
            Write-Host "Restored missing $name from the transfer folder."
        }
    }

    $forwarding = @($info | Where-Object { $_ -match '^Forwarding\(\d+\)=' })
    $expected = '="[^"]+,tcp,127\.0\.0\.1,22242,,22"$'
    if (-not @($forwarding | Where-Object { $_ -match $expected }).Count) {
        if (@($forwarding | Where-Object {
            $_ -match '^Forwarding\(\d+\)="guestssh,' -or
            $_ -match ',tcp,[^,]*,22242,'
        }).Count) {
            throw "An existing SSH forwarding rule conflicts with the expected rule. Nothing was changed:`n$($forwarding -join "`n")"
        }
        Write-Host 'Adding the missing loopback SSH forwarding rule...'
        Invoke-Native $vbox @(
            'controlvm', $vm, 'natpf1',
            'guestssh,tcp,127.0.0.1,22242,,22'
        ) | Out-Host
    }

    $sshArgs = @(
        '-n', '-i', $key, '-p', '22242',
        '-o', 'BatchMode=yes',
        '-o', 'ConnectTimeout=10',
        '-o', 'StrictHostKeyChecking=yes',
        '-o', "UserKnownHostsFile=$knownHosts",
        'ubuntu@127.0.0.1'
    )
    Write-Host 'Checking the Ubuntu SSH connection...'
    Invoke-Native 'ssh.exe' ($sshArgs + @('echo SSH_CONNECTED')) | Out-Host
    Write-Host 'Checking the Ubuntu app source switch...'
    $source = @(Invoke-Native 'ssh.exe' ($sshArgs + @(
        'sudo', '-n', '/usr/local/sbin/ubuntu-masterchief-source', 'status'
    )))
    $source | Out-Host
    if (-not @($source | Where-Object { $_ -match '^source=(pypi|github)$' }).Count) {
        throw 'The source switch did not report an active app. Check the guest services before switching sources.'
    }
    Write-Host 'Repair checks passed. Refresh the Masterchief page and connect to the Ubuntu desktop.'
}
catch {
    Write-Host "`nRepair stopped: $($_.Exception.Message)" -ForegroundColor Red
    Write-Host 'No VM was re-imported and no existing SSH credentials were overwritten.'
    exit 1
}
