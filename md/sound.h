/* The Z80 plays the sound on its own (tools/sound.py). The game only leaves it notes, which travel once per refresh,
 * and warns it before a picture is copied: during that time it must not touch the cartridge. */
#include "../build/sound.h"
#ifndef NO_ENGINE
#define NO_ENGINE 0
#endif
#define Z80_RAM  ((volatile uint8_t *)0xA00000)
#define Z80_BUS  (*(volatile uint16_t *)0xA11100)
#define Z80_RUN  (*(volatile uint16_t *)0xA11200)
#define Z_VCN    (Z_VNEW + 1)               /* place (2), length (2), loudness page, loop */
#define FULL     0x12                       /* pages of the loudness tables; then 3/4, 1/2, 1/4, nothing */
#define SILENT   0x16
#ifndef START_MUSIC
#define START_MUSIC 1
#endif

static volatile int8_t want_sound = -1, want_bar = -1;
static volatile uint8_t want_screech, want_music = START_MUSIC;
static volatile uint16_t want_rpm;
static void snd_play(int id) { want_sound = (int8_t)id; }
static void snd_music(int bar) { want_bar = (int8_t)bar; }

static void ym(int reg, int val) {
    volatile uint8_t *y = (volatile uint8_t *)0xA04000;
    while (*y & 0x80) { }
    y[0] = (uint8_t)reg;
    for (volatile int i = 0; i < 2; i++) { }
    y[1] = (uint8_t)val;
    for (volatile int i = 0; i < 2; i++) { }
}

static void snd_init(void) {
    const uint8_t *z = (const uint8_t *)Z80_ADDR;
    Z80_RUN = 0;                                        /* reset, which also silences the FM chip; it will start at address 0 */
    for (volatile int i = 0; i < 40; i++) { }
    Z80_BUS = 0x100; Z80_RUN = 0x100;
    while (Z80_BUS & 0x100) { }
    for (int i = 0; i < 0x2000; i++) Z80_RAM[i] = i < 0x1D00 ? z[i] : 0;
    for (int i = 0; i < NUM_BARS; i++) {                /* where the bars are */
        uint16_t at = (uint16_t)((SOUND_ADDR >> 5) + SOUNDS[i].at), n = SOUNDS[i].len;
        volatile uint8_t *t = Z80_RAM + 0x1B00 + i * 4;
        t[0] = (uint8_t)at; t[1] = (uint8_t)(at >> 8); t[2] = (uint8_t)n; t[3] = (uint8_t)(n >> 8);
    }
    ym(0x22, 0); ym(0x27, 0); ym(0x28, 0); ym(0x28, 1); ym(0x28, 2);
    ym(0x2B, 0x80);                                     /* channel 6 plays samples */
    for (unsigned i = 0; i < sizeof ENGINE_FM / 2; i++) ym(ENGINE_FM[i][0], ENGINE_FM[i][1]);
    for (int c = 0; c < 3; c++) { ym(0xA4 + c, 8); ym(0xA0 + c, 200); if (!NO_ENGINE) ym(0x28, 0xF0 | c); }
    *(volatile uint8_t *)0xA04002 = 0xB6;               /* its loudspeakers: both */
    for (volatile int i = 0; i < 2; i++) { }
    *(volatile uint8_t *)0xA04003 = 0xC0;
    Z80_BUS = 0;
}

/* Every refresh: hand over what is new. copying = a picture follows; snd_copied() says when it is done. */
static void snd_refresh(int copying) {
    static uint16_t busy; static uint8_t speaking, screeching, music = 1, turn;
    int id = want_sound, start = -1;
    want_sound = -1;
    if (busy) busy--;
    if (id >= 0 && !(busy && speaking && SOUND_KIND[id] == 1 && id != 11)) start = id;     /* a scrape does not cut a voice short */
    else if (!busy && want_screech != screeching) { start = SCREECH; screeching = want_screech; }

    Z80_BUS = 0x100;
    while (Z80_BUS & 0x100) { }
    volatile uint8_t *z = Z80_RAM;
    if (want_bar >= 0) { z[Z_MNEW] = (uint8_t)(want_bar + 1); want_bar = -1; }
    if (music != want_music) { music = want_music; z[Z_BASEVOL] = music ? FULL : SILENT; if (!busy) z[Z_VOLP] = music ? FULL : SILENT; }
    if (start >= 0) {
        uint16_t at = (uint16_t)((SOUND_ADDR >> 5) + SOUNDS[NUM_BARS + start].at), n = SOUNDS[NUM_BARS + start].len;
        int kind = SOUND_KIND[start];
        if (kind == 2) { if (!screeching) n = 0; }
        else { busy = (uint16_t)(((uint32_t)n * 89) >> 8) + 2; speaking = kind == 0; screeching = 0; }       /* 64 samples = 0.347 refreshes */
        z[Z_VCN] = (uint8_t)at; z[Z_VCN + 1] = (uint8_t)(at >> 8); z[Z_VCN + 2] = (uint8_t)n; z[Z_VCN + 3] = (uint8_t)(n >> 8);
        z[Z_VCN + 4] = !music ? SILENT : kind == 2 ? (n ? FULL + 1 : FULL) : kind == 1 ? FULL + 2 : FULL + 3;
        z[Z_VCN + 5] = kind == 2; z[Z_VNEW] = 1;
    }
    if ((++turn & 1) && z[Z_FQN] == 0) {                /* pitch of the engine; the list is played from its end */
        uint16_t rpm = want_rpm, hz = rpm <= 16 ? 7500 : rpm < 58 ? 7500 + (rpm - 16) * 398 : 24200 + (rpm - 58) * 200;
        for (int c = 0; c < 3; c++) {
            uint16_t f = (uint16_t)(((uint32_t)hz * ENGINE_PITCH[c]) >> 16);
            volatile uint8_t *q = z + 0x1D00 + c * 4;
            q[0] = (uint8_t)(0xA0 + c); q[1] = (uint8_t)f; q[2] = (uint8_t)(0xA4 + c); q[3] = (uint8_t)(8 | f >> 8);
        }
        z[Z_FQN] = 6;
    }
    z[Z_FLAG] = (uint8_t)copying;
    Z80_BUS = 0;
}
static void snd_copied(void) {
    Z80_BUS = 0x100;
    while (Z80_BUS & 0x100) { }
    Z80_RAM[Z_FLAG] = 0;
    Z80_BUS = 0;
}
