/* SPDX-License-Identifier: GPL-3.0-only */
#include "ms.h"
#include "audio.h"
#include <pjsua-lib/pjsua.h>
#include <limits.h>
#include <stdio.h>
#include <string.h>

/* SIP and RTP use the same ioqueue with no worker threads. Registration,
 * dialog and call-media callbacks run on the owner pumping pjsua events (or
 * reentrantly on that owner). The bridge completion is the audio module's
 * separate, media-thread callback. ms_emit only reads callback/context, set
 * before PJ startup and retained until all native workers are destroyed. */
typedef struct {
    uint64_t token, epoch;
    pjsua_call_id id;
    int incoming, answered, ending, end_accepted;
} active_call;

static struct {
    uint64_t generation, epoch, incoming_sequence;
    ms_callback callback;
    void *context;
    pjsua_acc_id account;
    pjsua_transport_id udp;
    int created, started, audio_started, closing, registered, wants_registration;
    char bind_ip[64];
    active_call call;
} engine;

#define INCOMING_BIT (UINT64_C(1) << 63)

void ms_emit(const ms_event *event)
{
    if (engine.callback) engine.callback(engine.context, event);
}

static ms_event event_for(int kind, int state)
{
    ms_event event = {0};
    event.generation = engine.generation;
    event.account_epoch = engine.epoch;
    event.kind = kind;
    event.state = state;
    event.native_id = PJSUA_INVALID_ID;
    event.slot = PJSUA_INVALID_ID;
    return event;
}

static uint64_t account_epoch(pjsua_acc_id id)
{
    if (id == PJSUA_INVALID_ID || !pjsua_acc_is_valid(id)) return 0;
    return (uint64_t)(uintptr_t)pjsua_acc_get_user_data(id);
}

static void emit_reg(pjsua_acc_id id, int state, int sip, int status, int expiry)
{
    uint64_t epoch = account_epoch(id);
    if (!epoch || epoch != engine.epoch) return;
    ms_event event = event_for(MS_REG, state);
    event.native_id = id;
    event.sip_code = sip;
    event.pj_status = status;
    event.expiry = expiry;
    ms_emit(&event);
}

static void on_reg_started(pjsua_acc_id id, pjsua_reg_info *info)
{
    emit_reg(id, info->renew ? MS_REG_START : MS_REG_STOP, 0, PJ_SUCCESS, 0);
}

static void on_reg_state(pjsua_acc_id id, pjsua_reg_info *info)
{
    if (account_epoch(id) != engine.epoch || !info->cbparam) return;
    const struct pjsip_regc_cbparam *result = info->cbparam;
    int state = MS_REG_FAILED;
    int expiry = result->expiration <= INT_MAX ? (int)result->expiration : -1;
    if (result->status == PJ_SUCCESS && result->code / 100 == 2) {
        if (result->is_unreg || !info->renew || expiry == 0)
            state = MS_REG_OFFLINE;
        else if (expiry > 0)
            state = MS_REG_ONLINE;
    }
    if (!engine.wants_registration && info->renew && !result->is_unreg) return;
    engine.registered = engine.wants_registration && state == MS_REG_ONLINE;
    emit_reg(id, state, result->code, result->status, expiry);
}

static void on_auth(pjsua_on_auth_challenge_param *p)
{
    if (p->tdata && p->rdata && p->tdata->msg->line.req.method.id == PJSIP_REGISTER_METHOD)
        emit_reg(p->acc_id, MS_REG_CHALLENGE,
                 p->rdata->msg_info.msg->line.status.code, PJ_SUCCESS, 0);
    /* Leave handled false: the stack performs its normal Digest exchange. */
}

static int current_call(pjsua_call_id id)
{
    return engine.call.token != 0 &&
           (uint64_t)(uintptr_t)pjsua_call_get_user_data(id) == engine.call.token;
}

static void audio_snapshot(pjsua_call_id id, const pjsua_call_info *info)
{
    ms_audio_update(engine.generation, engine.call.epoch, engine.call.token, id,
                    info, engine.call.incoming, engine.call.answered,
                    engine.call.ending || engine.closing);
}

static void on_media(pjsua_call_id id)
{
    pjsua_call_info info;
    if (current_call(id) && pjsua_call_get_info(id, &info) == PJ_SUCCESS)
        audio_snapshot(id, &info);
}

static int dialog_state(pjsip_inv_state state)
{
    switch (state) {
    case PJSIP_INV_STATE_CALLING: return MS_DIALING;
    case PJSIP_INV_STATE_INCOMING: return MS_INCOMING;
    case PJSIP_INV_STATE_EARLY: return MS_EARLY;
    case PJSIP_INV_STATE_CONNECTING: return MS_CONNECTING;
    case PJSIP_INV_STATE_CONFIRMED: return MS_CONFIRMED;
    case PJSIP_INV_STATE_DISCONNECTED: return MS_DISCONNECTED;
    default: return 0;
    }
}

static void on_call(pjsua_call_id id, pjsip_event *unused)
{
    pjsua_call_info info;
    (void)unused;
    if (!current_call(id) || pjsua_call_get_info(id, &info) != PJ_SUCCESS) return;
    int state = dialog_state(info.state);
    if (!state) return;
    engine.call.id = id;
    if (state == MS_DISCONNECTED) engine.call.ending = 1;
    ms_event event = event_for(MS_CALL, state);
    event.account_epoch = engine.call.epoch;
    event.token = engine.call.token;
    event.native_id = id;
    event.sip_code = info.last_status;
    event.incoming = engine.call.incoming;
    ms_emit(&event);
    audio_snapshot(id, &info);
    if (state == MS_DISCONNECTED) {
        engine.call.token = 0;
        engine.call.id = PJSUA_INVALID_ID;
    }
}

/* Only copy a simple extension, never arbitrary header/display text. */
static void caller_extension(const pjsip_rx_data *rdata, char *out, size_t size)
{
    if (!rdata || !rdata->msg_info.from || !rdata->msg_info.from->uri) return;
    const pjsip_uri *uri = pjsip_uri_get_uri(rdata->msg_info.from->uri);
    if (!PJSIP_URI_SCHEME_IS_SIP(uri)) return;
    pj_str_t user = ((const pjsip_sip_uri *)uri)->user;
    if (user.slen <= 0 || (size_t)user.slen >= size) return;
    for (pj_ssize_t i = 0; i < user.slen; ++i)
        if (user.ptr[i] < '0' || user.ptr[i] > '9') return;
    memcpy(out, user.ptr, (size_t)user.slen);
    out[user.slen] = '\0';
}

static void on_incoming(pjsua_acc_id account, pjsua_call_id id, pjsip_rx_data *rdata)
{
    if (engine.closing || engine.call.token || !engine.registered ||
        account != engine.account || account_epoch(account) != engine.epoch) {
        pjsua_call_answer(id, 486, NULL, NULL);
        return;
    }
    uint64_t token = INCOMING_BIT | ++engine.incoming_sequence;
    engine.call = (active_call){token, engine.epoch, id, 1, 0, 0, 0};
    int status = pjsua_call_set_user_data(id, (void *)(uintptr_t)token);
    if (status != PJ_SUCCESS) {
        engine.call.token = 0;
        pjsua_call_answer(id, 500, NULL, NULL);
        return;
    }
    ms_event event = event_for(MS_CALL, MS_INCOMING);
    event.token = token;
    event.incoming = 1;
    event.native_id = id;
    caller_extension(rdata, event.detail, sizeof event.detail);
    ms_emit(&event);
    status = pjsua_call_answer(id, 180, NULL, NULL);
    if (status != PJ_SUCCESS) pjsua_call_hangup(id, 500, NULL, NULL);
}

static int configure_codecs(void)
{
    pjsua_codec_info codecs[PJMEDIA_CODEC_MGR_MAX_CODECS];
    unsigned count = PJ_ARRAY_SIZE(codecs);
    unsigned found = 0;
    int status = pjsua_enum_codecs(codecs, &count);
    if (status != PJ_SUCCESS) return status;
    for (unsigned i = 0; i < count; ++i) {
        const pj_str_t *id = &codecs[i].codec_id;
        pj_uint8_t priority = 0;
        if (!pj_stricmp2(id, "PCMA/8000/1")) { priority = 250; found |= 1; }
        if (!pj_stricmp2(id, "PCMU/8000/1")) { priority = 249; found |= 2; }
        status = pjsua_codec_set_priority(id, priority);
        if (status != PJ_SUCCESS) return status;
    }
    return found == 3 ? PJ_SUCCESS : PJ_ENOTSUP;
}

int ms_open(uint64_t generation, const char *bind_ip, uint16_t port,
            int fail_after_init, ms_callback callback, void *context)
{
    if (engine.created || !callback || !generation) return PJ_EINVALIDOP;
    if (bind_ip && strlen(bind_ip) >= sizeof engine.bind_ip) return PJ_EINVAL;
    memset(&engine, 0, sizeof engine);
    engine.generation = generation;
    engine.callback = callback;
    engine.context = context;
    engine.account = engine.udp = engine.call.id = PJSUA_INVALID_ID;
    if (bind_ip) memcpy(engine.bind_ip, bind_ip, strlen(bind_ip) + 1);
    pj_log_set_level(0);
    int status = pjsua_create(); /* owns matching pj_init/pj_shutdown */
    if (status != PJ_SUCCESS) { engine.callback = NULL; return status; }
    engine.created = 1;
    pjsua_config cfg;
    pjsua_media_config media;
    pjsua_logging_config log;
    pjsua_transport_config transport;
    pjsua_config_default(&cfg);
    pjsua_media_config_default(&media);
    pjsua_logging_config_default(&log);
    pjsua_transport_config_default(&transport);
    log.level = log.console_level = 0;
    log.msg_logging = PJ_FALSE;
    cfg.thread_cnt = 0;
    cfg.max_calls = 1;
    cfg.user_agent = pj_str("MacroSIP-lab");
    cfg.cb.on_reg_started2 = on_reg_started;
    cfg.cb.on_reg_state2 = on_reg_state;
    cfg.cb.on_auth_challenge = on_auth;
    cfg.cb.on_incoming_call = on_incoming;
    cfg.cb.on_call_state = on_call;
    cfg.cb.on_call_media_state = on_media;
    ms_audio_setup(&cfg, &media);
    media.thread_cnt = 0;
    media.has_ioqueue = PJ_FALSE;
    media.enable_ice = media.enable_turn = PJ_FALSE;
    status = pjsua_init(&cfg, &log, &media);
    if (status == PJ_SUCCESS && fail_after_init) status = PJ_ECANCELLED;
    transport.port = port;
    if (engine.bind_ip[0]) {
        transport.bound_addr = pj_str(engine.bind_ip);
        transport.public_addr = pj_str(engine.bind_ip);
    }
    if (status == PJ_SUCCESS)
        status = pjsua_transport_create(PJSIP_TRANSPORT_UDP, &transport, &engine.udp);
    if (status == PJ_SUCCESS) status = pjsua_start();
    if (status == PJ_SUCCESS) {
        engine.started = 1;
        status = configure_codecs();
    }
    if (status == PJ_SUCCESS) {
        engine.audio_started = 1;
        status = ms_audio_init();
    }
    if (status != PJ_SUCCESS) ms_close();
    return status;
}

int ms_poll(unsigned timeout_ms)
{
    if (!engine.started || engine.closing) return PJ_EINVALIDOP;
    ms_audio_poll();
    int result = pjsua_handle_events(timeout_ms);
    ms_audio_poll();
    return result < 0 ? -result : PJ_SUCCESS;
}

void ms_close(void)
{
    if (!engine.created || engine.closing) return;
    engine.closing = 1;
    if (engine.call.token && engine.call.id != PJSUA_INVALID_ID) {
        engine.call.ending = 1;
        audio_snapshot(engine.call.id, NULL);
        pjsua_call_hangup(engine.call.id, 0, NULL, NULL);
    }
    if (engine.account != PJSUA_INVALID_ID) {
        pjsua_acc_del(engine.account);
        engine.account = PJSUA_INVALID_ID;
    }
    if (engine.audio_started) ms_audio_close();
    pjsua_destroy();
    if (engine.audio_started) ms_audio_done();
    memset(&engine, 0, sizeof engine);
}

int ms_register(uint64_t epoch, const char *server, const char *username,
                const char *password)
{
    if (!engine.started || engine.closing || engine.call.token) return PJ_EBUSY;
    if (!epoch || !server || !*server || !username || !*username || !password ||
        !*password || strlen(server) > 250 || strlen(username) > 120 ||
        strpbrk(username, "\r\n <>@;:") || strpbrk(server, "\r\n <>@;/"))
        return PJ_EINVAL;
    char registrar[256], identity[384];
    snprintf(registrar, sizeof registrar, "sip:%s", server);
    snprintf(identity, sizeof identity, "sip:%s@%s", username, server);
    if (pjsua_verify_sip_url(registrar) || pjsua_verify_sip_url(identity)) return PJ_EINVAL;
    /* Retire admission before deleting: deletion may fail while PJ recycles a
     * slot. Keep the handle to retry cleanup, but ignore all callbacks from
     * the previous account, even if a renewal completes during deletion. */
    engine.registered = engine.wants_registration = 0;
    engine.epoch = epoch;
    if (engine.account != PJSUA_INVALID_ID) {
        /* del2 without force refuses if PJ is still retiring a call slot. */
        pjsua_acc_del_param params;
        pjsua_acc_del_param_default(&params);
        int status = pjsua_acc_del2(engine.account, &params);
        if (status != PJ_SUCCESS) return status;
        engine.account = PJSUA_INVALID_ID;
    }
    engine.wants_registration = 1;
    pjsua_acc_config cfg;
    pjsua_acc_config_default(&cfg);
    cfg.user_data = (void *)(uintptr_t)epoch;
    cfg.id = pj_str(identity);
    cfg.reg_uri = pj_str(registrar);
    cfg.transport_id = engine.udp;
    cfg.register_on_acc_add = PJ_FALSE;
    cfg.publish_enabled = cfg.mwi_enabled = PJ_FALSE;
    cfg.allow_contact_rewrite = PJ_FALSE;
    cfg.reg_timeout = 120;
    cfg.cred_count = 1;
    cfg.cred_info[0].realm = pj_str("*");
    cfg.cred_info[0].scheme = pj_str("Digest");
    cfg.cred_info[0].username = pj_str((char *)username);
    cfg.cred_info[0].data_type = PJSIP_CRED_DATA_PLAIN_PASSWD;
    cfg.cred_info[0].data = pj_str((char *)password);
    cfg.use_srtp = PJMEDIA_SRTP_DISABLED;
    cfg.rtp_cfg.port = 0; /* Avoid collisions between laboratory endpoints. */
    if (engine.bind_ip[0]) {
        cfg.rtp_cfg.bound_addr = pj_str(engine.bind_ip);
        cfg.rtp_cfg.public_addr = pj_str(engine.bind_ip);
    }
    int status = pjsua_acc_add(&cfg, PJ_TRUE, &engine.account);
    if (status == PJ_SUCCESS) status = pjsua_acc_set_registration(engine.account, PJ_TRUE);
    return status;
}

int ms_unregister(uint64_t epoch)
{
    if (!engine.started || engine.closing || epoch != engine.epoch ||
        engine.account == PJSUA_INVALID_ID || engine.call.token) return PJ_EINVALIDOP;
    engine.registered = engine.wants_registration = 0;
    return pjsua_acc_set_registration(engine.account, PJ_FALSE);
}

static void voice_only(pjsua_call_setting *setting)
{
    pjsua_call_setting_default(setting);
    setting->aud_cnt = 1;
    setting->vid_cnt = 0;
    setting->txt_cnt = 0;
}

int ms_dial(uint64_t epoch, uint64_t token, const char *uri)
{
    if (!engine.started || engine.closing || epoch != engine.epoch ||
        !engine.registered || engine.account == PJSUA_INVALID_ID) return PJ_EINVALIDOP;
    if (engine.call.token || pjsua_call_get_count() >= pjsua_call_get_max_count()) return PJ_EBUSY;
    if (!token || (token & INCOMING_BIT) || !uri || strncmp(uri, "sip:", 4) ||
        strpbrk(uri, "\r\n") || pjsua_verify_sip_url(uri) != PJ_SUCCESS) return PJ_EINVAL;
    pj_str_t dest = pj_str((char *)uri);
    pjsua_call_setting setting;
    voice_only(&setting);
    engine.call = (active_call){token, epoch, PJSUA_INVALID_ID, 0, 0, 0, 0};
    pjsua_call_id id;
    int status = pjsua_call_make_call(engine.account, &dest, &setting,
                                      (void *)(uintptr_t)token, NULL, &id);
    if (engine.call.token == token) {
        if (status == PJ_SUCCESS) engine.call.id = id;
        else engine.call.token = 0;
    }
    return status;
}

static int matches(uint64_t token)
{
    return engine.started && !engine.closing && token && token == engine.call.token &&
           engine.call.id != PJSUA_INVALID_ID && current_call(engine.call.id);
}

int ms_answer(uint64_t token)
{
    if (!matches(token) || !engine.call.incoming || engine.call.answered ||
        engine.call.ending) return PJ_EINVALIDOP;
    pjsua_call_setting settings;
    voice_only(&settings);
    engine.call.answered = 1;
    int status = pjsua_call_answer2(engine.call.id, &settings, 200, NULL, NULL);
    if (status != PJ_SUCCESS && engine.call.token == token) {
        engine.call.answered = 0;
        on_media(engine.call.id);
    }
    return status;
}

static int end_call(uint64_t token, int reject)
{
    if (!matches(token)) return PJ_EINVALIDOP;
    if (reject && (!engine.call.incoming || engine.call.answered)) return PJ_EINVALIDOP;
    if (engine.call.end_accepted) return PJ_SUCCESS;
    engine.call.ending = 1;
    audio_snapshot(engine.call.id, NULL);
    int status = pjsua_call_hangup(engine.call.id, reject ? 486 : 0, NULL, NULL);
    /* Even on local error keep microphone forbidden, but allow another end
     * request. No stale command can target a reused slot. */
    if (status == PJ_SUCCESS && engine.call.token == token) engine.call.end_accepted = 1;
    return status;
}

int ms_reject(uint64_t token) { return end_call(token, 1); }
int ms_hangup(uint64_t token) { return end_call(token, 0); }

int ms_doctor(char *output, size_t capacity)
{
    if (!engine.started || !output || !capacity) return PJ_EINVAL;
    pjsua_codec_info codecs[PJMEDIA_CODEC_MGR_MAX_CODECS];
    unsigned count = PJ_ARRAY_SIZE(codecs);
    int status = pjsua_enum_codecs(codecs, &count);
    if (status != PJ_SUCCESS) return status;
    pjsua_transport_info tp;
    status = pjsua_transport_get_info(engine.udp, &tp);
    if (status != PJ_SUCCESS) return status;
    int written = snprintf(output, capacity,
        "PJPROJECT %s; UDP %.*s:%u\ncodecs compilados (prioridade):",
        pj_get_version(), (int)tp.local_name.host.slen, tp.local_name.host.ptr,
        (unsigned)tp.local_name.port);
    if (written < 0 || (size_t)written >= capacity) return PJ_ETOOSMALL;
    size_t used = (size_t)written;
    for (unsigned i = 0; i < count; ++i) {
        written = snprintf(output + used, capacity - used, " %.*s=%u",
                           (int)codecs[i].codec_id.slen, codecs[i].codec_id.ptr,
                           (unsigned)codecs[i].priority);
        if (written < 0 || (size_t)written >= capacity - used) return PJ_ETOOSMALL;
        used += (size_t)written;
    }
    if (capacity - used < 2) return PJ_ETOOSMALL;
    output[used++] = '\n';
    output[used] = '\0';
    return ms_audio_describe(output + used, capacity - used);
}
