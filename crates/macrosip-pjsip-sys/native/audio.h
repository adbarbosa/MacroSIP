/* SPDX-License-Identifier: GPL-3.0-only */
#ifndef MACROSIP_AUDIO_H
#define MACROSIP_AUDIO_H
#include "ms.h"
#include <pjsua-lib/pjsua.h>
/* The PJSUA owner calls these functions. PJ may synchronously or
 * asynchronously deliver bridge completions on its media clock thread. */
void ms_audio_setup(pjsua_config *cfg, pjsua_media_config *media);
int ms_audio_init(void);
void ms_audio_close(void);
void ms_audio_done(void);
void ms_audio_update(uint64_t generation, uint64_t epoch, uint64_t token,
                     pjsua_call_id id, const pjsua_call_info *info,
                     int incoming, int answered, int ending);
void ms_audio_poll(void);
int ms_audio_describe(char *out, size_t cap);
void ms_emit(const ms_event *event);
#endif
