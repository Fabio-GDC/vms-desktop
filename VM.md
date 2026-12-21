# Primeiro teste do Infinity em uma VM

Este roteiro usa uma VM com sessão gráfica, Python 3.12, LiveKit Server e Caddy 2. O Caddy recebe o HTTPS do pareamento e o WSS do LiveKit no mesmo nome. A administração fica na VM. O vídeo WebRTC chega diretamente às portas de mídia.

## 1. Prepare o servidor

Use a mesma versão do projeto no servidor e no cliente. Instale as dependências do README. Faça backup do banco anterior com o serviço parado. Atualize o cliente Windows antes de gerar novas chaves. O instalador antigo não implementa a ativação por máquina.

Na VM Windows, deixe `livekit-server.exe` e `caddy.exe` no PATH. Use o Python do ambiente virtual. Na pasta do projeto, execute `.\.venv\Scripts\python.exe -m vms.desktop server`. No macOS ou Linux com o ambiente ativado, use `python -m vms.desktop server`. O modo local dispensa o Caddy.

A janela inicia e encerra os serviços que ela gerencia. Mantenha a janela aberta durante o teste. Por padrão, o servidor gera as credenciais internas para a sessão. É possível fornecê-las por `VMS_PAIRING_ADMIN`, `LIVEKIT_API_KEY` e `LIVEKIT_API_SECRET`. Use segredos próprios de pelo menos 32 caracteres. O banco preserva as ativações entre reinicializações.

No Windows, o banco padrão é `%LOCALAPPDATA%\Spuzzle\Servidor\pairing.sqlite3` quando a pasta atual ainda não tem `pairing.sqlite3`. No macOS e no Linux fica na pasta de execução. Use `--database` com o caminho anterior para preservar os dispositivos ao migrar.

## 2. Configure a aba Rede

| Perfil | O que preencher | Certificado |
| --- | --- | --- |
| Teste local | Padrões locais ou portas internas alternativas | Dispensa proxy |
| Rede interna / VPN | IPv4 fixo da VM ou nome DNS completo acessível pela rede | O Caddy usa a própria autoridade local |
| Internet com domínio | Domínio apontado para o IP público, por exemplo `vms.empresa.com.br` | O Caddy solicita um certificado público |

Use **Detectar IP** para selecionar o primeiro IPv4 ativo e confira a interface escolhida. Em LAN, selecionar a interface preenche o IPv4 no campo do endereço. Você pode substituí-lo pelo DNS da rede. Em internet, preencha o domínio. A seleção limita o endereço de escuta HTTPS e os candidatos de mídia do LiveKit. Mantenha as restrições de firewall inclusive no TCP de mídia.

Ajuste as portas e clique em **Verificar portas**. **Salvar e aplicar** interrompe sessões, reinicia os serviços da janela e grava o perfil. Uma porta ocupada bloqueia a troca. Se o novo serviço falhar, o aplicativo tenta restaurar o perfil anterior. Confira em **Visão geral** o pareamento, o LiveKit e o processo do proxy. **Testar endereços** verifica o acesso HTTP ou HTTPS a partir da VM. Esses testes não confirmam o tráfego de mídia entre redes.

## 3. Confira o firewall e o roteador

No Windows, abra o servidor como administrador para marcar **Gerenciar regras do Firewall do Windows**. Ao aplicar, o Infinity cria regras de entrada específicas dos executáveis de mídia e proxy. Em LAN, limita as origens à sub-rede local e, opcionalmente, a uma rede VPN em formato CIDR. Em internet, permite origens externas. Para remover essas regras, desmarque e aplique novamente como administrador. As regras persistem quando a janela é fechada. Sem essa opção, gerencie as regras separadamente. As regras do Proxmox, NAT, DNS e roteador são externas à aplicação.

### Portas com os valores iniciais

| Porta | Destino | Regra |
| --- | --- | --- |
| TCP 443 | Caddy | HTTPS e WSS para clientes |
| TCP 80 | Caddy | Para internet, validação HTTP do domínio e redirecionamento |
| TCP 7881 | LiveKit | Transporte alternativo de mídia |
| UDP 7882 | LiveKit | Mídia UDP multiplexada em uma porta |
| TCP 7880 e 8090 | LiveKit e pareamento internos | Editáveis, manter restritas a 127.0.0.1 |

Em LAN/VPN, limite as regras de entrada aos endereços da rede autorizada. Na internet, confira firewall da VM, Proxmox e roteador. Com NAT, encaminhe as portas de mídia para as mesmas portas da VM. O perfil de internet usa descoberta de IP externo pelo LiveKit. CGNAT ou redes que bloqueiam mídia podem exigir outra topologia ou TURN. Os arquivos exportados não incluem TURN. Consulte as [portas do LiveKit](https://docs.livekit.io/transport/self-hosting/ports-firewall/), a [implantação com TLS e TURN](https://docs.livekit.io/transport/self-hosting/deployment/) e o [HTTPS automático do Caddy](https://caddyserver.com/docs/automatic-https).

Para a autoridade local do Caddy, distribua apenas o certificado público `pki/authorities/local/root.crt` do diretório de dados do Caddy por um canal confiável. Confira a impressão digital antes de confiar na raiz. Instale-a nas máquinas de teste, incluindo a que fará a verificação HTTPS. O Python e o SDK LiveKit precisam confiar na cadeia. Se o Python usar um armazenamento separado, inclua a raiz no conjunto de certificados confiáveis usado pelo Python. Mantenha as chaves privadas na VM.

## 4. Teste com outro computador

1. Em **Rede**, use **Copiar URL de acesso**. Um endereço local como `http://127.0.0.1:8090` só serve na própria VM. Em rede, o endereço esperado tem o formato `https://vms.empresa.com.br/vms`. Inclua a porta HTTPS na URL se ela for diferente de 443.
2. Em **Acesso dos clientes**, informe o nome do PC e use **Criar e copiar chave**. Entregue a chave completa por um canal privado ou utilize **Copiar só o token** para enviar à parte.
3. Abra o cliente atualizado. Cole a chave completa em **Token de ativação** ou preencha a URL e o token separadamente. Clique em **Entrar**. Se o acesso for válido, o cliente abrirá as abas **Transmitir** e **Mosaico**. Um acesso salvo será revalidado nas próximas aberturas.
4. Transmita uma janela de teste e abra **Mosaico → Conectar**. Arraste a fonte para um canal. Confira a prévia no servidor. Teste a mesma chave em outro PC para conferir a recusa do segundo uso.
5. Se a URL de acesso mudar, use **Trocar servidor** e gere uma nova chave. Revogue os registros antigos. Mudar apenas as portas internas com o mesmo endereço HTTPS não exige reativar clientes remotos. A revogação impede novos tokens. Sessões já iniciadas podem continuar.
6. Para HTTP ou HTTPS em portas alternativas, mantenha o encaminhamento externo necessário para a validação pública do domínio. Considere DNS interno se o roteador não suportar retorno pelo endereço público.

## Instalações com serviços externos

Use `python -m vms.desktop server --external` se o sistema operacional já controlar os serviços. Forneça as credenciais no ambiente dos processos e use o mesmo banco no pareamento. `python -m vms.pairing --database pairing.sqlite3` lê as portas internas salvas ao iniciar. Os argumentos explícitos `--port` e `--livekit-url` têm prioridade. Depois de salvar na aba Rede, exporte os arquivos para uma pasta vazia e reinicie os serviços externos. Ajuste os endereços de consulta do gerenciador para as portas novas. O perfil local exporta somente o arquivo de vídeo.

Execute o LiveKit com `livekit-server --config livekit.yaml` e a variável `LIVEKIT_KEYS` no formato `chave: segredo`, usando os valores do pareamento. Para rede, execute também `caddy run --config Caddyfile`. Os arquivos exportados não incluem segredos. O modo externo não altera o firewall nem encerra outros processos.
