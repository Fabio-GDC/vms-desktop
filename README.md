# VMS Desktop

Compartilhamento voluntário de telas e janelas em rede local. O transmissor e a central são aplicativos Python/PySide6. O LiveKit recebe cada transmissão por WebRTC e entrega os fluxos à central.

## Teste no mesmo computador

Requisitos: Python 3.12 e [LiveKit Server](https://docs.livekit.io/transport/self-hosting/local/). No macOS, o servidor pode ser instalado com `brew install livekit`.

Crie um ambiente virtual e instale as dependências:

```sh
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

No Windows, use `py -3.12 -m venv .venv` e ative com `.venv\Scripts\Activate.ps1` no PowerShell.

1. Inicie o LiveKit em um terminal com `livekit-server --dev --bind 127.0.0.1`.
2. Gere os tokens com `python -m vms.access panel central --dev` e `python -m vms.access client pc-01 --dev`.
3. Em terminais separados, execute `python -m vms.desktop panel` e `python -m vms.desktop client`.
4. Na central, cole o token do painel e clique em **Conectar**. No transmissor, cole o token do cliente, escolha uma tela ou janela e clique em **Transmitir**.
5. Na central, selecione **1×1**, **1×2**, **2×2** ou **4×4**. Na lista **Telas disponíveis**, clique com o botão direito sobre uma fonte e escolha o canal, ou arraste a fonte para o canal desejado. Ao enviar a mesma fonte a outro canal, ela muda de posição. Ao ocupar um canal que já tem uma fonte, a nova fonte substitui a anterior. A central recebe somente as fontes dos canais visíveis. Os canais ocultos ao reduzir o layout voltam ao ampliar, enquanto as fontes continuarem disponíveis.
6. O vídeo preenche o canal e corta as bordas quando a proporção é diferente. Clique em **Tela cheia** para ocultar os controles, as legendas e o espaço entre canais. Pressione **Esc** para voltar à central.

O macOS pode pedir permissão para gravar a tela. A lista de fontes depende do sistema operacional e do backend de captura. O transmissor usa 1080p por padrão, com até 30 quadros por segundo. Se o computador ou a rede tiver dificuldade para manter a fluidez, selecione 720p antes de iniciar a transmissão. As duas opções preservam a proporção da fonte e não ampliam imagens menores.

## Teste em rede

Configure o LiveKit com credenciais próprias, TLS e portas acessíveis pelos computadores da rede. Use a mesma URL `wss://` do servidor na central e nos transmissores. Emita tokens na central com `LIVEKIT_API_KEY` e `LIVEKIT_API_SECRET` no ambiente do terminal, omitindo `--dev`. Use uma identidade diferente para cada computador e a mesma sala para quem transmite e quem visualiza. Cada token dura duas horas para novas conexões.

Confira a configuração de [implantação](https://docs.livekit.io/transport/self-hosting/deployment/) e as [portas do LiveKit](https://docs.livekit.io/transport/self-hosting/ports-firewall/) antes do teste em rede.

Esta base transmite vídeo ao vivo. A distribuição inicial é por código-fonte.
