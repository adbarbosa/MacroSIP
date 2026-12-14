// SPDX-License-Identifier: GPL-3.0-only
mod input;

use input::{Account, Command};
use macrosip_pjsip::Engine;
use std::io::{self, Write};
use std::net::Ipv4Addr;
use std::process::ExitCode;
use std::sync::mpsc::{TryRecvError, sync_channel};

const COMMANDS: &str = "account EXT IP[:PORTA]   Configurar a conta para o próximo register.
                         Introduzir a palavra-passe na linha seguinte.
register                 Registar ou corrigir a conta configurada.
unregister               Cancelar o registo.
dial EXT|sip:EXT@IP      Iniciar uma chamada na central configurada.
answer G:T / reject G:T  Atender ou rejeitar a tentativa indicada.
cancel G:T / hangup G:T  Cancelar a tentativa ou terminar a conversa.
status / devices         Consultar estados, codecs e dispositivos.
help / quit              Mostrar comandos ou sair (também Ctrl+C ou EOF).";

const USAGE: &str = "MacroSIP — CLI experimental de uso exclusivo em laboratório
macrosip-cli [--bind IP] [--port PORTA] [doctor|self-test]
macrosip-cli --help | --version

O endereço local predefinido é 127.0.0.1. Na LAN use --bind com o IP privado
do computador. A porta UDP local predefinida é efémera. doctor abre o motor
e enumera capacidades, sem conta nem chamada. self-test verifica o ciclo de vida.";

fn show_state(engine: &Engine) {
    let core = engine.core();
    println!(
        "registo={:?} perfil={}",
        core.registration(),
        core.account_epoch()
    );
    if let Some(call) = core.call() {
        println!(
            "chamada={}:{} nativo={:?} estado={:?} captura={:?} reproducao={:?}",
            core.epoch(),
            call.token,
            call.native,
            call.dialog,
            call.capture,
            call.playback
        );
    } else {
        println!("linha=livre última_tentativa={:?}", core.last_end());
    }
}

fn interactive(mut engine: Engine) -> Result<(), String> {
    if !input::install_interrupt_handler() {
        return Err("Falhou a preparação do terminal.".into());
    }
    let (tx, rx) = sync_channel(16);
    let _reader = input::spawn_reader(tx).map_err(|e| e.to_string())?;
    let mut account: Option<Account> = None;
    let mut active_server: Option<String> = None;
    println!(
        "MacroSIP experimental · laboratório · PID={} · help para os comandos.",
        std::process::id()
    );
    loop {
        if input::interrupted() {
            break;
        }
        let messages = match engine.poll(15) {
            Ok(messages) => messages,
            // A console signal can interrupt the native poll before the next
            // loop iteration. Finish with the normal teardown on its owner.
            Err(_) if input::interrupted() => break,
            Err(error) => return Err(error.to_string()),
        };
        for message in messages {
            println!("{message}");
        }
        let result = match rx.try_recv() {
            Err(TryRecvError::Empty) => {
                io::stdout().flush().map_err(|e| e.to_string())?;
                continue;
            }
            Err(TryRecvError::Disconnected) | Ok(Command::Quit) => break,
            Ok(Command::Help) => {
                println!("{COMMANDS}");
                Ok(())
            }
            Ok(Command::Account(a)) => {
                account = Some(a);
                println!("Conta de sessão preparada. Use register.");
                Ok(())
            }
            Ok(Command::Register) => {
                if let Some(a) = &account {
                    engine
                        .register(&a.server, &a.user, &a.password)
                        .map(|()| {
                            active_server = Some(a.server.clone());
                            println!("Pedido local de registo aceite.");
                        })
                        .map_err(|e| e.to_string())
                } else {
                    Err("Configure a conta com account EXT IP[:PORTA].".into())
                }
            }
            Ok(Command::Unregister) => engine.unregister().map_err(|e| e.to_string()),
            Ok(Command::Status) => {
                show_state(&engine);
                Ok(())
            }
            Ok(Command::Devices) => engine
                .doctor()
                .map(|s| println!("{s}"))
                .map_err(|e| e.to_string()),
            Ok(Command::Dial(destination)) => match &active_server {
                Some(server) => input::dial_uri(&destination, server)
                    .map_err(str::to_owned)
                    .and_then(|uri| {
                        engine
                            .dial(&uri)
                            .map(|token| {
                                println!("Tentativa chamada={}:{}", engine.core().epoch(), token)
                            })
                            .map_err(|e| e.to_string())
                    }),
                None => Err("Registe uma conta antes de marcar.".into()),
            },
            Ok(Command::Act(gen_id, token, action)) => {
                engine.act(gen_id, token, action).map_err(|e| e.to_string())
            }
            Ok(Command::Error(e)) => Err(e.to_owned()),
        };
        if let Err(message) = result {
            eprintln!("Erro: {message}");
        }
        io::stdout().flush().map_err(|e| e.to_string())?;
    }
    drop(engine);
    println!("Motor encerrado.");
    Ok(())
}

#[derive(Default)]
enum Mode {
    #[default]
    Interactive,
    Doctor,
    SelfTest,
}

fn run() -> Result<(), String> {
    let mut mode = Mode::Interactive;
    let mut address = Ipv4Addr::LOCALHOST;
    let mut port = 0u16;
    let mut args = std::env::args().skip(1);
    while let Some(arg) = args.next() {
        match arg.as_str() {
            "--help" | "-h" => {
                println!("{USAGE}\n\n{COMMANDS}");
                return Ok(());
            }
            "--version" | "-V" => {
                println!("macrosip-cli {} (experimental)", env!("CARGO_PKG_VERSION"));
                return Ok(());
            }
            "--bind" => {
                address = args
                    .next()
                    .and_then(|s| s.parse().ok())
                    .filter(|ip| input::lab_ip(*ip))
                    .ok_or("Use --bind com um endereço IPv4 local de laboratório.")?;
            }
            "--port" => {
                port = args
                    .next()
                    .and_then(|s| s.parse().ok())
                    .ok_or("Porta UDP inválida.")?;
            }
            "doctor" if matches!(mode, Mode::Interactive) => mode = Mode::Doctor,
            "self-test" if matches!(mode, Mode::Interactive) => mode = Mode::SelfTest,
            _ => return Err("Argumentos inválidos. Consulte --help.".into()),
        }
    }
    let bind = address.to_string();
    if matches!(mode, Mode::SelfTest) {
        if Engine::open(1, &bind, port, true).is_ok() {
            return Err("A falha parcial injetada não foi detetada.".into());
        }
        for generation in 2..=3 {
            let engine = Engine::open(generation, &bind, port, false).map_err(|e| e.to_string())?;
            println!("geração={generation} inicializada");
            drop(engine);
            println!("geração={generation} destruída");
        }
        println!("Recuperação após falha parcial e dois ciclos completos: passou.");
        return Ok(());
    }
    let engine = Engine::open(1, &bind, port, false).map_err(|e| e.to_string())?;
    match mode {
        Mode::Doctor => {
            println!("{}", engine.doctor().map_err(|e| e.to_string())?);
            Ok(())
        }
        _ => interactive(engine),
    }
}

fn main() -> ExitCode {
    match run() {
        Ok(()) => ExitCode::SUCCESS,
        Err(e) => {
            eprintln!("MacroSIP: {e}");
            ExitCode::FAILURE
        }
    }
}
