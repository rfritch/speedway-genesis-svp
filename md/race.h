/* The race: 19 opponents, countdown, clock, laps, walls, cones, crashes. The rules are those of the 32X version;
 * positions along the track are 24.8 numbers and one node is 256 units, so a whole lap is 32768. */
#define NUM_RIVALS   19
#define FIELD_SIZE   20
#define TOTAL_LAPS   8
#define CAR_WIDTH    30
#define CAR_LEN_S    104
#define GRID_NODES   36
#define CHECKPOINT   79
#define CRASH_LEN    96
#define CONE_FLIGHT  54
#define PUFF_LIFE    34
#define MAX_PUFFS    8

enum { COUNTDOWN, ACTIVE, FINISHED, GAMEOVER };
enum { B_NONE, B_ROLLING, B_3, B_2, B_1, B_GO, B_TIME, B_GOAL, B_OVER };
enum { S_GENTLEMEN, S_THREE, S_TWO, S_ONE, S_GO, S_TIME, S_FINAL, S_VICTORY, S_GAMEOVER, S_OK, S_OFFTRACK, S_ROLL, S_WALL, S_CONE, S_GREAT };

typedef struct { int32_t s, lat; int16_t v, base_v, want, target, lane, cooldown; int8_t view; uint8_t livery; int16_t lap; } Rival;
typedef struct { int32_t s, lat; int16_t life; } Puff;
typedef struct { int32_t s, lat; int16_t v, vl, t; } Cone;
static const int16_t cone_at[][2] = {
    { 28 * 256, -168 }, { 30 * 256, -172 }, { 32 * 256, -174 }, { 34 * 256, -174 }, { 36 * 256, -176 },
    { 114 * 256, -178 }, { 115 * 256 + 128, -178 }, { 117 * 256, -178 }, { 118 * 256 + 128, -178 },
    { 120 * 256, -178 }, { 121 * 256 + 128, -178 }, { 123 * 256, -178 }, { 124 * 256 + 128, -178 } };
#define NUM_CONES 13
static const int16_t lanes[4] = { -120, -40, 40, 120 };

static Rival rivals[NUM_RIVALS];
static int16_t at_s[NUM_RIVALS], at_lat[NUM_RIVALS], to_lat[NUM_RIVALS];     /* the same in whole units, for quick comparisons */
static Puff puffs[MAX_PUFFS];
static Cone cone[NUM_CONES];
static struct {
    int32_t s, lat;                 /* 24.8 */
    int16_t v, vl, drift, brake_time, corner_time, swerve, crash_t, crash_dir, crash_wait, knock_wait, spark_t, spark_side;
    int16_t lap, timer, lap_time, best, last[TOTAL_LAPS], laps_done, state, count, banner, banner_t, banner_lap, chk, pos, final_pos;
    int16_t wall_cd, grass_cd, grass_t, bend, on_grass, scraping, braking, demo_lane;
} me;

/* distance ahead along the closed track, -16384 .. 16383 */
#define AHEAD(a, b) ((int16_t)((int16_t)(uint16_t)((uint16_t)((a) - (b)) << 1) >> 1))
static inline int16_t ahead(int32_t a, int32_t b) { int16_t d = (int16_t)((a - b) >> 8); return AHEAD(d, 0); }
static inline int32_t m16(int16_t a, int16_t b) { return (int32_t)a * b; }
static int hop(int t, int n, int peak) { return (int)(((int32_t)(4 * peak) * (t * (n - t))) / (n * n)); }
static int crash_lift(int t) { return t < 50 ? hop(t, 50, 52) : t < 80 ? hop(t - 50, 30, 20) : t < 96 ? hop(t - 80, 16, 6) : 0; }

static void puff(int32_t s, int32_t lat) {
    Puff *p = puffs;
    for (int i = 0; i < MAX_PUFFS; i++) if (puffs[i].life < p->life) p = &puffs[i];
    p->s = s; p->lat = lat; p->life = PUFF_LIFE;
}

static void race_start(void) {
    int16_t best = me.best;
    for (uint16_t i = 0; i < sizeof me / 2; i++) ((int16_t *)&me)[i] = 0;
    me.best = best;
    me.s = FP((int32_t)(TRACK_NODES - GRID_NODES) << 8); me.lat = FP(-40); me.v = FP(46);
    me.timer = 45 * 60; me.count = COUNTDOWN_LEN; me.banner = B_ROLLING; me.grass_cd = 240; me.pos = FIELD_SIZE; me.demo_lane = -40;
    for (int i = 0; i < NUM_CONES; i++) cone[i].t = 0;
    for (int i = 0; i < MAX_PUFFS; i++) puffs[i].life = 0;
    /* everybody lines up ahead of you: a tight rolling pack, then the front runners */
    for (int i = 0; i < NUM_RIVALS; i++) {
        Rival *c = &rivals[i];
        int32_t s = (me.s >> 8) + (i < 10 ? 240 + i * 200 : 2240 + (int32_t)(i - 9) * 620);
        c->lap = 0;
        if (s >= TRACK_LEN) { s -= TRACK_LEN; c->lap = 1; }
        c->s = s << 8; c->target = c->lane = lanes[(i * 3 + 2) & 3]; c->lat = FP(c->lane);
        c->v = c->want = FP(46); c->base_v = (int16_t)(FP(50) + i * 235); c->cooldown = (int16_t)(120 + i * 37);
        c->livery = (uint8_t)(i % LIVERIES); c->view = 0;
        at_s[i] = (int16_t)s; at_lat[i] = to_lat[i] = c->lane;
    }
    snd_music(0); snd_play(S_GENTLEMEN);
}

static int lane_free(int r, int16_t lat) {
    int16_t s = at_s[r], d = AHEAD((int16_t)(me.s >> 8), s), l = (int16_t)((me.lat >> 8) - lat);
    if (d > -230 && d < 260 && l > -40 && l < 40) return 0;
    for (int k = 0; k < NUM_RIVALS; k++) {
        if (k == r || to_lat[k] != lat) continue;
        d = AHEAD(at_s[k], s);
        if (d > -230 && d < 260) return 0;
    }
    return 1;
}

/* What a driver wants to do; every one of them thinks once in four pictures */
static void rival_think(Rival *c, int r, int racing) {
    int16_t lat = (int16_t)(c->lat >> 8), bend = (int16_t)track_bend(c->s >> 8);
    if (bend < 0) bend = -bend;
    int16_t want = racing ? c->base_v : FP(46), corner = (int16_t)(FP(70) - bend * 90);
    if (want > corner) want = corner;
    int16_t gap = 420, lead = 0, s = at_s[r], l = (int16_t)((me.lat >> 8) - lat), d = AHEAD((int16_t)(me.s >> 8), s);
    if (d > 0 && d < gap && l > -34 && l < 34) { gap = d; lead = me.v; }
    const int16_t *o = at_s;
    for (int k = 0; k < NUM_RIVALS; k++) {              /* nearest car ahead in the same lane */
        int16_t e = *o++;
        d = AHEAD(e, s);
        if (d <= 0 || d >= gap) continue;
        l = at_lat[k] - lat;
        if (l > -34 && l < 34) { gap = d; lead = rivals[k].v; }
    }
    int blocked = gap < 420 && lead < want;
    if (blocked && gap < 230) {
        int16_t m = (int16_t)(lead - (gap < 150 ? FP(3) : 0));
        if (m < 0) m = 0;
        if (want > m) want = m;
    }
    c->want = want;
    if (racing && c->cooldown <= 0 && (blocked || c->cooldown < -400)) {
        int lane = 0;
        while (lane < 3 && c->target > lanes[lane]) lane++;
        int side = ((r + (int)(c->s >> 17)) & 1) ? 1 : -1;
        for (int k = 0; k < 2; k++, side = -side) {
            int n = lane + side;
            if (n < 0 || n > 3 || !lane_free(r, lanes[n])) continue;
            c->target = to_lat[r] = lanes[n]; break;
        }
        c->cooldown = 110;
    }
    const TrackNode *t = &track_nodes[(c->s >> 16) & 127];
    int16_t lo = t->road_l + CAR_HALF_W + 4, hi = t->road_r - CAR_HALF_W - 4;
    c->lane = c->target < lo ? lo : c->target > hi ? hi : c->target;
}

static void rivals_step(int16_t dv, int tick) {
    int16_t up = (int16_t)(60 * dv), down = (int16_t)(170 * dv);
    int racing = me.state != COUNTDOWN;
    for (int r = 0; r < NUM_RIVALS; r++) {
        Rival *c = &rivals[r];
        if (((r ^ tick) & 3) == 0) rival_think(c, r, racing);
        c->cooldown -= dv;
        if (c->cooldown < -1000) c->cooldown = -1000;
        int16_t v = c->v, want = c->want;
        if (v < want) { v += up; if (v > want) v = want; } else if (v > want) { v -= down; if (v < want) v = want; }
        c->v = v;
        c->s += m16((int16_t)((uint16_t)(v * 3) >> 3), dv);
        if (c->s >= FP((int32_t)TRACK_LEN)) { c->s -= FP((int32_t)TRACK_LEN); c->lap++; }
        int32_t t = FP((int32_t)c->lane), off = t - c->lat;
        if (off) {                                  /* ease out of a lane change instead of stopping dead */
            if (off < 0) off = -off;
            int16_t rate = (int16_t)(off > 4672 ? 170 : 24 + (off >> 5));
            c->lat = approach(c->lat, t, m16(rate, dv));
        }
        at_s[r] = (int16_t)(c->s >> 8); at_lat[r] = (int16_t)(c->lat >> 8);
    }
}

static void spark(int t, int side) { me.spark_t = (int16_t)t; me.spark_side = (int16_t)side; }

static void contact(void) {
    int pos = 1;
    int16_t here = (int16_t)(me.s >> 8), laps = me.lap + (me.state == FINISHED);
    for (int r = 0; r < NUM_RIVALS; r++) {
        Rival *c = &rivals[r];
        int16_t ds = AHEAD(at_s[r], here), as = ds < 0 ? -ds : ds;
        if (as < CAR_LEN_S) {
            int16_t dl = (int16_t)((c->lat - me.lat) >> 8), al = dl < 0 ? -dl : dl;
            if (al < CAR_WIDTH && (me.crash_t == 0 || me.crash_t > 80)) {
                int dir = dl >= 0 ? 1 : -1, over_l = CAR_WIDTH - al, over_s = ((CAR_LEN_S - as) * 3) >> 2;
                spark(7, dir);
                if (me.wall_cd == 0) { snd_play(S_WALL); me.wall_cd = 22; }
                if (over_l <= over_s) {             /* side by side: push both apart */
                    int32_t half = over_l * 128 * dir;
                    me.lat -= half; c->lat += half;
                    if (me.vl * dir > 0) me.vl = -(me.vl >> 1);
                    me.vl -= dir * 60; me.v -= me.v >> 6;
                } else if (ds >= 0) {               /* we ran into the back of them: trade speed */
                    if (me.v > c->v) { int16_t v = c->v; c->v = v + ((me.v - v) >> 1) + FP(2); me.v = v - FP(1); }
                    c->s += FP((int32_t)(CAR_LEN_S - as));
                } else {                            /* they ran into us */
                    if (c->v > me.v) { int16_t v = me.v; me.v = v + ((c->v - v) >> 1); c->v = v - FP(1); }
                    c->s -= FP((int32_t)(CAR_LEN_S - as));
                }
                if (me.v < 0) me.v = 0;
                if (c->v < 0) c->v = 0;
                if (c->s < 0) { c->s += FP((int32_t)TRACK_LEN); c->lap--; }
                if (c->s >= FP((int32_t)TRACK_LEN)) { c->s -= FP((int32_t)TRACK_LEN); c->lap++; }
                at_s[r] = (int16_t)(c->s >> 8); at_lat[r] = (int16_t)(c->lat >> 8);
            }
        }
        if (c->lap > laps || (c->lap == laps && at_s[r] > here)) pos++;
    }
    if (me.state >= FINISHED) { if (!me.final_pos) me.final_pos = (int16_t)pos; pos = me.final_pos; }
    me.pos = (int16_t)pos;
}

/* The demo driver picks the clearest lane, preferring the usual line */
static void demo_think(int16_t ab) {
    int16_t lat = (int16_t)(me.lat >> 8), usual = ab > 6 ? -60 : -40, best = -32000, here = (int16_t)(me.s >> 8), room[4] = { 900, 900, 900, 900 };
    for (int r = 0; r < NUM_RIVALS; r++) {
        int16_t d = AHEAD(at_s[r], here), l = at_lat[r];
        if (d <= -130 || d >= 900) continue;
        if (d < 0) d = 0;
        for (int k = 0; k < 4; k++) if (l - lanes[k] > -42 && l - lanes[k] < 42 && d < room[k]) room[k] = d;
    }
    for (int k = 0; k < 4; k++) {
        int16_t off = lanes[k] - usual, move = lanes[k] - lat, score = room[k] * 2 - (off < 0 ? -off : off) - (move < 0 ? -move : move);
        if (score > best) { best = score; me.demo_lane = (room[k] < 900 || k != 1) ? lanes[k] : usual; }
    }
}

static void cones_step(void) {
    for (int i = 0; i < NUM_CONES; i++) {
        Cone *c = &cone[i];
        if (c->t == 0) {
            int16_t ds = ahead(FP((int32_t)cone_at[i][0]), me.s), dl;
            if (ds <= -46 || ds >= 58 || (dl = (int16_t)(cone_at[i][1] - (me.lat >> 8))) <= -21 || dl >= 21 || me.v <= FP(6) || me.crash_t) continue;
            c->t = 1; c->s = FP((int32_t)cone_at[i][0]); c->lat = FP((int32_t)cone_at[i][1]);
            c->v = me.v + (me.v >> 3); c->vl = (int16_t)(dl * 14 + (me.vl >> 1) + ((i & 1) ? 60 : -60));
            me.v -= me.v >> 5;
            snd_play(S_CONE);
        } else if (c->t < CONE_FLIGHT) {
            c->t++; c->s += (c->v * 3) >> 3; c->lat += c->vl; c->v -= c->v >> 6;
            if (c->s >= FP((int32_t)TRACK_LEN)) c->s -= FP((int32_t)TRACK_LEN);
        } else {                                    /* lies there until we are well past, then a marshal puts it back */
            int16_t ds = ahead(c->s, me.s);
            if (ds < -1500 || ds > 6000) c->t = 0;
        }
    }
}

/* One sixtieth of a second */
static void race_step(int steer, int gas, int brake) {
    if (me.state == COUNTDOWN) {
        me.count--;
        int b = me.count > 135 ? B_ROLLING : me.count > 90 ? B_3 : me.count > 45 ? B_2 : me.count > 0 ? B_1 : B_GO;
        if (b == B_GO) { me.state = ACTIVE; me.banner_t = 60; snd_music(MUSIC_LEAD); }
        if (b != me.banner && b != B_ROLLING) snd_play(S_THREE + b - B_3);
        me.banner = (int16_t)b;
    } else if (me.banner_t > 0 && --me.banner_t == 0 && me.state == ACTIVE) me.banner = B_NONE;
    if (me.wall_cd > 0) me.wall_cd--;
    if (me.grass_cd > 0) me.grass_cd--;
    if (me.crash_wait > 0) me.crash_wait--;
    if (me.spark_t > 0) me.spark_t--;

    const TrackNode *a = &track_nodes[(me.s >> 16) & 127], *b = &track_nodes[((me.s >> 16) + 1) & 127];
    int f = (int)((me.s >> 8) & 255);
    int16_t bend = me.bend, ab = bend < 0 ? -bend : bend, lat = (int16_t)(me.lat >> 8);
    me.on_grass = lat < mix(a->road_l, b->road_l, f) - 4 || lat > mix(a->road_r, b->road_r, f) + 4;
    if (me.on_grass && me.state == ACTIVE && me.v > FP(16)) {
        if (++me.grass_t == 48 && me.grass_cd == 0) { snd_play(S_OFFTRACK); me.grass_cd = 360; }
    } else me.grass_t = 0;

    int32_t v = me.v;
    int32_t top = FP(74);
    if (ab > 12) top = FP(76) - ab * 90;                    /* tyres scrub in the bends */
    if (me.on_grass) top = FP(38);
    if (me.state == COUNTDOWN) top = FP(46);
    if (v > top) v = approach(v, top, me.on_grass ? 110 : 60);
    else if (gas) v = approach(v, top, v < FP(34) ? 128 : v < FP(58) ? 77 : 31);
    else v = approach(v, 0, 40);
    if (brake) v = approach(v, 0, 230);
    me.v = (int16_t)v;

    if (steer > 200) me.swerve = me.swerve < 0 ? 1 : me.swerve + (me.swerve < 999);
    else if (steer < -200) me.swerve = me.swerve > 0 ? -1 : me.swerve - (me.swerve > -999);
    else me.swerve = 0;

    /* steering: sideways speed builds up smoothly, and bends push the car outwards */
    int16_t grip = (int16_t)(v > FP(25) ? 440 : (v * 440) / FP(25));
    if (me.on_grass) grip = (int16_t)((grip * 5) >> 3);
    int16_t want = (int16_t)(m16((int16_t)steer, grip) >> 8), mph = (int16_t)(v >> 8), push = (int16_t)(m16(ab, (int16_t)(mph * mph)) >> 10);
    me.vl += (want - me.vl) / 8;
    if (me.vl > -8 && me.vl < 8 && !want) me.vl = 0;
    if (push > 160) push = 160;
    me.lat += me.vl + (bend < 0 ? push : -push);

    /* the tail steps out when braking hard into a real bend, or a little after leaning on a tight one flat out for long */
    int into = (steer > 200 || steer < -200) && ((steer < 0) == (bend < 0)), slide = 0;
    if (into && brake && ab >= 12 && v > FP(38)) { if (me.brake_time < 46) me.brake_time++; } else if (me.brake_time > 0) me.brake_time -= 2;
    if (into && ab >= 26 && v > FP(62)) { if (me.corner_time < 130) me.corner_time++; } else if (me.corner_time > 0) me.corner_time -= 3;
    if (into) slide = me.brake_time > 12 ? 6 + me.brake_time - 12 : me.corner_time > 96 ? 11 : 0;
    if (slide > 34) slide = 34;
    me.drift = (int16_t)approach(me.drift, steer < 0 ? -slide : slide, slide ? 1 : 2);

    if (me.crash_t > 0) {                                   /* rolling: no grip, sliding away from the wall and slowing */
        if (me.v > FP(20)) me.v -= 90;
        me.vl = (int16_t)(-me.crash_dir * (CRASH_LEN - me.crash_t) * 3); me.drift = 0;
        if (me.crash_t == 50 || me.crash_t == 80 || me.crash_t == CRASH_LEN) {
            spark(8, -me.crash_dir); puff(me.s, me.lat - FP(12)); puff(me.s, me.lat + FP(12));
            if (me.crash_t == 80) snd_play(S_OK);
        }
        if (++me.crash_t > CRASH_LEN) me.crash_t = 0;
    }
    cones_step();

    int32_t lo = FP((int32_t)mix(a->wall_l, b->wall_l, f) + CAR_HALF_W), hi = FP((int32_t)mix(a->wall_r, b->wall_r, f) - CAR_HALF_W);
    if (me.lat < lo || me.lat > hi) {
        int16_t hit = me.vl < 0 ? -me.vl : me.vl, side = me.lat > hi ? 1 : -1;
        me.lat = side > 0 ? hi : lo;
        /* a long swerve straight into the wall nearly flat out: over she goes. Anything less only scrapes. */
        if (!me.crash_t && !me.crash_wait && me.state == ACTIVE && me.swerve * side > 34 && me.vl * side > 380 && me.v > FP(62)) {
            me.crash_t = 1; me.crash_wait = 480; me.crash_dir = side; me.wall_cd = 90;
            snd_play(S_ROLL);
        }
        if (hit > 150) me.v -= hit * 4;
        me.vl = -(me.vl >> 2);
        if (me.v > FP(40)) me.v -= 50;
        if (me.v < 0) me.v = 0;
        me.scraping = 1;
        if (me.v > FP(30)) spark(5, side);
        if (hit > 110 && !me.wall_cd) { snd_play(S_WALL); me.wall_cd = 24; }
    }

    int32_t before = me.s;
    me.s += (me.v * 3) >> 3;
    if (me.state == ACTIVE) {
        if (me.lap_time < 32000) me.lap_time++;
        if (!me.chk && before < FP((int32_t)CHECKPOINT << 8) && me.s >= FP((int32_t)CHECKPOINT << 8)) {
            me.chk = 1; me.timer += 15 * 60; me.banner = B_TIME; me.banner_t = 85; me.banner_lap = 0;
            snd_play(S_TIME);
        }
    }
    if (me.s >= FP((int32_t)TRACK_LEN)) {
        me.s -= FP((int32_t)TRACK_LEN);
        if (me.lap == 0) me.lap = 1;
        else if (me.state == ACTIVE && me.lap_time > 240) {
            int best = me.lap >= 2 && me.best && me.lap_time < me.best;
            me.last[me.laps_done++] = me.lap_time; me.banner_lap = me.lap_time;
            if (!me.best || me.lap_time < me.best) me.best = me.lap_time;
            if (me.lap >= TOTAL_LAPS) { me.state = FINISHED; me.banner = B_GOAL; snd_play(S_VICTORY); }
            else {
                me.lap++; me.timer += 20 * 60; me.banner = B_TIME; me.banner_t = 110;
                snd_play(me.lap == TOTAL_LAPS ? S_FINAL : best ? S_GREAT : S_TIME);
            }
        }
        me.chk = 0;
        if (me.state == ACTIVE) me.lap_time = 0;
    }
    if (me.state == ACTIVE && --me.timer <= 0) { me.timer = 0; me.state = GAMEOVER; me.banner = B_OVER; snd_play(S_GAMEOVER); }
    if (me.timer > 99 * 60) me.timer = 99 * 60;
}
