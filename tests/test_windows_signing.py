"""Test the policy decisions of the Windows signing and verification scripts.

PowerShell stubs replace Get-AuthenticodeSignature and the SignPath module
commands; no file is signed and no certificate store is used.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys

import pytest
from build_windows import SIGN_SCRIPT

VERIFY_SCRIPT = SIGN_SCRIPT.with_name("verify_signature.ps1")
EXPECTED_SIGNER = "TIP TEKNOLOGI I PRAKSIS AS"

pytestmark = pytest.mark.skipif(
    sys.platform != "win32" or shutil.which("pwsh") is None,
    reason="the signing scripts require Windows and PowerShell 7",
)

# Reads the result to report from TAPMAP_TEST_* environment variables.
_SIGNATURE_STUB = r"""
function New-TestCertificate {
    <#
    .SYNOPSIS
    Return an in-memory self-signed certificate with the given common name.
    #>
    param([string]$Name)
    $request = [System.Security.Cryptography.X509Certificates.CertificateRequest]::new(
        "CN=$Name",
        [System.Security.Cryptography.ECDsa]::Create(),
        [System.Security.Cryptography.HashAlgorithmName]::SHA256)
    return $request.CreateSelfSigned([DateTimeOffset]::UtcNow, [DateTimeOffset]::UtcNow.AddDays(1))
}

function Get-AuthenticodeSignature {
    <#
    .SYNOPSIS
    Return the signature result described by the TAPMAP_TEST_* environment variables.
    #>
    param([string]$LiteralPath)
    $timestamper = $null
    if ($env:TAPMAP_TEST_HAS_TIMESTAMP -eq "true") {
        $timestamper = New-TestCertificate "Test Timestamp Authority"
    }
    return [pscustomobject]@{
        Status = [System.Management.Automation.SignatureStatus]$env:TAPMAP_TEST_STATUS
        StatusMessage = "Stub status message"
        SignatureType = [System.Management.Automation.SignatureType]$env:TAPMAP_TEST_SIGNATURE_TYPE
        SignerCertificate = New-TestCertificate $env:TAPMAP_TEST_SIGNER
        TimeStamperCertificate = $timestamper
    }
}
"""

# Fails loudly if the script gets past the policy check.
_SIGNPATH_STUB = r"""
function Install-Module {
    <#
    .SYNOPSIS
    Throw instead of installing a module.
    #>
    throw "Install-Module called"
}

function Import-Module {
    <#
    .SYNOPSIS
    Throw instead of importing a module.
    #>
    throw "Import-Module called"
}

function Submit-SigningRequest {
    <#
    .SYNOPSIS
    Throw instead of submitting a signing request.
    #>
    throw "Submit-SigningRequest called"
}
"""


def _run_powershell(
    command: str, variables: dict[str, str | None]
) -> subprocess.CompletedProcess[str]:
    """Run a PowerShell 7 command with the given environment variables set, or removed if None."""
    env = os.environ.copy()
    for name, value in variables.items():
        if value is None:
            env.pop(name, None)
        else:
            env[name] = value

    return subprocess.run(
        ["pwsh", "-NoProfile", "-NonInteractive", "-Command", command],
        capture_output=True,
        text=True,
        timeout=60,
        env=env,
    )


def _verify(
    status: str = "Valid",
    signature_type: str = "Authenticode",
    signer: str = EXPECTED_SIGNER,
    has_timestamp: bool = True,
) -> subprocess.CompletedProcess[str]:
    """Run verify_signature.ps1 against a stubbed Get-AuthenticodeSignature result."""
    return _run_powershell(
        f"{_SIGNATURE_STUB}\n& '{VERIFY_SCRIPT}' -File 'tapmap.exe'",
        {
            "TAPMAP_TEST_STATUS": status,
            "TAPMAP_TEST_SIGNATURE_TYPE": signature_type,
            "TAPMAP_TEST_SIGNER": signer,
            "TAPMAP_TEST_HAS_TIMESTAMP": "true" if has_timestamp else "false",
        },
    )


def test_verify_signature_accepts_valid_timestamped_signature_from_expected_signer() -> None:
    """Accept a valid embedded signature from TapMap's publisher with a timestamp."""
    result = _verify()

    assert result.returncode == 0, result.stderr
    assert "Verified signature" in result.stdout


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"status": "HashMismatch"}, "Invalid signature"),
        ({"signature_type": "Catalog"}, "No embedded Authenticode signature"),
        ({"signer": "Other Publisher AS"}, "Unexpected signer"),
        ({"has_timestamp": False}, "No timestamp"),
    ],
    ids=["invalid-status", "catalog-signature", "unexpected-signer", "missing-timestamp"],
)
def test_verify_signature_rejects_missing_or_unexpected_evidence(
    overrides: dict[str, object], message: str
) -> None:
    """Fail when any part of the verification policy is not met."""
    result = _verify(**overrides)

    assert result.returncode != 0
    assert message in result.stderr


@pytest.mark.parametrize("github_actions", [None, "true"], ids=["local", "github-actions"])
def test_signtool_rejects_signpath_test_signing_policy(github_actions: str | None) -> None:
    """Reject the SignPath test-signing policy before any module or signing request is used."""
    result = _run_powershell(
        f"{_SIGNPATH_STUB}\n& '{SIGN_SCRIPT}' -File 'tapmap.exe'\nexit $LASTEXITCODE",
        {
            "TAPMAP_SIGNING_PROVIDER": "signpath",
            "SIGNPATH_SIGNING_POLICY": "test-signing",
            "SIGNPATH_API_TOKEN": "test-token",
            "GITHUB_ACTIONS": github_actions,
        },
    )

    assert result.returncode == 1
    assert "The SignPath test-signing policy is not allowed." in result.stderr
