// SPDX-License-Identifier: GPL-3.0-only
//! Estado de uma sessão de terminal. Este módulo só recebe dados próprios.

use std::{error::Error, fmt};

/// Espaços de identificação separados para a aplicação e para o agente SIP.
pub const INCOMING_BIT: u64 = 1 << 63;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Registration {
    Offline,
    Creating,
    Created,
    Trying,
    Challenge,
    Registered { expires: u32 },
    Unregistering,
    Failed { sip: i32, local: i32 },
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum RegUpdate {
    Created,
    Trying,
    Challenge,
    Registered { expires: u32 },
    Offline,
    Failed { sip: i32, local: i32 },
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Dialog {
    Dialing,
    Incoming,
    Early,
    Connecting,
    Confirmed,
    Ending,
}

impl Dialog {
    fn progress(self) -> u8 {
        match self {
            Self::Dialing | Self::Incoming => 0,
            Self::Early => 1,
            Self::Connecting => 2,
            Self::Confirmed => 3,
            Self::Ending => 4,
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Direction {
    Capture,
    Playback,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Bridge {
    Disconnected,
    Connecting,
    Connected,
    Failed(i32),
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Action {
    Answer,
    Reject,
    Cancel,
    Hangup,
}

/// Eventos de uma geração do motor. O adaptador identifica a geração em apply().
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Event {
    Registration {
        account: u64,
        update: RegUpdate,
    },
    Incoming {
        account: u64,
        token: u64,
        native: i32,
    },
    Dialog {
        token: u64,
        native: i32,
        state: Dialog,
    },
    Media {
        token: u64,
        active: bool,
        send: bool,
        recv: bool,
    },
    Bridge {
        token: u64,
        direction: Direction,
        result: Bridge,
    },
    Ended {
        token: u64,
        sip: i32,
        local: i32,
    },
}

/// Resultado de uma tentativa, inclusive uma rejeição local antes do INVITE.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Ended {
    pub token: u64,
    pub native: Option<i32>,
    pub sip: i32,
    pub local: i32,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Call {
    pub token: u64,
    pub native: Option<i32>,
    pub dialog: Dialog,
    pub capture: Bridge,
    pub playback: Bridge,
    answered: bool,
    retry_end: Option<Action>,
    media_active: bool,
    send: bool,
    recv: bool,
}

impl Call {
    fn new(token: u64, dialog: Dialog, native: Option<i32>) -> Self {
        Self {
            token,
            dialog,
            native,
            capture: Bridge::Disconnected,
            playback: Bridge::Disconnected,
            answered: false,
            retry_end: None,
            media_active: false,
            send: false,
            recv: false,
        }
    }

    pub fn incoming(&self) -> bool {
        self.token & INCOMING_BIT != 0
    }

    /// Autorizações (captura, reprodução). O resultado físico de cada operação
    /// de ponte chega ao adaptador separadamente.
    pub fn desired_audio(&self) -> (bool, bool) {
        let active = self.dialog != Dialog::Ending && self.media_active;
        let may_send = self.dialog == Dialog::Confirmed && (!self.incoming() || self.answered);
        (active && self.send && may_send, active && self.recv)
    }

    fn set_action(&mut self, action: Action) -> Result<(), DomainError> {
        if self.dialog == Dialog::Ending && self.retry_end == Some(action) {
            self.retry_end = None;
            return Ok(());
        }
        let ringing = matches!(self.dialog, Dialog::Incoming | Dialog::Early);
        match action {
            Action::Answer if self.incoming() && ringing && !self.answered => {
                self.answered = true;
            }
            Action::Reject if self.incoming() && ringing && !self.answered => {
                self.dialog = Dialog::Ending;
            }
            // The final answer may cross a queued cancellation. The token still
            // identifies the same outgoing attempt; PJSUA chooses CANCEL or BYE.
            Action::Cancel if !self.incoming() && self.dialog != Dialog::Ending => {
                self.dialog = Dialog::Ending;
            }
            Action::Hangup
                if self.dialog == Dialog::Confirmed
                    || (self.incoming() && self.answered && self.dialog != Dialog::Ending) =>
            {
                self.dialog = Dialog::Ending;
            }
            _ => return Err(DomainError::InvalidAction),
        }
        Ok(())
    }

    fn set_dialog(&mut self, native: i32, dialog: Dialog) -> bool {
        if native < 0 || self.native.is_some_and(|id| id != native) {
            return false;
        }
        if (dialog == Dialog::Dialing && self.incoming())
            || (dialog == Dialog::Incoming && !self.incoming())
            || dialog.progress() < self.dialog.progress()
        {
            return false;
        }
        let changed = self.native.is_none() || self.dialog != dialog;
        self.native = Some(native);
        self.dialog = dialog;
        changed
    }

    fn set_bridge(&mut self, direction: Direction, result: Bridge) -> bool {
        let (send, receive) = self.desired_audio();
        let (permitted, current) = match direction {
            Direction::Capture => (send, &mut self.capture),
            Direction::Playback => (receive, &mut self.playback),
        };
        // Uma confirmação antiga não pode voltar a autorizar a porta do
        // microfone após cancelamento, perda de media ou mudança de direção.
        if !permitted && matches!(result, Bridge::Connecting | Bridge::Connected) {
            return false;
        }
        if *current == result {
            return false;
        }
        *current = result;
        true
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum DomainError {
    Busy,
    NotRegistered,
    NoAccount,
    StaleCall,
    InvalidAction,
    Closing,
    IdExhausted,
}

impl fmt::Display for DomainError {
    fn fmt(&self, out: &mut fmt::Formatter<'_>) -> fmt::Result {
        out.write_str(match self {
            Self::Busy => "já existe uma chamada",
            Self::NotRegistered => "a conta não tem um registo ativo",
            Self::NoAccount => "não existe uma conta para desregistar",
            Self::StaleCall => "a chamada já terminou ou pertence a outra sessão",
            Self::InvalidAction => "ação indisponível neste estado da chamada",
            Self::Closing => "o motor está a encerrar",
            Self::IdExhausted => "identificadores de sessão esgotados",
        })
    }
}

impl Error for DomainError {}

#[derive(Debug)]
pub struct Core {
    epoch: u64,
    account_epoch: u64,
    wants_registration: bool,
    registration: Registration,
    call: Option<Call>,
    next_outgoing: u64,
    last_incoming: u64,
    last_end: Option<Ended>,
    closing: bool,
}

impl Core {
    pub fn new(engine_epoch: u64) -> Self {
        Self {
            epoch: engine_epoch,
            account_epoch: 0,
            wants_registration: false,
            registration: Registration::Offline,
            call: None,
            next_outgoing: 1,
            last_incoming: 0,
            last_end: None,
            closing: false,
        }
    }

    pub fn epoch(&self) -> u64 {
        self.epoch
    }
    pub fn account_epoch(&self) -> u64 {
        self.account_epoch
    }
    pub fn registration(&self) -> &Registration {
        &self.registration
    }
    pub fn call(&self) -> Option<&Call> {
        self.call.as_ref()
    }
    pub fn last_end(&self) -> Option<&Ended> {
        self.last_end.as_ref()
    }

    fn check_idle(&self) -> Result<(), DomainError> {
        if self.closing {
            Err(DomainError::Closing)
        } else if self.call.is_some() {
            Err(DomainError::Busy)
        } else {
            Ok(())
        }
    }

    pub fn begin_register(&mut self) -> Result<u64, DomainError> {
        self.check_idle()?;
        self.account_epoch = self
            .account_epoch
            .checked_add(1)
            .ok_or(DomainError::IdExhausted)?;
        self.wants_registration = true;
        self.registration = Registration::Creating;
        Ok(self.account_epoch)
    }

    pub fn begin_unregister(&mut self) -> Result<u64, DomainError> {
        self.check_idle()?;
        if !self.wants_registration {
            return Err(DomainError::NoAccount);
        }
        self.wants_registration = false;
        self.registration = Registration::Unregistering;
        Ok(self.account_epoch)
    }

    pub fn begin_dial(&mut self) -> Result<u64, DomainError> {
        self.check_idle()?;
        if !matches!(self.registration, Registration::Registered { .. }) {
            return Err(DomainError::NotRegistered);
        }
        let token = self.next_outgoing;
        if token >= INCOMING_BIT {
            return Err(DomainError::IdExhausted);
        }
        self.next_outgoing += 1;
        self.call = Some(Call::new(token, Dialog::Dialing, None));
        Ok(token)
    }

    pub fn begin_action(&mut self, token: u64, action: Action) -> Result<(), DomainError> {
        if self.closing {
            return Err(DomainError::Closing);
        }
        self.call
            .as_mut()
            .filter(|c| c.token == token)
            .ok_or(DomainError::StaleCall)?
            .set_action(action)
    }

    /// Para consumidores que enfileiram comandos entre recriações do motor.
    pub fn begin_action_in(
        &mut self,
        epoch: u64,
        token: u64,
        action: Action,
    ) -> Result<(), DomainError> {
        if epoch != self.epoch {
            return Err(DomainError::StaleCall);
        }
        self.begin_action(token, action)
    }

    /// Uma falha síncrona permite repetir o pedido. Falhar ao desligar nunca
    /// revoga a intenção de terminar nem volta a autorizar o microfone.
    pub fn action_failed(&mut self, epoch: u64, token: u64, action: Action) {
        if self.closing || epoch != self.epoch {
            return;
        }
        if let Some(call) = self.call.as_mut().filter(|c| c.token == token) {
            if action == Action::Answer {
                call.answered = false;
            } else if call.dialog == Dialog::Ending {
                call.retry_end = Some(action);
            }
        }
    }

    pub fn begin_shutdown(&mut self) {
        self.closing = true;
        self.wants_registration = false;
        if let Some(call) = &mut self.call {
            call.dialog = Dialog::Ending;
        }
    }

    fn registration_event(&mut self, account: u64, update: RegUpdate) -> bool {
        if account == 0 || account != self.account_epoch {
            return false;
        }
        let next = match update {
            RegUpdate::Offline => Registration::Offline,
            RegUpdate::Failed { sip, local } => Registration::Failed { sip, local },
            _ if !self.wants_registration => return false,
            // A criação síncrona pode regressar depois de um callback de registo.
            RegUpdate::Created if self.registration == Registration::Creating => {
                Registration::Created
            }
            RegUpdate::Created => return false,
            RegUpdate::Trying => Registration::Trying,
            RegUpdate::Challenge => Registration::Challenge,
            RegUpdate::Registered { expires: 0 } => Registration::Offline,
            RegUpdate::Registered { expires } => Registration::Registered { expires },
        };
        if next == self.registration {
            return false;
        }
        self.registration = next;
        true
    }

    /// Devolve true apenas quando o evento alterou esta sessão.
    pub fn apply(&mut self, engine_epoch: u64, event: Event) -> bool {
        if engine_epoch != self.epoch {
            return false;
        }
        match event {
            Event::Registration { account, update } => self.registration_event(account, update),
            Event::Incoming {
                account,
                token,
                native,
            } => {
                if self.closing
                    || account != self.account_epoch
                    || !self.wants_registration
                    || token & INCOMING_BIT == 0
                    || token <= self.last_incoming
                    || native < 0
                {
                    return false;
                }
                // O replay de uma entrada rejeitada por ocupado também é tardio.
                self.last_incoming = token;
                if self.call.is_some() {
                    return false;
                }
                self.call = Some(Call::new(token, Dialog::Incoming, Some(native)));
                true
            }
            Event::Dialog {
                token,
                native,
                state,
            } => self
                .call
                .as_mut()
                .filter(|c| c.token == token)
                .is_some_and(|c| c.set_dialog(native, state)),
            Event::Media {
                token,
                active,
                send,
                recv,
            } => {
                let Some(call) = self.call.as_mut().filter(|c| c.token == token) else {
                    return false;
                };
                if (active, send, recv) == (call.media_active, call.send, call.recv) {
                    return false;
                }
                call.media_active = active;
                call.send = send;
                call.recv = recv;
                true
            }
            Event::Bridge {
                token,
                direction,
                result,
            } => self
                .call
                .as_mut()
                .filter(|c| c.token == token)
                .is_some_and(|c| c.set_bridge(direction, result)),
            Event::Ended { token, sip, local } => {
                let Some(call) = &self.call else {
                    return false;
                };
                if call.token != token {
                    return false;
                }
                self.last_end = Some(Ended {
                    token,
                    native: call.native,
                    sip,
                    local,
                });
                self.call = None;
                true
            }
        }
    }
}
