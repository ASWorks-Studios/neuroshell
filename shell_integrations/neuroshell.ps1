# Copyright (c) 2024-2026 Abneesh Singh. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
# NeuroShell PowerShell 7 / Windows PowerShell Integration Hook
# Add this line to your PowerShell $PROFILE:
#   . "C:\path\to\neuroshell\shell_integrations\neuroshell.ps1"

if (-not (Get-Command Set-PSReadLineKeyHandler -ErrorAction SilentlyContinue)) {
    return
}

# Process-local guard (script scope, NOT $env:) so nested shells initialize cleanly.
if ($script:NeuroShellIntegrationActive) {
    return
}
$script:NeuroShellIntegrationActive = $true

function Invoke-NeuroShellIpcRequest {
    param(
        [Parameter(Mandatory = $true)]
        [hashtable]$Payload,
        [int]$ConnectTimeoutMs = 1500,
        [int]$IoTimeoutMs = 3000
    )

    $pipe = $null
    $cts = $null
    try {
        $pipe = New-Object System.IO.Pipes.NamedPipeClientStream(
            '.',
            'neuroshell_ipc',
            [System.IO.Pipes.PipeDirection]::InOut,
            [System.IO.Pipes.PipeOptions]::Asynchronous
        )
        $pipe.Connect($ConnectTimeoutMs)
        $pipe.ReadMode = [System.IO.Pipes.PipeTransmissionMode]::Message

        $json = ($Payload | ConvertTo-Json -Compress -Depth 8) + "`n"
        $outBytes = [System.Text.Encoding]::UTF8.GetBytes($json)

        $cts = New-Object System.Threading.CancellationTokenSource($IoTimeoutMs)
        $writeTask = $pipe.WriteAsync($outBytes, 0, $outBytes.Length, $cts.Token)
        if (-not $writeTask.Wait($IoTimeoutMs)) {
            return $null
        }
        $flushTask = $pipe.FlushAsync($cts.Token)
        if (-not $flushTask.Wait($IoTimeoutMs)) {
            return $null
        }

        # Read full message frame from message-mode pipe (never hangs on missing trailing newline)
        $ms = New-Object System.IO.MemoryStream
        $buf = New-Object byte[] 8192
        do {
            $readTask = $pipe.ReadAsync($buf, 0, $buf.Length, $cts.Token)
            if (-not $readTask.Wait($IoTimeoutMs)) {
                return $null
            }
            $n = $readTask.Result
            if ($n -le 0) {
                break
            }
            $ms.Write($buf, 0, $n)
            if ($ms.Length -gt 1048576) {
                return $null
            }
        } while (-not $pipe.IsMessageComplete)

        $respText = [System.Text.Encoding]::UTF8.GetString($ms.ToArray()).Trim()
        if ([string]::IsNullOrWhiteSpace($respText)) {
            return $null
        }
        return ($respText | ConvertFrom-Json)
    } catch {
        return $null
    } finally {
        if ($cts) { $cts.Dispose() }
        if ($pipe) { $pipe.Dispose() }
    }
}

Set-PSReadLineKeyHandler -Chord 'Alt+Space' -Description 'NeuroShell AI Translation' -ScriptBlock {
    $line = $null
    $cursor = $null
    [Microsoft.PowerShell.PSConsoleReadLine]::GetBufferState([ref]$line, [ref]$cursor)

    if ([string]::IsNullOrWhiteSpace($line)) {
        return
    }

    $resp = Invoke-NeuroShellIpcRequest -Payload @{
        jsonrpc = '2.0'
        method  = 'translate'
        params  = @{
            query = $line
            cwd   = (Get-Location).Path
            shell = 'powershell'
        }
        id      = 1
    }

    if ($resp -and $resp.result -and $resp.result.command) {
        $cmd = [string]$resp.result.command
        # Refuse multi-line/control injection so Alt+Space never auto-executes lines
        if ($cmd -notmatch '[\r\n\0]') {
            [Microsoft.PowerShell.PSConsoleReadLine]::RevertLine()
            [Microsoft.PowerShell.PSConsoleReadLine]::Insert($cmd)
        }
    }
}
