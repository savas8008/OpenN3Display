/* SPDX-License-Identifier: GPL-3.0-or-later */
/*
 * n3_osd_font.h — another font for the Betaflight and INAV flight OSD on Goggles N3.
 * Part of mod_n3_menu.c.
 *
 * libew_gls.so draws the flight controller's OSD from one picture per canvas, a sheet
 * of 16 cells a row, and gets it with EwLoadResource() from libewrte_gfx_soft.
 * That function is interposed: when one of DJI's four sheets is asked for and a valid font
 * file is on the goggles, the engine gets a copy of DJI's description that points to
 * our pixels. Every other resource, and every surprise, is passed on unchanged.
 *
 * Each sheet has two possible files, the first good one counts:
 *   osd_<sheet>.n3f     the user's own
 *   n3_osd_<sheet>.n3f  shipped, made by tools/build_osd_fonts.py from INAV's font
 * With a file named osd_font_off in the same folder DJI's font stays.
 * The format of a font file:
 *   uint32 magic "N3OF", version, width, height, stream bytes, CRC-32 of the stream
 *   then the pixels as the engine's own compressed stream
 * A file is read once, when its sheet is first asked for: a new one needs a restart.
 *
 * Structure facts: docs/REFERENCES.md (tinkerglass), checked in libew_gls.so of 01.00.09.00.
 */
#include <fcntl.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

#ifndef FONT_NEXT
#include <dlfcn.h>
#define FONT_NEXT(name) dlsym(RTLD_NEXT, name)
#define FONT_SYM(name)  dlsym(RTLD_DEFAULT, name)
#define FONT_DIR "/data/dji/analog/"
#endif

#define FONT_MAGIC      0x464f334eu /* "N3OF" */
#define FONT_MAX_STREAM (8u << 20)
#define SHEET_MAGIC     0x626d7064u

typedef struct { const void *entries; int64_t count, reserved; } font_resource;
typedef struct { int32_t lang, style; const void *sheet; int64_t reserved; } font_entry;
typedef struct {
    uint32_t magic;
    int32_t format, width, height, delay, frames;
    const void *mapping, *frame, *pixels, *pixels2, *clut;
    int32_t compressed;
    const char *name;
} font_sheet;
typedef struct { int32_t opaque[4]; uint32_t pixels, pixels2; } font_frame;
_Static_assert(sizeof(font_sheet) == 80 && sizeof(font_frame) == 24, "the engine's structures");

static struct font_slot {
    const char *symbol, *file;
    int32_t width, height;
    const font_resource *dji;
    int asked, ready;
    font_resource ours;
    font_entry entry;
    font_sheet sheet;
    font_frame frame;
} font_slots[] = {
    { .symbol = "MxDisplayPortINAVHDFont",   .file = "osd_inav_hd.n3f",   .width = 576, .height = 1728 },
    { .symbol = "MxDisplayPortINAVAutoFont", .file = "osd_inav_auto.n3f", .width = 704, .height = 2112 },
    { .symbol = "MxDisplayPortBFHDFont",     .file = "osd_bf_hd.n3f",     .width = 576, .height = 540 },
    { .symbol = "MxDisplayPortBFAutoFont",   .file = "osd_bf_auto.n3f",   .width = 704, .height = 660 },
};
enum { FONT_SLOTS = sizeof font_slots / sizeof *font_slots };
static int font_on;

static uint32_t font_crc(const uint8_t *p, size_t n)
{
    uint32_t c = ~0u;
    while (n--) {
        c ^= *p++;
        for (int i = 0; i < 8; i++) c = c >> 1 ^ (c & 1 ? 0xedb88320u : 0);
    }
    return ~c;
}

static void font_log(const struct font_slot *s, const char *what)
{
    char line[160];
    snprintf(line, sizeof line, "Flight OSD font %s: %s", s->symbol, what);
    mlog(line);
}

/* The checked file in memory (kept for good: the engine reads it at any time), or NULL. */
static uint8_t *font_read(const struct font_slot *s, const char *prefix)
{
    char path[128];
    struct stat st;
    uint32_t head[6];
    uint8_t *stream = NULL;
    snprintf(path, sizeof path, "%s%s%s", FONT_DIR, prefix, s->file);
    int fd = open(path, O_RDONLY | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK);
    if (fd < 0) return NULL;
    if (fstat(fd, &st) == 0 && S_ISREG(st.st_mode) && read(fd, head, sizeof head) == (ssize_t)sizeof head &&
        head[0] == FONT_MAGIC && head[1] == 1 && head[2] == (uint32_t)s->width &&
        head[3] == (uint32_t)s->height && head[4] >= 8 && head[4] <= FONT_MAX_STREAM && head[4] % 4 == 0 &&
        st.st_size == (off_t)(sizeof head + head[4]))
        stream = malloc(head[4]);
    size_t got = 0;
    while (stream && got < head[4]) {
        ssize_t n = read(fd, stream + got, head[4] - got);
        if (n <= 0) break;
        got += (size_t)n;
    }
    close(fd);
    if (stream && (got != head[4] || font_crc(stream, got) != head[5])) {
        free(stream);
        stream = NULL;
    }
    if (!stream) font_log(s, *prefix ? "the shipped file is damaged" : "the user's file is damaged or of another size");
    return stream;
}

/* DJI's description with our pixels in it. 0 when anything is not as on the checked firmware. */
static int font_build(struct font_slot *s)
{
    const font_entry *entry = s->dji->entries;
    const font_sheet *sheet = entry ? entry->sheet : NULL;
    if (!sheet || sheet->magic != SHEET_MAGIC || sheet->format != 1 || sheet->width != s->width ||
        sheet->height != s->height || sheet->frames != 1 || sheet->compressed != 1) {
        font_log(s, "DJI's sheet is not the expected one, DJI's font stays");
        return 0;
    }
    char off[128];
    snprintf(off, sizeof off, "%sosd_font_off", FONT_DIR);
    if (access(off, F_OK) == 0) {
        font_log(s, "switched off, DJI's font stays");
        return 0;
    }
    uint8_t *stream = font_read(s, "");
    const char *whose = stream ? "the user's font is in use" : "the shipped font is in use";
    if (!stream) stream = font_read(s, "n3_");
    if (!stream) {
        font_log(s, "no font file, DJI's font stays");
        return 0;
    }
    s->sheet = *sheet;
    s->sheet.frame = &s->frame; /* zero: no opaque part, pixels from the start */
    s->sheet.pixels = s->sheet.pixels2 = stream;
    s->entry = *entry;
    s->entry.sheet = &s->sheet;
    s->ours = *s->dji;
    s->ours.entries = &s->entry;
    s->ours.count = 1;
    font_log(s, whose);
    return 1;
}

/* The UI thread is the only caller, as for every function of the engine. */
__attribute__((visibility("default"))) void *EwLoadResource(const void *resource, const void *type)
{
    static void *(*dji)(const void *, const void *);
    if (!dji) {
        void *fn = FONT_NEXT("EwLoadResource");
        if (!fn) return NULL;
        memcpy(&dji, &fn, sizeof fn);
    }
    for (int i = 0; font_on && resource && i < FONT_SLOTS; i++) {
        struct font_slot *s = &font_slots[i];
        if (resource != s->dji) continue;
        if (!s->asked) {
            s->asked = 1;
            font_log(s, "asked for");
            s->ready = font_build(s);
        }
        if (s->ready) resource = &s->ours;
        break;
    }
    return dji(resource, type);
}

/* Only for 01.00.09.00, whose sheets were checked. */
static void font_enable(void)
{
    for (int i = 0; i < FONT_SLOTS; i++) font_slots[i].dji = FONT_SYM(font_slots[i].symbol);
    font_on = 1;
}
