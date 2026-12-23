/* SPDX-License-Identifier: GPL-3.0-or-later */
/*
 * n3_aircraft_row.h — an Analog row at the end of DJI's Select Aircraft list
 * (Status > Switch) for Goggles N3 01.00.09.00. Part of mod_n3_menu.c.
 *
 * The list asks its data source for Size() tiles, At(index) each, and hands the
 * pressed index to OnSetToSetUavType(). Those three functions are interposed the
 * way n3_guard.h does it, so nothing in libew_gls.so is written:
 *   Size  one more than DJI's
 *   At    DJI's tile, or ours for the index after the last one
 *   Set   ours starts Analog like Settings > Analog > Start Analog; the rest is DJI's
 * DJI's aircraft keep their indexes, because ours comes last. Until row_enable()
 * has checked everything, all three only pass the call on.
 *
 * The includer provides row_start() and row_channel(). Class and field facts:
 * docs/REFERENCES.md (tinkerglass).
 */
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#ifndef ROW_NEXT
#include <dlfcn.h>
#define ROW_NEXT(name) dlsym(RTLD_NEXT, name)
#define ROW_SYM(name)  dlsym(RTLD_DEFAULT, name)
#endif

/* MxBindableMenuItemData, a list tile */
#define TILE_PICTURE   0x20
#define TILE_TITLE     0x80
#define TILE_NAME_ID   0x88
#define TILE_KIND      0x90
#define KIND_AIRCRAFT  0x17
/* From the list's class to the pointer through which DJI's code reaches Set */
#define ROW_SET_POINTER 0x122610

typedef struct { void *obj, *fn; } row_slot; /* an Embedded Wizard slot, passed by value */

static int   (*row_dji_size)(void *);
static void *(*row_dji_at)(void *, int);
static void  (*row_dji_set)(void *, int);
static struct {
    void *(*string)(const char *);
    void *(*share)(void *);
    void *(*create)(const void *, void *);
    void *(*copy_tile)(void *);
    void  (*post)(row_slot, void *);
    void *(*shared_object)(const void *, const void *);
    int   (*connected)(void *);
    int   (*motors)(void *);
    void  *close_menus;
    const void *picture_class, *status, *status_class;
} row_ew;
static int row_on;
static int row_index = -1; /* where the list last got our tile */

/* Fills *var with DJI's function on first use. */
static int row_next(void *var, const char *name)
{
    void *fn;
    memcpy(&fn, var, sizeof fn);
    if (fn) return 1;
    fn = ROW_NEXT(name);
    if (fn) memcpy(var, &fn, sizeof fn);
    return fn != NULL;
}
#define ROW_DJI(var, name) row_next(&(var), name)

/* A linked aircraft whose motors turn: leaving O4 now would take its picture away. */
static int row_flying(void)
{
    void *s = row_ew.shared_object(row_ew.status, row_ew.status_class);
    return s && (row_ew.connected(s) & 0xff) && (row_ew.motors(s) & 0xff);
}

/* Made again for every list: Embedded Wizard frees what no live object holds. */
static void *row_tile(void *list, int n)
{
    uint8_t *model = NULL;
    int32_t kind = 0;
    for (int i = 0; i < n && !model; i++) {
        uint8_t *t = row_dji_at(list, i);
        if (t) memcpy(&kind, t + TILE_KIND, sizeof kind);
        if (t && kind == KIND_AIRCRAFT) model = t;
    }
    if (!model) return NULL;
    char text[40] = "Analog (disarm first)";
    if (!row_flying()) {
        char ch[8];
        row_channel(ch, sizeof ch);
        snprintf(text, sizeof text, "Analog %s", ch);
    }
    void *title = row_ew.string(text);
    /* An empty picture: the model's would show DJI's aircraft on our row. */
    void *picture = row_ew.create(row_ew.picture_class, NULL);
    uint8_t *tile = title && picture ? row_ew.copy_tile(model) : NULL;
    if (!tile) return NULL;
    title = row_ew.share(title);
    memcpy(tile + TILE_TITLE, &title, sizeof title);
    memcpy(tile + TILE_NAME_ID, &title, sizeof title);
    memcpy(tile + TILE_PICTURE, &picture, sizeof picture);
    return tile;
}

__attribute__((visibility("default")))
int DuStatusMenuUavSwitchItemMenuDataSource_Size(void *list)
{
    if (!ROW_DJI(row_dji_size, "DuStatusMenuUavSwitchItemMenuDataSource_Size")) return 0;
    int n = row_dji_size(list);
    return row_on && n > 0 ? n + 1 : n;
}

__attribute__((visibility("default")))
void *DuStatusMenuUavSwitchItemMenuDataSource_At(void *list, int index)
{
    if (!ROW_DJI(row_dji_at, "DuStatusMenuUavSwitchItemMenuDataSource_At")) return NULL;
    if (row_on) {
        int n = row_dji_size(list);
        if (n > 0 && index == n) {
            void *tile = row_tile(list, n);
            row_index = tile ? index : -1;
            return tile; /* the list leaves NULL out */
        }
    }
    return row_dji_at(list, index);
}

__attribute__((visibility("default")))
void DuStatusMenuUavSwitchDataSource_OnSetToSetUavType(void *self, int index)
{
    if (!ROW_DJI(row_dji_set, "DuStatusMenuUavSwitchDataSource_OnSetToSetUavType")) return;
    if (!row_on || row_index < 0 || index != row_index) {
        row_dji_set(self, index);
        return;
    }
    /* Asked again: the aircraft may have been armed while the list was open. */
    if (row_flying())
        mlog("Select Aircraft > Analog refused: the aircraft's motors are on");
    else
        row_start();
    /* Posted, not called: the pressed row is still in use further up. */
    row_ew.post((row_slot){ self, row_ew.close_menus }, self);
}

/* Shows the row only when every symbol is there and DJI's list really calls the three
 * functions above. Only for 01.00.09.00: ROW_SET_POINTER belongs to that build. */
static int row_enable(void)
{
    int ok = ROW_DJI(row_dji_size, "DuStatusMenuUavSwitchItemMenuDataSource_Size");
    ok &= ROW_DJI(row_dji_at, "DuStatusMenuUavSwitchItemMenuDataSource_At");
    ok &= ROW_DJI(row_dji_set, "DuStatusMenuUavSwitchDataSource_OnSetToSetUavType");
#define ROW_GET(field, name) do {                       \
        void *p_ = ROW_SYM(name);                       \
        memcpy(&row_ew.field, &p_, sizeof p_);          \
        ok &= p_ != NULL;                               \
    } while (0)
    ROW_GET(string, "EwNewStringAnsi");
    ROW_GET(share, "EwShareString");
    ROW_GET(create, "EwNewObjectIndirect");
    ROW_GET(copy_tile, "MxBindableMenuItemData_CreateCopy");
    ROW_GET(post, "EwPostSignal");
    ROW_GET(shared_object, "EwGetAutoObject");
    ROW_GET(connected, "DuOSDCommonStatus_OnGetIsUavConnectedProp");
    ROW_GET(motors, "DuOSDCommonStatus_OnGetIsMotorUpProp");
    ROW_GET(close_menus, "DuStatusMenuUavSwitchDataSource_DismissCurrentMenu");
    ROW_GET(picture_class, "__vmt_MxBindableMenuItemIndexedImageValue");
    ROW_GET(status, "DuOSDgCommonStatus");
    ROW_GET(status_class, "__vmt_DuOSDCommonStatus");
#undef ROW_GET
    void *const *list_class = ROW_SYM("__vmt_DuStatusMenuUavSwitchItemMenuDataSource");
    if (!ok || !list_class) {
        mlog("Select Aircraft: missing symbol(s), no Analog row");
        return 0;
    }
    if (list_class[11] != (void *)DuStatusMenuUavSwitchItemMenuDataSource_Size ||
        list_class[12] != (void *)DuStatusMenuUavSwitchItemMenuDataSource_At ||
        list_class[ROW_SET_POINTER / sizeof(void *)] !=
            (void *)DuStatusMenuUavSwitchDataSource_OnSetToSetUavType) {
        mlog("Select Aircraft: the list does not call this library, no Analog row");
        return 0;
    }
    row_on = 1;
    mlog("Analog row added to Select Aircraft");
    return 1;
}
