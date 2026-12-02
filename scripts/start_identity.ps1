# Локальный IdP загружается только при самостоятельном запуске этого скрипта.
param(
    [ValidateSet('docker', 'host')][string]$Backend = 'docker',
    [switch]$DownloadImage
)
$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
Push-Location $projectRoot
try {
    python scripts/configure_identity.py --backend $Backend
    if ($LASTEXITCODE -ne 0) { throw 'Не удалось подготовить .env.' }
    if ($DownloadImage) {
        docker compose --profile identity pull identity-provider
        if ($LASTEXITCODE -ne 0) { throw 'Не удалось загрузить Keycloak.' }
    }
    docker compose --profile identity up -d --no-build --pull never identity-provider
    if ($LASTEXITCODE -ne 0) { throw 'Не удалось запустить Keycloak. Для первой загрузки укажите -DownloadImage.' }
    $ready = $false
    for ($attempt = 0; $attempt -lt 60; $attempt++) {
        try {
            $discovery = Invoke-RestMethod -Uri 'http://127.0.0.1:8090/realms/rag/.well-known/openid-configuration' -NoProxy -TimeoutSec 3
            if ($discovery.issuer -eq 'http://127.0.0.1:8090/realms/rag') { $ready = $true; break }
        } catch { Start-Sleep -Seconds 2 }
    }
    if (-not $ready) { throw 'IdP не готов. Посмотрите docker compose --profile identity logs identity-provider.' }
    # Повторный import не обновляет realm: недостающий email старого demo-профиля
    # дополняется точечно, без удаления пользователей, ролей или volume.
    python scripts/configure_identity.py --sync-profile
    if ($LASTEXITCODE -ne 0) { throw 'Не удалось дополнить демо-профиль Keycloak.' }
    python scripts/configure_identity.py --backend $Backend --enable
    if ($LASTEXITCODE -ne 0) { throw 'Не удалось включить OIDC.' }
    if ($Backend -eq 'docker') {
        # Все процессы сервиса должны читать одинаковую новую конфигурацию входа.
        docker compose --profile observability --profile orchestration --profile web-operations build support-agent
        if ($LASTEXITCODE -ne 0) { throw 'Не удалось собрать API.' }
        docker compose --profile observability --profile orchestration --profile web-operations up -d --force-recreate support-agent orchestration-worker web-worker
        if ($LASTEXITCODE -ne 0) { throw 'Не удалось перезапустить API/workers.' }
    } else {
        Write-Host 'Перезапустите host rag-support с вашим provider-конфигом: он загрузит .env.'
    }
    Write-Host 'Keycloak: http://127.0.0.1:8090; приложение: http://127.0.0.1:5173.'
    Write-Host 'Имя и пароль демо-пользователя: KEYCLOAK_DEMO_USERNAME / KEYCLOAK_DEMO_PASSWORD в .env.'
} finally { Pop-Location }
