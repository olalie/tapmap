# Verify the Authenticode signature of a single signed executable.
#
# This script is used:
#   - by signtool.ps1 after each signing operation
#   - by the Windows Pipeline for the installer and the installed
#     application and uninstaller
#
# Policy, the same for every signing provider, as reported by
# Get-AuthenticodeSignature:
#   - status Valid: Windows accepts the Authenticode signature's
#     integrity and trust under its own policy
#   - signature embedded in the file, not taken from a catalog
#   - signer TIP TEKNOLOGI I PRAKSIS AS
#   - timestamp certificate present for the verified signature
#
# Digest algorithms and timestamp format are deliberately not enforced.
# SHA-256 and RFC 3161 are configured for Microsoft Artifact Signing in
# signtool.ps1; a SignPath production policy needs its own review.
#
# Throws if verification fails. Requires PowerShell 7.

param(
    [Parameter(Mandatory = $true)]
    [string]$File
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

# Subject name, not thumbprint: Artifact Signing certificates rotate daily.
$expectedSigner = "TIP TEKNOLOGI I PRAKSIS AS"

$signature = Get-AuthenticodeSignature -LiteralPath $File

if ($signature.Status -ne [System.Management.Automation.SignatureStatus]::Valid) {
    throw "Invalid signature on ${File}: $($signature.Status) $($signature.StatusMessage)"
}

# Catalog signatures depend on the local catalog store, not on the delivered file.
if ($signature.SignatureType -ne [System.Management.Automation.SignatureType]::Authenticode) {
    throw "No embedded Authenticode signature on ${File}: $($signature.SignatureType)"
}

$signer = $signature.SignerCertificate
if ($null -eq $signer) {
    throw "No signer certificate on $File"
}

$signerName = $signer.GetNameInfo(
    [System.Security.Cryptography.X509Certificates.X509NameType]::SimpleName,
    $false
)
if ($signerName -cne $expectedSigner) {
    throw "Unexpected signer on ${File}: '$signerName'"
}

# Artifact Signing certificates are valid for days; without a timestamp the
# signature stops validating when the certificate expires.
$timestamper = $signature.TimeStamperCertificate
if ($null -eq $timestamper) {
    throw "No timestamp on $File"
}

Write-Host "Verified signature: $File"
Write-Host "  Signer:      $($signer.Subject)"
Write-Host "  Issuer:      $($signer.Issuer)"
Write-Host "  Thumbprint:  $($signer.Thumbprint)"
Write-Host "  Timestamper: $($timestamper.Subject)"
