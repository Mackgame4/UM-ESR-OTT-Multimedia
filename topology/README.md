# Validação no CORE — dois servidores e várias streams

O README contém os comandos completos. Este guia descreve os ensaios e as
provas a guardar para o relatório. Executar na VM Linux, na topologia fornecida.

## Preparação

1. Atualizar o projeto e copiar ambos os ficheiros `videos/movie.Mjpeg` e
   `videos/movie-2.Mjpeg`, preservando a capitalização dos nomes.
2. Instalar uma vez as dependências no Python da VM. Para a janela são necessários
   Tkinter, Pillow e acesso ao display; não é obrigatório usar uma venv.
3. Reiniciar a sessão CORE para retirar processos da versão anterior.
4. Abrir `topology.xml`, iniciar a emulação e verificar conectividade IP de C1
   para Server1 (10.0.4.20) e Server2 (10.0.3.21).
5. Nos clientes gráficos, copiar DISPLAY/XAUTHORITY do ambiente gráfico da VM e
   confirmar que `python3 -m tkinter` abre uma janela. No ambiente observado:

   ```sh
   export DISPLAY=:0.0
   export XAUTHORITY=/home/core/.Xauthority
   ```

6. Se a deteção da sessão for ambígua, usar o diretório real com `--core-session`.
   `ps -eo args | grep '[v]noded'` mostra os canais dos namespaces ativos.

## Arranque simultâneo de quatro fluxos

Na raiz do projeto, no terminal CORE de cada servidor:

```sh
# Server1
python3 -m src.main --controller --id Server1 \
  --video video1=videos/movie.Mjpeg --video video2=videos/movie-2.Mjpeg
# Server2, simultaneamente
python3 -m src.main --controller --id Server2 \
  --video video1=videos/movie.Mjpeg --video video2=videos/movie-2.Mjpeg
```

Em cada nó cliente indicado, abrir uma janela:

```sh
# C1 e C2 recebem Server1/video1; prefixo partilhado e bifurcação em R3
python3 -m src.main 10.0.4.20 --id C1 --stream video1 --watch
python3 -m src.main 10.0.4.20 --id C2 --stream video1 --watch
# C3 recebe a segunda stream de Server1
python3 -m src.main 10.0.4.20 --id C3 --stream video2 --watch
# C4 recebe a primeira stream de Server2
python3 -m src.main 10.0.3.21 --id C4 --stream video1 --watch
# C5 e C6 recebem Server2/video2, com bifurcação no seu ramo comum
python3 -m src.main 10.0.3.21 --id C5 --stream video2 --watch
python3 -m src.main 10.0.3.21 --id C6 --stream video2 --watch
```

Os comandos da mesma caixa são executados nos respetivos nós, não todos num
terminal. Sem `--watch`, é possível testar sem display e usar comandos interativos.
O cliente consulta o catálogo e aprende as portas antes de abrir os sockets.

Confirmar em ambos os servidores:

```text
/streams
/members
/routes
/ping video1
/ping video2
```

Guardar saídas com ID da stream e versão. Os quatro fluxos devem coexistir.
Server1 usa TCP/UDP 5000/6000; Server2 usa 5010/6010 nos routers. Cada um mantém
bootstrap TCP 5001 no seu próprio IP. Os agentes dos routers são separados por
servidor e multiplexam as streams desse servidor no mesmo processo.

## Persistência dos vizinhos e isolamento das subscrições

1. Iniciar apenas os dois servidores e esperar pelo registo dos agentes.
2. Confirmar que os agentes CONTROL ONLY já estabelecem ligações TCP entre
   vizinhos disponíveis, mesmo sem pedidos de vídeo.
3. Para inspecionar um agente headless, consultar os logs de HELLO na sessão,
   por exemplo `R3-Server1-ott.log` e `R3-Server2-ott.log`, ou as ligações TCP com
   ferramentas do sistema no terminal do router.
4. Iniciar clientes sem janela, subscrever duas streams no mesmo processo:

   ```sh
   python3 -m src.main 10.0.4.20 --id C1 --stream video1
   ```

   Dentro da aplicação:

   ```text
   /subscribe video2
   /unsubscribe video1
   /routes
   /peers
   ```

5. Confirmar que o ramo de video1 é retirado para C1, mas video2 mantém a sua
   rota/versão se a rede não mudou. Os vizinhos continuam ligados.
6. Retirar a última subscrição: a tabela local fica INACTIVE, os destinos UDP
   ficam vazios, e os sockets TCP de controlo mantêm-se ativos.
7. Executar `/subscribe video1` e confirmar que os dados retomam.
8. Confirmar que estas operações em Server1 não modificam as subscrições ou
   terminam processos de Server2.

Só deve existir um cliente com um dado ID por servidor. Receber mais streams
no mesmo nó faz-se por subscrições desse processo; clientes de servidores
DIFERENTES podem coexistir no mesmo nó graças às portas distintas.

## Cortes, recuperação e perdas

1. Consultar `/routes video1` no servidor e escolher uma ligação router-router
   usada que tenha alternativa física. Evitar cortar a única ligação de acesso
   do cliente se o objetivo for demonstrar recuperação com conectividade.
2. Desativar a ligação em execução no CORE, sem editar o XML inicial.
3. Guardar os instantes, relatórios, versões e novos caminhos de cada stream.
4. Esperar pela sondagem, convergência IP e recolha dos planos. O intervalo
   configurado é 2 s mais o tempo das operações, não uma garantia de 2 s.
5. Repetir `/ping video1` e `/ping video2`, confirmar percursos e vídeo atualizado.
6. Restaurar a ligação e verificar que caminhos mais curtos voltam a ser considerados.

Um corte físico pode afetar ambos os servidores e várias streams que usavam
esse enlace; independência de subscrição não significa independência física.
O OSPF continua necessário ao plano de controlo. As sondas presas à interface,
com TTL IP 1, impedem que uma rota IP alternativa mascare a adjacência cortada.

Para perdas, aplicar perda/atraso num ramo exclusivo de um cliente. Verificar
que outros ramos continuam e que o cliente passa aos frames completos seguintes.
As sondas também podem ser afetadas pela perda: registar as mudanças de árvore
para distinguir esse efeito dos descartes apenas no transporte UDP.

Logs dos clientes: `logs/C1-Server1-video.log`, etc., ou o caminho `--loss-log`.
VIDEO_START identifica o início de receção por stream; FRAME_LOSS inclui a stream,
intervalos de frames e motivo. Durante a convergência, frames da versão anterior
são descartados. Não há retransmissões nem reprodução do intervalo perdido.

## Cenários e evidências do relatório

Guardar evidência dos três cenários sugeridos pelo enunciado:
- Quatro nós overlay: servidor, relay e dois clientes, demonstrando bifurcação.
- Seis nós: servidor, três intermediários e dois clientes, com caminho alternativo.
- Topologia complexa: os dois servidores, duas streams por servidor e múltiplos clientes.

Para os cenários pequenos, preparar um XML reduzido ou instanciar o conjunto
correspondente; não chamar ao cenário complexo um teste dos pequenos por omissão.
Como o lançamento usa vcmd, o XML e os namespaces têm de corresponder.

Capturar: configuração, caminhos, /ping por stream, logs de perdas, capturas UDP
no ramo comum/saídas e tempos efetivamente medidos. Medir overhead dos processos
por servidor se for discutida a eficiência. Não inventar métricas nem tratar a
suite local como benchmark de CORE. O relatório final é um artigo de até 12 páginas.

## Teste automatizado no host da VM

Fora dos terminais CORE, na raiz do projeto:

```sh
sudo python3 tests/core_smoke.py
```

O script exige os dois vídeos. Cria namespaces isolados com todas as ligações
do XML, configura rotas IP estáticas, arranca Server1/Server2 com duas streams
cada e seis clientes, e verifica receção UDP, multicast, uplink e PING por fluxo.
Depois desliga Server1 e liga C9 a Server2, verificando a independência das fontes.
Os recursos criados são removidos e os logs ficam no diretório indicado.
Não altera uma sessão existente e não testa cortes reais nem convergência OSPF.

Os testes locais são executados com:

```sh
python3 -m unittest discover -s tests -v
```

Passaram 56 testes locais e o teste de namespaces CORE em Linux/WSL, incluindo
a entrada de C9 após desligar Server1. Incluem TCP/UDP reais locais e cortes com
sondas simuladas. A execução final
na VM e a recolha de resultados para o relatório ainda têm de ser feitas pela equipa.
