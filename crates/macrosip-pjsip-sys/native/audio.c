/* SPDX-License-Identifier: GPL-3.0-only */
#include "audio.h"
#include <pjmedia-audiodev/config.h>
#include <pjmedia-audiodev/errno.h>
#include <stdarg.h>
#include <stdio.h>
#include <string.h>

#ifdef _WIN32
#include <windows.h>
static SRWLOCK ack_lock = SRWLOCK_INIT;
#define ACK_LOCK() AcquireSRWLockExclusive(&ack_lock)
#define ACK_UNLOCK() ReleaseSRWLockExclusive(&ack_lock)
#else
#include <pthread.h>
static pthread_mutex_t ack_lock = PTHREAD_MUTEX_INITIALIZER;
#define ACK_LOCK() pthread_mutex_lock(&ack_lock)
#define ACK_UNLOCK() pthread_mutex_unlock(&ack_lock)
#endif

enum { CAPTURE = 1, PLAYBACK = 2 };
enum { UNKNOWN_OP = 0, CONNECT = 1, DISCONNECT = 2 };

/* Each direction can have one outstanding operation, including operations on
 * old incarnations. PJ reports only the two slots and operation type. Never
 * reissue on a reused slot before consuming that direction's completion. */
typedef struct {
    int op, slot, complete, status;
} completion;
static completion mail[2];

typedef struct {
    uint64_t revision, issued_revision, failed_revision;
    ms_event owner;
    int op, connected;
} route;

static struct {
    ms_event media;
    route links[2];
    int wanted, tried, devices, unmuted, closing;
} audio;

static int same_call(const ms_event *a, const ms_event *b)
{
    return a->generation == b->generation && a->account_epoch == b->account_epoch &&
           a->token == b->token && a->slot == b->slot && a->native_id == b->native_id;
}

static void report(ms_event e, int kind, int state, int direction, int status,
                   const char *detail)
{
    e.kind = kind;
    e.state = state;
    e.direction = direction;
    e.pj_status = status;
    snprintf(e.detail, sizeof e.detail, "%s", detail);
    ms_emit(&e);
}

static void on_completed(const pjmedia_conf_op_info *info)
{
    int op;
    unsigned src, sink;
    if (info->op_type == PJMEDIA_CONF_OP_CONNECT_PORTS) {
        op = CONNECT;
        src = info->op_param.connect_ports.src;
        sink = info->op_param.connect_ports.sink;
    } else if (info->op_type == PJMEDIA_CONF_OP_DISCONNECT_PORTS) {
        op = DISCONNECT;
        src = info->op_param.disconnect_ports.src;
        sink = info->op_param.disconnect_ports.sink;
    } else {
        return;
    }
    if ((src == 0) == (sink == 0)) return;
    int index = src == 0 ? 0 : 1;
    unsigned slot = src == 0 ? sink : src;
    ACK_LOCK();
    completion *m = &mail[index];
    if (m->op == op && (unsigned)m->slot == slot && !m->complete) {
        m->status = info->status;
        m->complete = 1;
    }
    ACK_UNLOCK();
}

void ms_audio_setup(pjsua_config *cfg, pjsua_media_config *media)
{
    cfg->cb.on_conf_op_completed = on_completed;
    media->snd_auto_close_time = 1;
}

int ms_audio_init(void)
{
    memset(&audio, 0, sizeof audio);
    audio.media.slot = PJSUA_INVALID_ID;
    audio.media.native_id = PJSUA_INVALID_ID;
    int status = pjsua_conf_adjust_rx_level(0, 0);
    /* A clock lets SIP work headless. Never connect this device as evidence
     * of playback or capture. Real devices are explicitly opened below. */
    return status == PJ_SUCCESS ? pjsua_set_null_snd_dev() : status;
}

static void silence(void)
{
    if (!audio.unmuted) return;
    int status = pjsua_conf_adjust_rx_level(0, 0);
    if (status != PJ_SUCCESS) {
        /* Fail closed even if port 0 itself has become unusable. */
        pjsua_set_no_snd_dev();
        audio.devices = 0;
        report(audio.media, MS_DEVICE, 0, CAPTURE, status, "captura interrompida");
    }
    audio.unmuted = 0;
}

static const pjsua_call_media_info *active_audio(const pjsua_call_info *info)
{
    if (info) {
        for (unsigned i = 0; i < info->media_cnt; ++i) {
            const pjsua_call_media_info *m = &info->media[i];
            if (m->type == PJMEDIA_TYPE_AUDIO && m->status == PJSUA_CALL_MEDIA_ACTIVE &&
                m->stream.aud.conf_slot > 0) return m;
        }
    }
    return NULL;
}

static int wanted_routes(const pjsua_call_info *info, const pjsua_call_media_info *m,
                         int incoming, int answered, int ending)
{
    if (!m || ending || info->state == PJSIP_INV_STATE_DISCONNECTED) return 0;
    int wanted = (m->dir & PJMEDIA_DIR_DECODING) ? PLAYBACK : 0;
    if ((m->dir & PJMEDIA_DIR_ENCODING) && info->state == PJSIP_INV_STATE_CONFIRMED &&
        (!incoming || answered)) wanted |= CAPTURE;
    return wanted;
}

void ms_audio_update(uint64_t generation, uint64_t epoch, uint64_t token,
                     pjsua_call_id id, const pjsua_call_info *info,
                     int incoming, int answered, int ending)
{
    if (audio.closing) return;
    ms_event e = {0};
    const pjsua_call_media_info *m = ending ? NULL : active_audio(info);
    int wanted = wanted_routes(info, m, incoming, answered, ending);
    e.generation = generation;
    e.account_epoch = epoch;
    e.token = token;
    e.native_id = id;
    e.incoming = incoming;
    e.kind = MS_MEDIA;
    e.slot = m ? m->stream.aud.conf_slot : PJSUA_INVALID_ID;
    e.state = m != NULL;
    if (m) {
        pjsua_stream_info si;
        e.direction = (int)m->dir;
        e.pj_status = pjsua_call_get_stream_info(id, m->index, &si);
        if (!e.pj_status && si.type == PJMEDIA_TYPE_AUDIO) {
            pjmedia_codec_info *fmt = &si.info.aud.fmt;
            snprintf(e.detail, sizeof e.detail, "%.*s/%u", (int)fmt->encoding_name.slen,
                     fmt->encoding_name.ptr, fmt->clock_rate);
        }
    }
    int changed = !same_call(&audio.media, &e);
    if (changed || !(wanted & CAPTURE)) silence();
    for (unsigned i = 0; i < 2; ++i) {
        if (changed || ((wanted ^ audio.wanted) & (1 << i))) {
            ++audio.links[i].revision;
        }
    }
    if (changed || wanted != audio.wanted) audio.tried = 0;
    if (changed || audio.media.direction != e.direction || audio.media.state != e.state ||
        audio.media.pj_status != e.pj_status || strcmp(audio.media.detail, e.detail))
        ms_emit(&e);
    audio.media = e;
    audio.wanted = wanted;
}

static const char *backend(void)
{
#if PJMEDIA_AUDIO_DEV_HAS_ALSA
    return "ALSA";
#elif PJMEDIA_AUDIO_DEV_HAS_WMME
    return "WMME";
#else
    return "sem backend ALSA/WMME";
#endif
}

static void device_event(int dir, int status, const char *detail)
{
    report(audio.media, MS_DEVICE, pjsua_snd_is_active(), dir, status, detail);
}

static int select_device(int capture, pjmedia_aud_dev_info *device)
{
#if PJMEDIA_AUDIO_DEV_HAS_ALSA
    /* ALSA may enumerate a conversion plug-in before the desktop PCM. */
    const char *names[] = {"pipewire", "default"};
    unsigned count = pjmedia_aud_dev_count();
    for (unsigned n = 0; n < PJ_ARRAY_SIZE(names); ++n) {
        for (unsigned i = 0; i < count; ++i) {
            if (pjmedia_aud_dev_get_info(i, device) == PJ_SUCCESS &&
                !strcmp(device->driver, "ALSA") && !strcmp(device->name, names[n]) &&
                (capture ? device->input_count : device->output_count)) return PJ_SUCCESS;
        }
    }
#endif
    return pjmedia_aud_dev_get_info(capture ? PJMEDIA_AUD_DEFAULT_CAPTURE_DEV :
                                              PJMEDIA_AUD_DEFAULT_PLAYBACK_DEV, device);
}

static int open_device(int capture)
{
    pjmedia_aud_dev_info play, rec;
    int status = select_device(0, &play);
    if (status != PJ_SUCCESS) return status;
    pjsua_snd_dev_param p;
    pjsua_snd_dev_param_default(&p);
    p.playback_dev = play.id;
    if (capture) {
        status = select_device(1, &rec);
        if (status != PJ_SUCCESS) return status;
        p.capture_dev = rec.id;
    } else {
        p.mode = PJSUA_SND_DEV_SPEAKER_ONLY;
    }
    status = pjsua_set_snd_dev2(&p);
    return status ? status : (pjsua_snd_is_active() ? PJ_SUCCESS : PJMEDIA_EAUD_NOTREADY);
}

static void prepare_devices(void)
{
    int need = audio.wanted;
    if (!need || audio.tried == need) return;
    audio.tried = need;
    int capture = (need & CAPTURE) != 0;
    if (audio.devices == (capture ? CAPTURE | PLAYBACK : PLAYBACK) && pjsua_snd_is_active())
        return;
    if (capture) {
        int status = open_device(1);
        if (status == PJ_SUCCESS) {
            audio.devices = CAPTURE | PLAYBACK;
            device_event(audio.devices, status, "captura e reprodução abertas");
            return;
        }
        device_event(CAPTURE, status, "microfone indisponível: abertura duplex falhou");
    }
    int status = open_device(0);
    if (status == PJ_SUCCESS) {
        audio.devices = PLAYBACK;
        device_event(PLAYBACK, status, capture ? "apenas reprodução: microfone indisponível" :
                                                "reprodução aberta");
    } else {
        audio.devices = 0;
        device_event(PLAYBACK, status, pjmedia_aud_dev_count() ?
                     "falha ao abrir reprodução" : "sem dispositivos de reprodução enumerados");
        status = pjsua_set_null_snd_dev();
        if (status) device_event(0, status, "falha no relógio de áudio");
    }
}

static int desired(unsigned i)
{
    return (audio.wanted & audio.devices & (1 << i)) != 0;
}

static int is_current(unsigned i)
{
    route *r = &audio.links[i];
    return desired(i) && r->issued_revision == r->revision &&
           same_call(&audio.media, &r->owner);
}

static int linked(int source, int sink)
{
    pjsua_conf_port_info p;
    if (pjsua_conf_get_port_info(source, &p) != PJ_SUCCESS) return 0;
    for (unsigned i = 0; i < p.listener_cnt; ++i) {
        if (p.listeners[i] == sink) return 1;
    }
    return 0;
}

static void bridge_result(unsigned i, int status)
{
    route *r = &audio.links[i];
    int direction = 1 << i;
    int op = r->op;
    r->op = UNKNOWN_OP;
    if (status != PJ_SUCCESS) {
        report(r->owner, MS_BRIDGE, 3, direction, status,
               op == CONNECT ? "ligação falhou" : "desligação falhou");
        if (op == CONNECT) {
            r->failed_revision = r->issued_revision;
        } else {
            /* PJ may already have removed this port and its edges. A failed
             * disconnect alone does not establish that fact. */
            r->connected = linked(i ? r->owner.slot : 0, i ? 0 : r->owner.slot);
            if (!r->connected)
                report(r->owner, MS_BRIDGE, 0, direction, 0, "ligação ausente na ponte");
        }
        return;
    }
    r->connected = op == CONNECT;
    if (!r->connected) {
        report(r->owner, MS_BRIDGE, 0, direction, 0, "desligação concluída");
    } else if (is_current(i)) {
        if (i == 0) {
            int gate = pjsua_conf_adjust_rx_level(0, 1);
            if (gate != PJ_SUCCESS) {
                r->failed_revision = r->issued_revision;
                report(r->owner, MS_BRIDGE, 3, direction, gate, "captura bloqueada");
                return;
            }
            audio.unmuted = 1;
        }
        report(r->owner, MS_BRIDGE, 1, direction, 0, "ligação concluída");
    }
}

static void issue(unsigned i, int op)
{
    route *r = &audio.links[i];
    if (op == CONNECT) {
        r->owner = audio.media;
        r->issued_revision = r->revision;
    }
    int source = i ? r->owner.slot : 0;
    int sink = i ? 0 : r->owner.slot;
    r->op = op;
    /* Publish before entering PJ (it may call back before returning), and
     * release the mutex before calling either PJ or ms_emit. */
    completion expected = { op, r->owner.slot, 0, PJ_SUCCESS };
    ACK_LOCK();
    mail[i] = expected;
    ACK_UNLOCK();
    int status = op == CONNECT ? pjsua_conf_connect(source, sink) :
                                 pjsua_conf_disconnect(source, sink);
    if (status == PJ_SUCCESS) {
        report(r->owner, MS_BRIDGE, 2, 1 << i, status,
               op == CONNECT ? "ligação pendente" : "desligação pendente");
    } else {
        ACK_LOCK();
        memset(&mail[i], 0, sizeof mail[i]);
        ACK_UNLOCK();
        bridge_result(i, status);
    }
}

static void reconcile(unsigned i)
{
    completion result;
    ACK_LOCK();
    result = mail[i];
    if (result.complete) memset(&mail[i], 0, sizeof mail[i]);
    ACK_UNLOCK();
    if (result.complete) bridge_result(i, result.status);
    route *r = &audio.links[i];
    if (r->op) return;
    if (r->connected) {
        if (!is_current(i) || r->failed_revision == r->issued_revision)
            issue(i, DISCONNECT);
    } else if (desired(i) && r->revision != r->failed_revision) {
        issue(i, CONNECT);
    }
}

void ms_audio_poll(void)
{
    if (audio.closing) return;
    if (audio.devices && !pjsua_snd_is_active()) {
        silence();
        audio.devices = 0;
        audio.tried = 0;
        device_event(0, PJ_SUCCESS, "dispositivos fechados");
        if (!audio.wanted) {
            int status = pjsua_set_null_snd_dev();
            if (status) device_event(0, status, "falha no relógio de áudio");
        }
    }
    prepare_devices();
    reconcile(0);
    reconcile(1);
}

void ms_audio_close(void)
{
    audio.closing = 1;
    audio.wanted = 0;
    silence();
    /* The owner stops issuing commands. pjsua_destroy drains/tears down
     * ports and workers. Static mailbox storage outlives every callback. */
}

void ms_audio_done(void)
{
    ACK_LOCK();
    memset(mail, 0, sizeof mail);
    ACK_UNLOCK();
    memset(&audio, 0, sizeof audio);
}

static int append(char **out, size_t *left, const char *format, ...)
{
    va_list args;
    va_start(args, format);
    int n = vsnprintf(*out, *left, format, args);
    va_end(args);
    if (n < 0 || (size_t)n >= *left) return PJ_ETOOSMALL;
    *out += n;
    *left -= (size_t)n;
    return PJ_SUCCESS;
}

int ms_audio_describe(char *out, size_t cap)
{
    if (!out || !cap) return PJ_EINVAL;
    unsigned count = pjmedia_aud_dev_count();
    int status = append(&out, &cap, "backend compilado: %s; dispositivos enumerados: %u; "
                        "som PJ ativo: %s; fecho automático: 1 s\n",
                        backend(), count, pjsua_snd_is_active() ? "sim" : "não");
    for (unsigned i = 0; !status && i < count; ++i) {
        pjmedia_aud_dev_info dev;
        status = pjmedia_aud_dev_get_info((int)i, &dev);
        if (!status)
            status = append(&out, &cap, "[%d] %s/%s entrada=%u saída=%u\n",
                            dev.id, dev.driver, dev.name, dev.input_count, dev.output_count);
    }
    if (status) return status;
    for (unsigned i = 0; i < 2; ++i) {
        pjmedia_aud_dev_info dev;
        int found = select_device(i == 0, &dev);
        const char *kind = i ? "reprodução" : "captura";
        status = found ? append(&out, &cap, "%s selecionada: indisponível (PJ %d)\n", kind, found)
                       : append(&out, &cap, "%s selecionada: [%d] %s/%s\n", kind, dev.id,
                                dev.driver, dev.name);
        if (status) return status;
    }
    if (pjsua_snd_is_active()) {
        pjsua_snd_dev_param p;
        status = pjsua_get_snd_dev2(&p);
        if (status) return status;
        if (!(p.mode & PJSUA_SND_DEV_SPEAKER_ONLY)) {
            status = append(&out, &cap, "captura aberta: [%d]\n", p.capture_dev);
            if (status) return status;
        }
        return append(&out, &cap, "reprodução aberta: [%d]\n", p.playback_dev);
    }
    return PJ_SUCCESS;
}
