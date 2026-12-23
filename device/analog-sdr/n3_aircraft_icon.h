/* SPDX-License-Identifier: GPL-3.0-or-later */
/*
 * n3_aircraft_icon.h — the picture of the Analog row in Select Aircraft: an FPV camera
 * with an antenna, in greys like DJI's aircraft. Our own drawing, made of the shapes
 * below when it is needed, so there is no picture file.
 */
#include <stdint.h>

#define ICON_W 200 /* the size of DJI's pictures in this list */
#define ICON_H 120

/* A box with round corners (a circle when hw == hh == r), turned from grey `top` to `bottom`. */
typedef struct { float x, y, hw, hh, r, top, bottom; } icon_shape;
static const icon_shape k_icon[] = {
    { 151,  58,  2.5f, 34,    2.5f, 150,  70 }, /* antenna: stem, collar, cap */
    { 151,  88,  6,     8,    2,    170, 100 },
    { 151,  25, 15,    10,    9,    190,  80 },
    { 128,  92, 24,     4,    4,     95,  50 }, /* the lead to the camera */
    {  44,  62,  7,    16,    4,    120,  60 }, /* the ears of the mount */
    { 120,  62,  7,    16,    4,    120,  60 },
    {  82,  62, 37,    38,    8,    155,  55 }, /* body: edge, face */
    {  82,  62, 35,    36,    7,    112,  42 },
    {  53,  33,  2.5f,  2.5f, 2.5f, 180, 120 }, /* screws */
    { 111,  33,  2.5f,  2.5f, 2.5f, 180, 120 },
    {  53,  91,  2.5f,  2.5f, 2.5f, 180, 120 },
    { 111,  91,  2.5f,  2.5f, 2.5f, 180, 120 },
    {  82,  62, 29,    29,   29,     22,  22 }, /* lens: gap, ring, barrel, glass, glints */
    {  82,  62, 27,    27,   27,    205,  75 },
    {  82,  62, 21,    21,   21,     30,  52 },
    {  82,  62, 15,    15,   15,     95,  14 },
    {  76,  55,  4.5f,  3.5f, 3.5f, 235, 215 },
    {  89,  70,  2,     2,    2,    150, 150 },
};

/* sqrt(x*x + y*y) by Newton's method from above, so that no math library is needed */
static float icon_length(float x, float y)
{
    float v = x * x + y * y, r = x + y;
    for (int i = 0; i < 4; i++) r = 0.5f * (r + v / r);
    return r;
}

/* How much of the pixel around (x, y) the shape covers, 0 to 1 */
static float icon_cover(const icon_shape *s, float x, float y)
{
    float dx = __builtin_fabsf(x - s->x) - (s->hw - s->r);
    float dy = __builtin_fabsf(y - s->y) - (s->hh - s->r);
    float out = dx > 0 && dy > 0 ? icon_length(dx, dy) : dx > dy ? dx : dy;
    float c = s->r + 0.5f - out;
    return c < 0 ? 0 : c > 1 ? 1 : c;
}

/* One pixel: grey, already multiplied by the alpha, as the UI wants it. All three colours
 * are the same, so their order does not matter. */
static void icon_pixel(int px, int py, uint8_t out[4])
{
    float grey = 0, alpha = 0, x = (float)px + 0.5f, y = (float)py + 0.5f;
    for (unsigned i = 0; i < sizeof k_icon / sizeof k_icon[0]; i++) {
        const icon_shape *s = &k_icon[i];
        float c = icon_cover(s, x, y);
        if (c <= 0) continue;
        float t = (y - (s->y - s->hh)) / (2 * s->hh);
        t = t < 0 ? 0 : t > 1 ? 1 : t;
        grey = grey * (1 - c) + (s->top + (s->bottom - s->top) * t) * c;
        alpha = alpha * (1 - c) + c;
    }
    out[0] = out[1] = out[2] = (uint8_t)(grey + 0.5f);
    out[3] = (uint8_t)(alpha * 255 + 0.5f);
}
