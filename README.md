(# VMS Desktop

Compartilhamento voluntário de telas e janelas em rede local. O cliente Python/PySide6 reúne transmissão, montagem do mosaico, eventos de vídeo e painel de TVs. Na máquina servidora, o LiveKit recebe e encaminha as transmissões por WebRTC. A emissão de credenciais é feita separadamente da janela do cliente.

## Instalador do Cliente para Windows

O fluxo **Instalador Windows do Cliente**, na aba **Actions** do GitHub, gera o arquivo `VMS-Cliente-Windows-x64.exe`. Extraia o instalador do artefato da execução e abra-o no Windows. O atalho **VMS Desktop Cliente** abre as abas **Transmitir** e **Mosaico**.

No acesso manual, informe o endereço do LiveKit na rede e use o token da aba desejada. Para computadores pareados, ative o acesso com o token de conexão gerado no Servidor.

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
3. Execute `python -m vms.desktop client` para abrir uma única janela.
4. Na aba **Mosaico**, cole o token do painel e clique em **Conectar**. Na aba **Transmitir**, cole o token do cliente, escolha uma tela ou janela e clique em **Transmitir**. Você pode passar os tokens na inicialização com `--token` e `--viewer-token`, respectivamente para transmitir e visualizar.
5. Na aba **Mosaico**, selecione **1×1**, **1×2**, **2×2** ou **4×4**. Na lista **Telas disponíveis**, clique com o botão direito sobre uma fonte e escolha o canal, ou arraste a fonte para o canal desejado. Ao enviar a mesma fonte a outro canal, ela muda de posição. Ao ocupar um canal que já tem uma fonte, a nova fonte substitui a anterior. A central recebe somente as fontes dos canais visíveis. Os canais ocultos ao reduzir o layout voltam ao ampliar, enquanto as fontes continuarem disponíveis.
6. O vídeo preenche o canal e corta as bordas quando a proporção é diferente. Clique em **Tela cheia** para ocultar os controles, as legendas e o espaço entre canais. Pressione **Esc** para voltar à janela do cliente.

O macOS pode pedir permissão para gravar a tela. A lista de fontes depende do sistema operacional e do backend de captura. O transmissor usa 1080p por padrão, com até 30 quadros por segundo. Se o computador ou a rede tiver dificuldade para manter a fluidez, selecione 720p antes de iniciar a transmissão. As duas opções preservam a proporção da fonte e não ampliam imagens menores.

## Teste em rede

Configure o LiveKit com credenciais próprias, TLS e portas acessíveis pelos computadores da rede. Informe a URL do LiveKit em **Servidor LiveKit** nas abas que vai usar, ou passe o mesmo endereço para ambas com `--url`. No acesso manual, cada aba usa um token da sua função. Emita tokens na central com `LIVEKIT_API_KEY` e `LIVEKIT_API_SECRET` no ambiente do terminal, omitindo `--dev`. Use uma identidade diferente para cada computador e a mesma sala para quem transmite e quem visualiza. Cada token dura duas horas para novas conexões.

Confira a configuração de [implantação](https://docs.livekit.io/transport/self-hosting/deployment/) e as [portas do LiveKit](https://docs.livekit.io/transport/self-hosting/ports-firewall/) antes do teste em rede.

Esta base transmite vídeo ao vivo. A distribuição inicial é por código-fonte.

## Tela do servidor

Em uma sessão gráfica da máquina remota, abra `python -m vms.desktop server`. A aba **Serviços** mostra o tempo de resposta do LiveKit e do pareamento e atualiza os dados a cada 15 segundos. Com a chave de administração preenchida, também mostra a sala monitorada, as sessões conectadas, as telas transmitindo e os computadores autorizados. Use **Verificar serviços** para atualizar imediatamente. A aba **Acesso dos clientes** reúne a emissão de tokens e a lista de computadores autorizados. Clique em **Atualizar computadores** e selecione um dispositivo para ver a prévia da tela que ele estiver compartilhando. A prévia recebe somente a fonte selecionada e é encerrada ao sair da aba.

O gerenciador é uma interface de consulta e administração. Inicie o LiveKit e o serviço de pareamento separadamente. Em uma VM sem sessão gráfica, os serviços também funcionam sem abrir o gerenciador.

## Pareamento dos transmissores

Na VM que roda o LiveKit, inicie o serviço de pareamento com a mesma chave, segredo e sala do servidor de mídia. Exemplo com o LiveKit em modo de desenvolvimento, para testar no mesmo computador:

```sh
export LIVEKIT_API_KEY=devkey LIVEKIT_API_SECRET=secret
export VMS_PAIRING_ADMIN="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')"
python -m vms.pairing --livekit-url ws://127.0.0.1:7880
```

Abra o gerenciador gráfico em outro terminal com `python -m vms.desktop server`. Na aba **Acesso dos clientes**, informe o endereço do serviço (no teste, `http://127.0.0.1:8090`) e a chave de administração (`VMS_PAIRING_ADMIN`). Se a variável estiver definida no terminal que abre o gerenciador, o campo já vem preenchido. Dê um nome ao computador e clique em **Gerar token**. No Transmissor, cole o valor em **Token de conexão** e clique em **Ativar acesso**. Depois da ativação, **Transmitir** e **Conectar** solicitam automaticamente credenciais para as respectivas funções e usam o endereço recebido do serviço.

Para usar com o Proxmox, execute o serviço na VM com `--livekit-url` apontando para a URL `wss://` acessível pelos PCs. Publique o serviço de pareamento por um proxy HTTPS com certificado confiável, encaminhando para `127.0.0.1:8090`. Use esse endereço HTTPS no Gerenciador, pois ele também vai dentro do convite. Use credenciais LiveKit próprias e mantenha a chave de administração com o operador. Mantenha o banco `pairing.sqlite3` em armazenamento persistente da VM, ou escolha o caminho com `--database`.

O token de conexão pode ser **Temporário**, válido por cinco minutos, ou **Sem expiração**, válido até o primeiro uso. Ambos ativam apenas um computador. O Transmissor guarda a credencial de pareamento nas configurações locais do usuário. No Gerenciador, **Atualizar computadores** lista os dispositivos e **Revogar selecionado** bloqueia a emissão de novos tokens. Um token já emitido vale dois minutos para iniciar a conexão. Uma transmissão já iniciada pode continuar até ser encerrada. Após a ativação, as abas do cliente usam o pareamento e ocultam os campos manuais. Use **Esquecer pareamento** para voltar ao acesso manual.

## Montar o mosaico no cliente

Abra a aba **Mosaico**, clique em **Conectar** e coloque as fontes disponíveis nos canais. A montagem e a apresentação acontecem no cliente, e a troca de abas não interrompe a transmissão. As ferramentas opcionais de administração e visualização dos mosaicos anteriormente salvos continuam acessíveis pelos comandos `panel` e `viewer`, respectivamente.

## Evento de vídeo em tela cheia

Na aba **Mosaico** do cliente que vai exibir o painel, clique em **Evento de vídeo**. Escolha um arquivo local, marque **Reproduzir durante a tela cheia**, defina o intervalo e salve. O primeiro vídeo começa após o intervalo contado a partir da entrada em tela cheia. Ao terminar, o mosaico reaparece e o intervalo começa novamente. O vídeo é exibido sem áudio e ocupa a área de todos os canais como uma única imagem. Pressione **Esc** para sair da tela cheia e cancelar a reprodução ou a espera.

O arquivo e a programação são locais ao computador que exibe o mosaico.

## Painel de TVs

1. Conecte as TVs ao mesmo computador que executa a Central ou o Visualizador. No sistema operacional, deixe as telas em modo estendido, sem espelhamento. A grade de exibição é configurada na aplicação.
2. Use um layout que corresponda à disposição física, como **1×2** para duas TVs lado a lado ou **2×2** para quatro TVs. Você pode escolher quais monitores usar e manter um monitor extra para operar o aplicativo.
3. Clique em **Painel de TVs** e depois em **Identificar TVs**. Selecione a TV de cada linha e coluna. Ajuste a compensação horizontal e vertical para descontar as molduras ou os espaços entre as telas e clique em **Iniciar painel**. Cada TV recebe um canal. Durante o evento, o aplicativo decodifica o vídeo uma vez e exibe em cada TV a parte correspondente do mesmo quadro. Pressione **Esc** em uma das telas para voltar.

Para uma única TV, um projetor ou um controlador que apresenta o painel como um único monitor, use **Tela cheia**. O modo Painel de TVs usa um único computador de reprodução. A compensação é uniforme por eixo e funciona melhor com TVs de dimensões físicas iguais.
