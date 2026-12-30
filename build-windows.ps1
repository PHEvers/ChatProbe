param(
    [string]$Python = "python"
)

$ErrorActionPreference = "Stop"

function Get-DistDirectory([string]$Path) {
    $directory = Get-Item -LiteralPath $Path -Force
    $prefix = $distPath + [IO.Path]::DirectorySeparatorChar
    if (-not $directory.PSIsContainer -or
        ($directory.FullName -ne $distPath -and
         -not $directory.FullName.StartsWith($prefix, [StringComparison]::OrdinalIgnoreCase))) {
        throw "Pasta fora do diretório de distribuição: $Path"
    }
    for ($parent = $directory; $parent.FullName -ne $distPath; $parent = $parent.Parent) {
        if ($parent.Attributes -band [IO.FileAttributes]::ReparsePoint) {
            throw "A pasta de distribuição contém um vínculo: $($parent.FullName)"
        }
    }
    return $directory
}

function Remove-DistTree([string]$Path) {
    $directory = Get-DistDirectory $Path
    if ($directory.FullName -eq $distPath -or
        (Get-ChildItem -LiteralPath $directory.FullName -Recurse -Force -Attributes ReparsePoint |
            Select-Object -First 1)) {
        throw "Não foi possível confirmar que a pasta pode ser removida: $Path"
    }
    Remove-Item -LiteralPath $directory.FullName -Recurse -Force
}

function Get-PackageExecutable([string]$Package) {
    $executable = Join-Path $Package 'ChatProbe.exe'
    $pythonLibrary = Join-Path $Package '_internal/base_library.zip'
    if ((Test-Path -LiteralPath $executable -PathType Leaf) -and
        (Test-Path -LiteralPath $pythonLibrary -PathType Leaf)) {
        Get-Item -LiteralPath $executable
    }
}

Push-Location $PSScriptRoot
$previousBrowsersPath = $env:PLAYWRIGHT_BROWSERS_PATH
$buildLock = $null
$staging = $null
$preserveStaging = $false
try {
    $buildDirectory = New-Item -ItemType Directory -Path build -Force
    $lockPath = Join-Path $buildDirectory.FullName 'windows-build.lock'
    $buildLock = [IO.File]::Open($lockPath, 'OpenOrCreate', 'ReadWrite', 'None')
    $distDirectory = New-Item -ItemType Directory -Path dist -Force
    if ($distDirectory.Attributes -band [IO.FileAttributes]::ReparsePoint) {
        throw 'A pasta dist deve estar no projeto e não pode ser um vínculo.'
    }
    $distPath = $distDirectory.FullName
    $staging = New-Item -ItemType Directory -Path (Join-Path $distPath ".building-$([guid]::NewGuid())")

    $buildPython = "build/windows-venv/Scripts/python.exe"
    if (-not (Test-Path -LiteralPath $buildPython)) {
        & $Python -m venv build/windows-venv
        if ($LASTEXITCODE -ne 0) { throw "Não foi possível criar o ambiente Python de build." }
    }

    & $buildPython -m pip install playwright pyinstaller
    if ($LASTEXITCODE -ne 0) { throw "Não foi possível instalar as dependências do build." }

    $env:PLAYWRIGHT_BROWSERS_PATH = "0"
    & $buildPython -m playwright install --no-shell chromium
    if ($LASTEXITCODE -ne 0) { throw "Não foi possível baixar o Chromium para o pacote." }

    $versionFile = Join-Path $PSScriptRoot "VERSION"
    $releaseLabel = (Get-Content -LiteralPath $versionFile -Raw).Trim()
    if ($releaseLabel -notmatch '^\d{2}\.\d{2}\.\d{4}-\d+\.\d+\.\d+$') {
        throw 'Use DD.MM.AAAA-MAJOR.MINOR.PATCH em VERSION.'
    }
    $releaseName = "ChatProbe-$releaseLabel"
    $version = ($releaseLabel -split '-')[-1]
    $versionResource = Join-Path $buildDirectory.FullName "windows-version.txt"
    & $buildPython -m src.chatprobe.browser.version $versionResource
    if ($LASTEXITCODE -ne 0) { throw "Não foi possível gerar o recurso de versão do Windows." }

    $helpFile = Join-Path $PSScriptRoot "docs/guia-chatprobe.md"
    $example = Join-Path $PSScriptRoot "examples/prompts/cupom-nao-impresso.json"
    $importTemplate = Join-Path $PSScriptRoot "examples/prompt-import.json"
    & $buildPython -m PyInstaller --noconfirm --onedir --windowed --name ChatProbe `
        --paths $PSScriptRoot --specpath build --workpath build/pyinstaller `
        --distpath $staging.FullName --version-file $versionResource `
        --add-data "${versionFile}:." --add-data "${helpFile}:docs" --add-data "${example}:examples/prompts" `
        --add-data "${importTemplate}:examples" app/desktop.py
    if ($LASTEXITCODE -ne 0) { throw "Não foi possível gerar o ChatProbe.exe." }

    $package = Join-Path $staging.FullName "ChatProbe"
    $executable = Get-PackageExecutable $package
    $bundledVersion = Join-Path $package "_internal/VERSION"
    $bundledExample = Join-Path $package "_internal/examples/prompts/cupom-nao-impresso.json"
    $bundledImportTemplate = Join-Path $package "_internal/examples/prompt-import.json"
    $bundledChromium = Join-Path $package "_internal/playwright/driver/package/.local-browsers"
    if (-not $executable -or
        -not (Test-Path -LiteralPath $bundledExample -PathType Leaf) -or
        -not (Test-Path -LiteralPath $bundledImportTemplate -PathType Leaf) -or
        -not (Test-Path -LiteralPath $bundledChromium -PathType Container) -or
        -not (Get-ChildItem -LiteralPath $bundledChromium -Filter chrome.exe -Recurse |
              Select-Object -First 1)) {
        throw "O pacote está incompleto. Confira o executável, a biblioteca Python, os exemplos e o Chromium."
    }

    if (-not (Test-Path -LiteralPath $bundledVersion -PathType Leaf) -or
        (Get-Content -LiteralPath $bundledVersion -Raw).Trim() -ne $releaseLabel -or
        $executable.VersionInfo.ProductVersion -ne $version) {
        throw "A versão do aplicativo e a do executável devem corresponder a VERSION."
    }

    $zipName = "$releaseName.zip"
    $distributionZip = Join-Path $staging.FullName $zipName
    Compress-Archive -LiteralPath $package -DestinationPath $distributionZip
    & $buildPython -m zipfile -t $distributionZip
    if ($LASTEXITCODE -ne 0) { throw "O ZIP do ChatProbe é inválido." }

    $readyPackage = Get-DistDirectory $package
    Move-Item -LiteralPath $distributionZip -Destination $readyPackage.FullName
    $releasePath = Join-Path $distPath $releaseName
    $archive = Join-Path $staging.FullName 'previous'
    $archived = $false
    if (Test-Path -LiteralPath $releasePath) {
        $existing = Get-DistDirectory $releasePath
        $entries = @(Get-ChildItem -LiteralPath $existing.FullName -Force)
        if ($entries.Count -ne 3 -or
            -not (Get-PackageExecutable $existing.FullName) -or
            -not (Test-Path -LiteralPath (Join-Path $existing.FullName $zipName) -PathType Leaf) -or
            (Get-ChildItem -LiteralPath $existing.FullName -Recurse -Force -Attributes ReparsePoint |
                Select-Object -First 1)) {
            throw "A pasta já existe e contém arquivos fora do pacote esperado: $releasePath"
        }
        Move-Item -LiteralPath $existing.FullName -Destination $archive
        $archived = $true
    }

    try {
        Move-Item -LiteralPath $readyPackage.FullName -Destination $releasePath
    }
    catch {
        if ($archived) {
            try {
                $backup = Get-DistDirectory $archive
                Move-Item -LiteralPath $backup.FullName -Destination $releasePath
            }
            catch {
                $preserveStaging = $true
                Write-Warning "Confira a pasta de recuperação: $($staging.FullName)"
                throw
            }
        }
        throw
    }

    Write-Host "ZIP: $(Join-Path $releasePath $zipName)"
    Write-Host "Executável: $(Join-Path $releasePath 'ChatProbe.exe')"
    Write-Host "Dependências: $(Join-Path $releasePath '_internal')"
}
finally {
    if ($staging -and -not $preserveStaging) {
        try {
            Remove-DistTree $staging.FullName
        }
        catch {
            Write-Warning "Não foi possível limpar os arquivos temporários do build. $($_.Exception.Message)"
        }
    }
    if ($buildLock) {
        $buildLock.Dispose()
    }
    $env:PLAYWRIGHT_BROWSERS_PATH = $previousBrowsersPath
    Pop-Location
}
