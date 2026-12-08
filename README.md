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

Configure o LiveKit com credenciais próprias, TLS e portas acessíveis pelos computadores da rede. Na Central, abra **Conexão dos clientes**, informe o IP ou DNS acessível da VM e clique em **Copiar link**. Cole o link no campo **Servidor LiveKit** de cada Transmissor. Ao informar apenas um IP ou DNS, a aba monta um endereço `ws://` na porta 7880 para teste local. Para uso contínuo, informe a URL completa `wss://` do servidor. O link indica o endereço e cada Transmissor ainda precisa de um token. Emita tokens na central com `LIVEKIT_API_KEY` e `LIVEKIT_API_SECRET` no ambiente do terminal, omitindo `--dev`. Use uma identidade diferente para cada computador e a mesma sala para quem transmite e quem visualiza. Cada token dura duas horas para novas conexões.

Confira a configuração de [implantação](https://docs.livekit.io/transport/self-hosting/deployment/) e as [portas do LiveKit](https://docs.livekit.io/transport/self-hosting/ports-firewall/) antes do teste em rede.

Esta base transmite vídeo ao vivo. A distribuição inicial é por código-fonte.

## Pareamento dos transmissores

Na VM que roda o LiveKit, inicie o serviço de pareamento com a mesma chave, segredo e sala do servidor de mídia. Exemplo com o LiveKit em modo de desenvolvimento, para testar no mesmo computador:

```sh
export LIVEKIT_API_KEY=devkey LIVEKIT_API_SECRET=secret
export VMS_PAIRING_ADMIN="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')"
python -m vms.pairing --livekit-url ws://127.0.0.1:7880
```

A chave de administração é o valor de `VMS_PAIRING_ADMIN`. Na Central, abra **Pareamento**, informe o endereço do serviço (no teste, `http://127.0.0.1:8090`) e a chave. Dê um nome ao computador e clique em **Gerar e copiar convite**. No Transmissor, cole o convite, clique em **Parear** e deixe o campo **Token de acesso** vazio. Ao clicar em **Transmitir**, o aplicativo solicita um token automaticamente e usa o endereço LiveKit retornado pelo serviço.

Para usar com o Proxmox, execute o serviço na VM com `--livekit-url` apontando para a URL `wss://` acessível pelos PCs. Publique o serviço de pareamento por um proxy HTTPS com certificado confiável, encaminhando para `127.0.0.1:8090`. Use esse endereço HTTPS na aba **Pareamento**, pois ele também vai dentro do convite. Use credenciais LiveKit próprias e mantenha a chave de administração com o operador. Mantenha o banco `pairing.sqlite3` em armazenamento persistente da VM, ou escolha o caminho com `--database`.

O convite vale cinco minutos e só pode ser usado uma vez. O Transmissor guarda a credencial de pareamento nas configurações locais do usuário. Na Central, **Atualizar computadores** lista os dispositivos e **Revogar selecionado** bloqueia a emissão de novos tokens. Um token já emitido vale dois minutos para iniciar a conexão. Uma transmissão já iniciada pode continuar até ser encerrada. O acesso manual com token continua disponível.
