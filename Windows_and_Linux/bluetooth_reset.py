"""Cycle Windows Bluetooth through the supported WinRT radio API."""

import base64
import os
import subprocess
import sys
from pathlib import Path


# Windows PowerShell provides the .NET Framework WinRT task projection.
_SET_STATE_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
try {
    $desiredState = '__DESIRED_STATE__'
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
        Where-Object { $_.Kind -eq 'Bluetooth' })
    if ($radios.Count -eq 0) { throw 'Windows did not report a Bluetooth radio.' }
    $access = Await-Radio ($radioType::RequestAccessAsync()) $accessType
    if ($access -ne 'Allowed') { throw "Windows denied Bluetooth control ($access)." }

    if ($desiredState -eq 'Query') {
        if (@($radios | Where-Object { $_.State -eq 'On' }).Count -gt 0) {
            Write-Output 'On'
        } else {
            Write-Output 'Off'
        }
        exit 0
    }

    foreach ($radio in $radios) {
        if ($radio.State -ne $desiredState) { Set-RadioState $radio $desiredState }
    }
    Write-Output $desiredState
} catch {
    [Console]::Error.WriteLine($_.Exception.Message)
    exit 1
}
"""


def _run_bluetooth_state(desired_state: str) -> str:
    if sys.platform != "win32":
        raise RuntimeError("Bluetooth recovery is only available on Windows.")

    powershell = (
        Path(os.environ.get("SystemRoot", r"C:\Windows"))
        / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    )
    script = _SET_STATE_SCRIPT.replace("__DESIRED_STATE__", desired_state)
    command = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    result = subprocess.run(
        [str(powershell), "-NoProfile", "-NonInteractive", "-STA", "-EncodedCommand", command],
        capture_output=True,
        stdin=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW,
        text=True,
        errors="replace",
    )
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or "Windows Bluetooth state change failed.")
    status = result.stdout.strip()
    expected = {"On", "Off"} if desired_state == "Query" else {desired_state}
    if status not in expected:
        raise RuntimeError(f"Windows did not confirm Bluetooth was {desired_state}.")
    return status


def bluetooth_is_enabled() -> bool:
    """Return whether Windows currently reports an enabled Bluetooth radio."""
    return _run_bluetooth_state("Query") == "On"


def set_bluetooth_enabled(enabled: bool) -> None:
    """Set Bluetooth radio state and wait for Windows to confirm the change."""
    desired_state = "On" if enabled else "Off"
    _run_bluetooth_state(desired_state)
