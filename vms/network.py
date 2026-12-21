"""Perfil anunciado aos clientes e configuração correspondente da VM."""
from dataclasses import asdict, dataclass, replace
from ipaddress import IPv4Address, IPv4Network
import re
from urllib.parse import urlsplit


def service_url(value):
    url = urlsplit(value.strip())
    loopback = url.hostname in {"127.0.0.1", "localhost", "::1"}
    if (not url.hostname or url.username is not None or url.query or url.fragment
            or url.port == 0 or not (url.scheme == "https" or (url.scheme == "http" and loopback))):
        raise ValueError("Use HTTPS para o pareamento. HTTP é permitido apenas no teste local.")
    return url.geturl().rstrip("/")


@dataclass(frozen=True)
class Network:
    mode: str = "local"
    host: str = ""
    https_port: int = 443
    tcp_port: int = 7881
    udp_port: int = 7882
    livekit_port: int = 7880
    pairing_port: int = 8090
    http_port: int = 80
    interface_ip: str = ""
    firewall: bool = False
    vpn_subnet: str = ""

    @classmethod
    def parse(cls, data):
        # Os primeiros perfis no SQLite tinham somente os cinco campos originais.
        required = {"mode", "host", "https_port", "tcp_port", "udp_port"}
        if not isinstance(data, dict) or not required <= data.keys() <= asdict(cls()).keys():
            raise ValueError("Configuração de rede incompleta.")
        profile = cls(**data)
        if profile.mode not in ("local", "lan", "internet") or not isinstance(profile.host, str):
            raise ValueError("Modo de rede inválido.")
        if type(profile.firewall) is not bool or not isinstance(profile.vpn_subnet, str):
            raise ValueError("Configuração de firewall inválida.")
        if not isinstance(profile.interface_ip, str):
            raise ValueError("Interface de rede inválida.")
        tcp = [profile.livekit_port, profile.pairing_port, profile.tcp_port]
        for port in (*tcp, profile.http_port, profile.https_port, profile.udp_port):
            if type(port) is not int or not 1 <= port <= 65535:
                raise ValueError("Informe portas entre 1 e 65535.")
        if profile.mode != "local":
            tcp.append(profile.https_port)
        if profile.mode == "internet":
            tcp.append(profile.http_port)
        if len(set(tcp)) != len(tcp):
            raise ValueError("Cada serviço TCP ativo precisa de uma porta diferente.")
        if profile.mode == "local":
            return replace(profile, host="", interface_ip="", firewall=False, vpn_subnet="")
        if profile.interface_ip:
            try:
                address = IPv4Address(profile.interface_ip)
                if address.is_unspecified or address.is_loopback or address.is_multicast or address.is_reserved:
                    raise ValueError
            except ValueError as exc:
                raise ValueError("Selecione um IPv4 válido da máquina.") from exc
        if profile.vpn_subnet:
            try:
                subnet = IPv4Network(profile.vpn_subnet)
                if not subnet.prefixlen:
                    raise ValueError
            except ValueError as exc:
                raise ValueError("Use uma sub-rede VPN no formato 10.8.0.0/24.") from exc
        if profile.udp_port == profile.https_port:
            raise ValueError("Separe as portas de mídia UDP e HTTPS (HTTP/3).")
        host = profile.host.lower().strip().rstrip(".")
        try:
            ip = IPv4Address(host)
        except ValueError:
            labels = host.split(".")
            if (len(host) > 253 or len(labels) < 2 or labels[-1].isdigit()
                    or labels[-1] == "localhost" or any(
                        not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", part)
                        for part in labels)):
                raise ValueError("Informe um IPv4 ou domínio completo, sem protocolo, caminho ou porta.")
        else:
            if profile.mode == "internet":
                raise ValueError("Para internet, informe o domínio público da VM.")
            if ip.is_loopback or ip.is_unspecified or ip.is_multicast or ip.is_reserved or ip.is_link_local:
                raise ValueError("Informe um IPv4 acessível pelos clientes.")
        return replace(profile, host=host)

    @property
    def internal_pairing(self):
        return f"http://127.0.0.1:{self.pairing_port}"

    @property
    def internal_video(self):
        return f"ws://127.0.0.1:{self.livekit_port}"

    @property
    def authority(self):
        return self.host if self.https_port == 443 else f"{self.host}:{self.https_port}"

    @property
    def pairing_url(self):
        return f"https://{self.authority}/vms" if self.mode != "local" else ""

    @property
    def video_url(self):
        return f"wss://{self.authority}" if self.mode != "local" else ""

    def vm_files(self):
        external = "true" if self.mode == "internet" else "false"
        livekit = f"""port: {self.livekit_port}
bind_addresses: ["127.0.0.1"]
rtc:
  tcp_port: {self.tcp_port}
  udp_port: {self.udp_port}
  use_external_ip: {external}
"""
        if self.interface_ip:
            livekit += f"  ips:\n    includes: [\"{self.interface_ip}/32\"]\n"
        files = {"livekit.yaml": livekit}
        if self.mode == "local":
            return files
        options = ("auto_https disable_redirects" if self.mode == "lan"
                   else f"http_port {self.http_port}")
        bind = f"    bind {self.interface_ip}\n" if self.interface_ip else ""
        tls = "    tls internal\n" if self.mode == "lan" else ""
        # Somente as rotas do cliente passam pelo proxy. A administração fica na VM.
        caddy = f"""{{
    admin off
    skip_install_trust
    {options}
}}

https://{self.authority} {{
{bind}{tls}    @client path /vms/health /vms/pair /vms/challenge /vms/token /vms/viewer-token
    handle @client {{
        uri strip_prefix /vms
        reverse_proxy 127.0.0.1:{self.pairing_port}
    }}
    @mosaics {{
        path /vms/mosaics
        method GET
    }}
    handle @mosaics {{
        uri strip_prefix /vms
        reverse_proxy 127.0.0.1:{self.pairing_port}
    }}
    @rtc path / /rtc /rtc/*
    handle @rtc {{
        reverse_proxy 127.0.0.1:{self.livekit_port}
    }}
    handle {{
        respond 404
    }}
}}
"""
        files["Caddyfile"] = caddy.replace("    ", "\t")
        return files
