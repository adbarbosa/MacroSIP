# Resultados da prova de voz

**15 de dezembro de 2026 · MacroSIP CLI 0.1.0 experimental · PJPROJECT 2.18.** Em KDE neon, duas instâncias reais da CLI registaram-se na mesma central Asterisk, alternaram a origem das chamadas e completaram dez ciclos no mesmo par de processos. A medição do marcador de voz usou um par RTP independente. A execução nativa no runner Windows Server 2022 passou a compilação, o diagnóstico e os testes de ciclo de vida. A aceitação global continua **pendente** da prova auditiva entre duas pessoas e dos ensaios de chamada e privacidade do emissor em Windows.

## Estado por marco

Em 14 de dezembro, a preparação da CI foi repetida numa cópia limpa em KDE neon, com PJPROJECT obtido da tag oficial e compilado de raiz. Passaram os 13 testes do núcleo antes da obtenção de PJ, rustfmt, Clippy, os 20 testes Rust do workspace, os dois optativos, os dois CTest, `doctor` e `self-test` com zero dispositivos ALSA. As fontes selecionadas de PJ e Resample permitiram reconstruir a CLI offline. O laboratório em loopback também passou em KDE neon com as versões Ubuntu de PipeWire 1.0.5 e WirePlumber 0.4.17, incluindo dez ciclos duplex e zero deteções do marcador antes do atendimento. Na primeira execução do GitHub, ambos os runners compilaram o produto com Cargo 1.100.1, mas a CLI terminou antes de apresentar a ajuda. A biblioteca ficou numa pasta intermédia após a mudança de layout de Cargo. A correção usa os caminhos do executável e do adaptador comunicados por Cargo. [Primeira execução](https://github.com/adbarbosa/MacroSIP/actions/runs/49326202453)

Na revisão `6718927`, os dois runners x64 compilaram as fontes com Rust e Cargo 1.100.1. Em cada um passaram os 20 testes Rust do workspace, os dois testes optativos nativos e os dois CTest. A CLI executou `--help`, `--version`, `doctor` e `self-test` com ALSA em Ubuntu 24.04.5 e WMME em Windows Server 2022. O job do build Linux demorou 1 min 23 s, incluindo a montagem e a execução do pacote extraído. [Execução da CI de `6718927`](https://github.com/adbarbosa/MacroSIP/actions/runs/49327143263) · [Artefactos e reprodução](ci.md)

No primeiro push da CI integrada em `main` (`95ea99d`), a sonda PipeWire terminou com código 1 durante os ciclos de áudio virtual. O registo desse ensaio não permitiu identificar a causa da leitura indisponível. A repetição isolada do laboratório passou. Dez testes com relógio e grafos simulados verificam agora a recuperação após uma leitura indisponível, a recusa de estados de áudio incorretos, a saída da CLI e o limite comum de cinco segundos. [Primeira tentativa](https://github.com/adbarbosa/MacroSIP/actions/runs/49353618450/job/151883996753) · [Repetição](https://github.com/adbarbosa/MacroSIP/actions/runs/49353618450/job/151886093172)

Em KDE neon, o ensaio com a sonda corrigida usou o binário Linux publicado por esse push, Asterisk local e áudio sintético em PipeWire privado. Para reproduzir a condição intermitente, o primeiro `pw-dump` do ensaio de ciclos devolveu código 1. As recolhas seguintes usaram o executável do sistema. As duas CLI completaram dez chamadas, com vinte observações de áudio ativo e vinte confirmações da libertação de todos os nós e ligações.

Um ensaio local também identificou uma espera distinta durante o fecho do áudio. Seis leituras consecutivas ainda mostravam dois nós e três ligações. A CLI respondeu às primeiras seis consultas `devices`, mas não respondeu à sétima nos 3,8 segundos que restavam. O observador passou a aguardar pelo estado esperado no grafo antes de consultar a CLI. O diagnóstico de prazo esgotado identifica a operação em curso e a última observação.

Com essa ordem de observação, uma série de dez chamadas passou. Noutra série, após desligar, 28 leituras válidas do mesmo PID mostraram dois nós e três ligações ao longo dos cinco segundos. A CLI permaneceu viva e o ensaio falhou. Cinco segundos depois do limite, uma leitura de diagnóstico ainda mostrava os mesmos totais.

### Libertação da captura ALSA em 15 de dezembro

Em KDE neon, a fase `--phase cycles --virtual-audio` com o binário de `95ea99d` reproduziu a retenção no sétimo ciclo da segunda série. Trinta leituras em cinco segundos mostraram dois nós e três ligações. A reprodução tinha parado. O temporizador de fecho de PJ aguardava em `alsa_stream_stop` pelo fim da thread de captura, que continuava em `poll` dentro de `snd_pcm_mmap_readi`. A CLI não respondia a `devices`. A compilação local de `d257518` com símbolos completou três séries sem reproduzir a falha.

O teste `alsa_capture_release` usa a thread real de PJ com leituras simuladas e verifica o modo de captura, a entrega de uma trama completa após leituras parciais e o fecho quando a fonte para. Falhou com o backend original e passou 100 vezes consecutivas com a correção. Em Linux passaram também os 20 testes Rust, os dois optativos, os três CTest e os dez testes da sonda. Neste posto, a configuração ALSA vazia provocou o erro de inicialização PJ 420002 em ambas as versões. A validação local usou o PCM virtual do laboratório.

Com o backend corrigido, cinco séries de dez chamadas e o laboratório completo passaram à primeira tentativa. Ao todo, as 60 chamadas com áudio sintético produziram 120 confirmações de áudio ativo e 120 retornos a zero nós e zero ligações com PJ inativo dentro de cinco segundos. Em duplex, o par recebeu 32, 32 e 50 pacotes em 183, sem detetar o marcador de 440 Hz. Após o atendimento detetou-o em 18/18 e 18/21 pacotes. Passaram ainda o cenário sem captura e o ensaio de terminal. Para repetir, recompilar PJPROJECT e executar cinco vezes a fase de ciclos seguida de `bash scripts/ci/lab-linux.sh`. [Compilação e CTest](compilacao.md) · [Guião de laboratório](laboratorio.md)

| Marco | KDE neon x86_64 | Windows x64 MSVC |
|---|---|---|
| P1 · Compilar e arrancar | **passou**. Release, diagnóstico sem conta, falha parcial e duas reinicializações no mesmo processo. | **passou no runner**. Release MSVC com WMME, diagnóstico sem conta e ciclo de vida nativo. |
| P2 · Registar e corrigir | **passou**. Desafio, expiração positiva, contacto na central, 401, 408, correção e desregisto. | **pendente** |
| P3 · Fazer e receber chamadas | **passou**. Duas CLI Linux com origens alternadas, atendimento, rejeição, erros local/404/488 e comparação de codecs. | **pendente** |
| P4 · Voz e privacidade | **pendente**. Passaram o marcador remoto antes/depois de 200, o cancelamento e a falha de captura. Falta a prova auditiva Linux ↔ Windows. | **pendente** |
| P5 · Desligar e voltar a ligar | **pendente**. Passaram sinalização, remarcação com áudio sintético e libertação por PID. Falta a repetição da chamada com voz humana e equipamento identificado. | **pendente** |
| P6 · Ciclo de vida | **Passou com áudio virtual**. Saídas durante registo, toque e conversa, rejeição de evento antigo após recriação e libertação dos dispositivos nas seis séries de dez chamadas. | **pendente** |

## Prova local em KDE neon e verificações nativas da CI

KDE neon 24.04 x86_64, Rust e Cargo 1.99.1, GCC/G++ 13.3.0, CMake 3.30.5, ALSA 1.2.11, PipeWire 1.6.0 e WirePlumber 0.5.10. A central dedicada usou Asterisk 20.6.0 com o próprio módulo PJSIP. Os ensaios de chamadas correram em IPv4 loopback, fora da restrição inicial de sockets do ambiente de execução, sem ligações SIP a serviços externos. As versões, opções e dependências da CLI estão registadas no [guia de compilação](compilacao.md).

| Modalidade | Procedimento histórico em KDE neon | KDE neon x86_64 | Windows Server 2022 x64 na CI |
|---|---|---|---|
| Compilação nativa | Tag e HEAD de PJ iguais a `bd4a7189d83d94237b6f42f3b8274664dbe6ff94`. CMake Release e Cargo com `--locked`. Cópia temporária sem MicroSIP e sem relatórios, com prefixo de PJ verificado, compilou offline e arrancou com `--version`. | passou | Release de raiz e arranque com `--version` passaram |
| Análise estática | `cargo fmt --all -- --check` e Clippy workspace/all-targets com avisos tratados como erros. Cargo metadata confirmou GPL-3.0-only nas quatro crates. Três scripts PowerShell analisados sintaticamente em Linux. | passou | rustfmt e Clippy passaram |
| Testes determinísticos Rust | `cargo test --locked --workspace` passou 20 testes por omissão, incluindo 13 no domínio, cinco no adaptador, um da CLI e um do layout ABI. Eventos SIP/media injetados cobrem repetição, fora de ordem e colisão de ID. | passou | 20 passaram |
| Testes determinísticos C | CTest passou 2/2. Política de áudio, conclusão reentrante/tardia, slot reutilizado, recusa de retirar/substituir uma conta e renovação tardia após desregisto. | passou | 2/2 passaram |
| Execução nativa sem central | `doctor` mostrou PJ 2.18, ALSA, 32 entradas de dispositivo enumeradas e ALSA/pipewire selecionado para captura e reprodução, com som PJ inativo. Prioridades PCMA=250, PCMU=249. `--help` e `--version` funcionaram. | passou | Ajuda, versão e `doctor` WMME passaram |
| Ciclo de vida nativo | `self-test` e teste optativo de sys passaram a falha pós-init e dois ciclos. Um programa de controlo C ligado ao mesmo PJ completou dois ciclos. No segundo teste optativo, dois motores reais foram recriados e o callback sintético de G101, com o mesmo token, época e ID da G102, foi ignorado. O controlo positivo da geração corrente finalizou uma vez. | passou | `self-test` e ambos os testes optativos passaram |
| Proteção do segredo | O runner procurou os segredos sintéticos e cabeçalhos Authorization na saída de ambas as CLI. O ensaio PTY verificou eco desligado antes da introdução, ausência do segredo na saída e argumentos e restauro do terminal após leitura e Ctrl+C durante o pedido. | passou | pendente |
| Execução com hardware | Duas pessoas em máquinas separadas, códigos distintos ouvidos e confirmados nos dois sentidos, troca de iniciativa e nova chamada. | pendente | pendente |

As compilações registadas são nativas. Na prova local histórica, `doctor` enumerou o equipamento da máquina KDE neon. O laboratório usou áudio sintético num grafo privado. A prova com duas pessoas e equipamento físico em KDE neon e Windows continua pendente.

## Evidência por comportamento

| ID | Comportamento e observação | KDE neon x86_64 | Windows x64 |
|---|---|---|---|
| A01 | 7101 e 7102 obtiveram desafio e 200 com expiração positiva. O runner confirmou ambas em `pjsip show contacts` e a remoção após desregisto 200. O contacto 7101 tinha 120 s restantes na AstDB. | passou | pendente |
| A02 | O segredo incorreto produziu 401 final e zero contactos. Com o segredo correto no mesmo processo, o registo passou. | passou | pendente |
| A04 | Uma porta de laboratório sem resposta terminou com 408. Mudar para a central ativa recuperou o registo sem reiniciar. | passou | pendente |
| C01 | As duas CLI alternaram a marcação e a mesma identidade lógica progrediu até ao diálogo confirmado. | passou | pendente |
| C02 | URI inválido recusado localmente. A extensão inexistente recebeu 404 e uma oferta sem codec comum recebeu 488. A tentativa seguinte foi admitida. | passou | pendente |
| C03 | O runner verificou `Incoming` com `origem=7101` em 7102 e `origem=7102` em 7101, e leu o token de entrada. O módulo `res_pjsip_caller_id` da central forneceu a identidade. | passou | pendente |
| C04 | Atendimento explícito levou ambas as pontas a `Confirmed`. Um comando com token anterior foi recusado durante a chamada seguinte. | passou | pendente |
| C05 | A rejeição devolveu 486 nas duas pontas e uma finalização por tentativa. | passou | pendente |
| C06 | Cancelamento antes e depois do 180, cruzamento com atendimento sem segundo comando de fim e nova marcação após o primeiro `Disconnected`. No cruzamento observado, ambos os lados terminaram com 487. Na ordem inversa, após 200 e confirmação, um único `cancel` para a mesma tentativa terminou ambas as pontas com o último SIP 200. | passou | pendente |
| C07 | A e B alternaram quem desligava. Uma ação com identidade retirada não afetou a chamada seguinte. | passou | pendente |
| C08 | O fim remoto chegou à outra CLI sem ação local. A remarcação no mesmo processo foi atendida. | passou | pendente |
| C09 | `quit` durante registo pendente, Ctrl+C durante toque e EOF durante conversa encerraram o motor. A outra ponta terminou e a central ficou sem canais. | passou | pendente |
| S01 | Tom recebido após confirmação e na remarcação. Falta identificação auditiva dos códigos nas duas pontas com equipamento físico. | pendente | pendente |
| S02 | A configuração de reprodução isolada abriu a saída e gerou diagnóstico de microfone indisponível. O par não detetou tom após o atendimento. | passou | pendente |
| S03 | Grafo por PID regressou ao repouso e voltou a abrir na chamada seguinte, com nova receção de tom. Falta confirmar esta sequência com os auscultadores e microfones da prova auditiva. | pendente | pendente |
| S07 | PCMA/8000 em ambas as CLI com Asterisk. O par independente aceitou apenas PCMU/8000 e recebeu esse formato. O caso sem interseção terminou com 488. | passou | pendente |

## RTP, dispositivos e repetição

Na prova com o par de referência, a fonte forneceu 440 Hz continuamente. O par respondeu 183 com SDP bidirecional, enviou RTP de silêncio para exercitar a receção e avaliou a correlação espectral de cada carga útil PCMU a 8 kHz. A primeira janela terminou com CANCEL/487. A segunda terminou com 200/ACK e a terceira repetiu a marcação no mesmo processo. [Ensaio de privacidade](../../scripts/test-early-media.py)

| Janela de uma execução Linux | Pacotes PCMU no par | Pacotes com tom |
|---|---:|---:|
| 183 antes do cancelamento | 31 | 0 |
| 183 antes do atendimento | 31 | 0 |
| Primeira chamada confirmada | 18 | 18 |
| 183 na remarcação | 31 | 0 |
| Segunda chamada confirmada | 19 | 19 |

As contagens variam com o escalonamento. Numa reprodução independente, os três intervalos provisórios tiveram 0 deteções em 32, 32 e 51 pacotes. Após confirmação houve 17/17 e 19/22 pacotes com o tom. No ensaio de falha de captura, o diálogo confirmou e o par não recebeu o tom em nenhuma das duas chamadas.

Com a CLI aberta, a sonda encontrou 0 nós e 0 ligações em repouso, 2 nós e 3 ligações em duplex e novamente 0/0 após o fecho automático. Com reprodução isolada, observou 1 nó e 1 ligação em conversa e 0/0 depois. No Asterisk, duas CLI completaram dez ciclos PCMA/8000. Em cada ciclo, os dois PID apresentaram fluxos durante a chamada e regressaram a zero, o estado PJ ficou inativo, houve uma finalização por ponta e a central regressou a zero canais. [Observador por PID](../../scripts/pipewire-pid.py) · [Testes da central](../../lab/test_calls.py)

O slot nativo chegou a devolver PJ 70011 ao remarcar de imediato e a CLI identificou a ocupação transitória. Na reprodução dedicada, a chamada enfileirada logo após desligar e a chamada pedida no primeiro evento terminal da origem foram admitidas à primeira. O runner limita a repetição ao erro transitório e exige o fim do token da tentativa recusada.

## Revisão técnica e reprodução

A revisão independente e os ensaios revelaram três falhas corrigidas nesta entrega. Um cancelamento enfileirado podia perder a corrida com o 200 da mesma tentativa. Uma renovação tardia podia reabrir a admissão de uma conta que a sessão já tinha retirado. Um Ctrl+C durante o polling podia propagar o erro de interrupção do sistema em vez de terminar normalmente. A bateria relevante passou após cada correção.

Os dez especialistas trabalharam por lotes de até três subagentes em paralelo com o coordenador. Cobriram domínio Rust, build PJ/CMake, C/FFI, adaptador seguro, áudio, Linux/PipeWire, Windows/MSVC, laboratório, documentação/licenças e revisão independente. A coordenação integrou a CLI, os manifestos e os ensaios de privacidade.

A comparação final cobriu caminhos relativos e conteúdo de cada ficheiro, por ordem lexical. Os hashes SHA-256 agregados coincidiram com os que foram calculados antes da implementação: `13d84eade6b7fc11a9b90c6d0c0e249ac5b05e6958613979bbc40b73a744e91c` para os 232 ficheiros de MicroSIP e `62e3414682ccf33a85dbc8e7f4295816195439487551cdb9f7f187f3a05740d1` para os oito relatórios. A raiz não era uma árvore Git inicializada. A revisão verificou diretamente os ficheiros, ligações Markdown, metadados de licença e exclusões de artefactos.

**Próximo ensaio com hardware.** Num posto Windows x64, executar `doctor` com os dispositivos do ensaio, registar 7102 na central privada e chamar 7101 em KDE neon. Duas pessoas devem confirmar os códigos nos dois sentidos e repetir a chamada com a origem invertida. Medir a libertação por PID nas duas máquinas e verificar a privacidade do emissor Windows antes do atendimento. [Comandos Windows](windows.md) · [Guião de laboratório](laboratorio.md)
