/* Dashboard on the second tile plane: 22 rows of 32 characters over the picture. Only rows that changed are sent. */
#define ROWS      22
#define WHITE     0xA000                    /* in front of everything, palette 1 */
#define YELLOW    0xE000                    /* palette 3 */
#define DIGIT(d)  (DIGIT_TILE + (d) * 4)

static uint16_t scr[ROWS][32], scr_show[ROWS][32];
static uint32_t scr_dirty;                  /* rows changed since the last handover */
static volatile uint32_t show_dirty;        /* rows on their way to the screen */

static inline void cell(int r, int c, uint16_t t) { if (scr[r][c] != t) { scr[r][c] = t; scr_dirty |= 1UL << r; } }
static void text(int r, int c, const char *s, uint16_t look) {
    for (; *s; s++, c++) cell(r, c, *s == ' ' ? BLANK_TILE : (uint16_t)(look | (FONT_TILE + FONT_INDEX[(uint8_t)*s & 127])));
}
static void blank(int r, int c, int n) { while (n--) cell(r, c++, BLANK_TILE); }
static void big(int r, int c, int d, uint16_t look) {       /* a digit of 16 x 16, -1 = nothing */
    for (int i = 0; i < 4; i++) cell(r + (i & 1), c + (i >> 1), d < 0 ? BLANK_TILE : (uint16_t)(look | (DIGIT(d) + i)));
}
static void big_num(int r, int c, uint16_t v, int n, uint16_t look, int zeros) {
    for (int i = n - 1; i >= 0; i--, v /= 10) big(r, c + i * 2, (v || zeros || i == n - 1) ? v % 10 : -1, look);
}
static void num(int r, int c, uint16_t v, int n, uint16_t look) {
    char t[6]; t[n] = 0;
    for (int i = n - 1; i >= 0; i--, v /= 10) t[i] = (char)('0' + v % 10);
    text(r, c, t, look);
}
static void lap_time(int r, int c, uint16_t t, uint16_t look) {      /* m:ss.cc from sixtieths */
    uint16_t s = t / 60, h = (uint16_t)((t % 60) * 5) / 3;
    num(r, c, s / 60, 1, look); text(r, c + 1, ":", look); num(r, c + 2, s % 60, 2, look); text(r, c + 4, ".", look); num(r, c + 5, h, 2, look);
}
static void centre(int r, const char *s, uint16_t look) {
    int n = 0;
    while (s[n]) n++;
    int c = (32 - n) >> 1;
    blank(r, 1, c - 1); text(r, c, s, look); blank(r, c + n, 31 - c - n);
}

static void hud_init(void) {
    for (int r = 0; r < ROWS; r++) for (int c = 0; c < 32; c++) scr[r][c] = BLANK_TILE;
    text(0, 1, "LAP", WHITE); text(0, 14, "TIME", WHITE); text(0, 23, "POSITION", WHITE);
    text(2, 3, "/8", WHITE); text(2, 27, "/20", WHITE);
    for (int i = 0; i < 20; i++) cell(4 + (i & 3), 26 + (i >> 2), WHITE | (MAP_TILE + i));
    text(ROWS - 2, 8, "MPH", WHITE); text(ROWS - 3, 22, "GEAR", WHITE);
    scr_dirty = (1UL << ROWS) - 1;
}

static void hud_draw(int mph, int gear, int rpm, int demo) {
    static int16_t shown = -1, shown_laps = -1;
    static int16_t o_lap = -1, o_sec = -1, o_pos = -1, o_time = -1, o_mph = -1, o_rpm = -1, o_demo = -1, turn;
#define CHANGED(o, v) ((o) != (v) && ((o) = (int16_t)(v), 1))
    turn ^= 1;                                              /* the hundredths need not change in every picture */
    if (CHANGED(o_lap, me.lap)) big(1, 1, me.lap ? me.lap : 1, YELLOW);
    int16_t sec = (int16_t)((uint16_t)(me.timer + 59) / 60), blink = sec < 10 && (me.timer & 16) && me.state == ACTIVE;
    if (CHANGED(o_sec, sec | blink << 8)) big_num(1, 14, (uint16_t)sec, 2, blink ? WHITE : YELLOW, 1);
    if (CHANGED(o_pos, me.pos)) big_num(1, 23, (uint16_t)me.pos, 2, YELLOW, 0);
    if (turn && CHANGED(o_time, me.lap_time)) lap_time(4, 1, (uint16_t)me.lap_time, WHITE);
    if (shown_laps != me.laps_done) {                       /* the last laps, newest first, and the best one */
        shown_laps = me.laps_done;
        for (int i = 0; i < 2; i++) {
            int k = me.laps_done - 1 - i;
            if (k < 0) { blank(6 + i, 1, 7); continue; }
            lap_time(6 + i, 1, (uint16_t)me.last[k], me.last[k] == me.best ? YELLOW : WHITE);
        }
    }
    if (!turn && CHANGED(o_mph, mph)) { big_num(ROWS - 3, 1, (uint16_t)mph, 3, WHITE, 0); num(ROWS - 3, 27, (uint16_t)gear, 1, YELLOW); }
    if (!turn && CHANGED(o_rpm, rpm)) for (int i = 0; i < 9; i++) cell(ROWS - 2, 22 + i, (uint16_t)((i < 7 ? WHITE : YELLOW) | (rpm > 10 + i * 10 ? BAR_TILE : BAR_TILE + 1)));
    if (CHANGED(o_demo, demo)) text(ROWS - 2, 14, demo ? "DEMO" : "    ", YELLOW);

    int16_t want = (int16_t)(me.banner * 4 + (me.state >= FINISHED ? (me.count++ >> 5) & 1 : me.banner == B_TIME && me.lap == TOTAL_LAPS && me.banner_lap ? 2 : 0));
    if (want == shown) return;
    shown = want;
    for (int r = 7; r < 11; r++) blank(r, r == 7 ? 8 : 1, r == 7 ? 17 : 30);
    switch (me.banner) {
    case B_ROLLING: centre(9, "ROLLING START", YELLOW); break;
    case B_3: big(8, 15, 3, YELLOW); break;
    case B_2: big(8, 15, 2, YELLOW); break;
    case B_1: big(8, 15, 1, YELLOW); break;
    case B_GO: centre(9, "GO!", YELLOW); break;
    case B_TIME:
        centre(8, me.lap == TOTAL_LAPS && me.banner_lap ? "FINAL LAP!" : "TIME EXTENSION", YELLOW);
        if (me.banner_lap) lap_time(10, 12, (uint16_t)me.banner_lap, WHITE);
        break;
    case B_GOAL: centre(8, "GOAL!", YELLOW); if (want & 1) centre(10, "PRESS START", WHITE); break;
    case B_OVER: centre(8, "GAME OVER", YELLOW); if (want & 1) centre(10, "PRESS START", WHITE); break;
    }
}
