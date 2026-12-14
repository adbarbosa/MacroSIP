# Laboratório de voz

A central corre num processo Asterisk independente em Linux. A demonstração requer a CLI compilada em cada máquina, uma rede privada que transporte SIP e RTP entre os três processos e duas pessoas com auscultadores para validar voz física. Para ensaios automáticos numa única máquina, usar loopback. [Compilação](compilacao.md)

## Preparar a central

O ensaio em KDE neon usou os pacotes Ubuntu 24.04 de Asterisk 20.6. Uma instalação existente pode fornecer apenas o executável, os módulos e os dados. `central.py` cria o seu próprio `asterisk.conf`, base de dados, socket de controlo e dialplan num diretório temporário. A configuração existente do serviço do sistema não é usada. Para reproduzir a extração local dos pacotes, numa máquina Ubuntu compatível com as dependências de execução disponíveis, partir da raiz do projeto.

```bash
mkdir -p .build/asterisk/{debs,root}
(cd .build/asterisk/debs && apt-get download asterisk asterisk-modules asterisk-config libsrtp2-1)
for package in .build/asterisk/debs/*.deb; do
    dpkg-deb -x "$package" .build/asterisk/root
done
export MACROSIP_ASTERISK="$PWD/.build/asterisk/root/usr/sbin/asterisk"
export MACROSIP_AST_MODULES="$PWD/.build/asterisk/root/usr/lib/x86_64-linux-gnu/asterisk/modules"
python3 lab/central.py --check
```

O último comando valida o arranque, os módulos PJSIP, o transporte e o dialplan e termina a instância. Se o sistema não encontrar uma biblioteca, verificar a saída de `LD_LIBRARY_PATH="$PWD/.build/asterisk/root/usr/lib/x86_64-linux-gnu" ldd "$MACROSIP_ASTERISK"` e as dependências dos módulos da mesma distribuição. Numa instalação normal, apontar as duas variáveis para o binário e os módulos dessa instalação. [Configuração reproduzível da central](../../lab/central.py)

## Registar duas extensões

O exemplo atribui à máquina Linux da central o IP privado `192.168.56.10` e à máquina Windows o IP `192.168.56.20`. Substituí-los pelos IP da rede de ensaio. A central recebe SIP em UDP 15060 e usa RTP/RTCP no intervalo UDP 24000–24100. As CLI usam as portas SIP indicadas e portas locais efémeras para media. No laboratório a central ancora a media e só encaminha para 7101 e 7102. Manter esse tráfego dentro da rede dedicada.

**Linux, terminal da central**

```bash
python3 lab/central.py --bind 192.168.56.10 --port 15060
```

Introduzir no terminal da central um segredo efémero distinto com pelo menos 12 caracteres para cada extensão. Fornecê-lo à pessoa que utiliza essa extensão por um canal privado. A central guarda apenas o valor Digest necessário no diretório temporário privado. Ctrl+C termina a central e remove a configuração. O runner automático gera os segredos em memória.

**Linux, terminal de 7101**

```bash
./target/release/macrosip-cli --bind 192.168.56.10 --port 15101
```

**Windows, PowerShell de 7102**

```powershell
.\target\release\macrosip-cli.exe --bind 192.168.56.20 --port 15102
```

Na CLI Linux, escrever `account 7101 192.168.56.10:15060`. Aguardar o pedido oculto e introduzir o segredo. Executar `register` e `status`. Repetir na CLI Windows com `account 7102 192.168.56.10:15060`. Aguardar `Registered` e expiração positiva nos dois processos. Para o mesmo ensaio com duas CLI Linux numa máquina, substituir os IP por `127.0.0.1` nos três comandos e usar extensões e portas diferentes.

## Atender, falar e repetir

1. Em 7101, marcar `dial 7102`. Em 7102, procurar `estado=Incoming` e copiar o valor completo de `chamada=`. Por exemplo, para `chamada=1:9223372036854775809`, escrever `answer 1:9223372036854775809`. Cada ponta mostra o seu próprio identificador.
2. Após `Confirmed`, executar `devices` e `status` nas duas pontas. Registar o codec negociado, o nome da entrada e da saída que abriram, a versão e os resultados da ponte em cada sentido.
3. Sem contacto acústico direto, a pessoa em 7101 dita um código novo e 7102 repete-o para confirmação. Em seguida 7102 dita outro e 7101 confirma. Registar o êxito de cada direção sem gravar a conversa.
4. Terminar com `hangup G:T` usando os números reais dessa ponta. Após o atraso de fecho de um segundo, confirmar a ausência de fluxos próprios com o processo ainda aberto. Inverter a origem com `dial 7101` e repetir o ensaio com códigos novos.
5. Noutra tentativa, usar `reject G:T` antes de atender. Na origem, experimentar `cancel G:T` durante o toque. Para corrigir um registo, repetir `account` e `register` no mesmo processo. No fim, executar `unregister`, aguardar `Offline` e usar `quit`.

## Observar os dispositivos

Em Linux, usar uma segunda shell na mesma sessão PipeWire. Introduzir o PID anunciado no arranque da CLI e executar a sonda antes da chamada, em conversa e passados pelo menos dois segundos após desligar. Manter o processo vivo entre amostras.

```bash
read -r -p 'PID da CLI: ' cli_pid
python3 scripts/pipewire-pid.py "$cli_pid"
```

Durante a conversa devem existir nós e ligações de captura e reprodução desse processo. Depois do fecho, confirmar zero nós e zero ligações, o mesmo PID e `som PJ ativo: não` em `devices`. A falha de ligação ao servidor PipeWire invalida a amostra. Em Windows, usar a sonda de sessões Core Audio nas mesmas três fases, confrontando o estado de cada endpoint com `devices`. [Procedimento e comandos Windows](windows.md)

## Ensaios automáticos em Linux

Nos dez ciclos de áudio virtual, cada observação dispõe de cinco segundos para confirmar o grafo PipeWire e o estado de PJ. Durante a chamada, o ensaio aguarda pelos nós de captura e reprodução e pelas ligações ao processo. Depois de desligar, aguarda por zero nós e zero ligações. Quando o grafo apresenta o estado esperado, envia `devices` à CLI para confirmar o estado de PJ dentro do tempo restante. Uma leitura indisponível pode ser repetida enquanto a CLI estiver viva. A saída da CLI ou o fim do prazo sem confirmação faz falhar o ensaio.

Para testar o tratamento destas leituras com um relógio e grafos simulados, execute `python3 -m unittest discover -s lab -p 'test_pipewire.py'`. A CI Linux executa estes testes em cada build.

A partir da raiz, com a CLI de release e a instalação de Asterisk disponíveis, executar os seguintes comandos. Os comandos com dispositivos virtuais usam PipeWire, o plugin ALSA de PipeWire e WirePlumber 0.4 ou 0.5 com uma instância privada, uma fonte sintética de 440 Hz e uma saída virtual. Para ensaiar o binário de um pacote extraído, executar `bash scripts/ci/lab-linux.sh /caminho/para/macrosip-cli` com `dbus-run-session` disponível.

```bash
python3 lab/test_calls.py
python3 scripts/virtual-audio.py -- python3 lab/test_calls.py --phase cycles --virtual-audio
python3 scripts/virtual-audio.py -- python3 scripts/test-terminal.py
python3 scripts/virtual-audio.py -- python3 scripts/test-early-media.py
python3 scripts/virtual-audio.py --playback-only -- python3 scripts/test-early-media.py --no-capture
```

O primeiro ensaio controla duas CLI e uma central locais. O teste de privacidade usa um par SIP/RTP de referência em loopback que devolve 183/SDP antes de atender. Esse par avalia as amostras PCMU na memória e conta os pacotes correlacionados com o tom conhecido. Testa o cancelamento, a confirmação, a remarcação e o fecho dos dispositivos por PID. O cenário sem captura mantém a reprodução e verifica o diagnóstico correspondente. A aprovação auditiva exige o ensaio das duas pessoas descrito acima. [Resultados por plataforma](resultados.md)
