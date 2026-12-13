# Verify the Authenticode signature of a single signed executable.
#
# This script is used:
#   - by signtool.ps1 after each signing operation
#   - by the Windows Pipeline for the installer and the installed
#     application and uninstaller
#
# Public policy (all other cases, always in GitHub Actions):
#   - Windows reports the signature as valid: intact image, publicly
#     trusted signer chain, valid timestamp
#   - SHA-256 image digest
#   - signer TIP TEKNOLOGI I PRAKSIS AS
#   - RFC 3161 timestamp with SHA-256, bound to the signature and
#     validated by Windows
#
# Local SignPath test policy (TAPMAP_SIGNING_PROVIDER=signpath and
# SIGNPATH_SIGNING_POLICY=test-signing, outside GitHub Actions):
#   - valid signature over the signed image digest, checked without
#     Windows trust
#   - SHA-256 image digest that matches the digest Windows calculates
#     for the file
#   - signer certificate thumbprint SIGNPATH_TEST_CERTIFICATE_THUMBPRINT
#   No public trust or timestamp is required.
#
# Throws if verification fails. Requires PowerShell 7.

param(
    [Parameter(Mandatory = $true)]
    [string]$File
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

Add-Type -AssemblyName System.Formats.Asn1
Add-Type -AssemblyName System.Security.Cryptography.Pkcs

# Catalog hashing API: the same Authenticode image digest that Windows uses
# for signature verification, calculated without any certificate trust.
Add-Type -Namespace TapMap -Name WinTrust -MemberDefinition @'
[DllImport("wintrust.dll", SetLastError = true, CharSet = CharSet.Unicode)]
public static extern bool CryptCATAdminAcquireContext2(
    out IntPtr catAdmin, IntPtr subsystem, string hashAlgorithm, IntPtr strongHashPolicy, uint flags);

[DllImport("wintrust.dll", SetLastError = true)]
public static extern bool CryptCATAdminCalcHashFromFileHandle2(
    IntPtr catAdmin, Microsoft.Win32.SafeHandles.SafeFileHandle file, ref uint hashSize,
    byte[] hash, uint flags);

[DllImport("wintrust.dll", SetLastError = true)]
public static extern bool CryptCATAdminReleaseContext(IntPtr catAdmin, uint flags);
'@

# Subject name, not thumbprint: Artifact Signing certificates rotate daily.
$expectedSigner = "TIP TEKNOLOGI I PRAKSIS AS"
$sha256Oid = "2.16.840.1.101.3.4.2.1"
$rfc3161TimestampOid = "1.3.6.1.4.1.311.3.3.1"

function Test-LocalSignPathTestPolicy {
    <#
    .SYNOPSIS
    Return whether the local SignPath test policy applies.
    #>
    return $env:TAPMAP_SIGNING_PROVIDER -ceq "signpath" -and
        $env:SIGNPATH_SIGNING_POLICY -ceq "test-signing" -and
        $env:GITHUB_ACTIONS -ne "true"
}

function Get-EmbeddedSignature {
    <#
    .SYNOPSIS
    Return the decoded PKCS #7 signature embedded in a PE file.
    #>
    param([string]$Path)

    $bytes = [System.IO.File]::ReadAllBytes($Path)
    $optionalHeader = [BitConverter]::ToInt32($bytes, 0x3C) + 24
    $dataDirectories = switch ([BitConverter]::ToUInt16($bytes, $optionalHeader)) {
        0x10B { $optionalHeader + 96 }   # PE32
        0x20B { $optionalHeader + 112 }  # PE32+
        default { throw "Unsupported PE format: $Path" }
    }

    # Data directory 4 holds the certificate table as file offset and size.
    $offset = [BitConverter]::ToInt32($bytes, $dataDirectories + 32)
    if ([BitConverter]::ToInt32($bytes, $dataDirectories + 36) -eq 0) {
        throw "No embedded signature: $Path"
    }

    # WIN_CERTIFICATE: dwLength, wRevision, wCertificateType, bCertificate.
    $length = [BitConverter]::ToInt32($bytes, $offset)
    $certificateType = [BitConverter]::ToUInt16($bytes, $offset + 6)
    if ($certificateType -ne 2) {
        throw "Unsupported certificate type $certificateType in $Path"
    }

    $cms = [System.Security.Cryptography.Pkcs.SignedCms]::new()
    $cms.Decode([byte[]]$bytes[($offset + 8)..($offset + $length - 1)])
    if ($cms.SignerInfos.Count -ne 1) {
        throw "Expected one signer in ${Path}, found $($cms.SignerInfos.Count)"
    }
    return $cms
}

function Get-IndirectDataDigest {
    <#
    .SYNOPSIS
    Return the signed image digest algorithm and value from SpcIndirectDataContent.
    #>
    param([System.Security.Cryptography.Pkcs.SignedCms]$Cms)

    # SpcIndirectDataContent ::= SEQUENCE { data, messageDigest DigestInfo }
    $reader = [System.Formats.Asn1.AsnReader]::new(
        $Cms.ContentInfo.Content,
        [System.Formats.Asn1.AsnEncodingRules]::BER,
        [System.Formats.Asn1.AsnReaderOptions]::new()
    )
    $indirectData = $reader.ReadSequence($null)
    [void]$indirectData.ReadEncodedValue()
    $digestInfo = $indirectData.ReadSequence($null)
    $algorithm = $digestInfo.ReadSequence($null).ReadObjectIdentifier($null)
    $digest = $digestInfo.ReadOctetString($null)

    return [pscustomobject]@{ AlgorithmOid = $algorithm; Digest = $digest }
}

function Get-ImageDigest {
    <#
    .SYNOPSIS
    Return the SHA-256 Authenticode image digest that Windows calculates for a file.
    #>
    param([string]$Path)

    $catAdmin = [IntPtr]::Zero
    if (-not [TapMap.WinTrust]::CryptCATAdminAcquireContext2(
            [ref]$catAdmin, [IntPtr]::Zero, "SHA256", [IntPtr]::Zero, 0)) {
        throw [System.ComponentModel.Win32Exception]::new(
            [System.Runtime.InteropServices.Marshal]::GetLastPInvokeError())
    }

    $stream = [System.IO.File]::OpenRead($Path)
    try {
        $hashSize = [uint32]32
        $hash = [byte[]]::new($hashSize)
        if (-not [TapMap.WinTrust]::CryptCATAdminCalcHashFromFileHandle2(
                $catAdmin, $stream.SafeFileHandle, [ref]$hashSize, $hash, 0)) {
            throw [System.ComponentModel.Win32Exception]::new(
                [System.Runtime.InteropServices.Marshal]::GetLastPInvokeError())
        }
        if ($hashSize -ne 32) {
            throw "Unexpected image digest size $hashSize for $Path"
        }
        return , $hash
    }
    finally {
        $stream.Dispose()
        [void][TapMap.WinTrust]::CryptCATAdminReleaseContext($catAdmin, 0)
    }
}

function Assert-LocalTestSignature {
    <#
    .SYNOPSIS
    Throw unless the signature is intact and made with the configured test certificate.
    #>
    param(
        [System.Security.Cryptography.Pkcs.SignedCms]$Cms,
        [pscustomobject]$ImageDigest
    )

    $expectedThumbprint = $env:SIGNPATH_TEST_CERTIFICATE_THUMBPRINT
    if ([string]::IsNullOrWhiteSpace($expectedThumbprint)) {
        throw "SIGNPATH_TEST_CERTIFICATE_THUMBPRINT environment variable is not set."
    }

    $signer = $Cms.SignerInfos[0].Certificate
    if ($signer.Thumbprint -ne $expectedThumbprint) {
        throw "Unexpected test signer on ${File}: $($signer.Thumbprint)"
    }

    # Signature over the signed attributes and the indirect data they digest.
    $Cms.CheckSignature($true)

    $actualDigest = [Convert]::ToHexString((Get-ImageDigest -Path $File))
    if ($actualDigest -ne [Convert]::ToHexString($ImageDigest.Digest)) {
        throw "Image digest does not match the signature in $File"
    }

    Write-Host "Verified test signature (not publicly trusted): $File"
    Write-Host "  Signer:     $($signer.Subject)"
    Write-Host "  Thumbprint: $($signer.Thumbprint)"
}

function Assert-PublicSignature {
    <#
    .SYNOPSIS
    Throw unless Windows trusts the signature and its RFC 3161 timestamp from the expected signer.
    #>
    param([System.Security.Cryptography.Pkcs.SignedCms]$Cms)

    $signature = Get-AuthenticodeSignature -LiteralPath $File
    if ($signature.Status -ne [System.Management.Automation.SignatureStatus]::Valid) {
        throw "Invalid signature on ${File}: $($signature.Status) $($signature.StatusMessage)"
    }

    $signerInfo = $Cms.SignerInfos[0]
    $signer = $signature.SignerCertificate
    if ($signerInfo.Certificate.Thumbprint -ne $signer.Thumbprint) {
        throw "Embedded signer does not match the signer verified by Windows in $File"
    }

    $signerName = $signer.GetNameInfo(
        [System.Security.Cryptography.X509Certificates.X509NameType]::SimpleName,
        $false
    )
    if ($signerName -cne $expectedSigner) {
        throw "Unexpected signer on ${File}: '$signerName'"
    }

    # A timestamp certificate alone proves nothing; the token must be RFC 3161,
    # signed by its TSA, and bound to this signature.
    $timestampAttributes = @(
        $signerInfo.UnsignedAttributes | Where-Object { $_.Oid.Value -eq $rfc3161TimestampOid }
    )
    if ($timestampAttributes.Count -ne 1) {
        throw "No RFC 3161 timestamp in $File"
    }

    $token = $null
    $bytesConsumed = 0
    if (-not [System.Security.Cryptography.Pkcs.Rfc3161TimestampToken]::TryDecode(
            $timestampAttributes[0].Values[0].RawData, [ref]$token, [ref]$bytesConsumed)) {
        throw "Unreadable RFC 3161 timestamp in $File"
    }

    $tsaCertificate = $null
    if (-not $token.VerifySignatureForSignerInfo($signerInfo, [ref]$tsaCertificate, $null)) {
        throw "RFC 3161 timestamp does not match the signature in $File"
    }
    if ($token.TokenInfo.HashAlgorithmId.Value -ne $sha256Oid) {
        throw "Timestamp digest is not SHA-256 in $File"
    }

    # Windows validated the timestamp and its chain for the Valid status;
    # the matching TSA certificate ties that validation to this token.
    $windowsTimestamper = $signature.TimeStamperCertificate
    if ($null -eq $windowsTimestamper -or $windowsTimestamper.Thumbprint -ne $tsaCertificate.Thumbprint) {
        throw "Windows did not validate the RFC 3161 timestamp in $File"
    }

    $timestampUtc = $token.TokenInfo.Timestamp.UtcDateTime
    if ($timestampUtc -lt $signer.NotBefore.ToUniversalTime() -or
        $timestampUtc -gt $signer.NotAfter.ToUniversalTime()) {
        throw "Timestamp $timestampUtc is outside the signer certificate validity in $File"
    }

    Write-Host "Verified signature: $File"
    Write-Host "  Signer:     $($signer.Subject)"
    Write-Host "  Issuer:     $($signer.Issuer)"
    Write-Host "  Thumbprint: $($signer.Thumbprint)"
    Write-Host "  Timestamp:  $($timestampUtc.ToString('u')) ($($tsaCertificate.Subject))"
}

$cms = Get-EmbeddedSignature -Path $File

$imageDigest = Get-IndirectDataDigest -Cms $cms
if ($imageDigest.AlgorithmOid -ne $sha256Oid) {
    throw "Image digest is not SHA-256 in ${File}: $($imageDigest.AlgorithmOid)"
}

if (Test-LocalSignPathTestPolicy) {
    Assert-LocalTestSignature -Cms $cms -ImageDigest $imageDigest
}
else {
    Assert-PublicSignature -Cms $cms
}
