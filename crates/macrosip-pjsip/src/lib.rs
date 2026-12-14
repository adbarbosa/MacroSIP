// SPDX-License-Identifier: GPL-3.0-only
//! Adaptador de sessão da PoC. Uma única thread cria, comanda e destrói PJ.
//! Os callbacks só copiam eventos fixos para um canal sem limite de capacidade.
//! O consumidor nunca mantém um bloqueio desse canal ao entrar em PJSUA.

use macrosip_core::{Action, Bridge, Core, Dialog, Direction, DomainError, Event, RegUpdate};
use macrosip_pjsip_sys as sys;
use std::ffi::{CStr, CString, c_char, c_void};
use std::fmt;
use std::marker::PhantomData;
use std::net::{Ipv4Addr, SocketAddrV4};
use std::panic::catch_unwind;
use std::rc::Rc;
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::{Arc, mpsc};

#[derive(Debug)]
pub enum Error {
    Domain(DomainError),
    Invalid(&'static str),
    Native {
        operation: &'static str,
        status: i32,
    },
}

impl From<DomainError> for Error {
    fn from(value: DomainError) -> Self {
        Self::Domain(value)
    }
}

impl fmt::Display for Error {
    fn fmt(&self, out: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::Domain(e) => e.fmt(out),
            Self::Invalid(message) => out.write_str(message),
            Self::Native {
                operation: "marcar",
                status: 70011,
            } => out.write_str("marcar: slot SIP ainda ocupado (pj=70011). Repita a tentativa."),
            Self::Native { operation, status } => write!(out, "{operation}: pj={status}"),
        }
    }
}

impl std::error::Error for Error {}

fn checked(operation: &'static str, status: i32) -> Result<(), Error> {
    if status == 0 {
        Ok(())
    } else {
        Err(Error::Native { operation, status })
    }
}

// Validar antes da cópia evita que um NulError conserve o segredo na mensagem
// de erro. Reservar uma só vez evita a realocação ao adicionar o terminador.
struct Secret(Vec<u8>);
impl Secret {
    fn new(password: &str) -> Result<Self, Error> {
        if password.is_empty() || password.len() > 512 || password.as_bytes().contains(&0) {
            return Err(Error::Invalid("Palavra-passe de sessão inválida."));
        }
        let mut bytes = Vec::with_capacity(password.len() + 1);
        bytes.extend_from_slice(password.as_bytes());
        bytes.push(0);
        Ok(Self(bytes))
    }
}
impl Drop for Secret {
    fn drop(&mut self) {
        self.0.fill(0);
        std::hint::black_box(&mut self.0);
    }
}

static IN_USE: AtomicBool = AtomicBool::new(false);
static LAST_GENERATION: AtomicU64 = AtomicU64::new(0);

struct Lease;
impl Lease {
    fn acquire(generation: u64) -> Result<Self, Error> {
        IN_USE
            .compare_exchange(false, true, Ordering::Acquire, Ordering::Relaxed)
            .map_err(|_| Error::Invalid("Já existe um motor neste processo."))?;
        let lease = Self;
        if generation <= LAST_GENERATION.load(Ordering::Relaxed) {
            return Err(Error::Invalid("A geração tem de ser nova e crescente."));
        }
        Ok(lease)
    }
}
impl Drop for Lease {
    fn drop(&mut self) {
        IN_USE.store(false, Ordering::Release);
    }
}

// SAFETY (chamador C): context é Arc::as_ptr de um Sender válido até terminar
// ms_close; event aponta para um MsEvent alinhado e inicializado durante esta
// invocação. O endereço da pilha nativa nunca sai deste callback.
unsafe extern "C" fn enqueue(context: *mut c_void, event: *const sys::MsEvent) {
    if context.is_null() || event.is_null() {
        return;
    }
    let _ = catch_unwind(|| {
        // SAFETY: o produtor é partilhável entre threads, e a ABI garante o
        // tempo de vida das duas referências. MsEvent é Copy e não tem ponteiros.
        let (sender, event) = unsafe { (&*context.cast::<mpsc::Sender<sys::MsEvent>>(), *event) };
        let _ = sender.send(event);
    });
}

pub fn lab_ip(address: Ipv4Addr) -> bool {
    address.is_loopback() || address.is_private() || address.is_link_local()
}

pub fn lab_authority(server: &str) -> Option<String> {
    let endpoint: SocketAddrV4 = server
        .parse()
        .or_else(|_| {
            server
                .parse::<Ipv4Addr>()
                .map(|ip| SocketAddrV4::new(ip, 5060))
        })
        .ok()?;
    (lab_ip(*endpoint.ip()) && endpoint.port() != 0).then(|| endpoint.to_string())
}

pub fn valid_extension(user: &str) -> bool {
    !user.is_empty() && user.len() <= 32 && user.bytes().all(|c| c.is_ascii_digit())
}

pub fn lab_dial_uri(destination: &str, server: &str) -> Result<String, &'static str> {
    let server = lab_authority(server).ok_or("Central de laboratório inválida.")?;
    let user = if let Some(uri) = destination.strip_prefix("sip:") {
        let (user, host) = uri.split_once('@').ok_or("URI SIP inválido.")?;
        if lab_authority(host).as_ref() != Some(&server) {
            return Err("O destino tem de pertencer à central de laboratório configurada.");
        }
        user
    } else {
        destination
    };
    if !valid_extension(user) {
        return Err("Extensão ou URI SIP inválido.");
    }
    Ok(format!("sip:{user}@{server}"))
}

fn detail(raw: &[c_char]) -> String {
    let bytes: Vec<u8> = raw
        .iter()
        .take_while(|&&c| c != 0)
        .map(|&c| c as u8)
        .collect();
    String::from_utf8_lossy(&bytes)
        .chars()
        .filter(|c| !c.is_control())
        .collect()
}

// O estado apresentado é o do evento que passou os filtros do domínio. O
// mesmo diálogo Early pode receber 180 e 183, com SDP e codec diferentes.
#[derive(Default)]
struct Diagnostics {
    last_signal: Option<(u64, i32, i32)>,
    last_media: Option<(u64, i32, i32, i32, String)>,
}

impl Diagnostics {
    fn event(&mut self, core: &mut Core, e: sys::MsEvent) -> Option<String> {
        if e.generation != core.epoch()
            || e.account_epoch == 0
            || e.account_epoch != core.account_epoch()
        {
            return None;
        }
        if e.kind == sys::MS_REG {
            let update = match e.state {
                sys::MS_REG_START => RegUpdate::Trying,
                sys::MS_REG_CHALLENGE => RegUpdate::Challenge,
                sys::MS_REG_ONLINE if e.expiry > 0 => RegUpdate::Registered {
                    expires: e.expiry as u32,
                },
                sys::MS_REG_OFFLINE => RegUpdate::Offline,
                sys::MS_REG_FAILED | sys::MS_REG_ONLINE => RegUpdate::Failed {
                    sip: e.sip_code,
                    local: e.pj_status,
                },
                // begin_unregister já anunciou Unregistering.
                _ => return None,
            };
            let reason = match (update, e.sip_code) {
                (RegUpdate::Failed { .. }, 401 | 407) => " motivo=autenticação recusada",
                (RegUpdate::Failed { .. }, 403) => " motivo=registo recusado",
                (RegUpdate::Failed { .. }, 408 | 504) => " motivo=sem resposta dentro do prazo",
                (RegUpdate::Failed { .. }, 503) => " motivo=serviço indisponível",
                (RegUpdate::Failed { local, .. }, _) if local != 0 => {
                    " motivo=falha local de registo"
                }
                _ => "",
            };
            return core
                .apply(
                    e.generation,
                    Event::Registration {
                        account: e.account_epoch,
                        update,
                    },
                )
                .then(|| {
                    format!(
                        "registo={:?} perfil={} sip={} pj={} expira={}{reason}",
                        core.registration(),
                        e.account_epoch,
                        e.sip_code,
                        e.pj_status,
                        e.expiry
                    )
                });
        }
        if e.kind == sys::MS_CALL && e.state == sys::MS_INCOMING {
            if !core.apply(
                e.generation,
                Event::Incoming {
                    account: e.account_epoch,
                    token: e.token,
                    native: e.native_id,
                },
            ) {
                return None;
            }
        } else {
            let call = core.call()?;
            if call.token != e.token
                || call
                    .native
                    .zip((e.native_id >= 0).then_some(e.native_id))
                    .is_some_and(|(current, native)| current != native)
            {
                return None;
            }
        }

        let id = format!("chamada={}:{}", e.generation, e.token);
        match e.kind {
            sys::MS_CALL => {
                let state = match e.state {
                    sys::MS_INCOMING => Dialog::Incoming,
                    sys::MS_DIALING => Dialog::Dialing,
                    sys::MS_EARLY => Dialog::Early,
                    sys::MS_CONNECTING => Dialog::Connecting,
                    sys::MS_CONFIRMED => Dialog::Confirmed,
                    sys::MS_DISCONNECTED => {
                        core.apply(
                            e.generation,
                            Event::Ended {
                                token: e.token,
                                sip: e.sip_code,
                                local: e.pj_status,
                            },
                        );
                        self.last_signal = None;
                        self.last_media = None;
                        let reason = match e.sip_code {
                            200..=299 => "diálogo atendido e terminado",
                            404 => "extensão inexistente",
                            408 => "sem resposta dentro do prazo",
                            480 => "destino indisponível",
                            486 => "destino ocupado ou chamada rejeitada",
                            487 => "tentativa cancelada",
                            488 => "media recusada na negociação SDP",
                            503 => "serviço indisponível",
                            _ => "consultar códigos SIP e PJ",
                        };
                        return Some(format!(
                            "{id} estado=Disconnected nativo={} sip={} pj={} motivo={reason}",
                            e.native_id, e.sip_code, e.pj_status
                        ));
                    }
                    _ => return None,
                };
                core.apply(
                    e.generation,
                    Event::Dialog {
                        token: e.token,
                        native: e.native_id,
                        state,
                    },
                );
                if core.call()?.dialog != state
                    || self.last_signal == Some((e.token, e.state, e.sip_code))
                {
                    return None;
                }
                self.last_signal = Some((e.token, e.state, e.sip_code));
                let mut line = format!(
                    "{id} estado={state:?} nativo={} sip={} pj={}",
                    e.native_id, e.sip_code, e.pj_status
                );
                if e.state == sys::MS_INCOMING {
                    let user = detail(&e.detail);
                    if !user.is_empty() && user.bytes().all(|c| c.is_ascii_digit()) {
                        line.push_str(&format!(" origem={user}"));
                    }
                }
                Some(line)
            }
            sys::MS_MEDIA => {
                let active = e.state == 1;
                let send = e.direction & 1 != 0;
                let recv = e.direction & 2 != 0;
                core.apply(
                    e.generation,
                    Event::Media {
                        token: e.token,
                        active,
                        send,
                        recv,
                    },
                );
                let codec = detail(&e.detail);
                let current = (e.token, e.state, e.direction, e.slot, codec.clone());
                if self.last_media.as_ref() == Some(&current) {
                    return None;
                }
                self.last_media = Some(current);
                let media = if active { "ativa" } else { "inativa" };
                Some(format!(
                    "{id} media={media} envio={send} rececao={recv} slot={} codec={codec} pj={}",
                    e.slot, e.pj_status
                ))
            }
            sys::MS_BRIDGE | sys::MS_DEVICE => {
                if e.kind == sys::MS_DEVICE {
                    let label = match e.direction {
                        0 => "relogio",
                        1 => "captura",
                        2 => "reproducao",
                        3 => "duplex",
                        _ => return None,
                    };
                    let info = detail(&e.detail);
                    return Some(format!(
                        "{id} dispositivo_{label}={} pj={} {info}",
                        e.state, e.pj_status
                    ));
                }
                let (direction, label) = match e.direction {
                    1 => (Direction::Capture, "captura"),
                    2 => (Direction::Playback, "reproducao"),
                    _ => return None,
                };
                let result = match e.state {
                    0 => Bridge::Disconnected,
                    1 => Bridge::Connected,
                    2 => Bridge::Connecting,
                    3 => Bridge::Failed(e.pj_status),
                    _ => return None,
                };
                core.apply(
                    e.generation,
                    Event::Bridge {
                        token: e.token,
                        direction,
                        result,
                    },
                )
                .then(|| format!("{id} {label}={result:?} slot={} pj={}", e.slot, e.pj_status))
            }
            _ => None,
        }
    }
}

/// Dono exclusivo de uma instância PJSUA. O marcador Rc torna o motor !Send e
/// !Sync. As cópias de registo que PJSUA possui vivem até retirar a conta.
/// A geração é crescente dentro do mesmo processo.
pub struct Engine {
    core: Core,
    server: Option<String>,
    _sender: Arc<mpsc::Sender<sys::MsEvent>>,
    receiver: mpsc::Receiver<sys::MsEvent>,
    diagnostics: Diagnostics,
    pending: Vec<String>,
    _owner_thread: PhantomData<Rc<()>>,
    _lease: Lease,
}

impl Engine {
    pub fn open(
        generation: u64,
        bind: &str,
        port: u16,
        fail_after_init: bool,
    ) -> Result<Self, Error> {
        if !bind.parse::<Ipv4Addr>().is_ok_and(lab_ip) {
            return Err(Error::Invalid(
                "O endereço local tem de pertencer à rede de laboratório.",
            ));
        }
        let bind = CString::new(bind).map_err(|_| Error::Invalid("Endereço local inválido."))?;
        let lease = Lease::acquire(generation)?;
        let (sender, receiver) = mpsc::channel();
        let sender = Arc::new(sender);
        let context = Arc::as_ptr(&sender).cast_mut().cast();
        // SAFETY: só o dono da licença global pode usar PJSUA. O contexto
        // permanece estável até ao fim de ms_close (incluindo rollback em C);
        // bind é emprestado apenas nesta chamada.
        let status = unsafe {
            sys::ms_open(
                generation,
                bind.as_ptr(),
                port,
                fail_after_init.into(),
                enqueue,
                context,
            )
        };
        checked("arrancar motor", status)?;
        LAST_GENERATION.store(generation, Ordering::Relaxed);
        Ok(Self {
            core: Core::new(generation),
            server: None,
            _sender: sender,
            receiver,
            diagnostics: Diagnostics::default(),
            pending: Vec::new(),
            _owner_thread: PhantomData,
            _lease: lease,
        })
    }

    pub fn core(&self) -> &Core {
        &self.core
    }

    fn collect(&mut self) {
        for event in self.receiver.try_iter() {
            if let Some(line) = self.diagnostics.event(&mut self.core, event) {
                self.pending.push(line);
            }
        }
    }

    pub fn poll(&mut self, timeout_ms: u32) -> Result<Vec<String>, Error> {
        // SAFETY: a chamada corre na thread dona, enquanto o motor existe.
        let status = unsafe { sys::ms_poll(timeout_ms) };
        self.collect();
        checked("processar eventos", status)?;
        Ok(std::mem::take(&mut self.pending))
    }

    pub fn doctor(&self) -> Result<String, Error> {
        let mut buf = vec![0u8; 65536];
        // SAFETY: o buffer mutável tem a capacidade indicada. O diagnóstico
        // não retém o endereço. Validamos o terminador dentro desses limites.
        let status = unsafe { sys::ms_doctor(buf.as_mut_ptr().cast(), buf.len()) };
        checked("diagnosticar motor e dispositivos", status)?;
        let text = CStr::from_bytes_until_nul(&buf)
            .map_err(|_| Error::Invalid("Diagnóstico nativo incompleto."))?;
        Ok(text.to_string_lossy().into_owned())
    }

    pub fn register(&mut self, server: &str, user: &str, password: &str) -> Result<(), Error> {
        let authority =
            lab_authority(server).ok_or(Error::Invalid("Central de laboratório inválida."))?;
        let server =
            CString::new(authority.as_str()).map_err(|_| Error::Invalid("Central inválida."))?;
        if !valid_extension(user) {
            return Err(Error::Invalid("Extensão inválida."));
        }
        let user = CString::new(user).map_err(|_| Error::Invalid("Extensão inválida."))?;
        let secret = Secret::new(password)?;
        self.collect();
        let account = self.core.begin_register()?;
        // SAFETY: estas três cadeias terminam em NUL, permanecem vivas até ao
        // retorno e o contrato ms_register copia os dados de conta necessários.
        let status = unsafe {
            sys::ms_register(
                account,
                server.as_ptr(),
                user.as_ptr(),
                secret.0.as_ptr().cast(),
            )
        };
        drop(secret);
        self.server = (status == 0).then_some(authority);
        if status != 0 {
            self.collect();
        }
        let update = if status == 0 {
            RegUpdate::Created
        } else {
            RegUpdate::Failed {
                sip: 0,
                local: status,
            }
        };
        if self
            .core
            .apply(self.core.epoch(), Event::Registration { account, update })
        {
            self.pending.push(format!(
                "registo={:?} perfil={account} sip=0 pj={status} expira=0",
                self.core.registration()
            ));
        }
        self.collect();
        checked("criar conta ou iniciar registo", status)
    }

    pub fn unregister(&mut self) -> Result<(), Error> {
        self.collect();
        let account = self.core.begin_unregister()?;
        self.pending
            .push(format!("registo=Unregistering perfil={account}"));
        // SAFETY: chamada na thread dona com a época atual; C também a valida.
        let status = unsafe { sys::ms_unregister(account) };
        self.collect();
        if status != 0 {
            self.core.apply(
                self.core.epoch(),
                Event::Registration {
                    account,
                    update: RegUpdate::Failed {
                        sip: 0,
                        local: status,
                    },
                },
            );
        }
        checked("desregistar conta", status)
    }

    pub fn dial(&mut self, uri: &str) -> Result<u64, Error> {
        let server = self.server.as_deref().ok_or(DomainError::NotRegistered)?;
        let uri = lab_dial_uri(uri, server).map_err(Error::Invalid)?;
        let uri = CString::new(uri).map_err(|_| Error::Invalid("URI SIP inválido."))?;
        self.collect();
        let token = self.core.begin_dial()?;
        // SAFETY: C tem acesso à cadeia apenas até ao retorno, e usa cópias
        // próprias para o diálogo. A reserva lógica antecede callbacks reentrantes.
        let status = unsafe { sys::ms_dial(self.core.account_epoch(), token, uri.as_ptr()) };
        self.collect();
        if status != 0
            && self.core.apply(
                self.core.epoch(),
                Event::Ended {
                    token,
                    sip: 0,
                    local: status,
                },
            )
        {
            self.pending.push(format!(
                "chamada={}:{} estado=Disconnected sip=0 pj={status}",
                self.core.epoch(),
                token
            ));
        }
        checked("marcar", status)?;
        Ok(token)
    }

    pub fn act(&mut self, generation: u64, token: u64, action: Action) -> Result<(), Error> {
        self.collect();
        self.core.begin_action_in(generation, token, action)?;
        // SAFETY: chamada no dono, após validar a geração e o token. O C
        // verifica a associação antes de resolver o ID temporário de PJSUA.
        let status = unsafe {
            match action {
                Action::Answer => sys::ms_answer(token),
                Action::Reject => sys::ms_reject(token),
                Action::Cancel | Action::Hangup => sys::ms_hangup(token),
            }
        };
        if status != 0 {
            self.core.action_failed(generation, token, action);
        }
        self.collect();
        checked("comando de chamada", status)
    }
}
impl Drop for Engine {
    fn drop(&mut self) {
        self.core.begin_shutdown();
        // SAFETY: Drop corre na thread dona. O sender e receiver permanecem
        // válidos mesmo para callbacks durante destroy; C para os produtores
        // antes do retorno. O próximo dono só adquire a licença após este Drop.
        unsafe { sys::ms_close() };
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use macrosip_core::{INCOMING_BIT, Registration};

    fn event(core: &Core, kind: i32, state: i32, token: u64) -> sys::MsEvent {
        sys::MsEvent {
            generation: core.epoch(),
            account_epoch: core.account_epoch(),
            token,
            kind,
            state,
            native_id: 0,
            sip_code: 0,
            pj_status: 0,
            expiry: 0,
            direction: 0,
            slot: -1,
            incoming: 0,
            detail: [0; 128],
        }
    }

    fn registered() -> Core {
        let mut core = Core::new(1);
        let account = core.begin_register().unwrap();
        core.apply(
            1,
            Event::Registration {
                account,
                update: RegUpdate::Registered { expires: 120 },
            },
        );
        core
    }

    #[test]
    fn copied_callbacks_survive_stack_reuse_and_reentrant_command() {
        let mut core = registered();
        let token = core.begin_dial().unwrap();
        let (sender, receiver) = mpsc::channel::<sys::MsEvent>();
        let context = (&sender as *const mpsc::Sender<sys::MsEvent>)
            .cast_mut()
            .cast();
        let mut native = event(&core, sys::MS_CALL, sys::MS_EARLY, token);
        native.sip_code = 180;
        // SAFETY: reproduz uma emissão dentro de ms_dial com contexto e evento
        // válidos durante o callback, antes do retorno do comando ao dono.
        unsafe { enqueue(context, &native) };
        native.sip_code = 183;
        // SAFETY: o mesmo buffer pertence agora a outra resposta provisória.
        unsafe { enqueue(context, &native) };
        let mut diag = Diagnostics::default();
        for code in [180, 183] {
            let line = diag.event(&mut core, receiver.try_recv().unwrap()).unwrap();
            assert!(line.contains("estado=Early"));
            assert!(line.contains(&format!("sip={code}")));
        }
        assert!(diag.event(&mut core, native).is_none());
    }

    #[test]
    fn retired_account_and_engine_cannot_change_registration() {
        let mut core = registered();
        let mut diag = Diagnostics::default();
        let mut old = event(&core, sys::MS_REG, sys::MS_REG_ONLINE, 0);
        old.expiry = 120;
        let new_account = core.begin_register().unwrap();
        assert!(diag.event(&mut core, old).is_none());
        old.account_epoch = new_account;
        old.generation += 1;
        assert!(diag.event(&mut core, old).is_none());
        assert_eq!(*core.registration(), Registration::Creating);
    }

    #[test]
    #[ignore = "opens two real PJPROJECT engines on loopback; injects synthetic call events"]
    fn stale_callback_after_native_engine_recreation() {
        // A sinalização é sintetizada. Os dois arranques, polls e fechos usam PJ real.
        let open_call = |generation| {
            let mut engine = Engine::open(generation, "127.0.0.1", 0, false).unwrap();
            let account = engine.core.begin_register().unwrap();
            assert!(engine.core.apply(
                generation,
                Event::Registration {
                    account,
                    update: RegUpdate::Registered { expires: 120 },
                },
            ));
            let token = engine.core.begin_dial().unwrap();
            assert!(engine.core.apply(
                generation,
                Event::Dialog {
                    token,
                    native: 0,
                    state: Dialog::Confirmed
                },
            ));
            (engine, token)
        };
        let (first, token) = open_call(101);
        let mut delayed = event(&first.core, sys::MS_CALL, sys::MS_DISCONNECTED, token);
        delayed.sip_code = 200;
        drop(first);

        let (mut second, new_token) = open_call(102);
        assert_eq!(token, new_token);
        assert_eq!(delayed.account_epoch, second.core.account_epoch());
        assert_eq!(second.core.call().unwrap().native, Some(delayed.native_id));
        let context = Arc::as_ptr(&second._sender).cast_mut().cast();
        // SAFETY: o contexto pertence ao segundo motor vivo; delayed é uma cópia
        // por valor que sobreviveu ao fecho do primeiro. Não se usa o contexto antigo.
        unsafe { enqueue(context, &delayed) };
        assert!(second.poll(0).unwrap().is_empty());
        assert_eq!(second.core.call().unwrap().dialog, Dialog::Confirmed);

        // Controlo positivo: só a geração muda e o mesmo evento termina a chamada.
        delayed.generation = second.core.epoch();
        // SAFETY: contexto e evento continuam válidos até o callback regressar.
        unsafe { enqueue(context, &delayed) };
        let lines = second.poll(0).unwrap();
        assert_eq!(lines.len(), 1);
        assert!(lines[0].contains("estado=Disconnected"));
        assert!(second.core.call().is_none());
    }

    #[test]
    fn terminal_is_unique_and_old_slot_cannot_end_next_call() {
        let mut core = registered();
        let first = core.begin_dial().unwrap();
        let mut diag = Diagnostics::default();
        let end = event(&core, sys::MS_CALL, sys::MS_DISCONNECTED, first);
        assert!(
            diag.event(&mut core, end)
                .unwrap()
                .contains("estado=Disconnected")
        );
        assert!(diag.event(&mut core, end).is_none());
        let next = core.begin_dial().unwrap();
        let progress = event(&core, sys::MS_CALL, sys::MS_DIALING, next);
        assert!(diag.event(&mut core, progress).is_some());
        assert!(diag.event(&mut core, end).is_none());
        let mut wrong_slot = event(&core, sys::MS_CALL, sys::MS_DISCONNECTED, next);
        wrong_slot.native_id = 1;
        assert!(diag.event(&mut core, wrong_slot).is_none());
        assert_eq!(core.call().unwrap().token, next);
    }

    #[test]
    fn receive_only_until_answer_and_confirmation_then_ignore_late_bridge() {
        let mut core = registered();
        let token = INCOMING_BIT | 1;
        let mut diag = Diagnostics::default();
        let incoming = event(&core, sys::MS_CALL, sys::MS_INCOMING, token);
        assert!(diag.event(&mut core, incoming).is_some());
        let mut media = event(&core, sys::MS_MEDIA, 1, token);
        media.direction = 3;
        diag.event(&mut core, media);
        let mut bridge = event(&core, sys::MS_BRIDGE, 1, token);
        bridge.direction = 1;
        assert!(diag.event(&mut core, bridge).is_none());
        bridge.direction = 2;
        assert!(
            diag.event(&mut core, bridge)
                .unwrap()
                .contains("reproducao=Connected")
        );
        core.begin_action(token, Action::Answer).unwrap();
        bridge.direction = 1;
        assert!(diag.event(&mut core, bridge).is_none());
        let confirmed = event(&core, sys::MS_CALL, sys::MS_CONFIRMED, token);
        diag.event(&mut core, confirmed);
        assert!(
            diag.event(&mut core, bridge)
                .unwrap()
                .contains("captura=Connected")
        );
        core.begin_action(token, Action::Hangup).unwrap();
        assert!(diag.event(&mut core, bridge).is_none());
    }

    #[test]
    fn invalid_secret_and_uri_are_not_reflected_in_errors() {
        let synthetic = format!("{}\0{}", "conteudo", std::process::id());
        let error = Secret::new(&synthetic).err().unwrap().to_string();
        assert!(!error.contains("conteudo"));
        let error = lab_dial_uri(&synthetic, "127.0.0.1").unwrap_err();
        assert!(!error.contains("conteudo"));
        assert_eq!(
            lab_dial_uri("7102", "127.0.0.1").unwrap(),
            "sip:7102@127.0.0.1:5060"
        );
        assert!(lab_dial_uri("sip:7102@127.0.0.2", "127.0.0.1").is_err());
    }
}
