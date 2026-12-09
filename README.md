# esr-ott — vídeo multicast no CORE

Projeto ESR TP2: servidores de vídeo que também são bootstrappers/controladores,
rotas dinâmicas por stream e multicast aplicacional UDP. O controlo usa TCP.

## Estado atual

- Server1 e Server2 podem executar simultaneamente nos mesmos routers físicos.
- Cada servidor pode publicar várias streams, com `--video NOME=FICHEIRO` repetido.
- O cliente escolhe o servidor pelo IP e a stream com `--stream NOME`.
- As subscrições, versões, tabelas, diagnóstico e reconstrução são independentes
  por `(servidor, stream)`.
- As ligações TCP aos vizinhos persistem mesmo sem clientes a receber vídeo.
  A árvore de dados de cada stream é ativada apenas pelos pedidos dos clientes.
- Uma única fonte/leitor por stream; uma cópia por ramo e replicação nos filhos.
- Frames perdidos são descartados e registados em ficheiro, sem retransmissão.

A implementação usa a biblioteca standard no servidor, routers e clientes sem
janela. A janela requer Pillow e Tkinter. A VM precisa de `ping` e `vcmd`.

## Preparar a VM

Instalar uma vez no Linux que executa o CORE. Os nós partilham o filesystem e
podem usar o mesmo Python; uma venv é opcional. Em Ubuntu/Debian:

```sh
sudo apt update
sudo apt install python3-tk python3-pil python3-pil.imagetk
```

Ou instalar Pillow no ambiente Python escolhido com
`python3 -m pip install -r requirements.txt`, respeitando as regras desse ambiente.
Não é necessário repetir a instalação em cada terminal CORE.

Os dois ficheiros de teste são:

```text
videos/movie.Mjpeg
videos/movie-2.Mjpeg
```

Usar estes nomes exatos, incluindo maiúsculas/minúsculas no Linux. São ficheiros
MJPEG do formato do livro: cinco bytes ASCII com o tamanho, seguidos de um JPEG.
O segundo vídeo foi disponibilizado pelo utilizador. Não existe script de geração.

Abrir `topology/topology.xml` no CORE, iniciar a sessão e esperar pela convergência
IP. Confirmar em C1 que `ping -c 3 10.0.4.20` e `ping -c 3 10.0.3.21` funcionam.
Executar os comandos seguintes na raiz do projeto, no terminal do nó indicado.

## Dois servidores, duas streams por servidor

Em **Server1**:

```sh
python3 -m src.main --controller --id Server1 \
  --video video1=videos/movie.Mjpeg \
  --video video2=videos/movie-2.Mjpeg
```

Em **Server2**, simultaneamente:

```sh
python3 -m src.main --controller --id Server2 \
  --video video1=videos/movie.Mjpeg \
  --video video2=videos/movie-2.Mjpeg
```

Existem quatro fluxos lógicos distintos: Server1/video1, Server1/video2,
Server2/video1 e Server2/video2. Cada servidor disponibiliza os dois vídeos.
Cada fonte mantém o seu relógio e sequência, partilhados pelos seus subscritores.

### Escolher vídeo no cliente

Em **C1**, para Server1/video1:

```sh
python3 -m src.main 10.0.4.20 --id C1 --stream video1 --watch
```

Em **C2**, para a mesma emissão e demonstrar multicast:

```sh
python3 -m src.main 10.0.4.20 --id C2 --stream video1 --watch
```

Em **C3**, para Server1/video2:

```sh
python3 -m src.main 10.0.4.20 --id C3 --stream video2 --watch
```

Para demonstrar também as duas streams de Server2, nos respetivos nós:

```sh
# C4: Server2/video1
python3 -m src.main 10.0.3.21 --id C4 --stream video1 --watch
# C5: Server2/video2
python3 -m src.main 10.0.3.21 --id C5 --stream video2 --watch
# C6: mesma emissão que C5, demonstrando a bifurcação multicast
python3 -m src.main 10.0.3.21 --id C6 --stream video2 --watch
```

Sem `--stream`, é escolhida a primeira stream do catálogo. O formato antigo
`--video videos/movie.Mjpeg` continua a criar uma stream chamada `default`.
Omitir `--watch` permite testar sem janela e mantém os comandos no terminal.
Fechar uma janela termina esse cliente e envia LEAVE.

### DISPLAY nos clientes CORE

Num terminal normal do ambiente gráfico da VM, consultar:

```sh
echo "$DISPLAY"
echo "${XAUTHORITY:-$HOME/.Xauthority}"
```

Exportar esses valores nos terminais C1/C2/etc. antes de executar `--watch`.
Exemplo com os valores observados na VM do projeto:

```sh
export DISPLAY=:0.0
export XAUTHORITY=/home/core/.Xauthority
python3 -m tkinter
```

O teste Tkinter deve abrir uma janela. Fechá-la e iniciar o cliente. Se a sessão
usar outros valores, copiá-los do terminal gráfico; não assumir sempre `:0.0`.
Os servidores e routers não precisam de display.

## Isolamento dos servidores e portas

| Canal | Server1 | Server2 |
|---|---:|---:|
| Bootstrap TCP, no IP de cada servidor | 5001 | 5001 |
| Vizinhos TCP, por nó | 5000 | 5010 |
| Vídeo UDP, por nó | 6000 | 6010 |

As portas são calculadas pela ordem dos nomes dos servidores no inventário,
com incremento de 10. O cliente consulta CATALOG antes de abrir os sockets e
recebe automaticamente as portas e os nomes das streams. Basta indicar o IP
inicial e a stream; não é necessário saber previamente a porta dos routers.

O servidor inicia um agente por `(router, servidor)`, que trata todas as streams
desse servidor. R3 pode, por exemplo, ter um agente em 5000/6000 para Server1 e
outro em 5010/6010 para Server2. São processos isolados, sem sobrescrita de tabelas
ou colisão de portas. Não existe um processo adicional por stream ou por cliente.
Esta escolha aumenta o número de processos face a um agente multi-controlador,
mas simplifica o isolamento e o ciclo de vida de cada overlay.

`--port` e `--udp-port` permitem substituir as portas locais. Se forem usadas
substituições manuais nos servidores, escolher canais distintos nos routers.
Os clientes anunciam as suas portas efetivas no registo. É possível abrir dois
clientes de servidores diferentes no mesmo nó físico, pois os canais diferem;
para receber várias streams do mesmo servidor no mesmo nó, usar as subscrições
do mesmo processo sem janela. Não executar duas instâncias com o mesmo ID no
mesmo servidor: o registo identifica um nó, não uma janela.

## Sessão CORE e agentes

O projeto precisa de estar acessível no filesystem partilhado dos nós. O servidor
usa `vcmd` para iniciar a aplicação nos routers existentes; não cria routers físicos.
Se a deteção automática for ambígua, indicar a sessão ativa em ambos os servidores:

```sh
python3 -m src.main --controller --id Server1 --core-session /tmp/pycore.1 \
  --video video1=videos/movie.Mjpeg --video video2=videos/movie-2.Mjpeg
```

Substituir `.1` pelo ID real. Consultar `ls -d /tmp/pycore.*` e os comandos ativos
com `ps -eo args | grep '[v]noded'`. A emulação tem de estar em execução.
Após atualizar o código, reiniciar a sessão para remover agentes antigos.

Os logs dos agentes são separados por fonte, por exemplo:

```text
/tmp/pycore.1/R3-Server1-ott.log
/tmp/pycore.1/R3-Server2-ott.log
/tmp/pycore.1/R3-Server1-video.log
/tmp/pycore.1/R3-Server2-video.log
```

Terminar Server1 fecha os agentes que esse servidor iniciou; não deve terminar
os processos de Server2. Cada servidor é bootstrapper da sua rede; não existe
eleição, replicação entre controladores ou transferência automática de conteúdo.

## Vizinhos e rotas dinâmicas

O XML é o inventário inicial de candidatos e interfaces. Cada nó sonda vizinhos
com `ping -I INTERFACE -t 1`, impedindo que um caminho IP alternativo esconda
uma adjacência cortada. Uma ligação é utilizável se ambos os extremos a reportarem
operacional e tiverem registo válido. As renovações ocorrem a cada cerca de 2 s,
mais tempo de sondas/ligações; a lease é de 15 s.

As adjacências disponíveis dão origem a ligações TCP persistentes, incluindo
alternativas. Uma ordem fixa dos nomes escolhe um iniciador por ligação full-duplex.
Essas ligações mantêm-se quando os clientes fazem unsubscribe. Só um corte,
expiração/saída de nó ou encerramento do processo retira vizinhos disponíveis.

Separadamente, cada stream tem uma árvore BFS por pedido do cliente. A métrica
é número de saltos overlay, com custo 1 entre dispositivos e switches transparentes.
Os clientes não servem de trânsito. A tabela de cada nó inclui servidor, stream,
custo, origem, pai/filhos de dados, estado e versão. Sem subscritores, fica INACTIVE
e não transporta vídeo; os vizinhos e a monitorização permanecem ativos.

As versões são independentes por stream. Subscrever video2 não deve invalidar
o teste ou a emissão de video1. Um corte num ramo usado por ambas pode alterar
ambas. O OSPF continua necessário para a conectividade IP do plano de controlo;
o controlador não configura rotas IP. Ligações totalmente novas que não constem
do XML ainda exigem atualizar o inventário.

## Comandos na aplicação

```text
/streams                 Ver catálogo
/routes                  Servidor: rotas de todas as streams; nó: tabela local
/routes video2           Servidor: caminhos apenas de video2
/ping video1             Servidor: testar os clientes de video1
/ping video2             Servidor: testar os clientes de video2
/subscribe video2        Cliente sem janela: acrescentar subscrição
/unsubscribe video1      Cliente sem janela: retirar apenas essa stream
/members                 Servidor: agentes CONTROL ONLY, OVERLAY ROUTER ou OFFLINE
/peers                   Vizinhos TCP persistentes, incluindo ramos sem dados
/hello                   HELLO para vizinhos diretos
/quit                    LEAVE e encerramento
```

Sem argumento, `/ping` usa a stream selecionada e `/subscribe`/`/unsubscribe`
usam a seleção inicial do cliente. Os comandos são introduzidos dentro da aplicação,
não na shell. No modo gráfico, fechar a janela termina o cliente; a janela não
inclui um painel de comandos de terminal.

Texto no servidor desce pela stream selecionada; texto no cliente sobe apenas
para esse servidor, sem eco nem envio aos outros clientes. `/hello` continua
independente das subscrições e testa todos os vizinhos diretos.

## Diagnóstico e vídeo live

`/ping STREAM` envia ROUTE_PING pela árvore dessa stream, acumula `path` em cada
router e recebe ROUTE_PONG pelo percurso inverso com `return_path`. O resultado
inclui RTT medido no servidor, ID e versão. O timeout é de 3 s. Estados: OK,
TIMEOUT, UNREACHABLE, STALE, PATH_MISMATCH e CANCELLED. O RTT não altera a métrica BFS.
Os logs identificam o teste; o resultado identifica também a stream.

O vídeo adapta o exemplo docente VideoStream/RtpPacket/Servidor/ClienteGUI:
- Uma leitura/relógio por stream; 20 FPS e repetição por omissão (`--fps`, `--no-loop`).
- Sem filhos ativos, a fonte pausa; novos clientes acompanham a emissão atual.
- Cabeçalho RTP v2 com payload privado 96 e marca OTT2, não RFC 2435/RTSP completo.
- Metadados incluem controlador, sessão, stream, versão, frame, fragmentos e TTL.
- Datagramas até 1200 bytes: cabeçalhos 85 bytes e até 1115 bytes de JPEG.
- Frame de até 99999 bytes, até 90 fragmentos, ID de frame de 64 bits e sequência
  RTP de 16 bits. Cada stream tem reconstrução e estado de perdas separados.
- Um novo frame substitui imediatamente o anterior incompleto; prazo de limpeza
  de 100 ms. Não há NACK, retransmissão ou recuperação do trecho perdido.
- A janela usa uma fila de tamanho 1 e descodifica em memória na thread principal.

As perdas só são escritas em ficheiro. Exemplos de caminhos dos clientes:
`logs/C1-Server1-video.log` e `logs/C1-Server2-video.log`, alteráveis com `--loss-log`.
As entradas incluem a stream:

```text
VIDEO_START stream=video1 frame=1 bytes=6014
FRAME_LOSS stream=video2 reason=newer_frame frames=14..14 fragments=5/6
FRAME_LOSS stream=video1 reason=sequence_gap frames=18..20 fragments=0/0
```

Gaps totalmente invisíveis são conhecidos quando chega uma sequência posterior.
O primeiro frame ao entrar numa emissão define a referência, sem contar o passado
como perda. Descartes por mudança de rota, receção e apresentação são distinguíveis
nos logs; não confundir o contador agregado com perda pura da rede.

## Testes e entrega

```sh
python3 -m unittest discover -s tests -v
# No host Linux da VM, fora dos terminais CORE:
sudo python3 tests/core_smoke.py
```

A suite local inclui dois servidores, duas fontes de vídeo por servidor em
simultâneo nos mesmos hosts locais, isolamento de streams, sockets de vizinhos
mantidos sem subscritores, saída de uma stream sem afetar outra e diagnóstico
independente por fluxo. Os testes de cortes usam sondas simuladas e sockets reais.
Resultado da execução local: 56 testes passaram.

O smoke test cria namespaces CORE isolados, arranca os dois servidores e seis
clientes iniciais, usa os dois vídeos e verifica receção UDP e PING por stream.
Depois de desligar Server1, liga C9 a Server2 e verifica que continua a transmitir.
Este teste passou num ambiente Linux/WSL isolado com namespaces CORE. Usa rotas
IP estáticas e não mede a convergência OSPF. Requer os dois ficheiros de vídeo.
O procedimento para cortes reais, evidências e cenários está em `topology/README.md`.

A validação final na VM, a recolha de capturas/medições e o relatório de até 12
páginas continuam a precisar de execução/revisão pela equipa. Não tratar os
resultados locais como medições do CORE. A rede é considerada de confiança,
sem autenticação ou cifragem, sem FEC, adaptação de bitrate ou instalação atómica
entre nós; pode haver perdas durante a convergência.

O modo manual sem controlo dinâmico:

```sh
python3 -m src.main --id A
python3 -m src.main --id B --port 5002 --peer 127.0.0.1:5000
```
