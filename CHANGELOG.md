# Alterações

## Em desenvolvimento

- Em Linux, a captura ALSA verifica o pedido de paragem mesmo quando deixa de receber áudio. Isto evita que o fecho da chamada fique à espera de mais amostras e retenha os dispositivos PipeWire. Recompilar PJPROJECT com `bash scripts/build-linux.sh` para atualizar um prefixo anterior. [Compilação](docs/poc/compilacao.md)
- Nos dez ciclos de áudio virtual do laboratório Linux, a sonda PipeWire pode repetir uma leitura indisponível dentro dos cinco segundos de cada observação. O ensaio continua a exigir captura e reprodução durante a chamada e a libertação de todos os nós e ligações após desligar.
- O resultado conjunto de Linux e Windows identifica o evento que o produziu. A proteção da `main` pode exigir o check específico do pull request.
- A CI compilou a CLI e executou `doctor`, `self-test`, 20 testes Rust do workspace, dois testes nativos optativos e dois CTest em Ubuntu 24.04 e Windows Server 2022 x64. Cada build monta um pacote experimental e as fontes correspondentes. O laboratório em loopback aceita também WirePlumber 0.4 do Ubuntu 24.04 e pode exercitar o binário descarregado. [CI e reprodução](docs/poc/ci.md)

- Instalação do adaptador a partir das mensagens JSON de Cargo, compatível com a alteração do layout interno de compilação em Cargo 1.100.
- Primeira CLI experimental MacroSIP para uma conta de sessão e uma chamada de voz em laboratório. Inclui diagnóstico sem conta, autenticação Digest, atendimento explícito, rejeição, cancelamento e remarcação.
- Integração nativa de PJPROJECT 2.18 com Rust e CMake, SIP por UDP e codecs PCMA e PCMU. O perfil seleciona ALSA em Linux e WMME no alvo Windows.
- Controlo independente de captura e reprodução, confirmação assíncrona da ponte, bloqueio do microfone antes do atendimento e diagnóstico da captura indisponível.
- Laboratório Asterisk com duas extensões, testes do domínio e do adaptador, ensaios de chamadas e medição de um sinal sintético no par RTP.
- Licença do código próprio fixada em GPL-3.0-only. O estado de cada plataforma consta da [matriz de resultados](docs/poc/resultados.md).
