// SPDX-License-Identifier: GPL-3.0-only
use macrosip_pjsip::{lab_authority as authority, valid_extension};
pub use macrosip_pjsip::{lab_dial_uri as dial_uri, lab_ip};
use std::io::{self, BufRead, IsTerminal, Write};
use std::sync::mpsc::SyncSender;

use macrosip_core::Action;

unsafe extern "C" {
    fn ms_terminal_init() -> i32;
    fn ms_terminal_stopped() -> i32;
    fn ms_terminal_echo(enabled: i32) -> i32;
}

pub fn install_interrupt_handler() -> bool {
    // SAFETY: called once on the main thread, before starting the input reader.
    unsafe { ms_terminal_init() == 0 }
}

pub fn interrupted() -> bool {
    // SAFETY: reads the native signal flag, without interacting with PJ.
    unsafe { ms_terminal_stopped() != 0 }
}

struct HiddenEcho;

impl HiddenEcho {
    fn enter() -> Result<Self, &'static str> {
        // SAFETY: only the input thread changes the mode of its stdin console.
        if unsafe { ms_terminal_echo(0) } == 0 {
            Ok(Self)
        } else {
            Err("Não foi possível ocultar a palavra-passe.")
        }
    }
}

impl Drop for HiddenEcho {
    fn drop(&mut self) {
        // SAFETY: restores the mode saved at start. The native exit hook also
        // covers termination while this input thread is still awaiting a line.
        unsafe { ms_terminal_echo(1) };
    }
}

// Intentionally has no Debug or Display implementation.
pub struct Account {
    pub server: String,
    pub user: String,
    pub password: String,
}

impl Drop for Account {
    fn drop(&mut self) {
        let mut bytes = std::mem::take(&mut self.password).into_bytes();
        bytes.fill(0);
        std::hint::black_box(bytes);
    }
}

pub enum Command {
    Account(Account),
    Register,
    Unregister,
    Status,
    Devices,
    Dial(String),
    Act(u64, u64, Action),
    Help,
    Quit,
    Error(&'static str),
}

fn action(verb: &str, id: &str) -> Option<Command> {
    let (generation, token) = id.split_once(':')?;
    let op = match verb {
        "answer" => Action::Answer,
        "reject" => Action::Reject,
        "cancel" => Action::Cancel,
        "hangup" => Action::Hangup,
        _ => return None,
    };
    Some(Command::Act(
        generation.parse().ok()?,
        token.parse().ok()?,
        op,
    ))
}

fn read_account<R: BufRead>(
    input: &mut R,
    user: &str,
    server: &str,
    tty: bool,
) -> Result<Command, &'static str> {
    let server = authority(server)
        .ok_or("Indique o endereço IPv4 privado da central e a porta UDP opcional.")?;
    if !valid_extension(user) {
        return Err("A extensão tem de ser numérica.");
    }
    let guard = if tty {
        Some(HiddenEcho::enter()?)
    } else {
        None
    };
    if tty {
        eprint!("Palavra-passe (oculta): ");
        let _ = io::stderr().flush();
    }
    let mut password = String::new();
    let count = input
        .read_line(&mut password)
        .map_err(|_| "Falha na leitura do segredo.")?;
    drop(guard);
    if tty {
        eprintln!();
    }
    while password.ends_with(['\r', '\n']) {
        password.pop();
    }
    if count == 0 || password.is_empty() || password.len() > 512 || password.contains('\0') {
        return Err("Palavra-passe de sessão em falta ou inválida.");
    }
    Ok(Command::Account(Account {
        server,
        user: user.to_owned(),
        password,
    }))
}

pub fn read_commands<R: BufRead>(mut input: R, tty: bool, tx: SyncSender<Command>) {
    loop {
        let mut line = String::new();
        if !matches!(input.read_line(&mut line), Ok(n) if n != 0) {
            break;
        }
        let words: Vec<_> = line.split_whitespace().collect();
        let cmd = match words.as_slice() {
            [] => continue,
            ["account", user, host] => {
                read_account(&mut input, user, host, tty).unwrap_or_else(Command::Error)
            }
            ["register"] => Command::Register,
            ["unregister"] => Command::Unregister,
            ["status"] => Command::Status,
            ["devices"] => Command::Devices,
            ["dial", dest] => Command::Dial(dest.to_string()),
            [verb, id] => action(verb, id).unwrap_or(Command::Error(
                "Comando ou identificador inválido. Use help.",
            )),
            ["help"] => Command::Help,
            ["quit"] | ["exit"] => break,
            _ => Command::Error("Comando inválido. Use help."),
        };
        if tx.send(cmd).is_err() {
            return;
        }
    }
    let _ = tx.send(Command::Quit);
}

pub fn spawn_reader(tx: SyncSender<Command>) -> io::Result<std::thread::JoinHandle<()>> {
    std::thread::Builder::new()
        .name("terminal".to_owned())
        .spawn(move || {
            let stdin = io::stdin();
            read_commands(stdin.lock(), stdin.is_terminal(), tx)
        })
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn restricts_destinations_to_configured_lab_registrar() {
        let host = authority("127.0.0.1").unwrap();
        assert_eq!(
            dial_uri("7102", &host),
            dial_uri("sip:7102@127.0.0.1", &host)
        );
        for uri in [
            "sip:7102@1.1.1.1",
            "7101\r\nTo:other",
            "sip:7102@127.0.0.1;transport=tcp",
            "",
        ] {
            assert!(dial_uri(uri, &host).is_err());
        }
        assert!(authority("0.0.0.0").is_none());
    }
}
