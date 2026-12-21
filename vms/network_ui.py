"""Configuração da rede da VM na janela do servidor."""
import asyncio
from dataclasses import asdict
from pathlib import Path
import sys

import aiohttp
from PySide6.QtCore import Qt
from PySide6.QtNetwork import QNetworkInterface
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QFileDialog, QHBoxLayout, QVBoxLayout, QLabel, QLineEdit,
    QPushButton, QSpinBox, QWidget,
)
from qasync import asyncSlot

from vms import theme as ui
from vms.network import Network
from vms.server_runtime import check_ports


def interfaces():
    for adapter in QNetworkInterface.allInterfaces():
        if not adapter.flags() & QNetworkInterface.InterfaceFlag.IsUp:
            continue
        for entry in adapter.addressEntries():
            ip = entry.ip()
            if ip.toIPv4Address() and not ip.isLoopback() and not ip.isLinkLocal():
                yield adapter.humanReadableName(), ip.toString()


class NetworkTab(QWidget):
    def __init__(self, request, runtime=None, apply_services=None):
        super().__init__()
        self.request = request
        self.runtime = runtime
        self.apply_services = apply_services
        self.mode = QComboBox()
        self.mode.addItem("Teste local", "local")
        self.mode.addItem("Rede interna / VPN", "lan")
        self.mode.addItem("Internet com domínio", "internet")
        self.interface = QComboBox()
        self.detect = QPushButton("Detectar IP")
        self.host = QLineEdit()
        self.host.setPlaceholderText("192.168.1.50 ou vms.empresa.com.br")
        self.ports = {}
        for name in ("pairing_port", "livekit_port", "tcp_port", "udp_port", "https_port", "http_port"):
            port = QSpinBox()
            port.setRange(1, 65535)
            port.setValue(getattr(Network(), name))
            port.valueChanged.connect(self.describe)
            self.ports[name] = port
        self.firewall = QCheckBox("Gerenciar regras do Firewall do Windows")
        self.subnet = QLineEdit()
        self.subnet.setPlaceholderText("Opcional, ex. 10.8.0.0/24")
        self.addresses = QLabel()
        self.addresses.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.copy = QPushButton("Copiar URL de acesso")
        self.hint = QLabel()
        self.feedback = ui.Message()
        for label in (self.addresses, self.hint, self.feedback):
            label.setWordWrap(True)
            label.setTextFormat(Qt.TextFormat.PlainText)
        self.reload = QPushButton("Recarregar")
        self.save = QPushButton("Salvar e aplicar" if runtime else "Salvar no servidor externo")
        self.export = QPushButton("Exportar para a VM…")
        self.check = QPushButton("Testar endereços")
        self.available = QPushButton("Verificar portas")
        self.setObjectName("root")
        ui.button(self.reload, "refresh", "link")
        ui.button(self.save, "tune", "primary")
        ui.button(self.detect, "network", "link")
        ui.button(self.available, "pulse")
        ui.button(self.check, "signal")
        ui.button(self.copy, "copy")
        self.interface.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.interface.setMinimumContentsLength(12)
        form = QVBoxLayout(self)
        form.setContentsMargins(28, 26, 28, 24)
        form.setSpacing(15)
        form.addLayout(ui.row(ui.label("Rede", "title"), None, self.reload, self.save))
        panels = QHBoxLayout()
        panels.setSpacing(16)
        access, box = ui.panel(spacing=9)
        box.addLayout(ui.row(ui.glyph("network"), ui.label("Conexão", "section"), None))
        box.addSpacing(6)
        ui.field(box, "Modo de acesso", self.mode)
        box.addLayout(ui.row(ui.label("Interface de rede", "field"), None, self.detect))
        box.addWidget(self.interface)
        ui.field(box, "IPv4 ou domínio", self.host)
        if runtime and sys.platform == "win32":
            box.addWidget(self.firewall)
            ui.field(box, "Sub-rede VPN", self.subnet)
        else:
            self.firewall.hide()
            self.subnet.hide()
        box.addStretch()
        box.addWidget(ui.role(self.hint, "muted"))
        panels.addWidget(access, 1)
        ports, fields = ui.panel(spacing=10)
        fields.addLayout(ui.row(ui.glyph("server", ui.MINT), ui.label("Portas", "section"), None))
        fields.addSpacing(6)
        for name, port in zip(("Pareamento interno · TCP", "LiveKit interno · TCP", "Mídia · TCP",
                               "Mídia · UDP", "HTTPS e WSS · TCP", "HTTP · TCP"), self.ports.values()):
            port.setFixedWidth(112)
            fields.addLayout(ui.row(ui.label(name, "field"), None, port))
        fields.addStretch()
        fields.addWidget(self.available)
        panels.addWidget(ports, 1)
        form.addLayout(panels)
        address, info = ui.panel("address", 18, 8)
        address_row = QHBoxLayout()
        details = QVBoxLayout()
        details.addWidget(ui.label("URL de acesso", "field"))
        details.addWidget(ui.role(self.addresses, "section"))
        address_row.addLayout(details, 1)
        address_row.addWidget(self.copy)
        info.addLayout(address_row)
        form.addWidget(address)
        form.addLayout(ui.row(self.export, None, self.check))
        form.addWidget(self.feedback)
        form.addStretch()
        self.refresh_interfaces()
        self.interface.activated.connect(self.select_interface)
        self.detect.clicked.connect(self.detect_ip)
        self.mode.currentIndexChanged.connect(self.describe)
        self.host.textChanged.connect(self.describe)
        self.firewall.toggled.connect(self.describe)
        self.subnet.textChanged.connect(self.describe)
        self.reload.clicked.connect(self.load)
        self.save.clicked.connect(self.apply)
        self.copy.clicked.connect(self.copy_url)
        self.available.clicked.connect(self.verify_ports)
        self.check.clicked.connect(self.test)
        self.export.clicked.connect(self.export_files)
        self.show_profile(runtime.saved if runtime else Network())

    def refresh_interfaces(self):
        self.interface.clear()
        self.interface.addItem("Todas as interfaces", "")
        for name, ip in interfaces():
            self.interface.addItem(f"{name} · {ip}", ip)

    def detect_ip(self):
        self.refresh_interfaces()
        if self.interface.count() == 1:
            self.feedback.setText("Nenhum IPv4 de rede ativo encontrado.")
            return
        self.interface.setCurrentIndex(1)
        self.select_interface()

    def select_interface(self):
        if self.mode.currentData() == "lan" and self.interface.currentData():
            self.host.setText(self.interface.currentData())
        self.describe()

    def profile(self):
        return Network.parse(dict(mode=self.mode.currentData(), host=self.host.text(),
                                  interface_ip=self.interface.currentData(), firewall=self.firewall.isChecked(),
                                  vpn_subnet=self.subnet.text().strip() if self.subnet.isEnabledTo(self) else "",
                                  **{name: field.value() for name, field in self.ports.items()}))

    def describe(self):
        self.feedback.clear()
        mode = self.mode.currentData()
        remote = mode != "local"
        for field in (self.host, self.interface, self.detect, self.ports["https_port"], self.firewall):
            field.setEnabled(remote)
        self.ports["http_port"].setEnabled(mode == "internet")
        self.subnet.setEnabled(mode == "lan" and self.firewall.isChecked())
        hint = {
            "local": "Uso na mesma máquina. A URL de acesso inclui a porta do pareamento interno.",
            "lan": "Restrinja o acesso à LAN ou VPN. Instale a raiz do Caddy nos clientes.",
            "internet": "Encaminhe HTTP e HTTPS ao Caddy e a mídia ao LiveKit. Confira o DNS público.",
        }[mode]
        self.hint.setText(hint + (" Aplicar reinicia os serviços e interrompe transmissões."
                                  if self.runtime else " Modo externo. Reinicie os serviços manualmente."))
        try:
            profile = self.profile()
        except ValueError as exc:
            self.copy.setEnabled(False)
            self.addresses.setText(str(exc))
            return
        self.copy.setEnabled(True)
        self.addresses.setText(profile.pairing_url or profile.internal_pairing)

    def copy_url(self):
        if self.runtime and self.runtime.active != self.profile():
            self.feedback.setText("Clique em Salvar e aplicar antes de copiar a nova URL.")
            return
        QApplication.clipboard().setText(self.addresses.text())
        self.feedback.setText("URL copiada. Cole no cliente e informe o token da aba Acesso dos clientes.")

    def verify_ports(self):
        try:
            check_ports(self.profile(), self.runtime.active if self.runtime else None)
            self.feedback.setText("Portas disponíveis nesta máquina ou já em uso pelos serviços gerenciados.")
        except ValueError as exc:
            self.feedback.setText(str(exc))

    def show_profile(self, profile):
        self.mode.setCurrentIndex(self.mode.findData(profile.mode))
        self.host.setText(profile.host)
        self.refresh_interfaces()
        if profile.interface_ip and self.interface.findData(profile.interface_ip) < 0:
            self.interface.addItem(f"Indisponível · {profile.interface_ip}", profile.interface_ip)
        self.interface.setCurrentIndex(max(0, self.interface.findData(profile.interface_ip)))
        for name, field in self.ports.items():
            field.setValue(getattr(profile, name))
        self.firewall.setChecked(profile.firewall)
        self.subnet.setText(profile.vpn_subnet)
        self.describe()

    async def sync(self, save):
        if not self.isEnabled():
            return
        try:
            profile = self.profile() if save else None
            self.setEnabled(False)
            if self.runtime:
                if save:
                    self.feedback.setText("Aplicando e verificando os serviços…")
                    await self.apply_services(profile)
                profile = self.runtime.saved
            elif save:
                profile = Network.parse(await self.request("/network", "PUT", json=asdict(profile)))
            else:
                profile = Network.parse(await self.request("/network"))
            self.show_profile(profile)
            if save:
                self.feedback.setText("Serviços reiniciados e configuração salva." if self.runtime else
                                      "Perfil salvo. Exporte e aplique os arquivos e reinicie os serviços externos.")
            else:
                self.feedback.setText("Configuração carregada.")
        except (aiohttp.ClientError, ValueError, TimeoutError, OSError) as exc:
            self.feedback.setText(f"Erro de configuração. {exc}")
        finally:
            self.setEnabled(True)

    @asyncSlot()
    async def load(self):
        await self.sync(False)

    @asyncSlot()
    async def apply(self):
        await self.sync(True)

    def export_files(self):
        try:
            files = self.profile().vm_files()
            directory = QFileDialog.getExistingDirectory(self, "Escolha uma pasta para os arquivos da VM")
            if not directory:
                return
            if any((Path(directory) / name).exists() for name in files):
                raise ValueError("Já há arquivos com esses nomes. Escolha uma pasta vazia.")
            for name, content in files.items():
                with (Path(directory) / name).open("x", encoding="utf-8") as output:
                    output.write(content)
            self.feedback.setText(f"{', '.join(files)} em {directory}. "
                                  "Use as mesmas credenciais LiveKit nos dois serviços da VM.")
        except (OSError, ValueError) as exc:
            self.feedback.setText(str(exc))

    @asyncSlot()
    async def test(self):
        self.setEnabled(False)
        try:
            profile = self.profile()
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=6)) as session:
                async def probe(name, url):
                    try:
                        async with session.get(url, allow_redirects=False) as response:
                            if response.status == 200 and (await response.content.read(16)).strip() == b"OK":
                                return f"{name} respondeu"
                            return f"{name} retornou resposta inesperada (HTTP {response.status})"
                    except aiohttp.ClientConnectorCertificateError:
                        return f"{name} com certificado não confiável"
                    except (aiohttp.ClientError, TimeoutError):
                        return f"{name} sem resposta"
                base = profile.pairing_url or profile.internal_pairing
                video = profile.video_url or profile.internal_video
                results = await asyncio.gather(
                    probe("Pareamento", base + "/health"),
                    probe("LiveKit", "http" + video[2:] + "/"),
                )
            self.feedback.setText(". ".join(results) + ". Teste feito nesta máquina. "
                                  "Valide a mídia com uma transmissão de outro computador.")
        except ValueError as exc:
            self.feedback.setText(str(exc))
        finally:
            self.setEnabled(True)
