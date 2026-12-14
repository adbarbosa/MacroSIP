// SPDX-License-Identifier: GPL-3.0-only
//! Raw ABI of native/ms.h. The safe owner lives in macrosip-pjsip.
//! All commands require one persistent operating-system thread per lifecycle.
//! Callback event storage is borrowed only for the duration of the callback.
use std::ffi::{c_char, c_int, c_uint, c_void};

#[derive(Clone, Copy)]
#[repr(C)]
pub struct MsEvent {
    pub generation: u64,
    pub account_epoch: u64,
    pub token: u64,
    pub kind: i32,
    pub state: i32,
    pub native_id: i32,
    pub sip_code: i32,
    pub pj_status: i32,
    pub expiry: i32,
    pub direction: i32,
    pub slot: i32,
    pub incoming: i32,
    pub detail: [c_char; 128],
}

pub type MsCallback = unsafe extern "C" fn(*mut c_void, *const MsEvent);
pub const MS_REG: i32 = 1;
pub const MS_CALL: i32 = 2;
pub const MS_MEDIA: i32 = 3;
pub const MS_BRIDGE: i32 = 4;
pub const MS_DEVICE: i32 = 5;
pub const MS_REG_START: i32 = 1;
pub const MS_REG_CHALLENGE: i32 = 2;
pub const MS_REG_ONLINE: i32 = 3;
pub const MS_REG_FAILED: i32 = 4;
pub const MS_REG_OFFLINE: i32 = 5;
pub const MS_REG_STOP: i32 = 6;
pub const MS_DIALING: i32 = 1;
pub const MS_INCOMING: i32 = 2;
pub const MS_EARLY: i32 = 3;
pub const MS_CONNECTING: i32 = 4;
pub const MS_CONFIRMED: i32 = 5;
pub const MS_DISCONNECTED: i32 = 6;

unsafe extern "C" {
    pub fn ms_open(
        generation: u64,
        bind_ip: *const c_char,
        port: u16,
        fail_after_init: c_int,
        callback: MsCallback,
        context: *mut c_void,
    ) -> c_int;
    pub fn ms_poll(timeout_ms: c_uint) -> c_int;
    pub fn ms_close();
    pub fn ms_register(
        epoch: u64,
        server: *const c_char,
        username: *const c_char,
        password: *const c_char,
    ) -> c_int;
    pub fn ms_unregister(epoch: u64) -> c_int;
    pub fn ms_dial(epoch: u64, token: u64, uri: *const c_char) -> c_int;
    pub fn ms_answer(token: u64) -> c_int;
    pub fn ms_reject(token: u64) -> c_int;
    pub fn ms_hangup(token: u64) -> c_int;
    pub fn ms_doctor(output: *mut c_char, capacity: usize) -> c_int;
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::{ffi::CStr, ptr};

    unsafe extern "C" fn ignore_event(_ctx: *mut c_void, _event: *const MsEvent) {}

    #[test]
    fn event_layout_on_supported_targets() {
        assert_eq!(std::mem::size_of::<MsEvent>(), 192);
        assert_eq!(std::mem::offset_of!(MsEvent, detail), 60);
    }

    #[test]
    #[ignore = "requires native PJPROJECT and permission to bind a loopback UDP socket"]
    fn native_partial_init_and_two_lifecycles() {
        // SAFETY: this test is the sole PJ owner in this process. All calls
        // run on its OS thread. The callback is static and needs no context.
        unsafe {
            let open = |generation, inject| {
                ms_open(
                    generation,
                    c"127.0.0.1".as_ptr(),
                    0,
                    inject,
                    ignore_event,
                    ptr::null_mut(),
                )
            };
            assert_ne!(open(1, 1), 0);
            ms_close();
            for generation in 2..=3 {
                assert_eq!(open(generation, 0), 0);
                let mut buf = [0; 16384];
                let result = ms_doctor(buf.as_mut_ptr(), buf.len());
                ms_close();
                ms_close();
                assert_eq!(result, 0);
                // SAFETY: doctor succeeded, hence wrote a NUL in this buffer.
                let text = CStr::from_ptr(buf.as_ptr()).to_string_lossy();
                assert!(text.contains("PJPROJECT 2.18"));
                assert!(text.contains("PCMA/8000/1=250"));
                assert!(text.contains("PCMU/8000/1=249"));
            }
        }
    }
}
