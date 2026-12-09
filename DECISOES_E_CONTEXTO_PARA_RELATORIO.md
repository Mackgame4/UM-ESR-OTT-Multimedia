DOSSIÊ DE DECISÕES E CONTEXTO — UM-ESR-OTT-Multimedia
Preparado em: 09/12/2026 — Europe/Lisbon
Idioma: português de Portugal
Destinatários: colega de trabalho e agente de IA responsável pelo relatório
Código de referência: commit 1e3b4944cc3648a71d09a79e8d878c3becda5860

==========================================================================
0. COMO UTILIZAR ESTE DOCUMENTO E QUAL É A SUA COBERTURA
==========================================================================

Este TXT sintetiza a conversa disponível e foi cruzado com o código e a
documentação atuais do repositório. Não é uma transcrição literal dos diálogos.

IMPORTANTE: não houve acesso automático a outros chats separados. Portanto,
este documento não afirma compilar conversas que não foram fornecidas. Se
existirem outras decisões nesses chats, é necessário agregá-las posteriormente.

Para o agente que vai escrever o relatório:
- Distinguir decisões atuais, versões abandonadas, resultados observados e
  propostas de trabalho futuro.
- Usar a implementação atual como referência quando existirem mensagens
  antigas contraditórias. A arquitetura evoluiu substancialmente.
- Não apresentar exemplos de RTT, FPS observado, perdas ou convergência como
  medições reais, exceto quando existirem os respetivos registos experimentais.
- Não afirmar interoperabilidade RTP/JPEG, RTSP completo, alta disponibilidade
  ou descoberta de ligações arbitrárias: essas funcionalidades não existem.
- As referências [1] e [2] do enunciado precisam dos dados bibliográficos
  completos fornecidos pela equipa/docente. Não inventar autores ou edições.
- As instruções abaixo descrevem o sistema e fornecem material para o
  relatório; não substituem o enunciado integral da unidade curricular.

==========================================================================
1. OBJETIVO DO TRABALHO
==========================================================================

Construir, em Python, uma rede overlay para distribuição multicast de vídeo,
testada numa topologia emulada no CORE. Deve ser possível:
- Registar nós através de um contacto inicial de bootstrap.
- Descobrir caminhos disponíveis e escolher os de menor custo.
- Reagir a cortes e recuperações de ligações durante a execução.
- Testar os percursos instalados na própria aplicação.
- Distribuir uma única emissão de vídeo por ramos partilhados e replicá-la
  apenas onde os caminhos para os clientes se separam.
- Privilegiar reprodução live: perder um frame não obriga a esperar por ele.

Exemplo conceptual de multicast para clientes na mesma zona de acesso:

                        +--> C1
  Servidor ---> R3 -----+
                        +--> C2

Na estratégia dinâmica atual podem existir outros routers no percurso entre
o servidor e R3. A ideia do desenho é uma cópia no prefixo partilhado e duas
somente depois da bifurcação, não uma ligação física obrigatoriamente direta
entre o servidor e R3.

O multicast é realizado pela aplicação, usando envios UDP aos filhos da árvore.
Não foi implementada gestão de grupos IP multicast através de IGMP/PIM.

==========================================================================
2. DECISÕES FUNDAMENTAIS ATUAIS
==========================================================================

D01 — O servidor de streaming é também o bootstrapper e controlador.
Justificação expressa pelo utilizador: sem servidor não há fonte de vídeo;
é necessário pelo menos um servidor operacional, pelo que esse nó importante
assume também a gestão do overlay. Não existe um bootstrapper num router.

D02 — O cliente conhece apenas o contacto inicial do servidor.
O comando recebe HOST[:PORT], usando por omissão a porta de bootstrap 5001.
Os identificadores devem corresponder aos nomes presentes no inventário XML.

D03 — O utilizador inicia manualmente servidor e clientes.
Os agentes dos routers são iniciados automaticamente pelo servidor através
de vcmd, dentro dos namespaces da sessão CORE existente. Não são criados
novos routers físicos ou novas máquinas virtuais.

D04 — O XML é apenas o inventário e a topologia candidata inicial.
Fornece nomes, endereços, interfaces e ligações possíveis. A disponibilidade
atual das ligações é determinada por sondas e registos, não pela suposição de
que tudo o que consta do ficheiro continua operacional.

D05 — Não é necessário escrever um ficheiro JSON da topologia overlay.
A proposta inicial de topology/overlay.json foi rejeitada pelo utilizador e
removida. O uso de JSON nas mensagens TCP é uma decisão diferente e mantém-se.

D06 — Separar plano de controlo e plano de dados.
TCP transporta registos, pedidos de rota, configuração, mensagens de demonstração
e diagnóstico. UDP transporta os fragmentos de vídeo sem retransmissões.

D07 — A aplicação calcula rotas; não delega toda a recuperação no OSPF.
O OSPF continua a tratar do encaminhamento IP no CORE, mas o controlador também
mantém um grafo vivo e recalcula a árvore overlay quando as adjacências mudam.

D08 — Manter agentes de controlo nos routers candidatos.
Esta decisão substituiu a otimização anterior de executar Python apenas em R3.
O agente permite testar vizinhos e disponibilizar alternativas ao controlador.
Um agente sem ramo de dados ativo não encaminha a stream, mas continua a ter
o custo do processo Python e do tráfego de controlo.

D09 — Ativar a árvore de dados por iniciativa dos clientes.
Depois de registar-se, o cliente envia ROUTE_REQUEST. Só os caminhos necessários
a clientes subscritos e alcançáveis integram a árvore multicast de dados.

D10 — Menor número de saltos overlay como métrica.
Cada adjacência candidata entre dispositivos tem custo 1; usa-se BFS. A latência
medida pelo comando /ping é apenas diagnóstico e não influencia esta escolha.

D11 — Uma única fonte de vídeo por emissão.
Não é aberto um leitor ou um relógio de vídeo por cliente. Os clientes que
entram depois acompanham a posição atual da emissão partilhada.

D12 — Reprodução live com descarte, sem recuperação de frames perdidos.
Sem ACK/NACK ou retransmissões de vídeo. Frames incompletos/antigos são
descartados e as perdas registadas em ficheiro, sem bloquear os frames seguintes.

==========================================================================
3. EVOLUÇÃO DAS ABORDAGENS — NÃO CONFUNDIR COM O ESTADO FINAL
==========================================================================

3.1. Fase inicial: vizinhos manuais
Existia uma aplicação TCP em que cada nó aceitava ligações e podia iniciar
ligações aos vizinhos indicados com --peer. HELLO e MESSAGE eram enviados apenas
a vizinhos diretos. Não existiam registo central, forwarding ou vídeo.
Este modo continua disponível para testes simples.

3.2. Bootstrap inicial com vizinhos pré-definidos
Foi introduzido Server1 como controlador, com registos, renovação, LEAVE e
lançamento remoto em CORE. Chegou a existir uma proposta de overlay.json.
O utilizador esclareceu que não queria definir manualmente o overlay em JSON.

3.3. Uso inicial de caminhos físicos e otimização só com R3
Inicialmente, o cálculo a partir do XML lançava processos nos routers do caminho
físico, por exemplo R9/R7/R4/R3. Discutiu-se que, para simples conectividade IP,
bastava executar a aplicação em R3 e deixar o OSPF encaminhar o trânsito restante.
Foi implementada temporariamente a árvore simplificada Server1-R3-C1/C2.
Nessa fase, /members podia mostrar routers como UNDERLAY ONLY.

3.4. Multicast das mensagens de demonstração
Foi corrigido o comportamento em que uma mensagem de Server1 chegava apenas
ao primeiro vizinho e uma mensagem de C1 apenas a R3. O servidor passou a
distribuir mensagens por todos os ramos ativos; as mensagens de um cliente
sobem apenas ao servidor, sem eco para o emissor nem entrega aos irmãos.
A identidade da origem passou a ser preservada no encaminhamento.

3.5. Exigência de recuperação dinâmica de caminhos
O utilizador esclareceu que o XML é inicial e que serão cortadas ligações.
Foi identificada a insuficiência de um cálculo estático com reconexão aos
mesmos vizinhos. Foram discutidos anúncios periódicos por flooding e uma
solução centralizada por pedido do cliente.

3.6. Decisão final para rotas: estratégia 2 centralizada e grafo vivo
O utilizador escolheu a estratégia em que o servidor conhece o estado do
overlay, recebe os pedidos e instala os caminhos. Para descobrir alternativas,
foram introduzidos agentes de controlo nos routers candidatos.

CONSEQUÊNCIA: a afirmação antiga "Python corre apenas em R3" NÃO descreve a
versão atual. A afirmação atual é "todos os routers candidatos têm controlo;
apenas os ramos de clientes subscritos transportam dados".

3.7. Etapa 3: diagnóstico de percursos
Foi implementado /ping com ROUTE_PING/ROUTE_PONG, acumulação de percurso, logs,
validação da versão e RTT medido no servidor.

3.8. Etapa 4: vídeo
Foi adaptado o exemplo Python fornecido para uma fonte única e encaminhamento
multicast UDP. A preferência explícita foi registar perdas e continuar em live.

3.9. Modularização pedida pelo utilizador
O ficheiro monitoring/links.py foi movido para routing/links.py. Posteriormente,
foi removida a pasta monitoring. A gestão genérica dos sockets UDP foi extraída
de streaming/transport.py para network/udp.py.

3.10. Alternativas discutidas, mas não implementadas
Nas discussões iniciais apareceram bootstrap distribuído com eleição e vários
bootstrappers com configuração replicada. Não se deve apresentar nenhuma dessas
alternativas como funcionalidade existente. A solução atual é centralizada.

Nota de terminologia: "estratégia 2" foi usado em dois contextos do enunciado:
bootstrap baseado num controlador e descoberta/ativação de rotas por iniciativa
do cliente. Explicar a que contexto se refere cada secção do relatório.

==========================================================================
4. AMBIENTE, PAPÉIS E ARRANQUE
==========================================================================

Ambiente de utilização: CORE numa VM Linux do utilizador. O repositório é também
desenvolvido/testado localmente em Windows. Não presumir que o CORE da VM foi
executado automaticamente pelos testes locais.

Inventário: topology/topology.xml.
Exemplos importantes da topologia:
- Server1: 10.0.4.20.
- Server2: 10.0.3.21.
- C1: 10.0.2.20.
- C2: 10.0.2.21.
- Interface de acesso de R3 à LAN de C1/C2: 10.0.2.1.
Os IPs dos restantes enlaces devem ser retirados do XML, não inventados.

Há switches S1 a S5, routers R1 a R10 e PCs/servidores. Os routers do XML têm
serviços OSPF e IPForward; os PCs usam DefaultRoute. A disponibilidade efetiva
destes serviços na sessão deve ser verificada nos ensaios.

Servidor/bootstrapper:
- Aceita registos e pedidos de stream.
- Mantém o grafo vivo, calcula os caminhos e distribui os planos.
- Inicia os agentes de controlo nos routers.
- É a fonte de mensagens multicast e, com --video, da emissão MJPEG.

Router:
- Testa os seus vizinhos e renova o registo.
- Pode ficar só no controlo ou integrar um caminho ativo.
- Encaminha mensagens e fragmentos; não reproduz nem descodifica JPEGs.

Cliente:
- Regista-se, pede a stream e recebe o plano do servidor.
- Também testa as adjacências que lhe são atribuídas para monitorização.
- Recebe/reconstrói vídeo; opcionalmente abre uma janela com --watch.
- Não serve de nó de trânsito para outros clientes.

O CoreLauncher usa vcmd e os sockets da sessão em /tmp/pycore.<id>/NOME.
O projeto deve estar acessível no filesystem partilhado dos nós CORE.
O diretório da sessão é descoberto se houver uma correspondência única; existe
--core-session para o indicar explicitamente. O servidor usa o seu executável
Python para lançar os agentes. Não é necessário abrir um terminal por router.

Server2 também pode ser o servidor/bootstrapper do seu overlay. Todavia:
- Não há replicação de estado entre Server1 e Server2.
- Não há eleição nem substituição automática do servidor.
- Não há transferência automática de clientes entre fontes.
- Dois overlays nos mesmos routers/portas não são suportados simultaneamente.
Os servidores devem ser testados separadamente nesta versão.

==========================================================================
5. PROTOCOLOS E PORTAS
==========================================================================

TCP 5001 — bootstrap e pedidos de controlo ao servidor.
TCP 5000 — ligações persistentes e full-duplex entre vizinhos overlay.
UDP 6000 — vídeo entre vizinhos; --udp-port altera a porta local anunciada.

Os pedidos ao bootstrapper abrem uma ligação TCP de pedido/resposta; não são a
mesma coisa que as ligações persistentes entre vizinhos. As mensagens TCP são
objetos JSON UTF-8 terminados por newline. O limite é 65536 bytes por mensagem,
incluindo o delimitador. TCP pode dividir/juntar dados, pelo que há framing.

Tipos relevantes:
HELLO, MESSAGE, REGISTER, NEIGHBOURS, LEAVE, ACK, ERROR,
ROUTE_REQUEST, ROUTE_WITHDRAW, ROUTE_PING e ROUTE_PONG.

REGISTER identifica o nó e pode transportar resultados das sondas e a porta
UDP. NEIGHBOURS devolve contactos, papel, pai, filhos, versão, identificador
do controlador, alvos de sondagem e plano de destinos UDP.

Não existe uma sessão RTSP adicional: o controlo já existente no overlay
desempenha a gestão dos pedidos. O código do livro foi adaptado, não executado
sem modificações como um servidor RTSP/RTP convencional.

==========================================================================
6. GRAFO VIVO, MÉTRICA E RECUPERAÇÃO — ESTRATÉGIA 2
==========================================================================

6.1. Inventário inicial
O XML é lido no arranque. Ligações através de switches são projetadas em
adjacências entre dispositivos; switches são transparentes no cálculo final.
Existe uma lista de ligações candidatas, com os IPs e interfaces de cada extremo.

Não há descoberta de ligações inteiramente novas que nunca constaram do XML.
Cortar/restaurar uma ligação candidata não exige editar o ficheiro; adicionar
uma ligação desconhecida exige atualizar o inventário e o arranque relevante.

6.2. Sondas de disponibilidade
Cada nó testa periodicamente as suas adjacências com:

  ping -n -I INTERFACE -t 1 -c 1 -W 1 IP_DO_VIZINHO

O processo de sonda tem timeout de 2 s e são usadas até oito sondas paralelas.
A interface fixa e o TTL IP de 1 destinam-se a testar a adjacência direta,
evitando que o OSPF esconda um corte através de um percurso alternativo.

Uma ligação entra no grafo utilizável quando:
- Ambos os extremos têm registo dentro da lease.
- Ambos reportam essa ligação como operacional.
Relatório ausente ou negativo não é interpretado como ligação disponível.
Um extremo reportar falha é suficiente para excluir a ligação; a recuperação
requer confirmação positiva dos dois extremos.

6.3. Renovação e abandono
Intervalo configurado por omissão: 2 s, acrescido do tempo das sondas e pedidos.
Lease: 15 s desde a última renovação. Não prometer convergência fixa de 2 s.
Saída graciosa: LEAVE. Saída abrupta: expiração da lease e estado das ligações.
O servidor tenta relançar agentes de routers que iniciou e cujo processo terminou.

6.4. Pedido e ativação
O cliente envia ROUTE_REQUEST para a stream default, automaticamente no arranque
normal. /unsubscribe envia ROUTE_WITHDRAW; /subscribe volta a pedir o ramo.
Registar um router, por si só, não cria um ramo de dados.

6.5. Cálculo
BFS a partir do servidor no grafo operacional, com custo 1 por adjacência.
Métrica: menor número de saltos overlay. Não se usa RTT, largura de banda,
congestionamento ou perdas como custo. Empates: ordem lexicográfica dos nomes.
Clientes não são expandidos como vértices de trânsito.

A árvore de dados é a união dos caminhos escolhidos para clientes subscritos
e alcançáveis. Prefixos comuns são partilhados. É uma árvore de caminhos mínimos
a partir de uma raiz, não uma otimização global do custo multicast do tipo
árvore de Steiner nem um algoritmo de distribuição com balanceamento de carga.

6.6. Instalação
Cada nó recebe o pai e os filhos atuais, os destinos UDP e a versão. Nas
renovações, recolhe as alterações, fecha ligações TCP obsoletas e inicia as novas.
Apenas o lado mais distante da raiz inicia a ligação TCP de dados/controlo;
o socket resultante permite envio nos dois sentidos.

6.7. Versões v2, v3, etc.
São versões da configuração da árvore, não nomes de caminhos concorrentes.
O contador aumenta quando muda a assinatura relevante dos caminhos, pedidos
ou portas UDP dos nós usados. Uma geração do controlador identifica a execução
do servidor, permitindo distinguir versões de instâncias diferentes.

Exemplo observado pelo utilizador durante o arranque:
  Rotas v2: C1: UNREACHABLE
  Rotas v3: C1: Server1 -> R10 -> R7 -> R4 -> R3 -> C1
Isto mostra a passagem de ausência de informação/caminho para um caminho
disponível. Não prova, isoladamente, uma falha física ou um tempo de recuperação.

6.8. Mudanças e partições
Cortes, recuperação e expiração alteram o grafo e provocam recálculo. Se não
existir caminho, o cliente aparece UNREACHABLE; não se mantém um caminho antigo
como se estivesse operacional. As atualizações são recolhidas por polling.

A instalação não é atómica. Durante a convergência, podem coexistir versões em
nós diferentes e perder-se dados. As mensagens de versões incompatíveis são
descartadas para não misturar árvores. Não existe garantia de entrega nesse
intervalo nem armazenamento para reproduzir o intervalo perdido depois.

O encaminhamento IP continua necessário para os relatórios chegarem ao servidor.
O sistema não configura as rotas IP nem substitui o OSPF. Uma partição total
pode impedir os relatórios e não pode ser resolvida apenas pela aplicação.

==========================================================================
7. SEMÂNTICA MULTICAST E MENSAGENS DE DEMONSTRAÇÃO
==========================================================================

Mensagem originada no servidor:
- Desce pelos filhos da árvore ativa.
- Cada router replica uma cópia para cada filho do seu ramo.
- Chega a todos os clientes subscritos e alcançáveis.

Mensagem originada num cliente:
- Sobe pelo pai até ao servidor.
- O servidor não a volta a difundir para os clientes.
- Não há eco para o emissor nem entrega a clientes irmãos.

Routers apenas encaminham e não originam texto de aplicação. A origem preservada
numa mensagem encaminhada não substitui a identidade do vizinho TCP. HELLO
identifica o vizinho; MESSAGE identifica a origem da mensagem.

As mensagens encaminhadas têm ID, TTL, direção MULTICAST/UPSTREAM, versão e
identificador do controlador quando estão no modo dinâmico. Há uma cache
limitada de 4096 identificadores recentes para supressão de duplicados.

Não interpretar "Enviado por 1 ligação overlay" como "só um cliente recebe".
Uma única ligação inicial pode alimentar uma bifurcação com vários destinatários.

==========================================================================
8. ETAPA 3 — TESTAR OS PERCURSOS COM /ping
==========================================================================

O comando /ping é escrito dentro da aplicação no terminal do servidor,
não na shell Linux. São mecanismos diferentes:
- ping Linux: sonda ICMP para disponibilidade de uma adjacência.
- /hello: teste direto dos vizinhos TCP.
- /ping: teste extremo a extremo da árvore overlay instalada.

Funcionamento de /ping:
1. O servidor obtém um snapshot dos caminhos esperados e da versão.
2. Gera ROUTE_PING com ID único, TTL inicial 64 e path=[servidor].
3. Cada router acrescenta o seu nome, escreve um log e envia aos filhos.
4. Cada cópia acumula o percurso do seu próprio ramo.
5. O cliente devolve ROUTE_PONG pelo pai; os routers acumulam return_path
   no percurso inverso até à raiz.
6. O servidor compara o percurso observado com o esperado e mede RTT usando
   apenas o seu relógio monotónico. Não exige sincronizar relógios dos nós.

Espera máxima por omissão: 3 s. Uma linha por cliente subscrito.
Estados: OK, TIMEOUT, UNREACHABLE, STALE, PATH_MISMATCH e CANCELLED.
STALE significa que a árvore mudou durante o teste; é necessário repetir após
convergência. Duplicados e respostas tardias não contam como novas respostas.

Exemplo meramente ilustrativo, não uma medição:
  C1: OK | Server1 -> R10 -> R7 -> R4 -> R3 -> C1 | RTT: 18.00 ms

O RTT não é a métrica de seleção das rotas. /ping testa o encaminhamento sobre
TCP; não mede diretamente a perda ou a latência do vídeo UDP.
Os logs ROUTE_PING/PONG dos routers ficam no diretório da sessão CORE,
por exemplo /tmp/pycore.1/R3-ott.log.

==========================================================================
9. ETAPA 4 — VÍDEO UDP E REPRODUÇÃO LIVE
==========================================================================

9.1. Base do livro/docência
O utilizador disponibilizou o material Python em:
  C:\Users\fabio\Downloads\ProgEx\ProgEx\Python
Ficheiros de referência: VideoStream.py, RtpPacket.py, Servidor.py,
ClienteGUI.py, e as variantes Server/ServerWorker/Client do laboratório.
Foi usado o movie.Mjpeg fornecido, copiado para videos/movie.Mjpeg.
O tamanho atual do ficheiro é 4 269 893 bytes.

O ficheiro tem cinco bytes ASCII com o tamanho do JPEG, seguidos desse JPEG,
repetidamente. São cinco BYTES, não cinco bits. Não tratar qualquer ficheiro
com extensão .mjpeg como automaticamente compatível com este formato.

9.2. Fonte única
Existe um VideoStream/VideoSource por emissão. O ritmo padrão é 20 FPS.
O vídeo repete por omissão e os números de frame continuam a crescer ao repetir.
--fps permite alterar o ritmo; --no-loop impede a repetição.

Sem ramos ativos, a leitura pausa e não são enviados dados. Durante uma emissão
ativa, novos clientes entram no ponto atual da fonte comum, sem reprodução
independente desde o início. O ritmo evita enviar uma rajada de frames antigos
para tentar compensar um atraso de agendamento do servidor.

9.3. Packetização e formato de rede
Adaptação do cabeçalho RTP v2 do exemplo, com payload type dinâmico 96 e uma
estrutura privada para o overlay. Não é RTP/JPEG RFC 2435 nem RTSP completo.
Não alegar compatibilidade direta com VLC ou com o ClienteGUI original.

O cabeçalho RTP tem 12 bytes, sequência de pacotes de 16 bits, timestamp com
escala de 90 kHz e SSRC. A sequência RTP dá a volta a 65536; o identificador
de frame separado tem 64 bits, evitando usar essa volta como perda de frames.

O prefixo privado tem 57 bytes e contém:
- Marca OTT1.
- Token de 16 bytes do controlador.
- ID de 16 bytes da sessão de emissão.
- Versão da árvore e número do frame, ambos de 64 bits.
- Índice e total de fragmentos, ambos de 16 bits.
- TTL de aplicação de 8 bits, inicialmente 64.

Total de cabeçalhos da aplicação: 69 bytes. O datagrama da aplicação tem até
1200 bytes, deixando até 1131 bytes para fragmento JPEG. Um frame pode ter até
99999 bytes, pelo formato de cinco dígitos, e até 89 fragmentos.
Estes tamanhos não incluem os cabeçalhos UDP/IP.

O token do controlador é derivado com BLAKE2b para identificação, não constitui
autenticação criptográfica nem proteção contra falsificação de mensagens.

9.4. Encaminhamento
Os nós anunciam a sua porta UDP ao servidor através de REGISTER. O controlador
fornece os endpoints UDP do pai e dos filhos, de acordo com o mesmo grafo/árvore.

O servidor fragmenta cada frame uma vez e envia cada fragmento uma vez por ramo.
O router valida o datagrama e o remetente esperado, verifica geração/versão,
suprime duplicados recentes e decrementa TTL antes de encaminhar.
Não faz descodificação JPEG, reconstrução de frames ou reprodução.
A cache de pacotes recentes é limitada a 8192 entradas.

Uma perda no ramo exclusivo de C1 não obriga a atrasar C2. Uma perda antes da
bifurcação pode afetar ambos. Não existe retransmissão em nenhum desses casos.

9.5. Reconstrução live no cliente
O cliente mantém, no máximo, um frame em reconstrução. Permite fragmentos
fora de ordem dentro desse frame. Duplicados não contam duas vezes.

Ao observar um frame mais recente:
- Descarta o anterior se estiver incompleto.
- Regista os intervalos de sequência totalmente ausentes.
- Passa imediatamente à reconstrução do novo frame.
Fragmentos tardios de frames antigos não fazem a reprodução recuar.

Um prazo de 100 ms limpa reconstruções incompletas se não chegar novo tráfego.
É uma regra de limpeza; não introduz uma espera por frames perdidos antes de
apresentar um frame mais recente que já esteja completo.

IDs de sessão distinguem reinícios da fonte. Uma cache de oito sessões
anteriores evita regressão causada por pacotes tardios de fontes já substituídas.

9.6. Janela
Tkinter e Pillow, adaptados da lógica do exemplo docente. A descodificação é
feita em memória, sem escrever um cache JPEG no disco para cada frame.
Todas as operações gráficas ocorrem na thread principal.

A receção UDP ocorre numa thread separada. A fila para apresentação tem tamanho
1; um frame completo mais recente substitui outro que ainda esteja na fila.
Não se acumula um histórico de reprodução. Fechar a janela termina o cliente
e envia LEAVE. Sem --watch, existe receção sem janela e permanece a interface
de comandos no terminal. Com --watch, a interação principal é a janela; não
foi implementado um painel RTSP completo de Play/Pause/Setup/Teardown.

Se faltarem frames, a última imagem pode permanecer no ecrã até chegar outra.
Isto não significa que o protocolo esteja à espera de retransmissões.

9.7. Registo de perdas
Por omissão: logs/C1-video.log, logs/C2-video.log, etc. --loss-log altera o caminho.
Os agentes lançados pelo servidor têm os seus logs de vídeo na sessão CORE.

Entradas relevantes:
  VIDEO_START — primeiro frame reconstruído pelo cliente.
  FRAME_LOSS reason=newer_frame — anterior incompleto substituído.
  FRAME_LOSS reason=sequence_gap — números de frame inteiramente ausentes.
  FRAME_LOSS reason=fragment_deadline — expirou a reconstrução incompleta.
  FRAME_LOSS reason=route_change/source_restart/shutdown — descarte contextual.
  DISPLAY_DROP — frame completo retirado da fila gráfica por um mais recente.
  DECODE_DROP — falha ao descodificar uma imagem.
  UDP_SEND_DROP / UDP_RECEIVE_DROP — falhas no envio/receção.

As perdas não são despejadas continuamente no terminal: são escritas em ficheiro.
O recetor não pode contar um intervalo totalmente invisível enquanto não recebe
uma sequência posterior. O primeiro frame de uma entrada live define a referência;
os frames emitidos antes de o cliente entrar não são contados como perdas suas.

Perdas de rede, descartes por mudança de rota e descartes de apresentação devem
ser distinguidos na análise dos logs. O contador agregado de descartes não deve
ser apresentado como medição pura da taxa de perda da rede.

==========================================================================
10. ESTRUTURA MODULAR DO CÓDIGO
==========================================================================

src/main.py                  Ponto de entrada python -m src.main.
src/cli.py                   Argumentos, ciclo interativo, arranque e fecho.
src/config.py                Valores globais do controlo.
src/node.py                  Nó TCP, encaminhamento e integração dos componentes.

src/network/tcp.py           Framing JSON e envio concorrente no socket TCP.
src/network/udp.py           UDPEndpoint: bind, buffer, envio não bloqueante,
                             polling/receção de datagramas e fecho do socket.

src/protocol/messages.py     Codificação/validação das mensagens de controlo.

src/overlay/topology.py      Leitura do XML e construção do inventário candidato.
src/overlay/bootstrap.py     Registo, pedidos de stream, renovação e distribuição
                             dos planos. A CLI atual usa o controlador dinâmico.
src/overlay/core.py          Lançamento dos agentes com vcmd na sessão CORE.

src/routing/controller.py    Grafo vivo, BFS, subscrições, árvore e planos UDP.
src/routing/links.py         Sondas ICMP às adjacências.
src/routing/diagnostics.py   Testes ROUTE_PING/PONG e resultados por cliente.

src/streaming/video.py       Leitor do formato MJPEG do livro.
src/streaming/packet.py      Packetização, fragmentação e cabeçalhos privados.
src/streaming/source.py      Fonte única, ritmo de emissão e repetição.
src/streaming/receiver.py    Reconstrução limitada e política live de descarte.
src/streaming/transport.py   Encaminhamento UDP de vídeo, estatísticas e logs;
                             usa network/udp.py para os sockets genéricos.
src/streaming/player.py      Janela Tk/Pillow e fila de apresentação.

topology/topology.xml        Topologia inicial CORE.
topology/README.md           Procedimentos de ensaio na VM.
videos/movie.Mjpeg          Vídeo de teste fornecido pelo material docente.
requirements.txt            Pillow>=10.0; Tk depende da instalação do sistema.
tests/                      Testes de protocolos, rotas, multicast e vídeo.

A pasta src/monitoring foi removida. Não indicar monitoring/links.py como o
caminho atual. A gestão de sockets UDP não está concentrada no código de vídeo.

Alguns helpers/testes preservam o comportamento estático anterior como regressão
e suporte a fixtures. Isso não significa que a CLI --controller continue a usar
apenas o caminho simplificado do XML; a CLI instancia LiveRoutes.

==========================================================================
11. COMANDOS E OPERAÇÃO NA VM
==========================================================================

Pré-requisitos:
- CORE Linux e sessão em execução a partir de topology/topology.xml.
- Conectividade IP antes de iniciar a aplicação.
- Python 3 e ping/iputils; vcmd disponível para o lançamento dos agentes.
- Projeto acessível no filesystem partilhado dos nós.
- Pillow e suporte Tk no Python do cliente gráfico, com DISPLAY utilizável.
- Vídeo de teste disponível na VM.

Exemplo de preparação na raiz do projeto, no Linux da VM:
  python3 -m venv .venv
  .venv/bin/python -m pip install -r requirements.txt
O suporte Tk pode exigir instalar python3-tk no sistema Ubuntu/Debian.

No terminal CORE de Server1:
  .venv/bin/python -m src.main --controller --id Server1 --video videos/movie.Mjpeg

No terminal CORE de C1:
  .venv/bin/python -m src.main 10.0.4.20 --id C1 --watch

No terminal CORE de C2:
  .venv/bin/python -m src.main 10.0.4.20 --id C2 --watch

É possível usar python3 diretamente se as dependências estiverem disponíveis
nesse ambiente. O processo de cada nó precisa do diretório de trabalho correto.

Opções úteis:
  --core-session /tmp/pycore.1  Escolher explicitamente a sessão CORE.
  --topology CAMINHO           Escolher outro inventário XML.
  --fps 25                    Alterar o ritmo de emissão.
  --no-loop                   Não repetir o vídeo ao chegar ao fim.
  --udp-port 6001             Alterar a porta UDP local anunciada.
  --loss-log CAMINHO          Alterar o ficheiro de perdas.
  --headless                  Processo sem ciclo de stdin, usado nos agentes.

Comandos dentro da aplicação:
  /members       Papéis e disponibilidade; executar no servidor.
  /routes        Caminhos, métrica, estado e versão; executar no servidor.
  /ping          Diagnóstico da árvore; executar no servidor, não na shell.
  /peers         Vizinhos TCP diretos, não todos os destinatários finais.
  /hello         HELLO para vizinhos diretos.
  /subscribe     Pedir a stream; interface de comandos do cliente sem janela.
  /unsubscribe   Retirar o pedido de stream.
  /quit          Terminar graciosamente.

/members na versão atual:
  CONTROLLER / STREAM SERVER — servidor/bootstrapper.
  CONTROL ONLY              — agente ativo sem ramo de dados usado.
  OVERLAY ROUTER            — router usado num ramo ativo.
  OVERLAY CLIENT            — cliente com registo válido.
  OFFLINE                   — router sem registo válido.

UNDERLAY ONLY e OVERLAY INACTIVE pertencem a uma versão anterior do modo estático.
Não apresentar CONTROL ONLY como ausência de Python nesse router.

Após atualizar o código, reiniciar a sessão CORE evita agentes antigos com
protocolos/portas de versões anteriores. Logs e diretórios de sessão são
temporários; guardar as evidências antes de terminar/limpar a sessão.

==========================================================================
12. VALIDAÇÃO — O QUE FOI EFETIVAMENTE VERIFICADO
==========================================================================

12.1. Verificação atual desta compilação
Foi executado novamente em 09/12/2026:
  python -m unittest discover -s tests
Resultado: 48 testes, OK.

Os avisos de JSON inválido/mensagem demasiado grande durante os testes fazem
parte de casos de rejeição deliberada, não significam que a suite tenha falhado.
O estado Git estava limpo antes de acrescentar este TXT.

12.2. Cobertura dos testes
- Sockets TCP reais locais: HELLO, full-duplex, vários vizinhos, mensagens
  fragmentadas/coalescidas por TCP, limites, erros e fecho de workers.
- Bootstrap, registo/abandono, expiração e repetição da ligação a vizinho tardio.
- Rotas dinâmicas: ativação por pedido, corte unilateral reportado, alternativa,
  restauração, partição, reports ausentes, expiração e geração do controlador.
- Multicast: entrega a vários clientes e uplink de cada cliente só ao servidor.
- /ping: percursos de ida/volta, bifurcações, RTT não negativo, timeout por
  destinatário, STALE, duplicados, TTL e percurso divergente.
- Vídeo: limite dos datagramas, fragmentação/reconstrução, volta da sequência
  RTP, perda de fragmentos, frames fora de ordem, prazos, gaps e reinício da fonte.
- UDP real local: uma cópia no servidor e replicação no router; perda simulada
  só no ramo C1, com C2 intacto e C1 a receber o frame seguinte sem retransmissão.
- Fonte única em loop com os mesmos números/payloads para os dois clientes.
- Teste integrado de vídeo UDP, mensagens TCP e /ping antes/depois de corte
  simulado e de recuperação de um ramo da árvore.

Nos testes automáticos de recuperação, as sondas de adjacência são simuladas.
Não confundir esses testes com cortes físicos feitos no CORE real.

12.3. Verificações relatadas durante a implementação
Foi transmitida uma sequência de dez frames reais do movie.Mjpeg para dois
clientes locais por UDP, confirmando payloads iguais e JPEGs de 384x288.
Foi também validada localmente a conversão/apresentação de um frame real com
ImageTk na thread principal. Estas verificações não equivalem a um ensaio
completo de reprodução e recuperação na VM CORE do utilizador.

12.4. Observações do utilizador na VM
As capturas de ecrã mostraram agentes a registar-se em vários routers, estados
CONTROL ONLY, pedido de C1 e uma rota ACTIVE com cinco saltos:
  Server1 -> R10 -> R7 -> R4 -> R3 -> C1
Mostraram também a transição inicial de UNREACHABLE para um percurso disponível.
Não foram fornecidas nesta conversa medições finais de vídeo na VM, curvas de
perda/convergência ou um conjunto completo de logs de cortes reais.

12.5. Teste opcional com namespaces CORE
  sudo python3 tests/core_smoke.py
Executar no host Linux da VM, fora dos terminais dos nós. Requer vnoded, vcmd e ip.
Cria namespaces/interfaces isolados com a topologia XML, usando rotas IP
estáticas. Testa controlo, multicast, uplink, /ping e LEAVE; se o vídeo existir,
verifica também reconstrução de vídeo UDP sem janela. Conserva logs e remove
os recursos que criou. Não é um teste de convergência OSPF nem de cortes físicos.
Não foi reexecutado nesta compilação do TXT.

12.6. Dados experimentais ainda necessários para o relatório
Recolher na VM, identificando ambiente, carga e ligações exatas dos cortes:
- Caminhos e versões antes/depois de cada corte e recuperação.
- Logs /ping e percursos observados, com RTT efetivamente medido.
- Instantes de falha, deteção, alteração do controlador e retorno do vídeo.
- Efeito de perdas/delay configurados no CORE sobre frames reconstruídos.
- Contagens de datagramas no ramo comum e nos ramos individuais, por exemplo
  com capturas, para evidenciar a replicação apenas nas bifurcações.
- Evidência de C1/C2 a receberem a mesma emissão e de um cliente entrar depois.
- Consumo de CPU/memória/tráfego de controlo, se o relatório avaliar overhead.

Não inventar números para completar esta secção. Separar teste funcional,
medição de desempenho e simples exemplos de saída.

==========================================================================
13. LIMITAÇÕES E COMPROMISSOS A ASSUMIR NO RELATÓRIO
==========================================================================

- Servidor central é ponto único de falha; não há failover automático.
- Agentes Python nos routers candidatos têm overhead real de controlo.
- Inventário inicial estático; sem descoberta de ligações nunca descritas.
- IP/OSPF continua necessário, sobretudo para o contacto com o controlador.
- Escolha por saltos não considera capacidade, congestionamento ou atraso.
- A união dos menores caminhos não minimiza necessariamente o custo global
  de toda a distribuição multicast.
- Instalação por polling, sem transação atómica ou ausência garantida de perdas.
- Cenário de confiança: sem autenticação, TLS, integridade/autenticação de vídeo
  ou proteção contra relatórios falsificados.
- Uma stream lógica default; não existe catálogo completo de múltiplas streams.
- Formato RTP inspirado no livro, com payload privado, sem RFC 2435 completo.
- Controlo próprio pelo overlay, sem implementação integral RTSP.
- Vídeo MJPEG de tamanho limitado; sem áudio ou codec com dependências temporais.
- Sem retransmissões, FEC, adaptação de bitrate ou recuperação do trecho perdido.
- GUI e limite de reconstrução favorecem atualidade, sacrificando frames atrasados.
- Um intervalo totalmente perdido só pode ser contado quando chegam novas
  sequências; não se conhece a contagem exata durante uma interrupção invisível.
- Dois servidores podem ser escolhidos como raiz, mas não há suporte a dois
  overlays concorrentes nos mesmos routers/portas da configuração atual.
- Validação local robusta não substitui os ensaios finais no CORE da VM.

==========================================================================
14. HISTÓRICO GIT ÚTIL PARA LOCALIZAR AS FASES
==========================================================================

1e3b494 — make a network module only for udp handling
776a5a8 — + etapa 4 copy from book implementation in python
4df881f — + etapa 3 teste percurso overlay
0abb085 — + add server as network controller agent
4aa6496 — add server as boostrapper and clients connect to them via overlay and underlay

Estes são os commits recentes observados no repositório. A história Git e as
diferenças entre commits são mais adequadas para atribuir alterações específicas
do que deduzir datas exatas a partir da sequência da conversa.

Referências de apoio mencionadas na conversa:
- Material Python e movie.Mjpeg disponibilizados pela equipa docente/utilizador.
- README.md e topology/README.md deste repositório.
- Laboratório do livro consultado na fase de proposta:
  https://gaia.cs.umass.edu/kurose_ross/programming/Python_code_only/VideoStreaming_programming_lab_only.pdf
- CORE, documentação de vcmd:
  https://coreemu.github.io/core/devguide.html
- Pillow, integração ImageTk:
  https://pillow.readthedocs.io/en/stable/reference/ImageTk.html

Os links são referências de apoio já mencionadas; não foram revalidados para
esta compilação. Completar e conferir a bibliografia exigida pelo docente.

==========================================================================
15. ESTRUTURA SUGERIDA PARA O RELATÓRIO
==========================================================================

1. Introdução, requisitos e objetivos do trabalho.
2. Ambiente CORE, topologia inicial e papéis dos nós.
3. Arquitetura: planos de controlo/dados e servidor como bootstrapper.
4. Construção do overlay e evolução das opções de implementação.
5. Estratégia 2: registo, sondagem, grafo vivo, BFS e árvore por subscrição.
6. Tratamento de falhas, versões, abandono e recuperação.
7. Etapa 3: mensagens de diagnóstico, logs e validação dos percursos.
8. Etapa 4: adaptação do livro, packetização, multicast UDP e reprodução live.
9. Modularização e principais estruturas/mensagens.
10. Metodologia experimental, evidências e resultados efetivamente recolhidos.
11. Discussão: overhead dos agentes, escolhas e limitações.
12. Conclusões e trabalho futuro, claramente separado do que já existe.

Figuras/tabelas úteis:
- Topologia física e árvore overlay ativa, distinguidas visualmente.
- Diagrama da bifurcação multicast, mostrando uma cópia no ramo comum.
- Sequência de registo, pedido de rota, relatórios e instalação do plano.
- Tabela de portas/protocolos e de tipos de mensagens.
- Estrutura do datagrama de vídeo e processo de reconstrução/descarte.
- Cronologia de um corte real, com os instantes medidos e versões da árvore.

==========================================================================
16. INSTRUÇÃO PRONTA PARA O AGENTE QUE VAI ESCREVER O RELATÓRIO
==========================================================================

Escreve um relatório técnico em português de Portugal sobre este projeto,
usando este dossiê, o enunciado integral e o código disponibilizado. Apresenta
a arquitetura atual e justifica as decisões com os respetivos compromissos.
Explica a evolução só quando ajudar a compreender uma decisão; não descrevas
funcionalidades abandonadas como se coexistissem com a implementação final.

Distingue o bootstrap centralizado da estratégia de descoberta de rotas por
pedido do cliente. Explica por que o servidor é o bootstrapper, por que há
agentes de controlo nos routers, como BFS usa os relatórios atuais e como a
mesma árvore permite partilhar o tráfego multicast de vídeo.

Não confundas OSPF com o algoritmo da aplicação, /ping com ICMP, um vizinho
TCP com o total de clientes, versões de árvore com rotas concorrentes, nem
uma fonte partilhada com um leitor de ficheiro independente por cliente.

Apresenta a adaptação do exemplo docente e identifica o protocolo de vídeo
como formato privado baseado num cabeçalho RTP v2, sem alegar conformidade
RTP/JPEG/RTSP que não esteja implementada. Explica o descarte live e os logs.

Na avaliação, usa apenas medições e capturas efetivamente fornecidas. Os 48
testes locais confirmados não constituem uma medição de desempenho no CORE.
Se faltarem dados experimentais, assinala explicitamente [A MEDIR NA VM] ou
[EVIDÊNCIA A FORNECER], em vez de fabricar valores. Se faltarem referências,
assinala [REFERÊNCIA BIBLIOGRÁFICA A COMPLETAR].

Outros chats separados não estão incluídos neste dossiê. Havendo informação
adicional, reconciliar as datas/versões e registar o que altera o estado aqui
descrito antes de redigir conclusões definitivas.

FIM DO DOSSIÊ

==========================================================================
17. ATUALIZAÇÃO — CONCORRÊNCIA DE SERVIDORES, MULTI-STREAM E VIZINHOS PERSISTENTES
==========================================================================

Data: 09/12/2026. Esta secção foi acrescentada depois da validação do enunciado.
Prevalece sobre as descrições anteriores de uma única stream default, de
servidores executados separadamente e de ligações existentes apenas na árvore
ativa. O corpo anterior permanece como registo histórico; não o apresentar
integralmente como o estado final sem aplicar estas correções.

17.1. Requisitos que motivaram a alteração

A lista mínima do enunciado, página 3, exige pelo menos dois servidores, cada um
com pelo menos duas streams de vídeo distintas. A passagem simplificada anterior
a um servidor/fluxo não dispensa este requisito. As páginas 2–3 também pedem
vizinhos de transporte mantidos ativos, independentemente do tráfego de dados.

17.2. Dois servidores simultâneos nos mesmos routers físicos

A opção implementada é isolamento por servidor. Há um processo de agente por
(router físico, servidor), que trata todas as streams desse servidor. Não existe
um agente adicional por stream, cliente ou pedido.

Na topologia atual, por omissão:
- Server1: bootstrap TCP 5001 no seu IP; vizinhos TCP 5000; vídeo UDP 6000.
- Server2: bootstrap TCP 5001 no seu IP; vizinhos TCP 5010; vídeo UDP 6010.

Os canais são calculados pela ordem dos nomes dos servidores no inventário,
com incremento de dez. Os clientes consultam CATALOG no IP indicado, recebem
as portas e os identificadores das streams e só depois abrem os seus sockets.
Isso também permite clientes de servidores diferentes no mesmo nó físico.

Não há um único agente partilhado entre controladores: existem processos e
sockets isolados. Esta decisão é simples e evita sobrescritas, com o compromisso
de aumentar o número de processos conforme o número de servidores. Para dois
servidores e dez routers, podem existir vinte agentes. É overhead a discutir
honestamente, sem chamar CONTROL ONLY a ausência de Python.

O estado lógico é identificado pelo par (servidor, stream). O servidor está
associado ao processo/canal e ao identificador do controlador; as tabelas nesse
processo são indexadas por stream. Os datagramas também distinguem controlador
(e portanto fonte) e stream. Terminar Server1 não termina os agentes de Server2.
Não foi acrescentada eleição, replicação ou migração automática de conteúdo.

17.3. Catálogo e seleção de vídeos

--video pode ser repetido com NOME=FICHEIRO. Cada entrada cria uma fonte de vídeo
independente, com um único leitor/relógio partilhado por todos os seus clientes.
O cliente escolhe --stream NOME; se o omitir, seleciona a primeira do catálogo.
O uso antigo de um único --video FICHEIRO continua a criar default.

O ficheiro fornecido pelo utilizador é videos/movie-2.Mjpeg, com essa grafia e
capitalização. Não existe prepare_sample.py nem geração de um clip alternativo.
Os exemplos utilizam movie.Mjpeg e movie-2.Mjpeg. Ambos foram descodificados
integralmente na validação local: 500 JPEGs válidos cada; os ficheiros têm hashes
diferentes. A autoria/proveniência do segundo vídeo deve ser descrita pela equipa.

Exemplos nos terminais CORE, na raiz do projeto, usando o Python da VM:

# Server1
python3 -m src.main --controller --id Server1 \
  --video video1=videos/movie.Mjpeg --video video2=videos/movie-2.Mjpeg

# Server2, em simultâneo
python3 -m src.main --controller --id Server2 \
  --video video1=videos/movie.Mjpeg --video video2=videos/movie-2.Mjpeg

# C1 e C2: multicast de Server1/video1, em cada nó respetivo
python3 -m src.main 10.0.4.20 --id C1 --stream video1 --watch
python3 -m src.main 10.0.4.20 --id C2 --stream video1 --watch

# C3: segunda stream de Server1
python3 -m src.main 10.0.4.20 --id C3 --stream video2 --watch

# C4, C5 e C6: duas streams de Server2, com C5/C6 a partilhar video2
python3 -m src.main 10.0.3.21 --id C4 --stream video1 --watch
python3 -m src.main 10.0.3.21 --id C5 --stream video2 --watch
python3 -m src.main 10.0.3.21 --id C6 --stream video2 --watch

Os comandos são executados em nós diferentes, não todos num único terminal.
Fechar a janela termina esse cliente. Sem --watch, existe receção sem janela e
interface de comandos; o mesmo processo pode subscrever mais de uma stream.
Não iniciar duas instâncias com o mesmo ID no mesmo servidor: o registo é por nó.

17.4. Vizinhos estáveis e tabelas por fluxo

As adjacências disponíveis mantêm ligações TCP full-duplex mesmo sem subscritores.
Uma ordem fixa dos nomes escolhe um iniciador por aresta e evita sockets duplicados.
As alternativas também têm ligações de vizinhança. Subscrever ou abandonar uma
stream não fecha estes sockets. Falhas, saídas/leases e fim do processo podem
retirar vizinhos efetivamente indisponíveis.

Separadamente, cada stream mantém subscritores, árvore BFS, versão, custo,
origem e destinos. A tabela local inclui:
  servidor, stream, custo, origem, pai, filhos, estado e versão.

O estado pode ser ACTIVE, INACTIVE ou UNREACHABLE. Sem subscritores, os filhos
de dados ficam vazios, o vídeo pausa e a tabela fica INACTIVE; os vizinhos e
as sondas continuam. A métrica mantém-se número de saltos overlay, com switches
transparentes. O OSPF continua a suportar a conectividade IP.

As versões são independentes por fluxo. Uma alteração de subscrição de video1
não altera a versão de video2 se a sua árvore não mudou. Um corte físico comum
pode legitimamente afetar as árvores de várias streams ou dos dois servidores.

17.5. Protocolo e vídeo

CATALOG acrescenta descoberta de servidor, streams e portas. REGISTER anuncia
as portas TCP e UDP efetivas. ROUTE_REQUEST/ROUTE_WITHDRAW transportam o nome
da stream. As respostas incluem todas as tabelas e planos UDP desse servidor.
MESSAGE e ROUTE_PING/PONG identificam a stream e são encaminhados só nessa árvore.

O vídeo muda de OTT1 para OTT2: acrescenta um token de stream de 16 bytes ao
prefixo privado. O cabeçalho total passa a 85 bytes, com até 1115 bytes de JPEG
por datagrama de 1200 bytes e até 90 fragmentos por frame de 99999 bytes.
Mantém cabeçalho RTP v2/payload privado 96; não passou a RFC 2435/RTSP completo.
É necessário reiniciar todos os processos antigos por incompatibilidade de formato.

Planos, caches de pacotes, reconstrução e logs distinguem as streams. Uma perda
numa stream não mistura fragmentos ou sequências com outra. A receção live,
fila gráfica de tamanho 1, TTL e ausência de retransmissões mantêm-se.
A janela mostra a stream selecionada; não foi criada uma interface multijanela
para várias streams do mesmo servidor no mesmo processo.

Os logs são separados por nó e servidor, por exemplo:
  logs/C1-Server1-video.log
  logs/C1-Server2-video.log
  /tmp/pycore.1/R3-Server1-ott.log
  /tmp/pycore.1/R3-Server2-ott.log
  /tmp/pycore.1/R3-Server1-video.log

FRAME_LOSS e VIDEO_START incluem o nome da stream. --loss-log continua disponível.

17.6. Comandos atualizados

No servidor:
  /streams
  /routes
  /routes video1
  /ping video1
  /ping video2
  /members
  /peers

No cliente sem janela:
  /subscribe video2
  /unsubscribe video1
  /routes
  /peers

No router, a tabela é acessível pelo modo interativo manual ou no estado interno;
os agentes automáticos são headless. /hello testa vizinhos e não depende da
ativação das streams. /ping continua a medir RTT apenas para diagnóstico.
Uma alteração de outra stream não deve produzir STALE num teste pendente.

17.7. Dependências e arranque gráfico

Não é obrigatório usar venv. Instalar uma vez no Linux da VM e reutilizar esse
Python em todos os namespaces. Em Ubuntu/Debian, os pacotes usados são
python3-tk, python3-pil e python3-pil.imagetk; requirements.txt mantém Pillow>=10.0.

O cliente CORE precisa do DISPLAY/XAUTHORITY do ambiente gráfico da VM. Nos
valores observados pelo utilizador:
  export DISPLAY=:0.0
  export XAUTHORITY=/home/core/.Xauthority
  python3 -m tkinter

Usar os valores reais da sessão e confirmar que o teste Tkinter abre uma janela.
Se necessário, passar --core-session /tmp/pycore.ID com o ID real aos servidores.

17.8. Verificação e trabalho ainda pendente

Resultado da suite local: 56 testes passaram.

Foram acrescentados testes de:
- Dois controladores simultâneos com dois fluxos por controlador nos mesmos hosts.
- Quatro fontes com emissão UDP concorrente, sem mistura de payloads entre fontes.
- Seleção de catálogo, recusa de stream desconhecida e portas/logs dos agentes.
- Ligações TCP mantidas sem subscritores, sem reconexão por mudança de fluxo.
- Saída de uma stream sem afetar a outra nem o outro servidor.
- PING por fluxo, sem invalidar o teste por alterações noutra stream.
- Corte e recuperação de um enlace, recalculando as árvores de ambas as streams
  para cada servidor, com relatórios de sondas simulados.

Também foram transmitidos localmente os dois vídeos reais por UDP através de
um router partilhado em cada overlay, com descodificação JPEG nos destinatários.
Isto não constitui um ensaio da VM CORE do utilizador.

O smoke test passou em Linux/WSL com namespaces CORE isolados: dois servidores,
duas streams por servidor e seis clientes iniciais, com vídeo e diagnóstico por
fluxo. Depois de desligar Server1, C9 ligou-se a Server2 e recebeu vídeo, provando
que os agentes de Server2 continuam ativos nos routers partilhados.
Pode repetir-se no host Linux da VM com sudo python3 tests/core_smoke.py.
Usa rotas IP estáticas e não mede a convergência OSPF nem valida a janela gráfica.
Não foi executado na VM CORE do utilizador nesta atualização.

Os passos de CORE e os cenários/evidências estão em topology/README.md. Permanecem
por realizar pela equipa a demonstração final na VM, a recolha de medidas/capturas
e a revisão do artigo final de até 12 páginas e do pacote de submissão. Não
inventar resultados para completar estas partes. O requisito de menor overhead
continua a merecer discussão: dois agentes por router físico são uma escolha de
isolamento, não uma redução do custo face ao antigo agente de uma só fonte.

FIM DA ATUALIZAÇÃO


18. Correção de âmbito da documentação e ambiente de testes

O CORE do projeto executa numa VM VirtualBox. Não realizar mais testes em WSL;
os ensaios locais anteriores não substituem a validação nessa VM.
A estratégia mantém-se: "Strategy 2: server-owned live graph and demand-driven
multicast tree". A extensão multistream aplica árvores independentes ao mesmo
grafo vivo mantido pelo servidor; não substitui esta decisão.
Foram restauradas as explicações anteriores dos READMEs, com alterações pontuais
para catálogo, portas, logs e exemplos de duas streams. Foram repostas mensagens
anteriores que tinham sofrido alterações de redação sem necessidade funcional.
A separação de agentes por servidor evita colisões de portas, mas aumenta o
número de processos nos routers; deve ser descrita como uma escolha de isolamento.


19. Overlay reduzido por omissão e modo de redundância completa

Esta decisão atualiza a seleção dos nós e a monitorização descritas anteriormente.
Mantém-se "Strategy 2: server-owned live graph and demand-driven multicast tree",
com BFS e a métrica de número de saltos overlay, por servidor e por stream.

--redundancy=minimal é o modo por omissão no servidor. O XML continua a fornecer
o inventário físico, mas o overlay usa apenas o servidor, clientes e relays de
acesso aos locais dos clientes. Não é necessário definir um ficheiro JSON.
Um relay só é iniciado ao registar um cliente do seu local. C1 e C2 ativam R3;
R4, R10 e outros routers de trânsito não executam a aplicação nesse overlay.
O servidor envia uma cópia por ramo e R3 replica para C1/C2. Assim, Server1-R3-C1
tem dois saltos overlay, mesmo que existam vários routers físicos no percurso IP.

As ligações candidatas são servidor-relays, um anel entre os relays selecionados
e as ligações aos clientes dos respetivos locais. O anel oferece alternativas
entre locais já ativos; não provoca o arranque de relays sem clientes. Os relays
já iniciados mantêm-se depois de os clientes saírem, até terminar o servidor,
preservando as ligações TCP independentemente das subscrições de vídeo.

As sondas minimal verificam alcançabilidade IP, sem -I nem TTL limitado a 1.
O OSPF continua responsável pelo percurso físico de cada ligação virtual. Um
corte físico com alternativa pode alterar apenas a rota IP, sem mudar os saltos
overlay nem a versão da árvore. O controlador recalcula quando uma ligação
virtual fica indisponível. Relatórios de ambos os extremos e leases continuam
obrigatórios. Se não existir alternativa entre nós ativos, o destino é UNREACHABLE.
Falhar o único relay de acesso de um local não é resolvido por outro relay.

O UDP minimal é ligado ao IP anunciado de cada nó para evitar que o kernel
escolha uma origem diferente em cada interface. Nos relays escolhe-se a LAN de
acesso dos clientes, evitando usar como identidade uma interface de backbone.
/members identifica routers excluídos como UNDERLAY ONLY; os que têm agente
continuam CONTROL ONLY ou OVERLAY ROUTER conforme participem numa árvore ativa.

--redundancy=full preserva a implementação anterior: agentes em todos os routers,
grafo de adjacências físicas e sondas ping -I INTERFACE -t 1. O recálculo reage às
falhas dessas adjacências, mesmo quando o OSPF tem um percurso alternativo.
A opção aplica-se ao servidor; os clientes descobrem a configuração pelo bootstrap.
Cada servidor pode escolher o seu modo. As portas por servidor e o isolamento
das streams mantêm-se. É necessário terminar os processos da execução anterior
antes de mudar de modo, para não conservar agentes antigos.

Comandos de comparação e exemplos de clientes estão no README.md. Os ensaios
CORE de vídeo, cortes e recuperação devem ser realizados na VM VirtualBox.
Não foram executados novos ensaios WSL/CORE para validar esta alteração.
Na máquina Windows passaram os 61 testes da suite, incluindo seleção minimal,
arranque full, sondas virtuais, alternativa overlay e isolamento multistream.
Passou também a verificação adicional da CLI para ligar o UDP ao endereço
anunciado no modo minimal e conservar 0.0.0.0 em full. O inventário e as ligações
físicas produzidos por full foram comparados com a versão anterior e são iguais.
