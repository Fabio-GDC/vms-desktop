"""Regras de entrada específicas do Infinity no Firewall do Windows."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys


def rules(profile, programs):
    if not profile.firewall or profile.mode == "local":
        return []
    internet = profile.mode == "internet"
    remote = ["Any"] if internet else ["LocalSubnet"]
    if not internet and profile.vpn_subnet:
        remote.append(profile.vpn_subnet)
    proxy_ports = [profile.https_port]
    if internet:
        proxy_ports.append(profile.http_port)
    return [
        dict(program=programs[name], protocol=protocol, ports=ports,
             address=profile.interface_ip or "Any", remote=remote)
        for name, protocol, ports in [
            ("caddy", "TCP", proxy_ports),
            ("livekit-server", "TCP", [profile.tcp_port]),
            ("livekit-server", "UDP", [profile.udp_port]),
        ]
    ]


# Todos os valores configuráveis são dados JSON, nunca código PowerShell.
SCRIPT = r"""
$ErrorActionPreference = 'Stop'
$config = [Console]::In.ReadToEnd() | ConvertFrom-Json
$old = @(Get-NetFirewallRule -PolicyStore PersistentStore | Where-Object { $_.Group -eq $config.group })
$created = @()
try {
    foreach ($r in $config.rules) {
        $params = @{
            Group = $config.group
            DisplayName = "Infinity $($r.protocol) $($r.ports -join ',')"
            Direction = 'Inbound'
            Action = 'Allow'
            Program = $r.program
            Protocol = $r.protocol
            LocalPort = [string[]]$r.ports
            LocalAddress = $r.address
            RemoteAddress = [string[]]$r.remote
            PolicyStore = 'PersistentStore'
        }
        $created += New-NetFirewallRule @params
    }
    foreach ($rule in $old) { $rule | Remove-NetFirewallRule }
} catch {
    foreach ($rule in $created) { $rule | Remove-NetFirewallRule -ErrorAction SilentlyContinue }
    throw
}
"""


def check_permission():
    if sys.platform != "win32":
        raise ValueError("A configuração automática do firewall exige Windows.")
    import ctypes
    if not ctypes.windll.shell32.IsUserAnAdmin():
        raise ValueError("Para gerenciar o firewall, abra o servidor como administrador no Windows.")


def configure(database, profile, programs):
    check_permission()
    suffix = hashlib.sha256(os.path.normcase(str(database.resolve())).encode()).hexdigest()[:16]
    payload = {"group": "Spuzzle-VMS-" + suffix, "rules": rules(profile, programs)}
    executable = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    try:
        subprocess.run([str(executable), "-NoProfile", "-NonInteractive", "-Command", SCRIPT],
                       input=json.dumps(payload).encode("ascii"), capture_output=True,
                       timeout=30, check=True, creationflags=subprocess.CREATE_NO_WINDOW)
    except (subprocess.SubprocessError, OSError) as exc:
        raise ValueError("Falha ao configurar o Firewall do Windows. Confira as permissões e as regras.") from exc
