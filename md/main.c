/* Genesis side: driving, camera, opponents, copying the SVP's pictures to the screen, sprites, dashboard.
 *
 * Screen lines 24..199 show the picture and are switched on; everything else is kept dark, which leaves time to
 * copy half a picture in every refresh. So a new picture can appear every second refresh: 30 per second. */
#include <stdint.h>
#include "assets.h"
#include "layout.h"

#define VDP_DATA  (*(volatile uint16_t *)0xC00000)
#define VDP_DATA32 (*(volatile uint32_t *)0xC00000)
#define VDP_CTRL  (*(volatile uint16_t *)0xC00004)
#define VDP_CTRL32 (*(volatile uint32_t *)0xC00004)
#define VCOUNT    (*(volatile uint8_t *)0xC00008)
#define DRAM      ((volatile uint16_t *)0x300000)
#define JOB       DRAM[0xF000]
#define DONE      DRAM[0xF001]
#define PARAM     (DRAM + 0x6000)
#define SPRITE_LIST (DRAM + 0xF010)
#define REG(r, v) (VDP_CTRL = (uint16_t)(0x8000 | ((r) << 8) | (v)))
#define VRAM_W(a) (0x40000000UL | ((uint32_t)((a) & 0x3FFF) << 16) | ((a) >> 14))
#define FP(x)     ((int32_t)((x) * 256))

#define TRACK_NODES 128
#define TRACK_LEN  (TRACK_NODES << 8)
#define NODE_DIST  194
#define CAM_BACK   116
#define CAR_HALF_W 15
#define PLANE_A    0xC000
#define PLANE_B    0xE000
#define SPRITES    0xF000
#define HSCROLL    0xF400
#define SPARK_VRAM 0xF200
#define DIGIT_TILE (0xE800 / 32)
#define MAP_TILE   (DIGIT_TILE + 40)
#define BAR_TILE   (MAP_TILE + 20)
#define DOT_TILE   (BAR_TILE + 2)
#define FONT_TILE  (0xF800 / 32)
#define BLANK_TILE (0xF600 / 32)
#define PIC_BYTES  22528
#define PIC_WORDS  (PIC_BYTES / 2)
static const uint16_t car_vram[2] = { 0xB000, 0xD000 };

typedef struct { int16_t x, y, z, tx, ty, tz, rx, ry, rz, ux, uy, uz, bank, yaw_px, wall_l, wall_r, road_l, road_r; } TrackNode;
#define track_nodes ((const TrackNode *)TRACK_ADDR)

enum { PAD_UP = 1, PAD_DOWN = 2, PAD_LEFT = 4, PAD_RIGHT = 8, PAD_B = 16, PAD_C = 32, PAD_A = 64, PAD_START = 128 };

volatile uint16_t ticks;
static volatile uint16_t pad_now, pad_seen;
/* one picture on its way to the screen */
static volatile uint8_t up_busy, up_buf, up_slice, lit, shown;
static volatile uint16_t car_want, car_tiles;           /* view + 1 waiting to be loaded; tiles in use */
static uint8_t car_bank;
static uint16_t sprite_buf[4 * 16], sprite_show[4 * 16];
#define MAX_PICS 32
struct { uint16_t magic, pictures, svp_vblanks, wait_max, s, v, lat, lap, state, pos, late, crash, lap_[8]; } debug __attribute__((section(".data.0"))) = { 0x5350 };

static void dma_vram(uint32_t src, uint16_t dst, uint16_t words) {
    src >>= 1;
    REG(19, words & 255); REG(20, words >> 8);
    REG(21, src & 255); REG(22, (src >> 8) & 255); REG(23, (src >> 16) & 127);
    static volatile union { uint32_t l; uint16_t w[2]; } cmd;   /* the command has to come from work RAM */
    cmd.l = VRAM_W(dst) | 0x80;
    VDP_CTRL = cmd.w[0]; VDP_CTRL = cmd.w[1];
}
#define SVP_HALT (*(volatile uint16_t *)0xA15006)

static uint16_t read_pad(void) {
    volatile uint8_t *io = (volatile uint8_t *)0xA10003;
    *io = 0x40; __asm__("nop\n nop\n nop\n nop"); uint8_t a = *io;
    *io = 0x00; __asm__("nop\n nop\n nop\n nop"); uint8_t b = *io;
    *io = 0x40;
    return (uint16_t)(~((a & 0x3F) | ((b & 0x30) << 2)) & 0xFF);
}

#include "sound.h"
static int32_t approach(int32_t v, int32_t t, int32_t d) { if (v < t) { v += d; if (v > t) v = t; } else { v -= d; if (v < t) v = t; } return v; }
static inline int16_t mix(int16_t a, int16_t b, int f) { return (int16_t)(a + (((int32_t)(int16_t)(b - a) * (int16_t)f) >> 8)); }
static void copy_overlay(void);
#ifdef PROFILE
static uint16_t stamp(void) { uint16_t k; uint8_t v; do { k = ticks; v = VCOUNT; } while (k != ticks); return (uint16_t)(k * 262 + (v >= 199 ? v - 199 : v + 63)); }
#define MARK(i) { uint16_t k = stamp(); debug.lap_[i] += (uint16_t)(k - mark_); mark_ = k; }
static volatile uint16_t mark_;
#else
#define MARK(i)
#endif
/* Runs in every refresh, right below the picture */
void __attribute__((interrupt_handler)) hblank(void) {
    uint8_t v = VCOUNT;
    if (v < 100) {
        /* a new interval only counts from the next interrupt on: lines 11, 23, 199 */
        if (v < 10) return;     /* that needless one, late */
        if (v < 18) REG(10, 175); else { if (shown) REG(1, 0x54); REG(10, 11); lit = 1; }
        return;
    }
    if (v < 196) { REG(10, 11); return; }  /* out of step: start over */
    if (!lit) return;           /* the interval of 11 also fires once more at line 211 */
    lit = 0;
    REG(1, 0x14);
    ticks++;
#ifdef PROFILE
    uint16_t began = stamp();
#endif
    int copying = up_busy || car_want;
    snd_refresh(copying);
    if (copying) for (volatile int i = 0; i < 12; i++) { }      /* what the Z80 has begun to fetch it may finish */
    if (up_busy && !(up_slice == 0 && car_want)) {
        static const uint16_t from[3] = { 0, PIC_WORDS / 2, PIC_WORDS };
        uint16_t a = from[up_slice], n = (uint16_t)(from[up_slice + 1] - a);
        SVP_HALT = 0x0A;
        dma_vram(0x300000UL + (up_buf ? 0x6000UL : 0) + a * 2UL + 2, (uint16_t)((up_buf ? PIC_BYTES : 0) + a * 2), n);
        SVP_HALT = 0;
        if (++up_slice == 2) {              /* complete: turn to it, together with its sprites */
            VDP_CTRL32 = 0x40000010UL; VDP_DATA = up_buf ? 256 : 0; VDP_DATA = 0x3FF;   /* text one line lower: the top line is not shown */
            copy_overlay();
            up_busy = 0; shown = 1;             /* the screen stays dark until the first picture is there */
        }
    } else if (car_want) {
        car_bank ^= 1;
        dma_vram(CARS_ADDR + (uint32_t)(car_want - 1) * CAR_BYTES + 2, car_vram[car_bank], CAR_BYTES / 2);
        car_tiles = car_vram[car_bank] >> 5;
        car_want = 0;
    }
    if (copying) snd_copied();
    pad_now = read_pad(); pad_seen |= pad_now;
    /* the needless interrupt of line 211 may still be waiting: never return right before line 11, where the two would look alike */
    while ((v = VCOUNT) >= 8 && v < 13) { }
#ifdef PROFILE
    mark_ = (uint16_t)(mark_ + stamp() - began);
#endif
}

static void vdp_init(void) {
    static const uint8_t r[] = { 0x14, 0x14, PLANE_A >> 10, 0, PLANE_B >> 13, SPRITES >> 9, 0, 0, 0, 0, 11, 0, 0x00, HSCROLL >> 10, 0, 2, 0x10, 0, 0 };
    for (int i = 0; i < 19; i++) REG(i, r[i]);
    VDP_CTRL32 = 0xC0000000UL;
    for (int i = 0; i < 64; i++) VDP_DATA = PALETTE[i];
    VDP_CTRL32 = VRAM_W(PLANE_A);
    for (int i = 0; i < 32 * 64; i++) VDP_DATA = BLANK_TILE;
    VDP_CTRL32 = VRAM_W(PLANE_B);
    for (int i = 0; i < 32 * 64; i++) VDP_DATA = BLANK_TILE;
    /* the picture as tiles: cells of two tiles on top of each other */
    for (int pic = 0; pic < 2; pic++)
        for (int y = 0; y < 22; y++) {
            VDP_CTRL32 = VRAM_W(PLANE_A + (pic * 32 + 3 + y) * 64);
            for (int x = 0; x < 32; x++) VDP_DATA = (uint16_t)(pic * 704 + (y >> 1) * 64 + x * 2 + (y & 1));
        }
    VDP_CTRL32 = VRAM_W(FONT_TILE * 32);
    const uint16_t *f = (const uint16_t *)FONT_ADDR;
    for (int i = 0; i < FONT_CHARS * 16; i++) VDP_DATA = *f++;
    f = (const uint16_t *)EXTRA_ADDR;
    VDP_CTRL32 = VRAM_W(DIGIT_TILE * 32);
    for (int i = 0; i < 63 * 16; i++) VDP_DATA = *f++;
    VDP_CTRL32 = VRAM_W(SPARK_VRAM);
    for (int i = 0; i < 16 * 16; i++) VDP_DATA = *f++;
}

/* ---- track */
static int32_t mul14(int32_t a, int32_t b) { return ((int32_t)(int16_t)a * (int16_t)b) >> 14; }
static uint32_t isqrt32(uint32_t n) {
    uint32_t r = 0, b = 1UL << 30;
    while (b > n) b >>= 2;
    while (b) { if (n >= r + b) { n -= r + b; r = (r >> 1) + b; } else r >>= 1; b >>= 2; }
    return r;
}
/* how much the road turns over the next three nodes, left = negative; changes gradually along the way */
static int16_t node_bend(int16_t n) {
    int16_t c = track_nodes[(n + 3) & 127].yaw_px - track_nodes[n & 127].yaw_px;
    return c > 256 ? c - 512 : c < -256 ? c + 512 : c;
}
static int32_t track_bend(int32_t s) {
    int16_t f = (int16_t)(s & 255), n = (int16_t)(s >> 8), a = node_bend(n), b = node_bend(n + 1);
    return a + (((int32_t)(int16_t)(b - a) * f + 128) >> 8);
}

#include "race.h"
#include "hud.h"

/* dashboard rows and sprites go over together with the picture they belong to */
static void copy_overlay(void) {
    uint32_t d = show_dirty;
    show_dirty = 0;
    for (int r = 0; d; r++, d >>= 1) if (d & 1) dma_vram((uint32_t)scr_show[r], (uint16_t)(PLANE_B + (r + 3) * 64), 32);
    dma_vram((uint32_t)sprite_show, SPRITES, 4 * 16);
}

static int32_t cam_lat_fp;
/* ---- pictures the SVP puts into the scene: opponents, cones, smoke, your car rolling over */
static int16_t cam_x, cam_y, cam_z, view_m[9];          /* view_m: forward, right, up; 2.14 */
static struct Pic { int16_t z; uint16_t w[13]; } pics_[MAX_PICS];
static int npics;
typedef struct { int16_t x, z, foot, ground, rel, turned; } Spot;

static inline int16_t div16(int32_t a, int16_t b) { int32_t q = a; __asm__("divs.w %1,%0" : "+d"(q) : "dmi"(b) : "cc"); return (int16_t)q; }

#define TOP(v) ((int16_t)(((v) << 2) >> 16))            /* v / 16384 */
/* Track nodes as the camera sees them: position, direction to the right, direction ahead. Worked out when first needed. */
typedef struct { uint16_t when; int16_t x, y, z, rx, ry, rz, tx, tz; } NodeCam;
static NodeCam node_cam[32];
static uint16_t cam_when;
static const NodeCam *seen_node(int n) {
    NodeCam *o = &node_cam[n & 31];
    if (o->when == cam_when) return o;
    const TrackNode *t = &track_nodes[n & 127]; const int16_t *m = view_m;
    int16_t x = t->x - cam_x, y = t->y - cam_y, z = t->z - cam_z;
    o->when = cam_when;
    o->z = TOP(m16(x, m[0]) + m16(y, m[1]) + m16(z, m[2])); o->x = TOP(m16(x, m[3]) + m16(y, m[4]) + m16(z, m[5])); o->y = TOP(m16(x, m[6]) + m16(y, m[7]) + m16(z, m[8]));
    x = t->rx; y = t->ry; z = t->rz;
    o->rz = TOP(m16(x, m[0]) + m16(y, m[1]) + m16(z, m[2])); o->rx = TOP(m16(x, m[3]) + m16(y, m[4]) + m16(z, m[5])); o->ry = TOP(m16(x, m[6]) + m16(y, m[7]) + m16(z, m[8]));
    x = t->tx; y = t->ty; z = t->tz;
    o->tz = TOP(m16(x, m[0]) + m16(y, m[1]) + m16(z, m[2])); o->tx = TOP(m16(x, m[3]) + m16(y, m[4]) + m16(z, m[5]));
    return o;
}

/* where a place on the road appears on the screen; 0 = not in sight */
static int road_spot(int16_t s, int16_t lat, Spot *o, int heading) {
    int n = (s >> 8) & 127; int16_t f = s & 255;
    const NodeCam *a = seen_node(n), *b = seen_node(n + 1);
    int16_t vz = mix(a->z, b->z, f) + TOP(m16(mix(a->rz, b->rz, f), lat));
    if (vz < 56 || vz > 2380) return 0;
    int16_t vx = mix(a->x, b->x, f) + TOP(m16(mix(a->rx, b->rx, f), lat));
    if (vx > vz + 40 || vx < -vz - 40) return 0;
    int16_t vy = mix(a->y, b->y, f) + TOP(m16(mix(a->ry, b->ry, f), lat));
    if (vz < 1000) {                                    /* along the arc between the nodes, not the straight line */
        int16_t arc = (int16_t)((f * (256 - f)) >> 1);
        vx += (int16_t)(m16(TOP(m16((int16_t)(a->tx - b->tx), arc)), NODE_DIST / 2) >> 15);
        vz += (int16_t)(m16(TOP(m16((int16_t)(a->tz - b->tz), arc)), NODE_DIST / 2) >> 15);
    }
    o->x = 128 + div16(m16(vx, 192), vz); o->z = vz;
    int32_t y = m16(vy, 240);
    o->ground = 60 - div16(y, vz);
    o->turned = heading == 2;
    if (heading) o->foot = vz > 400 ? o->ground : 60 - div16(y, vz - 14);      /* the bodywork facing us touches the road a little nearer */
    if (heading == 2) {
        int16_t rx = mix(a->tx, b->tx, f), rz = mix(a->tz, b->tz, f);
        if (rz < 2048) rz = 2048;
        o->rel = div16((int32_t)rx << 8, rz) - div16((int32_t)vx << 8, vz);
    }
    return 1;
}

/* One picture with its foot at x, y: everything the chip needs to know, worked out here (see car_code() in tools/dsp.py) */
static void put_pic(int pic, int x, int y, int z, int buf) {
    static const uint16_t row_words[2] = { SVP_ROWT0, SVP_ROWT1 };
    if (npics >= MAX_PICS) return;
    uint32_t at = (SHELF_ADDR >> 1) + PICS[pic].at;
    int w = PICS[pic].w, h = PICS[pic].h;
    x -= PICS[pic].ax; y -= PICS[pic].ay;
    if (y < 0) { h += y; at -= m16((int16_t)y, (int16_t)w); y = 0; }
    if (h > 176 - y) h = 176 - y;
    int wx = x >> 2, s = x & 3, prime = 0;
    if (h <= 0 || wx >= 64 || wx + w < (s ? 0 : 1)) return;
    int c = wx < 0 ? -wx : 0, n = (w < 64 - wx ? w : 64 - wx) - c;
    uint16_t end = (s && wx + w < 64) ? SVP_CARFLUSH : SVP_CARNEXT;
    wx += c; at += (uint32_t)c;
    if (s && c) { prime = 1; at--; }
    struct Pic *p = &pics_[npics++];
    uint16_t *q = p->w;
    p->z = (int16_t)z;
    *q++ = (uint16_t)at; *q++ = (uint16_t)(0x0800 | (at >> 16)); *q++ = (uint16_t)w; *q++ = (uint16_t)h;
    *q++ = (uint16_t)(row_words[buf] + y); *q++ = (uint16_t)((wx >> 1) * 32 + (wx & 1)); *q++ = (uint16_t)prime;
    *q++ = (uint16_t)(s ? SVP_CARSHEND - 7 * (n & 7) : SVP_CARSTEND - 2 * (n & 7));
    *q++ = s ? SVP_CARSH : SVP_CARST; *q++ = end; *q++ = (uint16_t)((SVP_LISTC & 255) + 8 - (n >> 3));
    *q++ = (uint16_t)(0x8000U >> (4 * s)); *q = (uint16_t)(0xFFFFU >> (4 * s));
}

static int rival_view(int rel) {
    int m = rel < 0 ? -rel : rel, step = m < 16 ? 0 : m < 50 ? 1 : m < 96 ? 2 : m < 163 ? 3 : 4;
    return rel < 0 ? -step : step;
}

static void scene_pics(int buf, int dv, int chase, int tick) {
    static const uint16_t first_pic[6][9] = {
#define P(l, v) ((l) * 9 + (v)) * SIZES
#define L(l) { P(l, 0), P(l, 1), P(l, 2), P(l, 3), P(l, 4), P(l, 5), P(l, 6), P(l, 7), P(l, 8) }
        L(0), L(1), L(2), L(3), L(4), L(5) };
    Spot o;
    int16_t here = (int16_t)(me.s >> 8);
    npics = 0;
    if (++cam_when == 0) cam_when = 1;
    if (chase && me.crash_t > 0 && ((me.crash_t / 6) & 7)) {
        int turn = (me.crash_t / 6) & 7;
        if (me.crash_dir > 0) turn = 8 - turn;          /* the roof goes towards the track */
        int x = 128 + (int)((me.lat - cam_lat_fp) >> 8) * 192 / 88 + ((me.bend * 3) >> 3);
        put_pic(ROLL_PIC + turn - 1, x, 172 - crash_lift(me.crash_t), 88, buf);
        put_pic(SHADOW_PIC, x, 172, 89, buf);
    }
    for (int r = 0; r < NUM_RIVALS; r++) {
        Rival *c = &rivals[r];
        int16_t ds = AHEAD(at_s[r], here);
        if (ds < -CAM_BACK || ds > 2500 || !road_spot(at_s[r], at_lat[r], &o, ds < 400 || ((r ^ tick) & 3) == 0 ? 2 : 1)) continue;
        /* the pictures run from nose left to nose right. Keep the one in use until the angle is clearly past it. */
        if (o.turned) {
            int lo = rival_view(o.rel - 6), hi = rival_view(o.rel + 6);
            if (c->view < lo) c->view = (int8_t)lo;
            if (c->view > hi) c->view = (int8_t)hi;
        }
        put_pic(first_pic[c->livery][4 + c->view] + SIZE_OF[o.z >> 4], o.x, o.foot, o.z, buf);
    }
    for (int i = 0; i < NUM_CONES; i++) {
        const Cone *c = &cone[i];
        int16_t s = c->t ? (int16_t)(c->s >> 8) : cone_at[i][0], ds = AHEAD(s, here);
        if (ds < -CAM_BACK || ds > 1500 || !road_spot(s, c->t ? (int16_t)(c->lat >> 8) : cone_at[i][1], &o, 0)) continue;
        int pic = c->t == 0 ? 0 : c->t >= CONE_FLIGHT ? 2 : (c->t >> 2) & 7;
        put_pic(CONE_PIC + pic * SIZES + SIZE_OF[o.z >> 4], o.x, o.ground - (c->t ? hop(c->t, CONE_FLIGHT, 46) * 240 / o.z : 0), o.z, buf);
    }
    for (int i = 0; i < MAX_PUFFS; i++) {
        Puff *p = &puffs[i];
        if (p->life <= 0) continue;
        p->life -= dv; p->s += m16((int16_t)((me.v * 10) >> 5), (int16_t)dv);    /* hangs in the air just behind the car */
        if (p->life <= 0) continue;
        if (!road_spot((int16_t)((p->s >> 8) & 32767), (int16_t)(p->lat >> 8), &o, 0)) continue;
        int16_t age = PUFF_LIFE - p->life, w = div16(m16(17 + age, 80), o.z);
        put_pic(SMOKE_PIC + (age < 9 ? 0 : age < 17 ? 4 : age < 26 ? 8 : 12) + (w < 15 ? 0 : w < 22 ? 1 : w < 31 ? 2 : 3), o.x, o.ground + 4, o.z - 1, buf);
    }
}

/* farthest first */
static void send_pics(void) {
    uint8_t order[MAX_PICS];
    for (int i = 0; i < npics; i++) {
        int j = i;
        while (j > 0 && pics_[order[j - 1]].z < pics_[i].z) { order[j] = order[j - 1]; j--; }
        order[j] = (uint8_t)i;
    }
    *SPRITE_LIST = (uint16_t)npics;
    volatile uint16_t *e = SPRITE_LIST + 1;
    for (int i = 0; i < npics; i++) {
        const uint32_t *w = (const uint32_t *)pics_[order[i]].w; volatile uint32_t *q = (volatile uint32_t *)e;
        *q++ = *w++; *q++ = *w++; *q++ = *w++; *q++ = *w++; *q++ = *w++; *q++ = *w++;
        e += 12; *e++ = *(const uint16_t *)w;
    }
}

static void sprite(uint16_t *b, int x, int y, int size, uint16_t tile, int next) {
    b[0] = (uint16_t)(128 + y); b[1] = (uint16_t)(size << 8 | next); b[2] = tile; b[3] = (uint16_t)(128 + x);
}

/* Camera: a little above and behind the car, and which piece of the sky it sees. Fills in the SVP's parameters. */
static uint16_t param[25];
static void camera(int chase, int dv) {
    int32_t cam_s = (me.s >> 8) - (chase ? CAM_BACK : 0);
    if (cam_s < 0) cam_s += TRACK_LEN;
    cam_lat_fp += (((me.lat * (chase ? 7 : 8)) >> 3) - cam_lat_fp) * (dv > 5 ? 6 : dv + 1) >> 3;
    int16_t cl = (int16_t)(cam_lat_fp >> 8);
    const TrackNode *a = &track_nodes[(cam_s >> 8) & 127], *b = &track_nodes[((cam_s >> 8) + 1) & 127];
    int f = (int)(cam_s & 255); int32_t arc = (int32_t)f * (256 - f);
    int32_t ox = mix(a->x, b->x, f) + ((((a->tx - b->tx) * arc) >> 15) * (NODE_DIST / 2) >> 15);
    int32_t oy = mix(a->y, b->y, f) + ((((a->ty - b->ty) * arc) >> 15) * (NODE_DIST / 2) >> 15);
    int32_t oz = mix(a->z, b->z, f) + ((((a->tz - b->tz) * arc) >> 15) * (NODE_DIST / 2) >> 15);
    int16_t fx = mix(a->tx, b->tx, f), fy = mix(a->ty, b->ty, f), fz = mix(a->tz, b->tz, f);
    int16_t rx = mix(a->rx, b->rx, f), ry = mix(a->ry, b->ry, f), rz = mix(a->rz, b->rz, f);
    int16_t ux = mix(a->ux, b->ux, f), uy = mix(a->uy, b->uy, f), uz = mix(a->uz, b->uz, f);
    int32_t hl = (int32_t)isqrt32((uint32_t)((int32_t)fx * fx + (int32_t)fz * fz));
    int32_t lrx = ((int32_t)fz << 14) / hl, lrz = (-(int32_t)fx << 14) / hl;
    int32_t lux = mul14(fy, lrz), luy = mul14(fz, lrx) - mul14(fx, lrz), luz = -mul14(fy, lrx);
    int32_t cx = (lrx * 11 + rx * 5) >> 4, cy = (ry * 5) >> 4, cz = (lrz * 11 + rz * 5) >> 4;
    int32_t vx = (lux * 11 + ux * 5) >> 4, vy = (luy * 11 + uy * 5) >> 4, vz = (luz * 11 + uz * 5) >> 4;
    int32_t m[9] = { fx - mul14(vx, 629), fy - mul14(vy, 629), fz - mul14(vz, 629), cx, cy, cz, vx + mul14(fx, 629), vy + mul14(fy, 629), vz + mul14(fz, 629) };
    int eye = chase ? 38 : 22;
    cam_x = (int16_t)(ox + mul14(rx, cl) + mul14(ux, eye)); cam_y = (int16_t)(oy + mul14(ry, cl) + mul14(uy, eye)); cam_z = (int16_t)(oz + mul14(rz, cl) + mul14(uz, eye));
    int bg = (int)((cam_s + 128) >> 8) & 127;
    int16_t ya = SKY_YAW[(cam_s >> 8) & 127], yb = SKY_YAW[((cam_s >> 8) + 1) & 127], turn = yb - ya;      /* 1/16 pixels */
    if (turn > SKY_W * 8) turn -= SKY_W * 16;
    if (turn < -SKY_W * 8) turn += SKY_W * 16;
    int pan = ((ya + (int16_t)(m16(turn, (int16_t)f) >> 8) + 8) >> 4) - 128;
    if (pan < 0) pan += SKY_W;
    if (pan >= SKY_W) pan -= SKY_W;
    int row = SKY_HOR - 60 - (int)((m[1] * 240) >> 14);         /* the horizon rises and sinks with the slope of the road */
    if (row < 0) row = 0;
    if (row > SKY_ROWS - 68) row = SKY_ROWS - 68;
    uint16_t *q = param;
    *q++ = (uint16_t)cam_x; *q++ = (uint16_t)cam_y; *q++ = (uint16_t)cam_z;
    for (int i = 0; i < 9; i++) {
        int32_t v = m[i] * 2;
        view_m[i] = (int16_t)m[i];
        if (i >= 3 && i < 6) v = (m[i] * 8) / 5;                /* wide pixels: x is 4/5 */
        *q++ = (uint16_t)(v > 32767 ? 32767 : v < -32768 ? -32768 : v);
    }
    uint32_t na = NODE_AT[bg] >> 1, ta = SKY_ADDR >> 1, ba = ta + 256 + (uint32_t)((uint16_t)row * 188 + (pan >> 3));
    q++;                                                        /* which of the two pictures: filled in at the handover */
    *q++ = (uint16_t)na; *q++ = (uint16_t)(0x0800 | (na >> 16));
    *q++ = (uint16_t)ta; *q++ = (uint16_t)(0x0800 | (ta >> 16));
    *q++ = (uint16_t)ba; *q++ = (uint16_t)(0x0800 | (ba >> 16));
    *q++ = (uint16_t)(pan & 3); *q++ = (uint16_t)(pan >> 2 & 1);
    *q++ = GROUND_COL; *q++ = (uint16_t)(0x0800 | (CORNERS_ADDR >> 17));
    *q++ = 0; *q++ = SKY_SEEN[bg];
}

/* Hardware sprites: dots on the map, sparks, your car */
static void own_sprites(int chase, int tick) {
    static int view_now = 3, lead_node;
    if (!car_tiles && !car_want) car_want = (uint16_t)(view_now + 1);
    for (int i = 0; i < 12 * 4; i++) sprite_buf[i] = 0;
    int own = (int)(me.s >> 16) & 127, n = 2;
    int16_t far = (int16_t)(me.s >> 8), laps = me.lap;
    if ((tick & 7) == 0) {
        for (int r = 0; r < NUM_RIVALS; r++) if (rivals[r].lap > laps || (rivals[r].lap == laps && at_s[r] > far)) { laps = rivals[r].lap; far = at_s[r]; }
        lead_node = (far >> 8) & 127;
    }
#define MAP_XY(k) 208 + MAP_DOT[k][0], 24 + 32 + MAP_DOT[k][1]
    sprite(sprite_buf, MAP_XY(own), 0, 0xE000 | DOT_TILE, 1);
    sprite(sprite_buf + 4, MAP_XY(lead_node), 0, 0xA000 | DOT_TILE, 2);
    int32_t dl = (me.lat - cam_lat_fp) >> 8;                    /* CAM_BACK ahead of the camera, at its own place across the road */
    int mid = 128 + div16(m16((int16_t)dl, 192), (CAM_BACK * 194L) >> 8) + ((me.bend * 3) >> 3);
    if (chase && me.spark_t > 0) {
        sprite(sprite_buf + n * 4, mid + me.spark_side * 34 - 16, 24 + 156, 13, (uint16_t)(0x4000 | (SPARK_VRAM / 32 + (tick & 1) * 8)), n + 1);
        n++;
    }
    if (chase && !(me.crash_t > 0 && ((me.crash_t / 6) & 7))) {
        int32_t lean = (me.bend * (int32_t)(me.v >> 8)) >> 10;
        if (lean > 3) lean = 3;
        if (lean < -3) lean = -3;
        int32_t yaw = me.drift + lean + (me.vl >> 8);
        int view = 3 + (yaw > 24 ? 3 : yaw > 9 ? 2 : yaw > 3 ? 1 : yaw < -24 ? -3 : yaw < -9 ? -2 : yaw < -3 ? -1 : 0);
        if (view != view_now && !car_want) { view_now = view; car_want = (uint16_t)(view + 1); }
        int bounce = (me.v > FP(24) && (me.on_grass || me.scraping || (tick & 7) < 2)) ? tick & 1 : 0;
        int sx = mid - 44 + CAR_DX[view_now], sy = 24 + 176 - 88 - 4 + bounce - (me.crash_t ? crash_lift(me.crash_t) : 0);
        uint16_t t = car_tiles;
        for (int r = 0; r < 3; r++) for (int c = 0; c < 3; c++, n++) {
            int cw = c < 2 ? 4 : 3, ch = r < 2 ? 4 : 3;
            sprite(sprite_buf + n * 4, sx + c * 32, sy + r * 32, (cw - 1) << 2 | (ch - 1), (uint16_t)(0x4000 | t), n + 1);
            t = (uint16_t)(t + cw * ch);
        }
    }
    sprite_buf[n * 4 - 3] &= 0xFF00;                            /* end of the list */
}

int main(void) {
    vdp_init();
    JOB = 0; DONE = 0; *SPRITE_LIST = 0;
    hud_init();
    race_start();
    cam_lat_fp = (me.lat * 7) >> 3;
    snd_init();
    __asm__("move.w #0x2300,%sr");

    int autopilot = 1, chase_wanted = 1, buf = 0, first = 1, tick = 0;
    uint16_t last = ticks, prev = 0;
    for (;;) {
        uint16_t now = ticks, pad = (uint16_t)(pad_now | pad_seen), pressed = pad & (uint16_t)~prev;
        int dv = (uint16_t)(now - last);
        pad_seen = 0; prev = pad; last = now; tick++;
        if (dv < 1) dv = 1;
        if (dv > 2) debug.late++;
        if (dv > 12) dv = 12;
        if (me.state >= FINISHED) { if (pressed & PAD_START) { race_start(); autopilot = 1; } }
        else {
            if (pad & (PAD_LEFT | PAD_RIGHT | PAD_B | PAD_A)) autopilot = 0;
            if (pressed & PAD_START) autopilot ^= 1;
        }
        if (pressed & PAD_C) chase_wanted ^= 1;
        if (pressed & PAD_UP) want_music ^= 1;

        /* ---- driver, or the demo driver */
        int steer = 0, gas = 0, brake = 0;
        me.bend = (int16_t)track_bend(me.s >> 8);
        int16_t bend = me.bend, ab = bend < 0 ? -bend : bend;
        if (me.state >= FINISHED) brake = 1;
        else if (me.state == COUNTDOWN || autopilot) {
            gas = 1;
            if (me.state == COUNTDOWN) me.demo_lane = -40;
            else {
                if ((tick & 3) == 0) demo_think(ab);
                int32_t next = track_bend((me.s >> 8) + 500);
                if (next < 0) next = -next;
                if (next > 24 && me.v > FP(62)) { gas = 0; brake = me.v > FP(66); }
            }
            int16_t mph = me.v >> 8;
            int32_t st = (me.demo_lane - (me.lat >> 8)) * 8 - ((me.vl * 3) >> 2), hold = m16(ab, (int16_t)(mph * mph)) >> 11;
            st += bend < 0 ? -hold : hold;                      /* against the outward push */
            steer = (int)(st > 256 ? 256 : st < -256 ? -256 : st);
        } else {
            if (pad & PAD_LEFT) steer = -256;
            if (pad & PAD_RIGHT) steer = 256;
            gas = (pad & PAD_B) != 0; brake = (pad & PAD_A) != 0;
        }
        if (me.crash_t > 0) steer = gas = brake = 0;
        me.scraping = 0;
        for (int i = 0; i < dv; i++) race_step(steer, gas, brake);
        MARK(0)
        rivals_step(dv, tick);
        MARK(1)
        contact();
        int drifting = me.drift > 12 || me.drift < -12;
        if (!(tick & 1) && (drifting || (brake && me.v > FP(30) && me.state == ACTIVE) || (me.on_grass && me.v > FP(24) && !(tick & 2)))) {
            puff(me.s - FP(20), me.lat - FP(13)); puff(me.s - FP(20), me.lat + FP(13));
        }
        int chase = chase_wanted || me.crash_t > 0;             /* a crash is always shown from outside */
        MARK(2)
        camera(chase, dv);
        MARK(3)
        scene_pics(first ? buf : buf ^ 1, dv, chase, tick);

        MARK(4)
        /* ---- hand over: last picture to the screen, next one to the SVP */
        uint16_t t0 = ticks;
        if (!first) while (!DONE) { }
        uint16_t w = (uint16_t)(ticks - t0);
        while (up_busy) { }
        if (w > debug.wait_max) debug.wait_max = w;
        if (!first) {
            for (int i = 0; i < 16 * 4; i++) sprite_show[i] = sprite_buf[i];
            uint32_t d = scr_dirty; scr_dirty = 0;
            for (int r = 0; r < ROWS; r++) if (d >> r & 1) {
                uint32_t *p = (uint32_t *)scr[r], *q = (uint32_t *)scr_show[r];
                for (int i = 0; i < 16; i++) *q++ = *p++;
            }
            show_dirty = d;
            up_buf = (uint8_t)buf; up_slice = 0; up_busy = 1;
            buf ^= 1;
        }
        first = 0;
        MARK(5)
        param[12] = (uint16_t)buf;
        for (int i = 0; i < 25; i++) PARAM[i] = param[i];
        send_pics();
        DONE = 0; JOB = 1;
#ifdef MEASURE
        { uint16_t k0, k1; uint8_t v0, v1; do { k0 = ticks; v0 = VCOUNT; } while (k0 != ticks);
          while (!DONE) { }
          do { k1 = ticks; v1 = VCOUNT; } while (k1 != ticks);
          debug.svp_vblanks = (uint16_t)((uint16_t)(k1 - k0) * 262 + (v1 >= 199 ? v1 - 199 : v1 + 63) - (v0 >= 199 ? v0 - 199 : v0 + 63)); }
#endif
        MARK(6)
        debug.pictures++;
        debug.s = (uint16_t)(me.s >> 8); debug.v = (uint16_t)(me.v >> 8); debug.lat = (uint16_t)(me.lat >> 8); debug.lap = (uint16_t)me.lap;
        debug.state = (uint16_t)me.state; debug.pos = (uint16_t)me.pos; debug.crash = (uint16_t)me.crash_t;

        /* ---- what lies over the picture just handed over */
        own_sprites(chase, tick);
        int mph = (int)((me.v * 268L) / 25600), gear = mph < 58 ? 1 : mph < 110 ? 2 : mph < 158 ? 3 : 4;
        int rpm = gear == 1 ? 20 + mph * 80 / 58 : gear == 2 ? 45 + (mph - 58) * 55 / 52 : gear == 3 ? 52 + (mph - 110) : 58 + (mph - 158) * 42 / 44;
        if (rpm > 99) rpm = 99;
        want_rpm = (uint16_t)rpm; want_screech = (drifting || me.crash_t > 0) && me.v > FP(14);
        hud_draw(mph, gear, rpm, autopilot && me.state == ACTIVE);
        MARK(7)
    }
}
