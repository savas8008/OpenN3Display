/* SPDX-License-Identifier: GPL-3.0-or-later */
/* Host test of n3_aircraft_row.h against a stand-in for DJI's Select Aircraft list. */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define CHECK(x) do { if (!(x)) { printf("line %d: %s\n", __LINE__, #x); exit(1); } } while (0)

static void *fake_next(const char *name);
static void *fake_sym(const char *name);
#define ROW_NEXT fake_next
#define ROW_SYM  fake_sym
static void mlog(const char *msg) { (void)msg; }
static int starts;
static void row_start(void) { starts++; }
static void row_channel(char *out, size_t size) { snprintf(out, size, "R5"); }
#include "n3_aircraft_row.h"

enum { AIRCRAFT = 13, TILE_BYTES = 152 };
static uint64_t tiles[AIRCRAFT][TILE_BYTES / 8], copied[TILE_BYTES / 8], picture;
static int count = AIRCRAFT, first = 0, set_index = -1, sets, posts, linked, motors, no_status;
static char text[64];
static const char *missing = "";
static void *klass[ROW_SET_POINTER / 8 + 1];
static int source; /* stands for the object that gets the press */

static int dji_size(void *l) { (void)l; return count; }
static void *dji_at(void *l, int i)
{
    (void)l;
    CHECK(i >= 0 && i < count); /* DJI's own At stops the program past the end */
    return i < first ? NULL : (void *)tiles[i];
}
static void dji_set(void *s, int i) { CHECK(s == &source); set_index = i; sets++; }
static void *f_string(const char *s) { snprintf(text, sizeof text, "%s", s); return text; }
static void *f_share(void *s) { return s; }
static void *f_create(const void *c, void *a) { CHECK(c && !a); return &picture; }
static void *f_copy(void *t) { memcpy(copied, t, sizeof copied); return copied; }
static void f_close(void *o, void *s) { (void)o; (void)s; }
static void f_post(row_slot s, void *sender)
{
    CHECK(s.obj == &source && s.fn == (void *)f_close && sender == &source);
    posts++;
}
static void *f_shared(const void *o, const void *c) { CHECK(o && c); return no_status ? NULL : &source; }
/* Only the low byte of these two holds the answer. */
static int f_linked(void *s) { (void)s; return 0x7f00 | linked; }
static int f_motors(void *s) { (void)s; return 0x7f00 | motors; }

static const struct { const char *name; void *next, *sym; } table[] = {
    { "DuStatusMenuUavSwitchItemMenuDataSource_Size", (void *)dji_size, NULL },
    { "DuStatusMenuUavSwitchItemMenuDataSource_At", (void *)dji_at, NULL },
    { "DuStatusMenuUavSwitchDataSource_OnSetToSetUavType", (void *)dji_set, NULL },
    { "EwNewStringAnsi", NULL, (void *)f_string },
    { "EwShareString", NULL, (void *)f_share },
    { "EwNewObjectIndirect", NULL, (void *)f_create },
    { "MxBindableMenuItemData_CreateCopy", NULL, (void *)f_copy },
    { "EwPostSignal", NULL, (void *)f_post },
    { "EwGetAutoObject", NULL, (void *)f_shared },
    { "DuOSDCommonStatus_OnGetIsUavConnectedProp", NULL, (void *)f_linked },
    { "DuOSDCommonStatus_OnGetIsMotorUpProp", NULL, (void *)f_motors },
    { "DuStatusMenuUavSwitchDataSource_DismissCurrentMenu", NULL, (void *)f_close },
    { "__vmt_MxBindableMenuItemIndexedImageValue", NULL, &picture },
    { "DuOSDgCommonStatus", NULL, &source },
    { "__vmt_DuOSDCommonStatus", NULL, &source },
    { "__vmt_DuStatusMenuUavSwitchItemMenuDataSource", NULL, klass },
};
enum { SYMBOLS = sizeof table / sizeof table[0] };
static void *find(const char *name, int next)
{
    if (!strcmp(name, missing)) return NULL;
    for (int i = 0; i < SYMBOLS; i++)
        if (!strcmp(name, table[i].name)) return next ? table[i].next : table[i].sym;
    printf("unknown symbol %s\n", name);
    exit(1);
}
static void *fake_next(const char *name) { return find(name, 1); }
static void *fake_sym(const char *name) { return find(name, 0); }

#define SIZE()   DuStatusMenuUavSwitchItemMenuDataSource_Size(NULL)
#define AT(i)    DuStatusMenuUavSwitchItemMenuDataSource_At(NULL, i)
#define PRESS(i) DuStatusMenuUavSwitchDataSource_OnSetToSetUavType(&source, i)

static void reset(void)
{
    row_dji_size = NULL; row_dji_at = NULL; row_dji_set = NULL;
    memset(&row_ew, 0, sizeof row_ew);
    row_on = 0; row_index = -1;
    klass[11] = (void *)DuStatusMenuUavSwitchItemMenuDataSource_Size;
    klass[12] = (void *)DuStatusMenuUavSwitchItemMenuDataSource_At;
    klass[ROW_SET_POINTER / 8] = (void *)DuStatusMenuUavSwitchDataSource_OnSetToSetUavType;
}
static void check_stock(void)
{
    CHECK(SIZE() == AIRCRAFT);
    for (int i = 0; i < AIRCRAFT; i++) {
        CHECK(AT(i) == (void *)tiles[i]);
        PRESS(i);
        CHECK(set_index == i);
    }
    CHECK(!starts && !posts);
}

int main(void)
{
    for (int i = 0; i < AIRCRAFT; i++) {
        memset(tiles[i], 0x11 + i, sizeof tiles[i]);
        memcpy((uint8_t *)tiles[i] + TILE_KIND, &(int32_t){ KIND_AIRCRAFT }, 4);
    }

    /* Not enabled: DJI's list as it is */
    reset();
    check_stock();

    /* Any missing symbol, or a list that would not call us: no row, DJI's list as it is */
    for (int i = 0; i < SYMBOLS; i++) {
        reset();
        missing = table[i].name;
        CHECK(!row_enable() && !row_on);
        missing = "";
        check_stock();
    }
    static const int pointers[] = { 11, 12, ROW_SET_POINTER / 8 };
    for (int i = 0; i < 3; i++) {
        reset();
        klass[pointers[i]] = &picture;
        CHECK(!row_enable() && !row_on);
        check_stock();
    }

    /* Enabled: one row more, at the end; DJI's keep their indexes */
    reset();
    CHECK(row_enable());
    CHECK(SIZE() == AIRCRAFT + 1);
    for (int i = 0; i < AIRCRAFT; i++) CHECK(AT(i) == (void *)tiles[i]);
    uint64_t before[TILE_BYTES / 8];
    memcpy(before, tiles[0], sizeof before);
    uint8_t *tile = AT(AIRCRAFT);
    CHECK(tile == (uint8_t *)copied && !strcmp(text, "Analog R5"));
    CHECK(!memcmp(before, tiles[0], sizeof before)); /* DJI's tile is only read */
    void *p;
    memcpy(&p, tile + TILE_TITLE, sizeof p);   CHECK(p == text);
    memcpy(&p, tile + TILE_NAME_ID, sizeof p); CHECK(p == text);
    memcpy(&p, tile + TILE_PICTURE, sizeof p); CHECK(p == &picture);

    sets = 0;
    for (int i = 0; i < AIRCRAFT; i++) { PRESS(i); CHECK(set_index == i); }
    CHECK(sets == AIRCRAFT && !starts && !posts);
    PRESS(AIRCRAFT);
    CHECK(starts == 1 && posts == 1 && sets == AIRCRAFT); /* DJI never sees our index */

    /* Motors on, also when armed after the list was opened: refused, the menus close */
    linked = motors = 1;
    PRESS(AIRCRAFT);
    CHECK(starts == 1 && posts == 2 && sets == AIRCRAFT);
    CHECK(AT(AIRCRAFT) && !strcmp(text, "Analog (disarm first)"));
    motors = 0;
    CHECK(AT(AIRCRAFT) && !strcmp(text, "Analog R5"));
    PRESS(AIRCRAFT);
    CHECK(starts == 2);
    linked = 0; motors = 1; /* no aircraft: an old motor state does not count */
    PRESS(AIRCRAFT);
    CHECK(starts == 3);
    no_status = 1;
    PRESS(AIRCRAFT);
    CHECK(starts == 4);

    /* DJI leaves rows out: the first tile that is there is the model */
    first = 3;
    CHECK(AT(AIRCRAFT) == (void *)copied);
    CHECK(((uint8_t *)copied)[0] == 0x11 + 3);
    first = AIRCRAFT; /* no tile to copy: no row, and no press that counts as ours */
    CHECK(!AT(AIRCRAFT));
    PRESS(AIRCRAFT);
    CHECK(starts == 4 && set_index == AIRCRAFT);
    count = 0;
    CHECK(SIZE() == 0);
    puts("aircraft row: ok");
    return 0;
}
