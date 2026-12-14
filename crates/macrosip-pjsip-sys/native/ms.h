/* SPDX-License-Identifier: GPL-3.0-only */
#ifndef MACROSIP_MS_H
#define MACROSIP_MS_H
#include <stddef.h>
#include <stdint.h>

/* All commands are made on the owner OS thread. Callbacks may run on PJ
 * threads and during a command, including destroy. They only copy the event.
 * The callback and context must remain valid until ms_close returns. */
enum ms_kind { MS_REG = 1, MS_CALL, MS_MEDIA, MS_BRIDGE, MS_DEVICE };
enum ms_reg { MS_REG_START = 1, MS_REG_CHALLENGE, MS_REG_ONLINE,
              MS_REG_FAILED, MS_REG_OFFLINE, MS_REG_STOP };
enum ms_call { MS_DIALING = 1, MS_INCOMING, MS_EARLY, MS_CONNECTING,
               MS_CONFIRMED, MS_DISCONNECTED };
/* BRIDGE direction: bit 1 capture/send, bit 2 playback/receive.
 * BRIDGE state: 0 disconnected, 1 connected, 2 pending, 3 failed.
 * MEDIA state: 0 inactive, 1 active. MEDIA detail: codec name.
 * DEVICE state: PJ sound active. detail: diagnostic, never SIP headers. */
typedef struct ms_event {
    uint64_t generation, account_epoch, token;
    int32_t kind, state, native_id, sip_code, pj_status;
    int32_t expiry, direction, slot, incoming;
    char detail[128];
} ms_event;
typedef void (*ms_callback)(void *context, const ms_event *event);

/* PJ status: zero success; ms_poll also returns zero on idle. UDP port zero
 * selects an ephemeral port. bind_ip may be NULL. fail_after_init exercises
 * the same cleanup path as a failed transport constructor before start. */
int ms_open(uint64_t generation, const char *bind_ip, uint16_t port,
            int fail_after_init, ms_callback callback, void *context);
int ms_poll(unsigned timeout_ms);
void ms_close(void);
/* server is host[:port], username is an unescaped SIP user, password a
 * NUL-terminated UTF-8 session secret. Borrowed only for this call. */
int ms_register(uint64_t epoch, const char *server, const char *username,
                const char *password);
int ms_unregister(uint64_t epoch);
int ms_dial(uint64_t epoch, uint64_t token, const char *uri);
int ms_answer(uint64_t token);
int ms_reject(uint64_t token);
int ms_hangup(uint64_t token);
/* NUL-terminated UTF-8 output, includes versions, actual codecs and devices.
 * Returns status on insufficient space. Does not open/capture sound. */
int ms_doctor(char *output, size_t capacity);
#endif
