# Infinity

Compartilhamento voluntário de telas e janelas em rede local. O cliente Python/PySide6 reúne transmissão, montagem do mosaico, eventos de vídeo e painel de TVs. Na máquina servidora, o LiveKit recebe e encaminha as transmissões por WebRTC. A emissão de credenciais é feita separadamente da janela do cliente.

## Instalador do Cliente para Windows

O fluxo **Instalador Windows do Cliente**, na aba **Actions** do GitHub, gera o arquivo `Infinity-Cliente-Windows-x64.exe`. Extraia o instalador do artefato da execução e abra-o no Windows. O atalho **Infinity Cliente** abre a tela de entrada.

Atualize o servidor e o cliente juntos. O instalador Windows anterior precisa ser recompilado. Pareamentos sem chave no cofre do sistema exigem nova ativação.

Consulte o [guia de teste em VM](VM.md) para rede interna, VPN ou internet com domínio.

## Teste no mesmo computador

Requisitos: Python 3.12 e [LiveKit Server](https://docs.livekit.io/transport/self-hosting/local/). No macOS, o servidor pode ser instalado com `brew install livekit`.

Crie um ambiente virtual e instale as dependências:

```sh
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

No Windows, use `py -3.12 -m venv .venv` e ative com `.venv\Scripts\Activate.ps1` no PowerShell.

1. Execute `python -m vms.desktop server` com o executável `livekit-server` no PATH. O servidor inicia os serviços. Mantenha essa janela aberta.
2. Na aba **Rede**, escolha **Teste local**. Para mudar as portas use **Verificar portas** e **Salvar e aplicar**. O botão **Copiar URL de acesso** copia o endereço do pareamento.
3. Em **Acesso dos clientes**, dê um nome ao computador e clique em **Criar e copiar chave**.
4. Em outro terminal com o mesmo ambiente virtual, execute `python -m vms.desktop client`. Cole a chave completa em **Token de ativação** e clique em **Entrar**. A URL é preenchida automaticamente. Também é possível colar a URL e o token separadamente. Depois de validar o acesso, selecione uma tela ou janela e clique em **Transmitir**.
5. Na aba **Mosaico**, selecione **1×1**, **1×2**, **2×2** ou **4×4**. Na lista **Telas disponíveis**, clique com o botão direito sobre uma fonte e escolha o canal, ou arraste a fonte para o canal desejado. Ao enviar a mesma fonte a outro canal, ela muda de posição. Ao ocupar um canal que já tem uma fonte, a nova fonte substitui a anterior. A central recebe somente as fontes dos canais visíveis. Os canais ocultos ao reduzir o layout voltam ao ampliar, enquanto as fontes continuarem disponíveis.
6. O vídeo preenche o canal e corta as bordas quando a proporção é diferente. Clique em **Tela cheia** para ocultar os controles, as legendas e o espaço entre canais. Pressione **Esc** para voltar à janela do cliente.

O macOS pode pedir permissão para gravar a tela. A lista de fontes depende do sistema operacional e do backend de captura. O transmissor usa 1080p por padrão, com até 30 quadros por segundo. Se o computador ou a rede tiver dificuldade para manter a fluidez, selecione 720p antes de iniciar a transmissão. As duas opções preservam a proporção da fonte e não ampliam imagens menores.

## Tela do servidor

Em uma sessão gráfica da máquina remota, abra `python -m vms.desktop server`. A aba **Visão geral** mostra o tempo de resposta do LiveKit e do pareamento e atualiza os dados a cada 15 segundos. Com a chave de administração preenchida, também mostra a sala monitorada, as sessões conectadas, as telas transmitindo e os computadores autorizados. Use **Verificar serviços** para atualizar imediatamente. A aba **Acesso dos clientes** reúne a criação de chaves de ativação e a lista de computadores autorizados. Clique em **Atualizar** e selecione um dispositivo para ver a prévia da tela que ele estiver compartilhando. A prévia recebe somente a fonte selecionada e é encerrada ao sair da aba.

Por padrão, a janela gerencia o LiveKit, o pareamento e, em rede, o Caddy. O perfil e os dispositivos ficam em `pairing.sqlite3`. Use `--database` para escolher outro caminho. O modo `python -m vms.desktop server --external` preserva a administração de serviços gerenciados por fora. Nesse modo, aplique os arquivos exportados e reinicie os serviços separadamente.

## Ativação por máquina

1. O servidor copia a chave completa no formato `URL#token`. Para enviar em duas partes, use **Rede → Copiar URL de acesso** e **Acesso dos clientes → Copiar só o token**. Trate o token como segredo. A primeira ativação consome a chave, inclusive na opção **Sem expiração**. O prazo de cinco minutos se aplica somente à ativação.
2. O cliente valida a credencial e testa a entrada no LiveKit sem assinar vídeo. Só então a tela principal é criada. Ao abrir de novo, o cliente revalida o acesso salvo. Se o vídeo estiver indisponível após ativar, tente entrar novamente sem preencher outro token. **Trocar servidor** encerra as sessões e volta à entrada.
3. O cliente cria uma chave privada no cofre do usuário (Chaves do macOS, Gerenciador de Credenciais do Windows ou Secret Service no Linux). O serviço registra a chave pública e exige uma assinatura nova para transmitir, visualizar ou consultar mosaicos. Copiar apenas as preferências do aplicativo não transfere o acesso. O vínculo é por instalação e cofre do sistema, sem atestado de hardware. Proteja o perfil do usuário e evite clonar instalações já ativadas.
4. **Atualizar** mostra os computadores cadastrados. Registros antigos exigem nova ativação. **Revogar selecionado** impede novos tokens. Tokens já emitidos têm prazo de dois minutos para iniciar uma conexão. Sessões iniciadas podem continuar. **Esquecer acesso** apaga a chave privada local. Para voltar, peça outra chave ao servidor.

Uma única ativação autoriza as duas abas. Internamente o aplicativo solicita sessões distintas para que o mosaico e a transmissão funcionem ao mesmo tempo. A janela do cliente sempre exige validação. Mantenha as credenciais administrativas e de emissão somente no servidor.

Execute `python -m unittest discover -s tests -v` para testar ativação, expiração, assinatura, revogação, persistência e validação de rede.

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
