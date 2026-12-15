# Compilar a CLI experimental

Executar os comandos na raiz de uma cópia local do MacroSIP. O produto depende de Rust stable, de um compilador nativo x64, de Git, de Python 3 e de CMake 3.28 ou posterior. O build de PJ produz arquivos estáticos e exporta o pacote CMake `Pj`. Cargo e CMake compilam o adaptador partilhado ligado a `Pj::pjsua-lib`. O script de build instala-o junto da CLI. Os testes do núcleo podem ser executados antes de obter PJPROJECT. [Integração oficial com CMake](https://docs.pjsip.org/en/2.18/get-started/cmake/using.html)

## Bash em Linux x86_64

Em KDE neon/Ubuntu, preparar `build-essential`, Git, Python 3, CMake ≥ 3.28 e os cabeçalhos de `libasound2-dev`. Para o percurso de áudio e observação são necessários ALSA, o plugin ALSA de PipeWire e uma sessão PipeWire/WirePlumber. O laboratório sintético usa WirePlumber 0.4 ou 0.5, `pw-dump` e o gerador SPA de teste. Confirmar que Rust stable está instalado com rustfmt e Clippy. O procedimento automatizado e a montagem dos pacotes constam do [guia de CI](ci.md).

```bash
rustc -vV
cargo -V
cmake --version
python3 --version
cargo test --locked -p macrosip-core
bash scripts/fetch-linux.sh
bash scripts/build-linux.sh
./target/release/macrosip-cli --help
./target/release/macrosip-cli --version
./target/release/macrosip-cli doctor
./target/release/macrosip-cli self-test
```

A obtenção é explícita. O primeiro script faz o clone caso a pasta ainda não exista ou verifica um checkout existente. Valida o URL oficial, o HEAD e o destino da tag anotada `2.18` em `bd4a7189d83d94237b6f42f3b8274664dbe6ff94`, bem como o estado da árvore. A verificação compara origem e revisão. O procedimento não verifica uma assinatura de mantenedor. [Release oficial](https://github.com/pjsip/pjproject/releases/tag/2.18) · [Verificação de revisão](../../cmake/pj_revision.py)

O build executa `python3 cmake/build-pj.py`, que configura CMake com `--fresh -C cmake/pj-profile.cmake`, exige ALSA, compila em Release e instala em `.build/pj-install`. Segue-se `python3 scripts/build-cli.py`, que chama Cargo em Release com `--locked` e instala o adaptador junto do executável pelos caminhos emitidos na saída JSON de Cargo. Os diretórios predefinidos da fonte e da compilação são `.build/pjproject` e `.build/pj-build`. As variáveis CMake resolvidas podem ser consultadas com `cmake -LAH -N .build/pj-build`.

Em Linux, o CMake copia `alsa_dev.c` para `.build/pj-build/macrosip-alsa/` e aplica a correção de captura com `git apply`. Compila essa cópia em `pjmedia-audiodev` e mantém a árvore de origem verificável. O recibo inclui o SHA-256 da correção. Se o prefixo for anterior à correção ou a soma diferir, executar novamente `bash scripts/build-linux.sh` para reconstruir PJPROJECT e o adaptador. [Configuração ALSA](../../cmake/pj-alsa.cmake) · [Correção](../../cmake/pj-alsa-capture.patch)

Se os ficheiros de desenvolvimento ALSA estiverem num prefixo local, definir `MACROSIP_ALSA_PREFIX` com o diretório que contém `include/` e `lib/` antes de invocar o build. Nesta máquina o cabeçalho e a ligação de desenvolvimento do pacote oficial 1.2.11-1ubuntu0.6 foram extraídos no workspace. A biblioteca partilhada efetiva foi a da distribuição. Com esse prefixo, o comando de compilação é:

```bash
MACROSIP_ALSA_PREFIX="$PWD/.build/deps/alsa/usr" bash scripts/build-linux.sh
```

Para usar outra árvore local da revisão oficial e produzir um prefixo alternativo na máquina atual:

```bash
python3 scripts/fetch-pj.py --source /caminho/pjproject
python3 cmake/build-pj.py --source /caminho/pjproject --prefix /caminho/pj-install
export MACROSIP_PJ_PREFIX=/caminho/pj-install
bash scripts/build-linux.sh --use-prefix "$MACROSIP_PJ_PREFIX"
```

Um prefixo já produzido por estes scripts permite começar diretamente no `export` e em `--use-prefix`. Necessita de `macrosip-pj.json` e das dependências de desenvolvimento no host. CMake valida a revisão, sistema, perfil e SHA-256 de cada ficheiro instalado contra esse recibo local. O prefixo deve provir de uma compilação de confiança. Se for movido entre máquinas, recompilá-lo quando as dependências externas apontarem para caminhos indisponíveis. O executável e a biblioteca instalados funcionam lado a lado. O loader Linux usa `$ORIGIN`.

## PowerShell em Windows x64

Na **Developer PowerShell x64** de Visual Studio 2022 ou Build Tools 2022, instalar a carga de trabalho C++, MSVC v143 e o Windows SDK. Usar Rust stable com host `x86_64-pc-windows-msvc`, Python 3 (`python`), Git e CMake ≥ 3.28 no PATH. O runner Windows Server 2022 executou este procedimento com Visual Studio 17.14.45, ferramentas MSVC 14.44.35207 e SDK 10.0.26100.0. [Execução da CI de `6718927`](https://github.com/adbarbosa/MacroSIP/actions/runs/49327143263)

```powershell
cl.exe
rustc -vV
cargo -V
cmake --version
python --version
cargo test --locked -p macrosip-core
.\scripts\fetch-windows.ps1
.\scripts\build-windows.ps1
.\target\release\macrosip-cli.exe --help
.\target\release\macrosip-cli.exe --version
.\target\release\macrosip-cli.exe doctor
.\target\release\macrosip-cli.exe self-test
```

O gerador é `Visual Studio 17 2022` com `-A x64` e `--config Release`. A configuração seleciona WMME. Para usar um checkout existente, os dois scripts aceitam `-Source D:\deps\pjproject`. Alternativamente, um prefixo verificado desta plataforma permite recompilar só o produto.

```powershell
$env:MACROSIP_PJ_PREFIX = 'D:\deps\pj-install'
.\scripts\build-windows.ps1 -UsePrefix $env:MACROSIP_PJ_PREFIX
```

Conservar `macrosip_native.dll` junto do executável. Fechar as instâncias da CLI antes de substituir a DLL. A vista de dispositivos e a sonda de sessões Core Audio estão descritas no [guião Windows](windows.md).

## Perfil, versões e diagnóstico

As versões da tabela correspondem à prova local em KDE neon. Nos runners x64 do GitHub, Rust e Cargo 1.100.1 compilaram o produto com GCC 13.3 em Ubuntu 24.04.5 e com MSVC v143 em Windows Server 2022. [Execução da CI de `6718927`](https://github.com/adbarbosa/MacroSIP/actions/runs/49327143263)

| Elemento | Configuração ou versão verificada |
|---|---|
| Linux | KDE neon User Edition 24.04, kernel 7.0.0-44-generic, x86_64 |
| Rust | rustc 1.99.1 (`58cf8f9c3`), LLVM 23.1.1, Cargo 1.99.1 (`5f94df478`), stable, alvo `x86_64-unknown-linux-gnu` |
| Build local | GCC/G++ 13.3.0, CMake 3.30.5, Git 2.43.0 e Python 3.12.3 |
| Linux áudio | alsa-lib 1.2.11, PipeWire 1.6.0 e WirePlumber 0.5.10 |
| Sinalização e voz | PJPROJECT 2.18. UDP e RTP, codecs compilados G.711 PCMA e PCMU. No arranque o motor atribui prioridades 250 e 249 respetivamente e põe as restantes prioridades de codec a zero. |
| Perfil nativo | Arquivos estáticos PIC de PJ, componentes C, vídeo desligado, backend SSL `none`, SRTP e UPnP desativados. ALSA no build Linux, WMME configurado para Windows. Resample incorporado assegura conversão de taxa da ponte. |

O perfil completo regista ainda a exclusão de aplicações PJ, PortAudio, bibliotecas de vídeo, codecs opcionais e canceladores de eco Speex/WebRTC. O relógio nulo usado em repouso pela API PJSUA é distinto do driver opcional de dispositivo nulo PJMEDIA. [Perfil comum do MacroSIP](../../cmake/pj-profile.cmake) · [Opções CMake de PJ 2.18](https://docs.pjsip.org/en/2.18/get-started/cmake/options.html) · [Inventário e licenças](../../THIRD_PARTY_NOTICES.md)

- **Erro de tag, origem ou árvore alterada.** Indicar um checkout limpo da revisão fixada. Preservar qualquer checkout com alterações locais.
- **CMake não encontra ALSA.** Confirmar cabeçalhos e biblioteca de ligação instalados na mesma arquitetura e o caminho de `MACROSIP_ALSA_PREFIX`. Este erro de compilação é independente da disponibilidade de um microfone.
- **Prefixo rejeitado ou hashes diferentes.** Verificar host, revisão e perfil. Criar uma instalação nova a partir da fonte verificada.
- **Erro ao carregar o motor.** Confirmar que a CLI está ao lado de `libmacrosip_native.so` ou `macrosip_native.dll`. Em Linux usar `ldd target/release/libmacrosip_native.so`. Em Windows usar `dumpbin /dependents` na DLL e no executável.
- **Diagnóstico sem dispositivos ou captura indisponível.** Inspecionar `doctor` e `devices`, os sentidos enumerados e os erros PJ de abertura. Em Linux usar a sessão PipeWire do utilizador. Em Windows confirmar a permissão de microfone e o dispositivo predefinido. A enumeração não comprova receção de voz.
- **Falha na criação UDP.** Confirmar que o endereço indicado pertence à máquina e que o processo pode abrir sockets. Repetir com a porta local efémera predefinida.

## Verificação do produto

A partir da raiz, com o prefixo local disponível, executar em Bash ou PowerShell:

```text
cargo fmt --all -- --check
cargo test --locked -p macrosip-core
cargo clippy --locked --workspace --all-targets -- -D warnings
cargo test --locked --workspace
cargo run --locked --release -p macrosip-cli -- doctor
cargo test --locked -p macrosip-pjsip-sys native_partial_init_and_two_lifecycles -- --ignored
cargo test --locked -p macrosip-pjsip stale_callback_after_native_engine_recreation -- --ignored
```

Cada teste optativo precisa do motor nativo, de UDP local e de um backend que se consiga inicializar. Os testes determinísticos CTest verificam a conclusão da ponte e a recusa de substituir ou retirar uma conta. Substituem operações PJ no teste e injetam a resposta tardia da conta anterior. Em Bash e PowerShell, usar o caminho absoluto do prefixo para a descoberta do pacote Pj.

```text
cmake -S crates/macrosip-pjsip-sys/native/tests -B .build/audio-tests "-DCMAKE_PREFIX_PATH=$PWD/.build/pj-install"
cmake --build .build/audio-tests --config Release
ctest --test-dir .build/audio-tests -C Release --output-on-failure --no-tests=error
```

Em Linux, o CTest inclui ainda `alsa_capture_release`. O teste usa uma thread de captura PJ com um PCM virtual, simula leituras parciais, uma sobrecarga e uma fonte que deixa de fornecer áudio. Confirma a entrega de uma trama completa e o fecho da captura. Para repetir, executar `ctest --test-dir .build/audio-tests -R alsa_capture_release --repeat until-fail:100 --output-on-failure`.

Em Developer PowerShell, acrescentar `-G "Visual Studio 17 2022" -A x64` à configuração CMake. O script `scripts/ci/test-native.py` reproduz os testes nativos, incluindo a verificação de que ambos os testes optativos foram encontrados e executados.

Os ensaios de chamadas precisam de uma central local. O de privacidade usa um par RTP controlado e um servidor PipeWire próprio. Os resultados da execução e a validação de hardware são registados por sistema operativo. [Laboratório](laboratorio.md) · [Resultados](resultados.md)
