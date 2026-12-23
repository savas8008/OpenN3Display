/* SPDX-License-Identifier: GPL-3.0-or-later */
/* Host test of n3_osd_font.h. argv[1]: an empty folder, with a final slash. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define CHECK(x) do { if (!(x)) { printf("line %d: %s\n", __LINE__, #x); exit(1); } } while (0)
static void *fake_next(const char *name);
static void *fake_sym(const char *name);
static const char *dir;
#define FONT_NEXT fake_next
#define FONT_SYM  fake_sym
#define FONT_DIR  dir
static char logged[200];
static void mlog(const char *msg) { snprintf(logged, sizeof logged, "%s", msg); }
#include "n3_osd_font.h"

static const void *asked;
static int result, no_symbols;
static void *dji_load(const void *r, const void *t) { CHECK(t == &result); asked = r; return &result; }
static void *fake_next(const char *n)
{
    CHECK(!strcmp(n, "EwLoadResource"));
    void *(*f)(const void *, const void *) = dji_load;
    void *p;
    memcpy(&p, &f, sizeof p);
    return p;
}
static font_frame frame = { { 1, 2, 3, 4 }, 5, 6 };
static font_sheet hd, large, bf, bf_large;
static font_entry e_hd = { 0, 0, &hd, 0 }, e_large = { 0, 0, &large, 0 },
                  e_bf = { 0, 0, &bf, 0 }, e_bf_large = { 0, 0, &bf_large, 0 };
static font_resource r_hd = { &e_hd, 3, 0 }, r_large = { &e_large, 1, 0 }, r_bf = { &e_bf, 1, 0 },
                     r_bf_large = { &e_bf_large, 1, 0 }, other;
static void *fake_sym(const char *n)
{
    if (no_symbols) return NULL;
    if (!strcmp(n, "MxDisplayPortINAVHDFont")) return &r_hd;
    if (!strcmp(n, "MxDisplayPortINAVAutoFont")) return &r_large;
    if (!strcmp(n, "MxDisplayPortBFHDFont")) return &r_bf;
    CHECK(!strcmp(n, "MxDisplayPortBFAutoFont"));
    return &r_bf_large;
}
static void put(const char *file, uint32_t w, uint32_t h, int harm)
{
    char path[512];
    uint8_t body[64];
    for (int i = 0; i < 64; i++) body[i] = (uint8_t)(i * 7);
    uint32_t head[6] = { FONT_MAGIC, 1, w, h, 64, font_crc(body, 64) };
    if (harm == 1) body[20] ^= 1;
    if (harm == 2) head[4] = 0xfffffff0u;
    if (harm == 3) head[1] = 2;
    snprintf(path, sizeof path, "%s%s", dir, file);
    FILE *f = fopen(path, "wb");
    CHECK(f && fwrite(head, 1, 24, f) == 24 && fwrite(body, 1, harm == 4 ? 40 : 64, f) >= 40);
    fclose(f);
}
static const void *load(const void *r) { CHECK(EwLoadResource(r, &result) == &result); return asked; }
static void reset(void)
{
    font_sheet s = { SHEET_MAGIC, 1, 576, 1728, 0, 1, &frame, &frame, &frame, &frame, NULL, 1, "dji" };
    hd = large = bf = bf_large = s;
    large.width = 704;
    large.height = 2112;
    bf.height = 540;
    bf_large.width = 704;
    bf_large.height = 660;
    for (int i = 0; i < FONT_SLOTS; i++) {
        if (font_slots[i].ready) free((void *)font_slots[i].sheet.pixels);
        font_slots[i].asked = font_slots[i].ready = 0;
    }
    font_enable();
}

int main(int argc, char **argv)
{
    CHECK(argc == 2);
    dir = argv[1];
    CHECK(font_crc((const uint8_t *)"123456789", 9) == 0xcbf43926u);
    CHECK(load(&r_hd) == &r_hd);            /* before font_enable() */
    reset();
    CHECK(load(&r_hd) == &r_hd);            /* no file */
    put("osd_inav_hd.n3f", 576, 1728, 0);
    CHECK(load(&r_hd) == &r_hd);            /* asked once only */
    reset();
    const font_resource *ours = load(&r_hd);
    CHECK(ours != &r_hd && ours->count == 1);
    const font_sheet *s = ((const font_entry *)ours->entries)->sheet;
    CHECK(s != &hd && s->width == 576 && s->height == 1728 && s->mapping == &frame && s->compressed == 1);
    CHECK(((const uint8_t *)s->pixels)[1] == 7 && s->pixels2 == s->pixels && hd.pixels == &frame);
    const font_frame *f = s->frame;
    CHECK(f != &frame && !f->opaque[2] && !f->pixels && !f->pixels2);
    CHECK(load(&r_hd) == ours && load(&other) == &other && load(NULL) == NULL);
    CHECK(load(&r_large) == &r_large);      /* the other size has no file */
    put("osd_inav_auto.n3f", 704, 2112, 0);
    reset();
    CHECK(load(&r_large) != &r_large);
    CHECK(load(&r_bf) == &r_bf && load(&r_bf_large) == &r_bf_large); /* INAV's files are not used for them */
    put("osd_bf_hd.n3f", 576, 540, 0);
    put("osd_bf_auto.n3f", 704, 660, 0);
    reset();
    ours = load(&r_bf);
    CHECK(ours != &r_bf);
    CHECK(((const font_sheet *)((const font_entry *)ours->entries)->sheet)->height == 540);
    ours = load(&r_bf_large);
    CHECK(((const font_sheet *)((const font_entry *)ours->entries)->sheet)->height == 660);
    for (int harm = 1; harm <= 4; harm++) {
        put("osd_inav_hd.n3f", 576, 1728, harm);
        reset();
        CHECK(load(&r_hd) == &r_hd);
    }
    put("osd_inav_hd.n3f", 704, 2112, 0);   /* the wrong size's file */
    reset();
    CHECK(load(&r_hd) == &r_hd);
    put("osd_inav_hd.n3f", 576, 1728, 0);
    for (int i = 0; i < 6; i++) {
        reset();
        if (i == 0) hd.magic = 0;
        if (i == 1) hd.format = 0;
        if (i == 2) hd.width = 577;
        if (i == 3) hd.frames = 2;
        if (i == 4) hd.compressed = 0;
        if (i == 5) e_hd.sheet = NULL;
        CHECK(load(&r_hd) == &r_hd);
    }
    e_hd.sheet = &hd;
    put("n3_osd_inav_hd.n3f", 576, 1728, 0);
    reset();
    ours = load(&r_hd);                     /* the user's file comes before the shipped one */
    CHECK(ours != &r_hd && strstr(logged, "user's font is in use"));
    put("osd_inav_hd.n3f", 576, 1728, 1);
    reset();
    CHECK(load(&r_hd) != &r_hd && strstr(logged, "shipped font is in use"));
    put("osd_font_off", 0, 0, 0);
    reset();
    CHECK(load(&r_hd) == &r_hd && strstr(logged, "switched off"));
    char off[512];
    snprintf(off, sizeof off, "%sosd_font_off", dir);
    CHECK(remove(off) == 0);
    no_symbols = 1;
    reset();
    CHECK(load(&r_hd) == &r_hd && load(NULL) == NULL);
    puts("ok");
    return 0;
}
