"""Cycle Windows Bluetooth through the supported WinRT radio API."""

import base64
import os
import subprocess
import sys
from pathlib import Path


# Windows PowerShell provides the .NET Framework WinRT task projection. Keep
# the entire cycle in one process so the restore runs even if Settings closes.
_CYCLE_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
try {
    Add-Type -AssemblyName System.Runtime.WindowsRuntime
    $radioType = [Windows.Devices.Radios.Radio,Windows.System.Devices,ContentType=WindowsRuntime]
    $accessType = [Windows.Devices.Radios.RadioAccessStatus,Windows.System.Devices,ContentType=WindowsRuntime]
    $asTask = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
        $_.Name -eq 'AsTask' -and $_.IsGenericMethodDefinition -and
        $_.GetGenericArguments().Count -eq 1 -and $_.GetParameters().Count -eq 1 -and
        $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
    } | Select-Object -First 1

    function Await-Radio($operation, [type]$resultType) {
        $task = $asTask.MakeGenericMethod($resultType).Invoke($null, @($operation))
        if (!$task.Wait(8000)) { throw 'Windows Bluetooth did not respond in time.' }
        return $task.Result
    }
    function Set-RadioState($radio, $state) {
        $status = Await-Radio ($radio.SetStateAsync($state)) $accessType
        if ($status -ne 'Allowed') { throw "Windows denied Bluetooth control ($status)." }
        for ($i = 0; $i -lt 30; $i++) {
            if ($radio.State -eq $state) { return }
            Start-Sleep -Milliseconds 100
        }
        throw "Windows did not confirm Bluetooth was $state."
    }

    $radios = @(Await-Radio ($radioType::GetRadiosAsync()) ([System.Collections.Generic.IReadOnlyList[Windows.Devices.Radios.Radio]]) |
        Where-Object { $_.Kind -eq 'Bluetooth' -and $_.State -eq 'On' })
    if ($radios.Count -eq 0) { Write-Output 'skipped'; exit 0 }
    $access = Await-Radio ($radioType::RequestAccessAsync()) $accessType
    if ($access -ne 'Allowed') { throw "Windows denied Bluetooth control ($access)." }

    foreach ($radio in $radios) {
        try {
            Set-RadioState $radio 'Off'
            Start-Sleep -Milliseconds 1000
        } finally {
            # Restore even if switching off timed out or state reporting failed.
            try { Set-RadioState $radio 'On' }
            catch {
                try { Set-RadioState $radio 'On' }
                catch { throw 'Could not turn Bluetooth back on. Turn it on in Windows Settings.' }
            }
        }
    }
    Write-Output 'cycled'
} catch {
    [Console]::Error.WriteLine($_.Exception.Message)
    exit 1
}
"""


def cycle_bluetooth() -> bool:
    """Return False when no Bluetooth radio was on; never enable an off radio."""
    if sys.platform != "win32":
        return False

    powershell = (
        Path(os.environ.get("SystemRoot", r"C:\Windows"))
        / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    )
    command = base64.b64encode(_CYCLE_SCRIPT.encode("utf-16-le")).decode("ascii")
    result = subprocess.run(
        [str(powershell), "-NoProfile", "-NonInteractive", "-STA", "-EncodedCommand", command],
        capture_output=True,
        stdin=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW,
        text=True,
        errors="replace",
    )
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or "Windows Bluetooth reset failed.")
    status = result.stdout.strip()
    if status not in {"cycled", "skipped"}:
        raise RuntimeError("Windows did not report the Bluetooth reset result.")
    return status == "cycled"
