# Windows x64 com Visual Studio 2022

O alvo é Windows 10 ou 11 x64 com o SDK de Windows, MSVC v143 e a carga de trabalho **Desenvolvimento para desktop com C++** do Visual Studio 2022 ou Build Tools. Utilizar Developer PowerShell x64 com Git, Python 3, CMake 3.28 ou posterior e Rust stable para `x86_64-pc-windows-msvc` no PATH. A CI validou a compilação nativa com as ferramentas MSVC 14.44.35207 e o SDK 10.0.26100.0 em Windows Server 2022 x64. Falta executar o ensaio num posto Windows com os auscultadores e o microfone do laboratório. A sonda Core Audio requer compilação com o Windows SDK. [Execução da CI de `6718927`](https://github.com/adbarbosa/MacroSIP/actions/runs/49327143263)

## Compilação e primeiro arranque

O job inicializa a Developer PowerShell x64 em cada passo que usa MSVC. Na revisão `6718927`, a CLI apresentou ajuda e versão, `doctor` confirmou o perfil WMME e `self-test` passou. O mesmo runner passou 20 testes Rust do workspace, os dois optativos nativos e os dois CTest. A verificação do pacote extraído tem um passo próprio. [Integração contínua e pacotes](ci.md)

Numa cópia limpa, a partir da raiz, executar a sequência seguinte. O primeiro script obtém a dependência pública e valida a origem, a tag 2.18 e o commit. O segundo compila PJ com o perfil comum, WMME, G.711 e o gerador do Visual Studio 2022 para x64. Cargo liga a CLI ao adaptador. O script de build copia a DLL para a pasta do executável indicada por Cargo.

```powershell
cl.exe
cmake --version
python --version
rustc -vV
cargo -V
.\scripts\fetch-windows.ps1
.\scripts\build-windows.ps1
.\target\release\macrosip-cli.exe --help
.\target\release\macrosip-cli.exe --version
.\target\release\macrosip-cli.exe doctor
.\target\release\macrosip-cli.exe self-test
cargo fmt --all -- --check
cargo test --locked -p macrosip-core
cargo clippy --locked --workspace --all-targets -- -D warnings
cargo test --locked --workspace
cargo test --locked -p macrosip-pjsip-sys native_partial_init_and_two_lifecycles -- --ignored
cargo test --locked -p macrosip-pjsip stale_callback_after_native_engine_recreation -- --ignored
```

O caminho do executável apresentado é o predefinido por Cargo. Para reutilizar um checkout local, passar `-Source D:\deps\pjproject` aos dois scripts. Para usar uma instalação Windows produzida anteriormente pelo script comum, executar `.\scripts\build-windows.ps1 -UsePrefix D:\deps\pj-install`. Para futuras invocações Cargo com esse prefixo, definir `$env:MACROSIP_PJ_PREFIX = 'D:\deps\pj-install'` na mesma sessão. O adaptador verifica o manifesto, o sistema, a revisão, o perfil e os hashes. Fechar uma CLI que esteja a usar a DLL antes de a recompilar. Um erro de gerador ou de descoberta de `cl.exe` pede a verificação de VS 2022, do SDK e da arquitetura da consola. Um erro de criação do transporte no `self-test` pede a verificação do endereço de ligação e da disponibilidade de UDP local.

Em `doctor`, confirmar PJPROJECT 2.18, backend WMME, prioridades positivas apenas para PCMA e PCMU e pelo menos um dispositivo de cada direção para o ensaio físico. Um dispositivo enumerado pode falhar ao abrir na chamada. Registar o aviso da CLI, confirmar o dispositivo predefinido e a permissão de microfone para aplicações de ambiente de trabalho nas Definições do Windows. Observar o nome e ID dos dispositivos efetivamente abertos com `devices` durante a chamada.

## Duas pessoas numa rede privada

Exemplo de endereçamento dedicado ao ensaio: central Linux em `192.168.56.10:15060`, máquina Windows em `192.168.56.20` e segunda CLI na máquina Linux. Substituir pelas interfaces privadas atribuídas à rede do laboratório. Consultar o [guião da central e das duas extensões](laboratorio.md). A sinalização e o RTP UDP devem circular entre as máquinas de teste no perfil de rede privado.

```powershell
.\target\release\macrosip-cli.exe --bind 192.168.56.20 --port 15102
```

No terminal da CLI, introduzir `account 7102 192.168.56.10:15060`, fornecer o segredo no pedido oculto e executar `register`. Aguardar `registo=Registered`. Quando 7101 ligar, copiar o identificador completo de `chamada=G:T` e executar `answer G:T` com os números apresentados. Confirmar `status`, `devices`, codec e ambos os sentidos da ponte. As duas pessoas ditam e confirmam códigos diferentes com auscultadores e microfones em locais separados. Terminar com `hangup G:T`, manter ambas as CLI abertas e inverter a origem com `dial 7101`. Repetir a troca de códigos. Para o relatório bastam o resultado de cada sentido, os dispositivos por alcunha, o codec e a repetição da chamada.

## Sessões e atividade por processo

Abrir uma segunda Developer PowerShell x64 na raiz. Usar o PID apresentado pela CLI interativa. A primeira invocação compila a sonda com o SDK e guarda o executável em `.build/audio-probe`. Executar o mesmo comando antes da chamada, em conversa com voz nas duas pontas e após desligar, mantendo o processo vivo. O atraso de fecho de PJ é um segundo. Recolher pelo menos três amostras depois desse intervalo. Repetir durante os dez ciclos de P6.

```powershell
$cliProcessId = [int](Read-Host 'PID indicado pela CLI')
.\scripts\audio-pid.ps1 -ProcessId $cliProcessId -Samples 5 -IntervalMs 500
```

A sonda enumera endpoints ativos de captura e reprodução, consulta as sessões de cada endpoint e compara o PID comunicado por Core Audio. O identificador do endpoint é resumido localmente. `pico_endpoint` mede a atividade de todos os clientes daquele dispositivo. `ativas_pid` conta as sessões ativas atribuídas especificamente à CLI. A obtenção de um valor de pico lê metadados. [Processo da sessão](https://learn.microsoft.com/en-us/windows/win32/api/audiopolicy/nf-audiopolicy-iaudiosessioncontrol2-getprocessid) e [medidor do endpoint](https://learn.microsoft.com/en-us/windows/win32/api/endpointvolume/nf-endpointvolume-iaudiometerinformation-getpeakvalue).

Para S03 guardar uma série com as duas direções ativas na conversa, seguida de ausência de sessões ativas desse PID em ambas, com o `devices` da CLI a indicar o fecho do som. Uma sessão inativa pode continuar enumerada. A enumeração é instantânea e pode omitir uma sessão criada durante a amostra. Se a atividade do processo não for visível durante a conversa, houver sessão multiprocesso ambígua, falha de enumeração ou faltar equipamento, registar **pendente** e guardar o diagnóstico. Um relatório com zero sessões só é interpretável depois de observar as sessões correspondentes durante a chamada. [Limites do enumerador Core Audio](https://learn.microsoft.com/en-us/windows/win32/api/audiopolicy/nf-audiopolicy-iaudiosessionmanager2-getsessionenumerator).
