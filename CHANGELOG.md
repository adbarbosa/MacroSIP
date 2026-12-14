# Alterações

## Em desenvolvimento

- CI de Linux e Windows x64 preparada com builds limpos, testes nativos, validação do pacote extraído e fontes para recompilar offline. O laboratório em loopback aceita também WirePlumber 0.4 do Ubuntu 24.04 e pode exercitar o binário descarregado. [CI e reprodução](docs/poc/ci.md)

- Instalação do adaptador a partir das mensagens JSON de Cargo, compatível com a alteração do layout interno de compilação em Cargo 1.100.
- Primeira CLI experimental MacroSIP para uma conta de sessão e uma chamada de voz em laboratório. Inclui diagnóstico sem conta, autenticação Digest, atendimento explícito, rejeição, cancelamento e remarcação.
- Integração nativa de PJPROJECT 2.18 com Rust e CMake, SIP por UDP e codecs PCMA e PCMU. O perfil seleciona ALSA em Linux e WMME no alvo Windows.
- Controlo independente de captura e reprodução, confirmação assíncrona da ponte, bloqueio do microfone antes do atendimento e diagnóstico da captura indisponível.
- Laboratório Asterisk com duas extensões, testes do domínio e do adaptador, ensaios de chamadas e medição de um sinal sintético no par RTP.
- Licença do código próprio fixada em GPL-3.0-only. O estado de cada plataforma consta da [matriz de resultados](docs/poc/resultados.md).
