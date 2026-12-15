# Integração contínua da CLI

O workflow **MacroSIP CI** compila as quatro crates, o adaptador C e PJPROJECT 2.18 em runners standard x64, com Ubuntu 24.04/ALSA e Windows Server 2022/MSVC v143/WMME. Cada push de branch executa a matriz a partir da fonte, sem cache. A execução manual pelo separador Actions fica disponível após a integração do workflow em `main`. [Workflow](../../.github/workflows/ci.yml) · [Imagens de execução](https://github.com/actions/runner-images)

## Checks e cobertura

- Os jobs `push / Linux x64` e `push / Windows x64` usam Rust stable, rustfmt, Clippy com avisos tratados como erros e Cargo com `--locked`. Os testes do núcleo correm antes da obtenção de PJ. O log identifica a imagem, as ferramentas e a revisão da dependência.
- A CLI de Release executa `--help`, `--version`, `doctor` e `self-test`. O diagnóstico confirma backend, PJ e prioridades de PCMA/PCMU mesmo sem microfone. O job Linux testa com uma configuração ALSA vazia. A suite Rust corre os dois testes optativos de ciclo de vida pelo nome exato. O CTest verifica a ponte e a conta nas duas plataformas. Em Linux exige ainda `alsa_capture_release`, que simula a paragem de uma fonte de captura num PCM virtual.
- Num PR da própria origem para `main`, o job de comparação consulta a árvore do merge de teste e a da cabeça do PR. Só reutiliza os dois jobs do push se ambas coincidirem e se a API confirmar também os passos de verificação e montagem dessa revisão e branch. Se o push ainda estiver a correr, aguarda até 7 min 30 s. Um fork, árvores diferentes ou falta de prova desencadeiam os dois builds completos do PR. O check `pull_request / Resultado Linux e Windows` exige a prova ou o sucesso da matriz. Só o evento de pull request produz esse nome, pelo que a proteção da `main` pode exigir o resultado do PR.
- Com os dois builds aprovados num evento que publica pacotes, o laboratório Linux usa o binário dessa execução, uma central Asterisk em loopback, segredos efémeros e áudio sintético num grafo PipeWire privado. Mede o marcador de 440 Hz em 183 e após o atendimento, testa reprodução sem captura, terminal e dez ciclos de chamada. [Guião de laboratório](laboratorio.md)
- A aceitação de S01, S03, da privacidade do emissor Windows e da prova auditiva KDE neon ↔ Windows exige os ensaios específicos da matriz manual. [Resultados P1–P6](resultados.md)

## Primeira execução completa

No push `6718927`, o job Ubuntu demorou 1 min 23 s, o job Windows 4 min 21 s e o laboratório Ubuntu 2 min 13 s. Em ambas as plataformas passaram o arranque da CLI extraída e a reconstrução offline do kit de fontes. Após o download dos quatro ficheiros originais, as somas coincidiram com os digests da API. Mantêm-se os limites iniciais de 30 minutos, que também abrangem instalação de ferramentas e dependências em imagens futuras. [Execução verificada](https://github.com/adbarbosa/MacroSIP/actions/runs/49327143263)

O laboratório exercitou o binário desse push. Nas três janelas 183, o par recebeu 31, 32 e 50 pacotes PCMU com zero deteções do marcador de 440 Hz. Depois do atendimento detetou o marcador em 17/17 pacotes e, na remarcação, em 17/21. Passaram o cenário sem captura, o teste do terminal e dez ciclos alternados com verificação da libertação dos dispositivos. [Log do laboratório Ubuntu](https://github.com/adbarbosa/MacroSIP/actions/runs/49327143263/job/151789343216)

## Descarregar e verificar

Os pushes do repositório de origem em `ci/github-actions` e `main`, e a execução manual em `main`, disponibilizam os pacotes de cada plataforma aprovada durante sete dias. Cada job monta os arquivos em diretórios temporários, inspeciona os imports com `ldd` ou `dumpbin /DEPENDENTS` e executa a CLI extraída com o ambiente do carregador limpo. O job extrai o tar das fontes, reconstrói PJPROJECT e a CLI offline num diretório novo e executa a CLI reconstruída. O upload das fontes tem de passar antes do upload do binário. Os builds de PR terminam após testar os pacotes.

1. Em **Actions → MacroSIP CI**, abra o evento e confirme a branch e o SHA. Em **Artifacts**, escolha `macrosip-linux-x86_64-<sha>.tar.gz` ou `macrosip-windows-x86_64-<sha>.zip`, e `macrosip-sources-<plataforma>-x86_64-<sha>.tar.gz`.
2. Compare o SHA-256 de cada arquivo com o resumo do respetivo job. Use `sha256sum FICHEIRO` ou `Get-FileHash FICHEIRO -Algorithm SHA256`.
3. Extraia o binário numa pasta vazia e mantenha o adaptador junto da CLI. Em Linux use `tar -xzf FICHEIRO` e `./macrosip-cli doctor`. Em Windows use `Expand-Archive FICHEIRO -DestinationPath pacote` e `.\pacote\macrosip-cli.exe doctor`. Execute depois `self-test` e consulte `PACKAGE.md` para o ensaio de voz. O manifesto identifica as dependências externas.
4. Extraia as fontes em separado. O kit inclui o perfil, o lockfile, os scripts e as fontes PJ/Resample necessárias para recompilar e voltar a ligar a biblioteca offline. [Instruções incluídas nos pacotes](../../scripts/ci/PACKAGE.md) · [Inventário e licenças](../../THIRD_PARTY_NOTICES.md)

Em GitHub CLI 2.107.0, `gh run download` tenta descompactar os tar.gz como ZIP. Para conservar os bytes do ficheiro original na linha de comandos, consulte o ID e o nome em `gh api repos/adbarbosa/MacroSIP/actions/runs/RUN_ID/artifacts`. Em Bash, use `gh api repos/adbarbosa/MacroSIP/actions/artifacts/ID/zip > FICHEIRO`, substituindo os três marcadores pelos valores da execução. A interface web permite descarregar diretamente cada ficheiro.

## Reproduzir localmente

Execute o build e o teste do núcleo pela ordem indicada no guia da plataforma. Depois do build Linux, execute `ALSA_CONFIG_PATH=/dev/null python3 scripts/ci/test-native.py`. Em Developer PowerShell x64, execute `python scripts/ci/test-native.py`. Para montar os pacotes de uma revisão limpa, use `python3 scripts/ci/package.py` ou `python scripts/ci/package.py`. Os arquivos ficam em `.build/packages/`. A montagem usa Git para exportar a revisão exata do produto e de PJ. Para executar os testes via Cargo, mantenha os intermédios sob o diretório de destino predefinido ou sob `CARGO_TARGET_DIR`. Com `CARGO_BUILD_BUILD_DIR` numa árvore independente, o carregador dos testes pode perder o caminho da biblioteca. [Preparar as dependências](compilacao.md)

## Utilização do GitHub Actions

A matriz tem um limite de 30 minutos por job e as execuções ultrapassadas da mesma branch e evento são canceladas. Push e PR têm grupos diferentes para que a abertura do PR preserve a execução consultada. Os tempos reais de cada job ficam na página do run. As medições por plataforma e o âmbito dos ensaios constam da [matriz de resultados](resultados.md).

Em repositórios privados, os minutos de computação e o armazenamento de artefactos consomem as franquias aplicáveis à conta. A retenção é de sete dias. Este workflow não utiliza armazenamento de cache. Um alerta de orçamento apenas notifica o proprietário. Para excluir despesas antes do primeiro push, verificar a cobertura de computação e armazenamento ou um limite de zero com **Stop usage when budget limit is reached** aplicável a todo o Actions. Os runners standard têm computação gratuita em repositórios públicos. [Faturação do Actions](https://docs.github.com/en/billing/concepts/product-billing/github-actions) · [Orçamentos e bloqueios](https://docs.github.com/en/billing/how-tos/set-up-budgets)
