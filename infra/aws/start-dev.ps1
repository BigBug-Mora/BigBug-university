[CmdletBinding()]
param(
    [ValidatePattern('^[a-zA-Z0-9_.-]+$')]
    [string]$AwsProfile = 'estateflow-dev',
    [switch]$Check
)

$ErrorActionPreference = 'Stop'
$region = 'ap-south-1'
$port = 15432
$repo = (Resolve-Path (Join-Path $PSScriptRoot '../..')).Path
$identityFile = (Resolve-Path (Join-Path $repo 'project/.env.identity')).Path
$caFile = (Resolve-Path (Join-Path $repo 'project/ap-south-1-bundle.pem')).Path
$aws = (Get-Command aws.exe).Source
$null = Get-Command session-manager-plugin.exe
$awsOptions = @('--profile', $AwsProfile, '--region', $region, '--no-cli-pager')
$compose = @(
    '-p', 'estateflow-identity-live', '--env-file', $identityFile,
    '-f', (Join-Path $repo 'project/compose.yaml'),
    '-f', (Join-Path $repo 'project/compose.identity-rds.yaml'),
    '--profile', 'identity', '--profile', 'jobs'
)

function Test-TunnelPort {
    $client = [System.Net.Sockets.TcpClient]::new()
    try {
        $client.Connect('127.0.0.1', $port)
        return $true
    } catch [System.Net.Sockets.SocketException] {
        return $false
    } finally {
        $client.Dispose()
    }
}

docker info --format '{{.ServerVersion}}' | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'Start Docker Desktop and try again.' }
$reuseTunnel = Test-TunnelPort
if ($reuseTunnel) {
    $listeners = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue |
        Where-Object LocalAddress -eq '127.0.0.1'
    $owners = @($listeners | ForEach-Object { (Get-Process -Id $_.OwningProcess).ProcessName })
    if ($owners.Count -ne 1 -or $owners[0] -ne 'session-manager-plugin') {
        throw "Port $port is in use by another program."
    }
}
if ($Check) {
    $running = docker ps --filter 'label=com.docker.compose.project=estateflow-identity-live' --format '{{.Names}}'
    if ($LASTEXITCODE -ne 0 -or $running) { throw 'Check mode requires the AWS development containers to be stopped.' }
}

$credentialsJson = & $aws configure export-credentials @awsOptions --format process
if ($LASTEXITCODE -ne 0) {
    throw "Run aws login --profile $AwsProfile --region $region and retry."
}
$credentials = $credentialsJson | ConvertFrom-Json
if (-not ($credentials.AccessKeyId -and $credentials.SecretAccessKey -and $credentials.SessionToken)) {
    throw "The AWS profile $AwsProfile must supply temporary session credentials."
}

$instanceQuery = @(
    'ec2', 'describe-instances', '--filters',
    'Name=tag:Name,Values=estateflow-tunnel', 'Name=instance-state-name,Values=running',
    '--query', 'Reservations[].Instances[].InstanceId', '--output', 'text'
)
$instance = & $aws @instanceQuery @awsOptions
if ($LASTEXITCODE -ne 0 -or $instance -isnot [string] -or $instance -notmatch '^i-[a-f0-9]+$') {
    throw 'Expected one running EC2 instance named estateflow-tunnel.'
}
$dbQuery = @(
    'rds', 'describe-db-instances', '--db-instance-identifier', 'estateflow-postgres-dev',
    '--query', 'DBInstances[0].Endpoint.Address', '--output', 'text'
)
$endpoint = & $aws @dbQuery @awsOptions
if ($LASTEXITCODE -ne 0 -or $endpoint -notmatch '^[a-z0-9.-]+\.rds\.amazonaws\.com$') {
    throw 'Could not resolve the estateflow-postgres-dev RDS endpoint.'
}

$environment = @{
    AWS_ACCESS_KEY_ID = $credentials.AccessKeyId
    AWS_SECRET_ACCESS_KEY = $credentials.SecretAccessKey
    AWS_SESSION_TOKEN = $credentials.SessionToken
    ESTATEFLOW_RDS_CA_FILE = $caFile
}
$previousEnvironment = @{}
foreach ($name in $environment.Keys) {
    $previousEnvironment[$name] = [Environment]::GetEnvironmentVariable($name, 'Process')
}

$tunnelOutput = $null
$tunnelErrors = $null
$tunnel = $null
$composeStarted = $false
try {
    if ($reuseTunnel) {
        Write-Host 'Using the existing local AWS Session Manager tunnel.'
    } else {
        $tunnelOutput = New-TemporaryFile
        $tunnelErrors = New-TemporaryFile
        $tunnelArgs = @('ssm', 'start-session') + $awsOptions + @(
            '--target', $instance, '--document-name', 'AWS-StartPortForwardingSessionToRemoteHost',
            '--parameters', "host=$endpoint,portNumber=5432,localPortNumber=$port"
        )
        $processOptions = @{
            FilePath = $aws
            ArgumentList = $tunnelArgs
            WindowStyle = 'Hidden'
            PassThru = $true
            RedirectStandardOutput = $tunnelOutput.FullName
            RedirectStandardError = $tunnelErrors.FullName
        }
        Write-Host 'Opening the shared RDS tunnel...'
        $tunnel = Start-Process @processOptions

        $deadline = [DateTime]::UtcNow.AddSeconds(45)
        while (-not (Test-TunnelPort)) {
            if ($tunnel.HasExited -or [DateTime]::UtcNow -ge $deadline) {
                $detail = [string](Get-Content -LiteralPath $tunnelErrors.FullName -Raw)
                throw "The SSM tunnel did not open on port $port. $($detail.Trim())"
            }
            Start-Sleep -Milliseconds 500
        }
    }

    foreach ($name in $environment.Keys) {
        [Environment]::SetEnvironmentVariable($name, $environment[$name], 'Process')
    }
    $composeStarted = $true
    docker compose @compose up --build --detach --wait
    if ($LASTEXITCODE -ne 0) { throw 'Docker Compose could not start the AWS development stack.' }

    $probe = @'
import os
import psycopg

url = os.environ["ESTATEFLOW_PROPERTY_DATABASE_URL"].replace("postgresql+psycopg://", "postgresql://", 1)
with psycopg.connect(url, connect_timeout=8) as db:
    print(db.execute("select current_database()").fetchone()[0])
'@
    $database = $probe | docker compose @compose exec -T property-service python -
    if ($LASTEXITCODE -ne 0 -or $database -ne 'estateflow_app') {
        throw 'The Property service could not verify its connection to the shared EstateFlow database.'
    }
    Write-Host 'EstateFlow is running at http://localhost:3000.'
    if (-not $Check) {
        $null = Read-Host 'Press Enter to stop the stack'
    }
} finally {
    if ($composeStarted) {
        docker compose @compose stop
        if ($LASTEXITCODE -ne 0) { Write-Warning 'Docker Compose could not stop every development container.' }
    }
    if ($null -ne $tunnel) {
        $log = Get-Content -LiteralPath $tunnelOutput.FullName -Raw
        if ($log -match 'Starting session with SessionId:\s*([a-zA-Z0-9_.-]+)') {
            & $aws ssm terminate-session @awsOptions --session-id $Matches[1] | Out-Null
            if ($LASTEXITCODE -ne 0) { Write-Warning 'AWS did not confirm termination of the RDS tunnel session.' }
        }
        if (-not $tunnel.WaitForExit(5000)) {
            taskkill.exe /PID $tunnel.Id /T /F | Out-Null
        }
        $tunnel.Dispose()
    }
    foreach ($name in $previousEnvironment.Keys) {
        [Environment]::SetEnvironmentVariable($name, $previousEnvironment[$name], 'Process')
    }
    foreach ($logFile in @($tunnelOutput, $tunnelErrors)) {
        if ($null -ne $logFile) { Remove-Item -LiteralPath $logFile.FullName }
    }
}
