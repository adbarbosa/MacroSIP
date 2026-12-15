/* SPDX-License-Identifier: GPL-3.0-only */
/* Use the installed PJMEDIA capture thread and an isolated ALSA null PCM.
 * The test supplies partial periods, an overrun, then a stalled source. */
#ifdef NDEBUG
#undef NDEBUG
#endif
#include <alsa/asoundlib.h>
#include <assert.h>
#include <errno.h>
#include <pjlib.h>
#include <pjmedia-audiodev/alsa.h>
#include <pjmedia-audiodev/audiodev.h>
#include <stdatomic.h>
#include <stdint.h>

enum { SAMPLES = 160 };
static int nonblocking;
static unsigned reads, delivered;
static atomic_int stalled;

int __real_snd_pcm_nonblock(snd_pcm_t *pcm, int mode);
int __wrap_snd_pcm_nonblock(snd_pcm_t *pcm, int mode)
{
    assert(snd_pcm_type(pcm) == SND_PCM_TYPE_NULL);
    int status = __real_snd_pcm_nonblock(pcm, mode);
    if (!status) nonblocking = mode;
    return status;
}

snd_pcm_sframes_t __wrap_snd_pcm_readi(snd_pcm_t *pcm, void *buffer,
                                       snd_pcm_uframes_t count)
{
    (void)pcm;
    assert(nonblocking == 1);
    int16_t *samples = buffer;
    switch (++reads) {
    case 1:
        assert(count == SAMPLES);
        samples[0] = -1;
        return 1;
    case 2:
        assert(count == SAMPLES - 1);
        return -EPIPE;
    case 3:
        assert(count == SAMPLES);
        samples[0] = 123;
        return 1;
    case 4: return -EINTR;
    case 5: return 0;
    case 6: return -EAGAIN;
    case 7:
        assert(count == SAMPLES - 1);
        for (unsigned i = 0; i < count; ++i) samples[i] = 456;
        return count;
    case 8:
        assert(count == SAMPLES);
        samples[0] = 789;
        return 1;
    default:
        assert(count == SAMPLES - 1);
        atomic_store(&stalled, 1);
        return -EAGAIN;
    }
}

static pj_status_t receive(void *context, pjmedia_frame *frame)
{
    (void)context;
    const int16_t *samples = frame->buf;
    assert(frame->size == SAMPLES * sizeof(*samples));
    assert(frame->timestamp.u64 == 0);
    assert(samples[0] == 123);
    for (unsigned i = 1; i < SAMPLES; ++i) assert(samples[i] == 456);
    ++delivered;
    return PJ_SUCCESS;
}

int main(void)
{
    pj_caching_pool pools;
    pjmedia_aud_param params;
    pjmedia_aud_stream *stream;
    const char *names[] = {"macrosip"};
    pj_log_set_level(0);
    assert(pj_init() == PJ_SUCCESS);
    pj_caching_pool_init(&pools, NULL, 0);
    assert(pjmedia_aud_subsys_init(&pools.factory) == PJ_SUCCESS);
    assert(pjmedia_aud_alsa_set_devices(NULL, 1, names) == PJ_SUCCESS);
    assert(pjmedia_aud_dev_default_param(0, &params) == PJ_SUCCESS);
    params.dir = PJMEDIA_DIR_CAPTURE;
    params.samples_per_frame = SAMPLES;
    assert(pjmedia_aud_stream_create(&params, receive, NULL, NULL, &stream) == PJ_SUCCESS);
    assert(pjmedia_aud_stream_start(stream) == PJ_SUCCESS);
    /* CTest bounds both the wait for the stall and the native join. */
    while (!atomic_load(&stalled)) pj_thread_sleep(1);
    assert(pjmedia_aud_stream_stop(stream) == PJ_SUCCESS);
    assert(delivered == 1);
    assert(pjmedia_aud_stream_destroy(stream) == PJ_SUCCESS);
    assert(pjmedia_aud_subsys_shutdown() == PJ_SUCCESS);
    pj_caching_pool_destroy(&pools);
    pj_shutdown();
    return 0;
}
