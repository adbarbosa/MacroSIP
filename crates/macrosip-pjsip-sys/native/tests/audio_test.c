/* SPDX-License-Identifier: GPL-3.0-only */
/* Deterministic callback scheduling against the production audio state
 * machine. Only the PJ operations it issues are substituted. */
#ifdef NDEBUG
#undef NDEBUG
#endif
#include <assert.h>
#define pjsua_conf_connect fake_connect
#define pjsua_conf_disconnect fake_disconnect
#define pjsua_conf_adjust_rx_level fake_gain
#define pjsua_call_get_stream_info fake_stream
#define pjsua_snd_is_active fake_active
#define pjsua_set_snd_dev2 fake_sound
#define pjsua_set_null_snd_dev fake_clock
#define pjmedia_aud_dev_count fake_count
#define pjmedia_aud_dev_get_info fake_device
#include "../audio.c"

static int connects[2], disconnects[2], duplex_refused, capture_errors, reentrant;
static int active, gain, connected_events[2], immediate_error;
static pjsua_config cfg;
static pjsua_call_info ci;

static void complete(int op, int src, int sink, int status)
{
    pjmedia_conf_op_info result = {0};
    result.status = status;
    if (op == CONNECT) {
        result.op_type = PJMEDIA_CONF_OP_CONNECT_PORTS;
        result.op_param.connect_ports.src = src;
        result.op_param.connect_ports.sink = sink;
    } else {
        result.op_type = PJMEDIA_CONF_OP_DISCONNECT_PORTS;
        result.op_param.disconnect_ports.src = src;
        result.op_param.disconnect_ports.sink = sink;
    }
    cfg.cb.on_conf_op_completed(&result);
}

void ms_emit(const ms_event *e)
{
    if (e->kind == MS_BRIDGE && e->state == 1) ++connected_events[e->direction == PLAYBACK];
    if (e->kind == MS_DEVICE && e->pj_status && e->direction == CAPTURE) ++capture_errors;
}

pj_bool_t fake_active(void) { return active; }
pj_status_t fake_clock(void) { active = 0; return PJ_SUCCESS; }
pj_status_t fake_gain(int slot, float level)
{
    assert(slot == 0);
    gain = (int)level;
    return PJ_SUCCESS;
}
pj_status_t fake_connect(int src, int sink)
{
    ++connects[src != 0];
    if (immediate_error) return PJ_ENOMEM;
    if (reentrant) complete(CONNECT, src, sink, PJ_SUCCESS);
    return PJ_SUCCESS;
}
pj_status_t fake_disconnect(int src, int sink)
{
    ++disconnects[src != 0];
    if (reentrant) complete(DISCONNECT, src, sink, PJ_SUCCESS);
    return PJ_SUCCESS;
}
pj_status_t fake_sound(const pjsua_snd_dev_param *params)
{
    if (duplex_refused && !(params->mode & PJSUA_SND_DEV_SPEAKER_ONLY)) {
        active = 0;
        return PJMEDIA_EAUD_NOTREADY;
    }
    active = 1;
    return PJ_SUCCESS;
}
unsigned fake_count(void) { return 0; }
pj_status_t fake_device(int id, pjmedia_aud_dev_info *device)
{
    (void)id;
    memset(device, 0, sizeof *device);
    device->id = 2;
    return PJ_SUCCESS;
}
pj_status_t fake_stream(int id, unsigned idx, pjsua_stream_info *si)
{
    (void)id;
    (void)idx;
    si->type = PJMEDIA_TYPE_AUDIO;
    si->info.aud.fmt.encoding_name.ptr = "PCMA";
    si->info.aud.fmt.encoding_name.slen = 4;
    si->info.aud.fmt.clock_rate = 8000;
    return PJ_SUCCESS;
}

static void setup(void)
{
    pjsua_media_config media = {0};
    ms_audio_setup(&cfg, &media);
    assert(media.snd_auto_close_time == 1);
    assert(ms_audio_init() == PJ_SUCCESS);
    memset(&ci, 0, sizeof ci);
    ci.media_cnt = 1;
    ci.media[0].stream.aud.conf_slot = 5;
    ci.media[0].type = PJMEDIA_TYPE_AUDIO;
    ci.media[0].status = PJSUA_CALL_MEDIA_ACTIVE;
    ci.media[0].dir = PJMEDIA_DIR_ENCODING_DECODING;
    memset(connects, 0, sizeof connects);
    memset(disconnects, 0, sizeof disconnects);
    memset(connected_events, 0, sizeof connected_events);
    duplex_refused = capture_errors = reentrant = immediate_error = 0;
}
static void snapshot(int token, int state, int incoming, int answered, int ending)
{
    ci.state = (pjsip_inv_state)state;
    ms_audio_update(3, 9, token, 0, &ci, incoming, answered, ending);
    ms_audio_poll();
}
static void finish(void)
{
    ms_audio_close();
    assert(!gain);
    ms_audio_done();
}

static void early_and_confirmed(void)
{
    setup();
    snapshot(1, PJSIP_INV_STATE_EARLY, 1, 0, 0);
    snapshot(1, PJSIP_INV_STATE_EARLY, 1, 0, 0);
    assert(connects[1] == 1 && connects[0] == 0);
    complete(CONNECT, 5, 0, PJ_SUCCESS);
    snapshot(1, PJSIP_INV_STATE_CONFIRMED, 1, 0, 0);
    assert(connected_events[1] == 1 && connects[0] == 0 && !gain);
    snapshot(1, PJSIP_INV_STATE_CONFIRMED, 1, 1, 0);
    assert(connects[0] == 1 && !gain);
    complete(CONNECT, 0, 7, PJ_SUCCESS);
    complete(DISCONNECT, 0, 5, PJ_SUCCESS);
    ms_audio_poll();
    assert(!gain);
    complete(CONNECT, 0, 5, PJ_SUCCESS);
    complete(CONNECT, 0, 5, PJ_SUCCESS);
    ms_audio_poll();
    assert(gain && connects[0] == 1 && connected_events[0] == 1);
    ci.media[0].dir = PJMEDIA_DIR_DECODING;
    snapshot(1, PJSIP_INV_STATE_CONFIRMED, 1, 1, 0);
    assert(!gain && disconnects[0] == 1);
    finish();
}

static void late_after_slot_reuse(void)
{
    setup();
    snapshot(1, PJSIP_INV_STATE_CONFIRMED, 0, 0, 0);
    snapshot(1, PJSIP_INV_STATE_CONFIRMED, 0, 0, 1);
    snapshot(2, PJSIP_INV_STATE_EARLY, 0, 0, 0);
    complete(CONNECT, 0, 5, PJ_SUCCESS);
    complete(CONNECT, 5, 0, PJ_SUCCESS);
    ms_audio_poll();
    assert(!gain && !connected_events[0] && !connected_events[1]);
    assert(disconnects[0] == 1 && disconnects[1] == 1);
    snapshot(2, PJSIP_INV_STATE_CONFIRMED, 0, 0, 0);
    assert(connects[0] == 1);
    complete(DISCONNECT, 0, 5, PJ_SUCCESS);
    complete(DISCONNECT, 5, 0, PJ_SUCCESS);
    ms_audio_poll();
    assert(connects[0] == 2 && !gain);
    complete(CONNECT, 0, 5, PJ_SUCCESS);
    ms_audio_poll();
    assert(gain && connected_events[0] == 1);
    finish();
}

static void failures_and_reentrancy(void)
{
    setup();
    reentrant = duplex_refused = 1;
    snapshot(1, PJSIP_INV_STATE_CONFIRMED, 0, 0, 0);
    ms_audio_poll();
    assert(capture_errors == 1 && connects[0] == 0 && !gain && connected_events[1] == 1);
    finish();

    setup();
    immediate_error = 1;
    snapshot(1, PJSIP_INV_STATE_CONFIRMED, 0, 0, 0);
    ms_audio_poll();
    assert(connects[0] == 1 && connects[1] == 1 && !gain);
    finish();

    setup();
    snapshot(1, PJSIP_INV_STATE_CONFIRMED, 0, 0, 0);
    complete(CONNECT, 0, 5, PJ_ECANCELLED);
    complete(CONNECT, 5, 0, PJ_SUCCESS);
    ms_audio_poll();
    assert(connects[0] == 1 && !gain && connected_events[1] == 1);
    finish();
}

int main(void)
{
    early_and_confirmed();
    late_after_slot_reuse();
    failures_and_reentrancy();
    puts("audio policy and bridge completion scenarios passed (simulated PJ operations)");
    return 0;
}
