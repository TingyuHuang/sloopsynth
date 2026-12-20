/* SPDX-License-Identifier: GPL-3.0-only
 * libsloopsynth: a thin C interface to the SLOOP 3 synth engine (vendor/sloop3-fm1, isod89, GPL-3.0), for a
 * computer. No firmware, no screen, no buttons: one sound engine with 8 tracks, notes in, stereo samples out.
 *
 * The engine keeps some state in globals (grain pools, block counter), so there is one engine per process. */
#include "../vendor/sloop3-fm1/engine/engine.h"
#include "../vendor/sloop3-fm1/engine/sample.h"
#include "../vendor/sloop3-fm1/app/presets.h"
#include "../vendor/sloop3-fm1/app/demo_song.h"
#include <string.h>
#include <stdlib.h>

#if defined(_WIN32)
#define API __declspec(dllexport)
#else
#define API __attribute__((visibility("default")))
#endif

static gb_sound S;
static int16_t fxmem[GB_FX_MEM];
static int16_t pmem[GB_PUNCH_MEM];
static uint8_t *bank;

API int ss_version(void) { return 1; }
API int ss_block(void) { return GB_BLOCK; }
API float ss_rate(void) { return GB_SR; }
API int ss_tracks(void) { return GB_NTRACK; }

/* the factory sample bank (vendor/sloop3-fm1/assets/samples.bin), copied; 0 ok, -1 not a bank */
API int ss_load_bank(const uint8_t *img, int len)
{
    if (!img || len <= 0) return -1;
    uint8_t *b = malloc((size_t)len);
    if (!b) return -1;
    memcpy(b, img, (size_t)len);
    smp_bank_set(b);
    if (!smp_bank_ok()) { smp_bank_set(0); free(b); return -1; }
    free(bank); bank = b;
    return 0;
}

/* a fresh engine: as the FM-1 starts (the effects' settings of its start), every
 * track silent until given a sound; bpm sets the delay's time (a dotted eighth) */
API void ss_reset(float bpm)
{
    gb_blocks = 0;
    snd_init(&S, fxmem, pmem);     /* (mix_gain 1: headroom; the FM-1 sets 2 for its speaker) */
    demo_song song;
    demo_song_init(&song, &S, GB_SR, bpm > 20.0f ? bpm : 120.0f, 0);
    for (int t = 0; t < GB_NTRACK; t++) {
        gb_track *k = &S.trk[t];
        sm_jump(&k->level, 0.7f); sm_jump(&k->pan, 0.5f);
        sm_jump(&k->send_dly, 0.0f); sm_jump(&k->send_rev, 0.0f); sm_jump(&k->send_cho, 0.0f);
    }
    sm_jump(&S.master, 0.8f);
}

/* the factory sounds and kits, in the firmware's order */
API int ss_preset_count(void) { return gb_npresets; }
API const char *ss_preset_name(int i) { return i >= 0 && i < gb_npresets ? gb_presets[i].name : 0; }
API int ss_preset_kind(int i) { return i >= 0 && i < gb_npresets ? gb_presets[i].kind : -1; }
API int ss_preset_engine(int i) { return i >= 0 && i < gb_npresets ? gb_presets[i].engine : -1; }
API const char *ss_kind_name(int k) { return k >= 0 && k < K_N ? gb_kind_name[k] : 0; }
API const char *ss_engine_name(int e) { return e >= 0 && e < gb_nengines ? gb_engines[e]->name : 0; }

/* track t takes factory sound i (its engine, values, gain and sends); 0 ok */
API int ss_track_preset(int t, int i)
{
    if (t < 0 || t >= GB_NTRACK || i < 0 || i >= gb_npresets) return -1;
    gb_track *k = &S.trk[t];
    snd_owner_off(&S, GB_OWNER(OWN_SEQ, t));
    k->patch.engine = gb_presets[i].engine;
    preset_apply(&S, t, i);
    return 0;
}
/* a value of the track's sound, SP_* k in its own units (gb_sp ranges); 0 ok */
API int ss_track_param(int t, int k, int v)
{
    if (t < 0 || t >= GB_NTRACK || k < 0 || k >= GB_NPARAM) return -1;
    gb_patch_set(&S.trk[t].patch, k, v);
    return 0;
}
API float ss_track_param_get(int t, int k) { return t >= 0 && t < GB_NTRACK && k >= 0 && k < GB_NPARAM ? S.trk[t].patch.p[k] : -1.0f; }
/* level 0..1, pan 0 (left) .. 1 (right), the sends 0..1 */
API void ss_track_mix(int t, float level, float pan, float rev, float dly, float cho)
{
    if (t < 0 || t >= GB_NTRACK) return;
    gb_track *k = &S.trk[t];
    sm_jump(&k->level, level); sm_jump(&k->pan, pan);
    sm_jump(&k->send_rev, rev); sm_jump(&k->send_dly, dly); sm_jump(&k->send_cho, cho);
}
API void ss_master(float v) { sm_jump(&S.master, v); }

API void ss_note_on(int t, int note, float vel)
{
    if (t < 0 || t >= GB_NTRACK || note < 0 || note > 127) return;
    snd_note_on(&S, GB_OWNER(OWN_SEQ, t), t, note, vel);
}
API void ss_note_off(int t, int note)
{
    if (t < 0 || t >= GB_NTRACK || note < 0 || note > 127) return;
    snd_note_off(&S, GB_OWNER(OWN_SEQ, t), t, note);
}
API void ss_bend(int t, float semis) { if (t >= 0 && t < GB_NTRACK) S.trk[t].bend = semis; }
API void ss_all_off(void) { snd_all_off(&S); }
API int ss_voices(void) { return snd_voices(&S); }

/* n blocks of GB_BLOCK frames into out: stereo interleaved floats, full scale 1.0 */
API void ss_render(float *out, int nblocks)
{
    int32_t o[GB_BLOCK * 2];
    for (int b = 0; b < nblocks; b++) {
        snd_render(&S, o);
        for (int i = 0; i < GB_BLOCK * 2; i++) out[b * GB_BLOCK * 2 + i] = (float)o[i] * (1.0f / 8388608.0f);
    }
}
