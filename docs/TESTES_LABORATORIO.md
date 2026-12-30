# Roteiro de testes no laboratório — Microscope-Move-Pro

O que precisa de hardware para ser validado: Corvus, câmera e calibração. Os
testes automatizados (`python -m pytest tests`) usam uma Corvus e uma câmera
simuladas. Eles só verificam a lógica do programa, não os aparelhos.

Para cada item, preencha a data, o resultado (**OK** / **Falhou** / **N/A**) e as
observações. Uma falha não precisa ser resolvida na hora: anote o que aconteceu
e, se houver, o conteúdo de `errors.log`. As tabelas são a base da seção de
validação do relatório técnico.

## Resumo

| Item | Assunto | Data | Resultado |
|---|---|---|---|
| L0 | Registro do ambiente | 30/12/2026 | Em andamento |
| L1 | Conexão e configuração | 30/12/2026 | Em andamento |
| L2 | Homing | | Pendente: a correção do homing fica para outra etapa (30/12/2026) |
| L3 | Movimentos | 30/12/2026 | Em andamento |
| L4 | Jog contínuo | 30/12/2026 | Em andamento |
| L5 | Parada de emergência | 30/12/2026 | Em andamento |
| L6 | Calibração µm/pixel | 30/12/2026 | Em andamento |
| L7 | Câmera e imagem | | Pendente |
| L8 | Regressão da interface | | Pendente |

## L0 — Registro do ambiente

| Dado | Valor |
|---|---|
| Data / operador | 30/12/2026 (sondagem da câmera) / Eduardo Sell Gonçalves |
| Commit do programa (`git rev-parse --short HEAD`) | 6dc8e5e (branch probe-camera), com `scripts/probe_camera.py` modificado |
| Windows (versão) | |
| Python (`python --version`) | 3.12.16 (Anaconda, ambiente `microscope`); OpenCV 5.1.0 |
| Pacotes (`pip freeze > requirements-tested.txt`) | arquivo gerado? |
| Firmware da Corvus (comando `version`) | 4.58 (resposta `' 4.58'`) |
| Modelo da Corvus (comando `identify`) | `Corvus Eco 1 458 1 200` |
| Porta COM | COM5: "USB Serial Port", FTDI, VID:PID 0403:6001, nº de série 5 (única porta serial do PC) |
| Câmera (modelo, resolução capturada) | The Imaging Source DFK 23U445, nº de série 8410454; 1280×960. No Windows: **índice 1** no OpenCV (o 0 é a webcam HD Pro Webcam C920) |
| Driver da câmera (Gerenciador de Dispositivos: fornecedor e versão) | |
| Objetivas disponíveis | |
| Padrão de calibração (régua micrométrica: divisão em µm) | |

Para conferir a porta e ler o firmware e o modelo sem abrir a interface:
`python scripts/probe_corvus.py` (porta do `config.ini`) ou
`python scripts/probe_corvus.py --port COM5 --out corvus_probe.txt`. Ela lista
as portas seriais, manda só `version` e `identify` e não trava se nada responder.

Depois que a sondagem der certo, o comando abaixo lê também o estado de
calibração (troque `COM5` pela porta). Ele usa o `pystages` direto, sem
timeout: se a Corvus não responder, fica parado para sempre (Ctrl-C para sair).

```
python -c "import pystages; c = pystages.Corvus('COM5'); print('version', c.send_receive('version')); print('identify', c.send_receive('identify')); print('getcaldone', [c.send_receive(f'{a} getcaldone') for a in (1, 2, 3)]); c.serial.close()"
```

`getcaldone` exige firmware 4.42 ou mais novo. O programa usa esse comando para
saber se o homing já foi feito.

### Sondagem da câmera no Windows (30/12/2026)

`scripts/probe_camera.py --index 1`, OpenCV 5.1.0. A sondagem não altera
exposição, ganho nem balanço de branco.

| | auto (= MSMF, o que o programa usa) | DSHOW |
|---|---|---|
| Tamanho padrão entregue | 1280×960 | 1280×960 |
| Outros tamanhos pedidos (14) | Nenhum aceito; vem sempre 1280×960 | Nenhum aceito; vem sempre 1280×960 |
| FPS medido | ~16,3 (nominal 15) | ~16,3 |
| Brilho médio | 126 de 255 | 126 de 255 |
| Exposição lida | −4 (valor padrão, não o atual) | −3 |
| Ganho lido | 174 (valor padrão, não o atual) | 174 |
| Balanço de branco lido | não disponível | 6500, automático |

- A captura já abre em 1280 px de largura, a largura de referência da
  calibração (L6). Não é preciso forçar a resolução.
- Pelo MSMF, o OpenCV 5.1.0 devolve o valor **padrão** do controle, não o atual
  (`readComplexProperty` em `cap_msmf.cpp`). Pelo DSHOW ele lê o valor atual.
- Cor: a conferir nas imagens de `probe_frames`.

### Corvus no Windows (30/12/2026)

Com a câmera funcionando, ao conectar a Corvus o programa abria com a janela
branca e "Não está respondendo".

- Causa no programa: o `pystages` abre a porta sem timeout e espera a resposta
  de `-1 getunit` para sempre. Isso acontecia antes do Qt desenhar a janela.
  Corrigido: cada pergunta espera no máximo 3 s (`replyTimeout`), a janela é
  desenhada antes da conexão e, sem resposta, aparece o aviso de L1.
- Sondagem depois do travamento (`scripts/probe_corvus.py`, commit ac07549,
  Python 3.15.0, pyserial 3.5): a Corvus responde em COM5 a 57600 baud,
  `version` e `identify` em 0,01 a 0,02 s. Porta e velocidade estão certas.
  O firmware 4.58 tem `getcaldone` (exige 4.42).
  Relatório: [sondagens/2026-12-30_corvus_probe.txt](sondagens/2026-12-30_corvus_probe.txt).
- Em seguida o programa (commit ac07549) abriu e conectou: "Corvus: COM5" e
  LEDs verdes, ou seja, a Corvus respondeu a `-1 getunit` e informou os três
  eixos com homing feito. O travamento não se repetiu; a causa da falta de
  resposta naquela vez não foi identificada.

## L1 — Conexão e configuração

| # | Passo | Esperado | Resultado / observações |
|---|---|---|---|
| 1.1 | Primeira execução sem `config.ini` | Arquivo criado com os valores padrão | |
| 1.2 | Porta correta no `config.ini` | Barra de status "Corvus: COMx"; LEDs verdes (ou amarelos, pedindo homing) | OK em 30/12/2026: "Corvus: COM5", LEDs verdes (commit ac07549) |
| 1.3 | Porta errada no `config.ini` | Aviso "Corvus not connected" com a porta e o erro; LEDs vermelhos; o programa continua aberto | |
| 1.4 | Corvus desligada ou cabo solto ao abrir | Mesmo aviso de 1.3 | |
| 1.5 | A porta abre mas a Corvus não responde (Corvus desligada com o USB ligado, ou outro aparelho na porta) | Janela desenhada, "Corvus: connecting (COMx)..." na barra de status por até ~3 s, depois aviso "Corvus not connected" com "COMx opened, but nothing on it answered"; LEDs vermelhos; o programa continua aberto | |
| 1.6 | Fechar o programa e abrir de novo | Conecta de novo (a porta foi liberada) | |

## L2 — Homing

**Antes:** afaste a objetiva de tudo. O homing leva os três eixos, inclusive o Z,
**aos dois fins de curso** (`cal` e depois `rm`).

**Atenção: nesta versão, o programa não consegue parar o homing.** Pelo
manual (Venus-1, `cal` e `rm`), a Corvus não atende nenhum comando enquanto
faz `cal` e `rm`. O programa fica esperando a resposta e a janela não
responde durante o homing. O botão vermelho e o Esc não funcionam, embora o
diálogo diga que funcionam. Além disso, o Ctrl-C só interromperia o comando
em execução: o `rm`, que já está na fila, começaria logo depois. Para parar o
homing, desligue a Corvus.

**A correção fica para outra etapa do projeto (decisão de 30/12/2026).** Até
lá, o diálogo de homing e o guia do programa avisam que ele não pode ser
parado pelo programa. Não desligue a Corvus durante os outros testes: ela perde
o homing ao ser desligada, e sem homing os controles ficam desabilitados.

| # | Passo | Esperado | Resultado / observações |
|---|---|---|---|
| 2.1 | Ligar a Corvus sem homing e abrir o programa | Diálogo de homing com OK/Cancelar | |
| 2.2 | Cancelar | Nada se move; LEDs amarelos; botões de movimento sem efeito | |
| 2.3 | File → Home stage → OK | Os eixos vão aos fins de curso; anote o sentido de cada eixo e a duração | |
| 2.4 | Fim do homing | LEDs verdes; posições na interface (anote X, Y e Z: se o `rm` termina no fim do curso, esse é o curso de cada eixo) | |
| 2.5 | O texto do diálogo descreve o que aconteceu? | Sim. Se não, anote o que corrigir | |
| 2.6 | O homing cabe em `homingTimeout` (300 s)? | Sim; anote o tempo real | |

**Ajustes a partir do L2:**
- `homingTimeout`, em `src/hardware/CorvusStage.py`.
- O curso de cada eixo vem da Corvus (`getlimit`) depois do homing. Confira
  se os valores que o programa mostra na barra de status (e na dica de
  "Corvus: COMx") batem com o curso real de cada eixo.

## L3 — Movimentos

| # | Passo | Esperado | Resultado / observações |
|---|---|---|---|
| 3.1 | Setas X/Y/Z com passo de 0,1 mm, nos dois sentidos | Cada eixo anda 0,1 mm (leitura na interface); anote o sentido do movimento **na imagem**; Z Up sobe e Z Down desce | 30/12/2026: anda com as setas; distância e sentido na imagem a anotar. Z estava invertido (Z Up descia, Z Down subia): +Z da Corvus desce. Corrigido com `zUpSign = -1` (commit 58bd714): **OK**, Z Up sobe e Z Down desce. Sentido de X e Y na imagem: a anotar |
| 3.2 | Clicar duas vezes rápido na mesma seta | O segundo clique é ignorado ("Stage is still moving") | |
| 3.3 | Digitar uma posição em X e dar Enter | Vai à posição; Y e Z não mudam | 30/12/2026: vai à posição digitada |
| 3.4 | Go To numa posição salva (diferente nos 3 eixos) | **Os três eixos** chegam ao alvo (pela leitura do código e do manual, na versão anterior cada comando desfazia o anterior; não foi visto no hardware) | |
| 3.5 | Duplo clique num detalhe fora do centro | O detalhe vai para o centro da imagem; anote o erro em px | |
| 3.6 | Duplo clique com Flip H/V ligados | Anotar o comportamento (limitação conhecida: o duplo clique supõe imagem sem espelhamento) | |
| 3.7 | Pedir posição acima do limite e abaixo de 0 | O movimento para no limite do eixo (o curso lido da Corvus) | 30/12/2026, commit ac07549 (limite fixo de 25 mm nos três eixos): ia de 0 a 25, mas em 25 o eixo ainda estava antes do meio do curso. Com o curso lido da Corvus (commit 58bd714): **OK**, para no limite |
| 3.8 | Mexer o joystick da Corvus e depois digitar só o Z | X e Y ficam onde o joystick deixou | |
| 3.9 | Abrir o programa com a Corvus já com homing | Barra de status: "Stage travel from the controller (mm): X 0 to …, Y …, Z …"; os valores batem com o curso real; as caixas de posição vão até eles | **OK** em 30/12/2026 (commit 58bd714) |

## L4 — Jog contínuo

| # | Passo | Esperado | Resultado / observações |
|---|---|---|---|
| 4.1 | Arrastar com o botão direito: perto e longe do centro | Mais longe = mais rápido; para ao soltar | |
| 4.2 | Velocity Multiplier no mínimo e no máximo | A velocidade muda | |
| 4.3 | Slider do Z para cima e para baixo; soltar | Slider para cima sobe o Z, para baixo desce; para ao soltar (antes, mexer o slider fechava o programa) | **OK** em 30/12/2026 (commit 58bd714) |
| 4.4 | O movimento é contínuo ou aos solavancos? | Anotar (o programa manda um passo de 0,1 s por vez e espera o anterior terminar) | |
| 4.5 | Depois do jog, um passo de 1 mm com a seta | Mesma velocidade de antes do jog (a velocidade é restaurada) | |
| 4.6 | Velocidades máximas (0,4 mm/s XY, 0,16 mm/s Z) | Adequadas? Anote os valores desejados (`maxXYVel`, `maxZVel`) | |

## L5 — Parada de emergência

Ela manda Ctrl-C, que passa à frente da fila de comandos da Corvus, e depois
`abort`.

| # | Passo | Esperado | Resultado / observações |
|---|---|---|---|
| 5.1 | Movimento longo (ex.: X de 0 a 20 mm) e botão vermelho no meio | Para na hora; anote quanto andou depois do clique | **OK** em 30/12/2026: para. Distância depois do clique não anotada |
| 5.2 | O mesmo com a tecla Esc | Igual a 5.1 | |
| 5.3 | Durante o jog com o slider do Z (Esc) | Para | |
| 5.4 | Depois da parada: novo movimento | Funciona normalmente | |
| 5.5 | Cabo USB solto e botão vermelho | Aviso "Stop failed" | |
| 5.6 | (Só se for seguro) parada durante o homing | Aviso "Homing interrupted"; é preciso refazer o homing (o manual diz que os limites mudam) | **Não fazer nesta versão:** o programa não consegue parar o homing (ver L2); fica para a etapa da correção |

## L6 — Calibração µm/pixel

Siga o procedimento do README ("Scale calibration"). Fórmula:
K = N / (L × objetiva × zoom), com a captura a 1280 px de largura.

| Objetiva | Zoom | L (µm) | N (px) | K calculado | Observações |
|---|---|---|---|---|---|
| 10× | 0,58 | 300 (3 intervalos da régua de 0,1 mm) | 1035 | 0,5948 | 30/12/2026. Com K = 0,1498 o programa mostrava 1191,3 µm. Dá 3,45 px/µm (0,290 µm/px), campo de 371 × 278 µm |
| | | | | | |
| | | | | | |

- K adotado (gravado em `config.ini`): **0,5948** (30/12/2026; também é o
  valor padrão do programa a partir deste registro).
- Conferência com a mesma objetiva e zoom (10×, 0,58), depois de gravar o K:
  os mesmos 3 intervalos (300 µm) mediram 299,15 µm (erro −0,28 %).
  Imagem (Save Image → All, no tamanho da tela, 830 × 679):
  [calibracao/2026-12-30_10x_zoom0.58.png](calibracao/2026-12-30_10x_zoom0.58.png).
- Verificação com outra objetiva ou zoom: comprimento conhecido ____ µm,
  medido ____ µm, erro ____ %.
- Verificação pelo deslocamento da Corvus: X andou 0,100 mm, o detalhe andou
  ____ px, ou seja ____ µm pela escala (erro ____ %).
- Guardar as imagens (Save Image → All) com a régua medida, para o relatório.

## L7 — Câmera e imagem

| # | Passo | Esperado | Resultado / observações |
|---|---|---|---|
| 7.1 | Start → Stop → Start | A imagem volta com o mesmo brilho; a Corvus continua conectada | |
| 7.2 | Câmera desconectada → Start | Aviso "Camera not found"; o programa continua; fecha normalmente | |
| 7.3 | Índice errado no `config.ini` (ex.: webcam do notebook no 0) | Abre a câmera errada ou mostra o aviso; corrigir o índice resolve | |
| 7.4 | FPS na barra de status | Anote o valor | |
| 7.5 | Exposure e Gain | Têm efeito? Os valores aparecem acima dos sliders. Anote as faixas úteis e grave os valores escolhidos no `config.ini` | |
| 7.6 | Redimensionar a janela | A imagem não fica esticada; a barra de escala e a medida continuam certas | |

**Exposição e ganho, corrigidos depois da sondagem de 30/12/2026.** Achado na
leitura do código: a exposição ficava em −4 no primeiro Start e em −6 nos
seguintes, sem o slider mudar, e o ganho pedido era 150, abaixo do mínimo da
câmera (174). Agora os sliders usam as unidades da câmera, começam nos valores
do `config.ini` (exposição −4, ganho 174) e são aplicados a cada Start. O 7.1
confere a correção na câmera.

## L8 — Regressão da interface

| # | Passo | Esperado | Resultado / observações |
|---|---|---|---|
| 8.1 | Measurement → Draw e arrastar | Linha com o valor em µm (antes não funcionava) | |
| 8.2 | Marcadores: círculo, triângulo, quadrado, estrela, texto | Desenhados no ponto clicado | |
| 8.3 | Save/Load de medida e de marcador | O PNG salvo volta a aparecer | |
| 8.4 | Save Image → Clean e → All | Clean na resolução da câmera; All com as sobreposições, no tamanho da tela | |
| 8.5 | Salvar, ir para e apagar posições | `positions.txt` atualizado | |
| 8.6 | Help → Guide | Mostra o guia rápido | |
| 8.7 | Fechar a janela | O processo termina (conferir no Gerenciador de Tarefas) | |
| 8.8 | Algum erro inesperado? | Se houve, anexar o `errors.log` | |

## Depois dos testes

1. Gravar as versões usadas: `pip freeze > requirements-tested.txt` (commitar).
2. Ajustar as velocidades e o `homingTimeout` em `CorvusStage.py`,
   e o K em `config.ini`. Registrar no README os valores e a data.
3. Passar os resultados para o relatório técnico (validação e limitações).
