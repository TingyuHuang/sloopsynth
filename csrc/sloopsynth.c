/* SPDX-License-Identifier: GPL-3.0-only
 * libsloopsynth: a thin C interface to the SLOOP 3 synth engine (vendor/sloop3-fm1, isod89, GPL-3.0), for a
 * computer. No firmware, no screen, no buttons: one sound engine with 8 tracks, notes in, stereo samples out.
 *
 * The engine keeps some state in globals (grain pools, block counter), so there is one engine per process. */
#include "../vendor/sloop3-fm1/engine/engine.h"
#include "../vendor/sloop3-fm1/engine/sample.h"
#include "../vendor/sloop3-fm1/app/presets.h"
#include "../vendor/sloop3-fm1/app/demo_song.h"
#include "../vendor/sloop3-fm1/app/engdesc.h"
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

API int ss_version(void) { return 2; }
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
/* the parameters as the engine knows them: k < 8 are engine e's own (E0..E7), the rest every engine's (SP_*).
 * out[0..2] = min, max, default in SLOOP's units; 0 ok */
API int ss_param_range(int e, int k, int *out)
{
    if (e < 0 || e >= gb_nengines || k < 0 || k >= SP_N || !out) return -1;
    const gb_pd *d = k < 8 ? &gb_engines[e]->ed[k] : &gb_sp[k];
    out[0] = d->min; out[1] = d->max; out[2] = d->def;
    return 0;
}
/* engine e's E0..E7 as its screen shows them (app/engdesc.c): label, format (PF_*), choices */
API const char *ss_param_label(int e, int k) { return e >= 0 && e < ENG_N && k >= 0 && k < 8 ? gb_edesc[e].p[k].name : 0; }
API int ss_param_format(int e, int k) { return e >= 0 && e < ENG_N && k >= 0 && k < 8 ? gb_edesc[e].p[k].fmt : -1; }
API int ss_param_nchoices(int e, int k) { return e >= 0 && e < ENG_N && k >= 0 && k < 8 && gb_edesc[e].p[k].ch ? gb_edesc[e].p[k].n : 0; }
API const char *ss_param_choice(int e, int k, int i) { return i >= 0 && i < ss_param_nchoices(e, k) ? gb_edesc[e].p[k].ch[i] : 0; }
/* which of E0..E7 is engine e's cutoff (or brightness) and its resonance: -1 none */
API int ss_engine_cut(int e) { return e >= 0 && e < ENG_N ? gb_edesc[e].cut : -1; }
API int ss_engine_res(int e) { return e >= 0 && e < ENG_N ? gb_edesc[e].res : -1; }
API int ss_engine_count(void) { return gb_nengines; }
API int ss_track_engine(int t) { return t >= 0 && t < GB_NTRACK ? S.trk[t].patch.engine : -1; }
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
