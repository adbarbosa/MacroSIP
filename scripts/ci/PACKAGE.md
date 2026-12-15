# MacroSIP para laboratório

Descarregue o binário e o kit de fontes da mesma plataforma e revisão na página da execução de MacroSIP CI. Compare a soma SHA-256 de cada arquivo com o resumo da execução, usando `sha256sum` ou `Get-FileHash -Algorithm SHA256`. Extraia cada arquivo numa pasta vazia. Mantenha a CLI e o adaptador na mesma pasta.

Em Linux x86_64, execute `./macrosip-cli doctor` e `./macrosip-cli self-test`. O build Ubuntu requer um sistema compatível com as versões de glibc, libgcc e ALSA indicadas em `MANIFEST.json`. Para voz em KDE neon, use ALSA com o dispositivo predefinido ligado à sessão PipeWire.

Em Windows x64, execute `.\macrosip-cli.exe doctor` e `.\macrosip-cli.exe self-test`. O adaptador usa WMME e os dispositivos predefinidos do sistema. Instale o Microsoft Visual C++ Redistributable x64 suportado para VS 2022 se faltar um runtime MSVC listado nos imports de `MANIFEST.json`.

Para conversar, execute a CLI sem argumentos em cada ponta de um laboratório privado. Use `help`, configure cada extensão com `account EXT IP:PORTA` e introduza o segredo efémero quando a CLI o pedir. Faça `register` em cada ponta. Quando ambas mostrarem `Registered`, use `dial EXT` e atenda com `answer G:T`, usando o identificador apresentado. Confirme a voz nos dois sentidos com auscultadores e microfone.

## Recompilar e voltar a ligar

O kit inclui as fontes MacroSIP, a seleção da revisão PJPROJECT 2.18 usada pelo perfil, Resample com as adaptações do fornecedor e os avisos nos ficheiros originais. O pré-processador de PJ lê também três cabeçalhos do codec iLBC desativado, © The Internet Society (2004), incluídos no kit com as atribuições originais. [RFC 3951, apêndice A e aviso de direitos](https://www.rfc-editor.org/rfc/rfc3951)

`evidence/` contém os valores efetivos da configuração CMake do perfil e o recibo da instalação de referência. Os ficheiros instalados, incluindo as bibliotecas estáticas, aparecem nesse recibo com as suas somas SHA-256. `MANIFEST.json` identifica as ferramentas, o sistema, os imports e os ficheiros do pacote binário. O texto da GPL acompanha o produto em `LICENSE`.

Na raiz do kit extraído, com a toolchain Rust indicada no manifesto, Python 3 e CMake ≥ 3.28 instalados, execute os comandos seguintes. Em Linux prepare GCC, G++, Make, Git e os cabeçalhos ALSA de desenvolvimento. O CMake usa Git localmente para aplicar `cmake/pj-alsa-capture.patch` a uma cópia do backend de captura. Em Windows abra a Developer PowerShell x64 com Visual Studio 2022, v143 e Windows SDK.

```bash
python3 cmake/build-pj.py --source-kit
python3 scripts/build-cli.py --offline
```

Em Windows use `python` em vez de `python3`. O resultado fica em `target/release/`. Para experimentar uma alteração a Resample, modifique as fontes em `pjproject/third_party/resample/` e atualize em `pjproject-sha256.json` as somas dos ficheiros que alterou intencionalmente. Repita os dois comandos numa nova extração com essas alterações. O primeiro reconstrói e instala Resample e PJPROJECT, o segundo volta a ligar o adaptador partilhado e a CLI.
