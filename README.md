# MacroSIP

Softphone experimental de terminal para uma conta e uma chamada de voz em laboratório privado. Usa Rust e PJPROJECT 2.18 para registar uma extensão, fazer e receber chamadas, falar por G.711 e voltar a ligar no mesmo processo.

Em KDE neon x86_64, duas CLI registaram-se em Asterisk e completaram dez chamadas alternadas sem reiniciar. O ensaio com um par RTP em Linux confirmou que o tom do microfone sintético só chega após o atendimento. A CI compilou a CLI e passou os testes Rust, C e de ciclo de vida em Ubuntu 24.04 e Windows Server 2022 x64. Falta a prova auditiva entre duas pessoas em KDE neon e Windows. [Matriz de resultados P1–P6](docs/poc/resultados.md)

## Binários experimentais

Abra **Actions → MacroSIP CI**, selecione o push pelo commit e procure **Artifacts** no resumo. Descarregue o `.tar.gz` de Linux ou o `.zip` de Windows e o pacote `macrosip-sources` da mesma plataforma e revisão. Compare as somas SHA-256 com o resumo e extraia os ficheiros para uma pasta vazia.

Mantenha a CLI ao lado da biblioteca e execute `./macrosip-cli doctor` ou `.\macrosip-cli.exe doctor`. O ficheiro `PACKAGE.md` acompanha ambos os pacotes. [Cobertura, artefactos e custos da CI](docs/poc/ci.md)

## Experimentar

Nesta cópia Linux já compilada, executar `./target/release/macrosip-cli` a partir da raiz. Para reconstruir só a aplicação com o prefixo de PJ já verificado, executar `bash scripts/build-linux.sh --use-prefix .build/pj-install`.

Em Linux são necessários Git, Rust stable com Cargo, CMake 3.28 ou posterior, Python 3, compiladores C/C++ e ficheiros de desenvolvimento ALSA. A partir da raiz do projeto, executar:

```bash
bash scripts/fetch-linux.sh
bash scripts/build-linux.sh
./target/release/macrosip-cli doctor
./target/release/macrosip-cli
```

Em Windows, usar Developer PowerShell x64 com Visual Studio 2022, SDK de Windows, MSVC, Rust stable MSVC, Git, Python e CMake:

```powershell
.\scripts\fetch-windows.ps1
.\scripts\build-windows.ps1
.\target\release\macrosip-cli.exe doctor
.\target\release\macrosip-cli.exe
```

Para uma chamada local, arrancar a central com `python3 lab/central.py` e abrir duas CLI. Na primeira, usar `account 7101 127.0.0.1:15060`, fornecer o segredo quando solicitado e executar `register`. Na segunda repetir com a extensão 7102. Quando ambas mostrarem `Registered`, executar `dial 7102` na primeira e `answer G:T` na segunda, substituindo `G:T` pelo identificador mostrado nessa ponta. O comando `help` lista as ações. O guião inclui os endereços e comandos para máquinas separadas. [Laboratório de voz](docs/poc/laboratorio.md)

## Documentação e licença

- [Compilação e testes](docs/poc/compilacao.md)
- [Arquitetura e política do microfone](docs/poc/arquitetura.md)
- [Validação Windows e observação por processo](docs/poc/windows.md)
- [Alterações em desenvolvimento](CHANGELOG.md)

O código original do MacroSIP tem licença **GNU GPL versão 3 apenas** (`GPL-3.0-only`). As dependências conservam as suas licenças e avisos. [Texto integral da GPLv3](LICENSE) · [Componentes e proveniência](THIRD_PARTY_NOTICES.md)
