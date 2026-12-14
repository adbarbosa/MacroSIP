// SPDX-License-Identifier: GPL-3.0-only
use macrosip_core::{
    Action, Bridge, Core, Dialog, Direction, DomainError, Event, INCOMING_BIT, RegUpdate,
    Registration,
};

const ENGINE: u64 = 7;

fn online() -> Core {
    let mut core = Core::new(ENGINE);
    let account = core.begin_register().unwrap();
    core.apply(
        ENGINE,
        Event::Registration {
            account,
            update: RegUpdate::Registered { expires: 60 },
        },
    );
    core
}

fn register(core: &mut Core, account: u64, update: RegUpdate) -> bool {
    core.apply(ENGINE, Event::Registration { account, update })
}

fn media(core: &mut Core, token: u64, active: bool, send: bool, recv: bool) {
    core.apply(
        ENGINE,
        Event::Media {
            token,
            active,
            send,
            recv,
        },
    );
}

fn dialog(core: &mut Core, token: u64, state: Dialog) -> bool {
    core.apply(
        ENGINE,
        Event::Dialog {
            token,
            native: 0,
            state,
        },
    )
}

fn incoming(core: &mut Core, sequence: u64) -> bool {
    core.apply(
        ENGINE,
        Event::Incoming {
            account: core.account_epoch(),
            token: INCOMING_BIT | sequence,
            native: 0,
        },
    )
}

#[test]
fn distinguishes_creation_challenge_failure_timeout_and_new_registration() {
    let mut core = Core::new(ENGINE);
    assert_eq!(core.begin_dial(), Err(DomainError::NotRegistered));
    let a = core.begin_register().unwrap();
    for (event, expected) in [
        (RegUpdate::Created, Registration::Created),
        (RegUpdate::Trying, Registration::Trying),
        (RegUpdate::Challenge, Registration::Challenge),
        (
            RegUpdate::Failed { sip: 403, local: 0 },
            Registration::Failed { sip: 403, local: 0 },
        ),
    ] {
        assert!(register(&mut core, a, event));
        assert_eq!(*core.registration(), expected);
    }
    let b = core.begin_register().unwrap();
    assert!(!register(&mut core, a, RegUpdate::Offline));
    assert!(register(
        &mut core,
        b,
        RegUpdate::Failed {
            sip: 408,
            local: 21
        }
    ));
    assert_eq!(
        *core.registration(),
        Registration::Failed {
            sip: 408,
            local: 21
        }
    );
    assert!(register(
        &mut core,
        b,
        RegUpdate::Registered { expires: 60 }
    ));
    assert!(!register(&mut core, b, RegUpdate::Created));
    assert!(core.begin_dial().is_ok());
}

#[test]
fn late_registration_success_during_unregister_never_marks_online() {
    let mut core = online();
    let a = core.begin_unregister().unwrap();
    assert!(!register(
        &mut core,
        a,
        RegUpdate::Registered { expires: 90 }
    ));
    assert_eq!(*core.registration(), Registration::Unregistering);
    assert!(register(&mut core, a, RegUpdate::Offline));
    assert_eq!(*core.registration(), Registration::Offline);
    assert!(!register(
        &mut core,
        a,
        RegUpdate::Registered { expires: 90 }
    ));
    let b = core.begin_register().unwrap();
    assert!(register(&mut core, b, RegUpdate::Registered { expires: 0 }));
    assert_eq!(core.begin_dial(), Err(DomainError::NotRegistered));
}

#[test]
fn reserves_token_before_callback_and_tracks_native_slot() {
    let mut core = online();
    let token = core.begin_dial().unwrap();
    assert_eq!(core.call().unwrap().native, None);
    assert!(dialog(&mut core, token, Dialog::Early));
    assert_eq!(core.call().unwrap().native, Some(0));
    assert!(!dialog(&mut core, token, Dialog::Dialing));
    assert!(!core.apply(
        ENGINE,
        Event::Dialog {
            token,
            native: 2,
            state: Dialog::Confirmed
        }
    ));
    assert_eq!(core.call().unwrap().dialog, Dialog::Early);
    assert_eq!(core.begin_register(), Err(DomainError::Busy));
}

#[test]
fn early_media_only_receives_then_confirmation_opens_capture_without_new_media_event() {
    let mut core = online();
    let t = core.begin_dial().unwrap();
    assert!(dialog(&mut core, t, Dialog::Early));
    media(&mut core, t, true, true, true);
    assert_eq!(core.call().unwrap().desired_audio(), (false, true));
    assert!(!core.apply(
        ENGINE,
        Event::Bridge {
            token: t,
            direction: Direction::Capture,
            result: Bridge::Connected
        }
    ));
    assert!(dialog(&mut core, t, Dialog::Confirmed));
    assert_eq!(core.call().unwrap().desired_audio(), (true, true));
}

#[test]
fn incoming_needs_explicit_answer_and_active_send_direction() {
    let mut core = online();
    let t = INCOMING_BIT | 1;
    assert!(incoming(&mut core, 1));
    media(&mut core, t, true, true, true);
    assert_eq!(core.call().unwrap().desired_audio(), (false, true));
    // Mesmo um CONFIRMED entregue por engano não dá consentimento.
    assert!(dialog(&mut core, t, Dialog::Confirmed));
    assert_eq!(core.call().unwrap().desired_audio(), (false, true));

    let mut core = online();
    assert!(incoming(&mut core, 1));
    core.begin_action(t, Action::Answer).unwrap();
    assert!(dialog(&mut core, t, Dialog::Confirmed));
    assert_eq!(core.call().unwrap().desired_audio(), (false, false));
    media(&mut core, t, true, false, true);
    assert_eq!(core.call().unwrap().desired_audio(), (false, true));
    media(&mut core, t, true, true, false);
    assert_eq!(core.call().unwrap().desired_audio(), (true, false));
    media(&mut core, t, false, true, true);
    assert_eq!(core.call().unwrap().desired_audio(), (false, false));
}

#[test]
fn cancel_overlapping_confirm_and_late_connect_keeps_microphone_disabled() {
    let mut core = online();
    let t = core.begin_dial().unwrap();
    media(&mut core, t, true, true, true);
    core.begin_action(t, Action::Cancel).unwrap();
    assert!(!dialog(&mut core, t, Dialog::Confirmed));
    assert_eq!(core.call().unwrap().desired_audio(), (false, false));
    assert!(!core.apply(
        ENGINE,
        Event::Bridge {
            token: t,
            direction: Direction::Capture,
            result: Bridge::Connected
        }
    ));
    assert_eq!(core.call().unwrap().capture, Bridge::Disconnected);
}

#[test]
fn one_way_bridge_failure_is_visible_without_claiming_duplex() {
    let mut core = online();
    let t = core.begin_dial().unwrap();
    assert!(dialog(&mut core, t, Dialog::Confirmed));
    media(&mut core, t, true, true, true);
    for (direction, result) in [
        (Direction::Capture, Bridge::Connecting),
        (Direction::Capture, Bridge::Failed(17)),
        (Direction::Playback, Bridge::Connected),
    ] {
        assert!(core.apply(
            ENGINE,
            Event::Bridge {
                token: t,
                direction,
                result
            }
        ));
    }
    let call = core.call().unwrap();
    assert_eq!(call.dialog, Dialog::Confirmed);
    assert_eq!(
        (call.capture, call.playback),
        (Bridge::Failed(17), Bridge::Connected)
    );
}

#[test]
fn rejected_incoming_and_duplicate_terminal_do_not_revive_slot() {
    let mut core = online();
    let t = INCOMING_BIT | 1;
    assert!(incoming(&mut core, 1));
    core.begin_action(t, Action::Reject).unwrap();
    let ended = Event::Ended {
        token: t,
        sip: 486,
        local: 0,
    };
    assert!(core.apply(ENGINE, ended));
    assert!(!core.apply(ENGINE, ended));
    assert!(!incoming(&mut core, 1));
    assert_eq!(core.last_end().unwrap().sip, 486);
    assert!(incoming(&mut core, 2));
    assert!(!core.apply(ENGINE, ended));
    assert_eq!(core.call().unwrap().token, INCOMING_BIT | 2);
}

#[test]
fn callbacks_and_actions_cannot_cross_engine_generations() {
    let mut core = online();
    let token = core.begin_dial().unwrap();
    assert!(!core.apply(
        ENGINE - 1,
        Event::Ended {
            token,
            sip: 200,
            local: 0
        }
    ));
    assert_eq!(
        core.begin_action_in(ENGINE - 1, token, Action::Cancel),
        Err(DomainError::StaleCall)
    );
    assert_ne!(core.call().unwrap().dialog, Dialog::Ending);
}

#[test]
fn busy_then_transient_native_failure_allows_a_new_attempt() {
    let mut core = online();
    let a = core.begin_dial().unwrap();
    assert_eq!(core.begin_dial(), Err(DomainError::Busy));
    assert!(!incoming(&mut core, 1));
    let ended = Event::Ended {
        token: a,
        sip: 0,
        local: 19,
    };
    assert!(core.apply(ENGINE, ended));
    let b = core.begin_dial().unwrap();
    assert_ne!(a, b);
    assert!(dialog(&mut core, b, Dialog::Confirmed));
    assert_eq!(
        core.begin_action(a, Action::Hangup),
        Err(DomainError::StaleCall)
    );
    assert!(!core.apply(ENGINE, ended));
    core.begin_action(b, Action::Hangup).unwrap();
}

#[test]
fn shutdown_is_idempotent_and_preserves_terminal_delivery() {
    let mut core = online();
    let t = core.begin_dial().unwrap();
    assert!(dialog(&mut core, t, Dialog::Confirmed));
    media(&mut core, t, true, true, true);
    core.begin_shutdown();
    core.begin_shutdown();
    assert_eq!(core.call().unwrap().desired_audio(), (false, false));
    assert!(core.apply(
        ENGINE,
        Event::Ended {
            token: t,
            sip: 200,
            local: 0
        }
    ));
    assert!(!incoming(&mut core, 1));
    assert_eq!(core.begin_dial(), Err(DomainError::Closing));
}

#[test]
fn failed_cancel_can_be_retried_without_reopening_capture() {
    let mut core = online();
    let t = core.begin_dial().unwrap();
    core.begin_action(t, Action::Cancel).unwrap();
    core.action_failed(ENGINE, t, Action::Cancel);
    assert!(!dialog(&mut core, t, Dialog::Confirmed));
    media(&mut core, t, true, true, true);
    assert_eq!(core.call().unwrap().desired_audio(), (false, false));
    core.begin_action(t, Action::Cancel).unwrap();
}

#[test]
fn queued_cancel_ends_only_the_same_outgoing_dialog_after_200() {
    let mut core = online();
    let first = core.begin_dial().unwrap();
    assert!(dialog(&mut core, first, Dialog::Confirmed));
    media(&mut core, first, true, true, true);
    core.begin_action(first, Action::Cancel).unwrap();
    assert_eq!(core.call().unwrap().desired_audio(), (false, false));
    assert!(core.apply(
        ENGINE,
        Event::Ended {
            token: first,
            sip: 200,
            local: 0
        }
    ));
    let next = core.begin_dial().unwrap();
    assert!(dialog(&mut core, next, Dialog::Confirmed));
    assert!(core.begin_action(first, Action::Cancel).is_err());
    assert_eq!(core.call().unwrap().dialog, Dialog::Confirmed);
}
