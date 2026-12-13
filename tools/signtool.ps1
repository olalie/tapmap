# Sign and verify a single executable.
#
# This script is used:
#   - directly by build_windows.py to sign TapMap.exe
#   - by Inno Setup to sign the generated uninstaller and installer
#
# Signing provider, selected by TAPMAP_SIGNING_PROVIDER:
#   microsoft (default)
#       Microsoft Artifact Signing with the authenticated Azure CLI session.
#       Requires AZURE_SIGNING_ACCOUNT and AZURE_CERTIFICATE_PROFILE.
#   signpath
#       SignPath. Requires SIGNPATH_API_TOKEN and SIGNPATH_SIGNING_POLICY.
#       The test-signing policy is rejected in GitHub Actions; local
#       packages with it also require SIGNPATH_TEST_CERTIFICATE_THUMBPRINT.
#
# A failure with the selected provider fails the script; there is no
# fallback to another provider. Every signed file is verified with
# verify_signature.ps1, which selects the verification policy.
#
# Missing PowerShell modules are installed for the current user.
# Requires PowerShell 7.

param(
    [Parameter(Mandatory = $true)]
    [string]$File
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

function Get-RequiredVariable {
    <#
    .SYNOPSIS
    Return a non-empty environment variable; throw if it is unset.
    #>
    param([string]$Name)

    $value = [Environment]::GetEnvironmentVariable($Name)
    if ([string]::IsNullOrWhiteSpace($value)) {
        throw "$Name environment variable is not set."
    }
    return $value
}

function Invoke-MicrosoftSigning {
    <#
    .SYNOPSIS
    Sign a file in place with Microsoft Artifact Signing.
    #>
    param([string]$Path)

    # Same module version as azure/artifact-signing-action v2.
    $moduleVersion = "0.1.8"
    $endpoint = "https://neu.codesigning.azure.net/"
    $signingAccount = Get-RequiredVariable "AZURE_SIGNING_ACCOUNT"
    $certificateProfile = Get-RequiredVariable "AZURE_CERTIFICATE_PROFILE"

    if (-not (Get-Module -ListAvailable ArtifactSigning |
            Where-Object Version -eq $moduleVersion)) {
        Write-Host "Installing ArtifactSigning PowerShell module $moduleVersion..."
        Install-Module ArtifactSigning `
            -RequiredVersion $moduleVersion `
            -Repository PSGallery `
            -Scope CurrentUser `
            -Force
    }

    Import-Module ArtifactSigning -RequiredVersion $moduleVersion

    # Azure CLI session only: never pick up other credentials on the machine.
    $parameters = @{
        Endpoint                            = $endpoint
        CodeSigningAccountName              = $signingAccount
        CertificateProfileName              = $certificateProfile
        Files                               = $Path
        FileDigest                          = "SHA256"
        TimestampRfc3161                    = "http://timestamp.acs.microsoft.com"
        TimestampDigest                     = "SHA256"
        ExcludeEnvironmentCredential        = $true
        ExcludeWorkloadIdentityCredential   = $true
        ExcludeManagedIdentityCredential    = $true
        ExcludeSharedTokenCacheCredential   = $true
        ExcludeVisualStudioCredential       = $true
        ExcludeVisualStudioCodeCredential   = $true
        ExcludeAzurePowerShellCredential    = $true
        ExcludeAzureDeveloperCliCredential  = $true
        ExcludeInteractiveBrowserCredential = $true
    }

    # Throws on SignTool errors but accepts SignTool warnings, such as a
    # missing timestamp; verify_signature.ps1 rejects those files.
    Invoke-ArtifactSigning @parameters
}

function Invoke-SignPathSigning {
    <#
    .SYNOPSIS
    Sign a file in place with SignPath.
    #>
    param([string]$Path)

    $organizationId = "95d3450c-5444-470c-a16f-9e990aacf813"
    $projectSlug = "tapmap"
    $signingPolicy = Get-RequiredVariable "SIGNPATH_SIGNING_POLICY"
    $apiToken = Get-RequiredVariable "SIGNPATH_API_TOKEN"

    # Test signatures are accepted only for local packages.
    if ($signingPolicy -ceq "test-signing") {
        if ($env:GITHUB_ACTIONS -eq "true") {
            throw "The SignPath test-signing policy is not allowed in GitHub Actions."
        }
        [void](Get-RequiredVariable "SIGNPATH_TEST_CERTIFICATE_THUMBPRINT")
    }

    if (-not (Get-Module -ListAvailable SignPath)) {
        Write-Host "Installing SignPath PowerShell module..."
        Install-Module SignPath `
            -Scope CurrentUser `
            -Force `
            -AllowClobber
    }

    Import-Module SignPath

    Submit-SigningRequest `
        -ApiToken $apiToken `
        -OrganizationId $organizationId `
        -ProjectSlug $projectSlug `
        -SigningPolicySlug $signingPolicy `
        -InputArtifactPath $Path `
        -WaitForCompletion `
        -OutputArtifactPath $Path `
        -Force
}

$provider = $env:TAPMAP_SIGNING_PROVIDER
if ([string]::IsNullOrWhiteSpace($provider)) {
    $provider = "microsoft"
}

try {
    Write-Host "Signing with ${provider}: $File"

    switch -CaseSensitive ($provider) {
        "microsoft" { Invoke-MicrosoftSigning -Path $File }
        "signpath" { Invoke-SignPathSigning -Path $File }
        default {
            throw "Unknown TAPMAP_SIGNING_PROVIDER '$provider'. Use 'microsoft' or 'signpath'."
        }
    }

    & (Join-Path $PSScriptRoot "verify_signature.ps1") -File $File

    Write-Host "Signing completed."
    exit 0
}
catch {
    $Host.UI.WriteErrorLine("Signing failed: $_")
    exit 1
}
