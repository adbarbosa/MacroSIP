# Arquitetura da prova de voz

A CLI é dona de uma sessão SIP com uma conta e uma única tentativa de chamada. O motor anuncia apenas G.711 PCMA e PCMU a 8 kHz, por ordem de preferência. SIP usa UDP. A configuração da conta fixa a central e limita os destinos ao mesmo endereço e porta. RTP termina na central do laboratório quando esta ancora a media. A aplicação aceita IPv4 privado, loopback ou link-local, sem resolução de nomes.

| Módulo | Responsabilidade e fronteira |
|---|---|
| [macrosip-cli](../../crates/macrosip-cli/src/main.rs) | Recebe comandos de um leitor de terminal independente, esconde o eco ao pedir o segredo, chama o adaptador e apresenta mudanças assíncronas. A fila de comandos tem capacidade 16. EOF, Ctrl+C e `quit` convergem na destruição do motor. |
| [macrosip-core](../../crates/macrosip-core/src/lib.rs) | Redutor Rust sem dependências. Valida ações e aplica eventos à geração, conta e chamada atuais. Mantém o resultado da última tentativa na sessão. |
| [macrosip-pjsip](../../crates/macrosip-pjsip/src/lib.rs) | Valida entradas, reserva identidades, serializa ordens e converte eventos C em transições e mensagens. Mantém uma referência estável ao canal de callbacks e admite um motor por processo. |
| [macrosip-pjsip-sys](../../crates/macrosip-pjsip-sys/native/ms.h) | ABI de funções e estrutura de dados de tamanho fixo. O adaptador C gere os objetos PJSUA, transportes, respostas SIP, dispositivos e ponte. Cargo liga a biblioteca partilhada local produzida por CMake. |

## Registo e identidade da chamada

`account` prepara as credenciais na memória da CLI. `register` inicia uma nova época da conta, cria a conta local com o registo automático desativado e depois envia REGISTER. Um desafio Digest produz `Challenge`. O registo confirmado exige sucesso local, resposta SIP 2xx e expiração positiva. O desregisto encerra a admissão e devolve a conta a `Offline` quando confirmado. A CLI distingue o código SIP do resultado local PJ. A correção de credenciais pode reutilizar o processo.

Uma tentativa de saída reserva o token antes de entrar em `pjsua_call_make_call`. A entrada recebe um token de outro intervalo. O comando de utilizador transporta o par `geração:token`. O ID temporário do PJSUA pode voltar a zero na chamada seguinte. O adaptador associa esse ID à identidade lógica através de `user_data` e valida-a novamente antes de cada ação. A época da conta impede que uma resposta atrasada de uma configuração substituída atualize o perfil atual. O nativo retira a admissão antes de tentar apagar a conta. Mesmo que o slot ainda esteja ocupado ou falhe o pedido de desregisto, uma renovação tardia já não volta a aceitar chamadas para o perfil retirado.

O domínio aceita progressão de diálogo, intenção de fim e uma única finalização. Um pedido de fim impede o envio de voz imediatamente. Se o 200 se cruzar com um cancelamento da mesma tentativa de saída, o adaptador continua a terminar esse diálogo e o PJSUA escolhe CANCEL ou BYE conforme o estado. O sinal `Disconnected` liberta a identidade no domínio. O PJSUA ainda pode devolver ocupação transitória ao tentar criar a chamada seguinte. A CLI apresenta o resultado dessa tentativa para que o utilizador possa voltar a marcar. [Implementação de sinalização](../../crates/macrosip-pjsip-sys/native/engine.c)

## Concorrência, memória e fecho

A thread que inicializa o motor executa as ordens, o polling SIP e a destruição. O adaptador Rust impede o transporte de `Engine` entre threads. O PJSUA usa zero workers de sinalização e a fila de E/S partilhada com RTP. Um callback pode ocorrer durante a própria ordem. O callback FFI copia o evento completo para um canal sem capacidade fixa, com contenção de panic na fronteira. O leitor de stdin nunca detém o motor. A ABI só transporta inteiros e um campo limitado de texto, sem ponteiros para buffers da pilha SIP.

O relógio da ponte pode concluir operações noutra thread. O callback de conclusão guarda o resultado numa caixa por direção, sob um lock curto. O dono consome-o durante o polling. Nenhuma operação de PJ nem escrita no terminal ocorre com esse lock adquirido. Só há uma operação em voo por direção, incluindo operações da tentativa anterior cujo slot poderá voltar a ser usado.

No fecho, o domínio bloqueia novas admissões. O nativo assinala fim, silencia a captura, desliga a chamada, retira a conta e chama `pjsua_destroy`. A fila Rust e o contexto de callback sobrevivem ao retorno dessa função. A falha a meio da inicialização usa o mesmo percurso, respeitando os recursos já criados. O ensaio `self-test` injeta uma falha depois de `pjsua_init` e cria/destrói dois motores sucessivos no mesmo processo.

## Áudio e privacidade

A porta zero representa o dispositivo principal. Em repouso o relógio nulo permite ao motor funcionar sem equipamento. Com media ativa, o percurso chamada → saída pode ser estabelecido durante 183/SDP. O percurso inverso exige diálogo confirmado, envio negociado, chamada atual e ausência de pedido de fim. Uma chamada recebida exige ainda atendimento explícito. Mudanças de sinalização e de media recalculam ambas as direções. [Política e operações de áudio](../../crates/macrosip-pjsip-sys/native/audio.c)

O adaptador verifica o retorno de cada operação de ponte e o resultado de `on_conf_op_completed`. Uma revisão por direção invalida pedidos cujo destino ou intenção mudou. A captura fica silenciada até à confirmação da ligação atual. Um pedido de fim retira o ganho antes da remoção assíncrona. Uma falha duplex permite tentar reprodução isolada e produz um diagnóstico específico de captura. A abertura de captura usa o dispositivo principal em duplex e requer uma saída utilizável. O atraso de fecho automático é de um segundo.

Em Linux, a seleção privilegia o PCM ALSA `pipewire`, seguido de `default`, em cada direção disponível. Em Windows usa a escolha predefinida do backend WMME. `devices` mostra os dispositivos selecionados, o que está aberto e a atividade PJ. O estado da ponte, o marcador recebido por um par RTP e a audição humana são verificações independentes. [Ensaios e resultados](resultados.md)

No backend ALSA, a thread de captura lê o PCM em modo não bloqueante. Guarda as leituras parciais no buffer de PJ até completar uma trama e só então entrega o áudio e avança o relógio de amostras. Se faltar áudio ou a leitura for interrompida, espera 5 ms antes de voltar a verificar o pedido atómico de paragem. Em caso de sobrecarga (`EPIPE`), descarta a trama incompleta e prepara novamente o PCM. Uma falha de preparação termina a captura pelo percurso de erro do backend.

No fecho, cada thread interrompe o seu próprio PCM com `snd_pcm_drop`. O motor espera pelas threads antes de fechar os dispositivos e libertar a memória dos buffers. A paragem da captura pode assim terminar mesmo que a fonte deixe de produzir amostras após o fim da reprodução. [Adaptação de PJPROJECT 2.18](../../cmake/pj-alsa-capture.patch)
