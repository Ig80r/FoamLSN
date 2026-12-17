/* Rasterize planar mesh lines and cell fills into a clipped RGB viewport. */
#include <math.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

#ifdef _WIN32
#define EXPORTED __declspec(dllexport)
#else
#define EXPORTED __attribute__((visibility("default")))
#endif

static void pixel(uint8_t *rgb, int width, int x, int y, const uint8_t *color)
{
    memcpy(rgb + ((size_t)y * width + x) * 3, color, 3);
}

static int clip(double p, double q, double *first, double *last)
{
    if (p == 0) return q >= 0;
    double t = q / p;
    if (p < 0) *first = fmax(*first, t);
    else *last = fmin(*last, t);
    return *first <= *last;
}

static void line(uint8_t *rgb, int width, int height, double x, double y,
                 double end_x, double end_y, const uint8_t *color)
{
    double dx = end_x - x, dy = end_y - y, first = 0, last = 1;
    if (!clip(-dx, x, &first, &last) || !clip(dx, width - 1 - x, &first, &last)
        || !clip(-dy, y, &first, &last) || !clip(dy, height - 1 - y, &first, &last)) return;
    int a = (int)round(fmax(0, fmin(width - 1, x + dx * first)));
    int b = (int)round(fmax(0, fmin(height - 1, y + dy * first)));
    int c = (int)round(fmax(0, fmin(width - 1, x + dx * last)));
    int d = (int)round(fmax(0, fmin(height - 1, y + dy * last)));
    int horizontal = abs(c - a), vertical = -abs(d - b);
    int sx = a < c ? 1 : -1, sy = b < d ? 1 : -1;
    int error = horizontal + vertical;
    for (;;) {
        pixel(rgb, width, a, b, color);
        if (a == c && b == d) break;
        int twice = 2 * error;
        if (twice >= vertical) { error += vertical; a += sx; }
        if (twice <= horizontal) { error += horizontal; b += sy; }
    }
}

static int compare(const void *a, const void *b)
{
    double left = *(const double *)a, right = *(const double *)b;
    return (left > right) - (left < right);
}

EXPORTED int draw_planar(const double *xy, const double *boxes, const uint32_t *ends,
    uint32_t count, uint32_t max_vertices, const uint8_t *colors, const uint8_t *stroke,
    uint8_t *rgb, uint32_t *labels, int width, int height, double sx, double sy,
    double ox, double oy)
{
    double *crossings = colors ? malloc((size_t)max_vertices * sizeof(double)) : NULL;
    if (colors && !crossings) return 0;
    for (uint32_t shape = 0; shape < count; ++shape) {
        const double *box = boxes + 4 * (size_t)shape;
        double left = ox + sx * box[0], right = ox + sx * box[2];
        double top = oy - sy * box[3], bottom = oy - sy * box[1];
        if (right < 0 || left >= width || bottom < 0 || top >= height) continue;
        uint32_t start = ends[shape], end = ends[shape + 1];
        if (colors) {
            const uint8_t *color = colors + 3 * (size_t)shape;
            int row_start = (int)fmax(0, ceil(top - 0.5));
            int row_end = (int)fmin(height, ceil(bottom - 0.5));
            for (int y = row_start; y < row_end; ++y) {
                uint32_t found = 0;
                double scan = (oy - y - 0.5) / sy;
                for (uint32_t a = end - 1, b = start; b < end; a = b++) {
                    double ay = xy[2 * (size_t)a + 1], by = xy[2 * (size_t)b + 1];
                    if ((ay > scan) != (by > scan)) {
                        double ax = xy[2 * (size_t)a], bx = xy[2 * (size_t)b];
                        crossings[found++] = ox + sx * (ax + (bx - ax) * (scan - ay) / (by - ay));
                    }
                }
                if (found == 2 && crossings[0] > crossings[1]) {
                    double swap = crossings[0];
                    crossings[0] = crossings[1];
                    crossings[1] = swap;
                } else if (found > 2) {
                    qsort(crossings, found, sizeof(double), compare);
                }
                for (uint32_t i = 0; i + 1 < found; i += 2) {
                    int low = (int)fmax(0, fmin(width, ceil(crossings[i] - 0.5)));
                    int high = (int)fmax(0, fmin(width, ceil(crossings[i + 1] - 0.5)));
                    for (int x = low; x < high; ++x) {
                        pixel(rgb, width, x, y, color);
                        if (labels) labels[(size_t)y * width + x] = shape + 1;
                    }
                }
            }
        }
        if (stroke && (!colors || (right - left >= 3 && bottom - top >= 3))) {
            for (uint32_t a = end - 1, b = start; b < end; a = b++) {
                const double *p = xy + 2 * (size_t)a, *q = xy + 2 * (size_t)b;
                line(rgb, width, height, ox + sx*p[0], oy - sy*p[1], ox + sx*q[0], oy - sy*q[1], stroke);
                if (end - start == 2) break;
            }
        }
    }
    free(crossings);
    return 1;
}

EXPORTED int draw_volume(const double *xyz, const uint32_t *triangles, uint32_t count,
    const uint8_t *colors, const uint32_t *ids, uint8_t *rgb, uint32_t *labels,
    int width, int height, int wire)
{
    size_t size = (size_t)width * height;
    float *depth = malloc(size * sizeof(float));
    if (!depth) return 0;
    for (size_t i = 0; i < size; ++i) depth[i] = -INFINITY;
    for (uint32_t i = 0; i < count; ++i) {
        const uint32_t *face = triangles + 3 * (size_t)i;
        const double *a = xyz + 3 * (size_t)face[0], *b = xyz + 3 * (size_t)face[1], *c = xyz + 3 * (size_t)face[2];
        double ux = b[0] - a[0], uy = b[1] - a[1], vx = c[0] - a[0], vy = c[1] - a[1];
        double area = ux * vy - uy * vx;
        if (fabs(area) < 1e-12) continue;
        double xmin = fmax(0, floor(fmin(a[0], fmin(b[0], c[0]))));
        double xmax = fmin(width - 1, ceil(fmax(a[0], fmax(b[0], c[0]))));
        double ymin = fmax(0, floor(fmin(a[1], fmin(b[1], c[1]))));
        double ymax = fmin(height - 1, ceil(fmax(a[1], fmax(b[1], c[1]))));
        if (xmin > xmax || ymin > ymax) continue;
        uint32_t id = ids[i];
        const uint8_t *color = colors + 3 * (size_t)id;
        double dzb = b[2] - a[2], dzc = c[2] - a[2];
        double nx = uy * dzc - dzb * vy, ny = dzb * vx - ux * dzc;
        double brightness = wire & 2 ? .64 + .36 * fabs(area) / sqrt(nx * nx + ny * ny + area * area) : 1.;
        double strip = fabs(area) / fmax(1, fmax(hypot(ux, uy), fmax(hypot(vx, vy), hypot(vx-ux, vy-uy))));
        for (int y = (int)ymin; y <= (int)ymax; ++y) {
            for (int x = (int)xmin; x <= (int)xmax; ++x) {
                double dx = x + .5 - a[0], dy = y + .5 - a[1];
                double u = (dx * vy - dy * vx) / area, v = (ux * dy - uy * dx) / area;
                double w = 1 - u - v;
                if (u < -1e-9 || v < -1e-9 || w < -1e-9) continue;
                size_t j = (size_t)y * width + x;
                float z = (float)(a[2] + u * dzb + v * dzc);
                if (z < depth[j]) continue;
                depth[j] = z;
                double light = (wire & 1) && strip * fmin(w, fmin(u, v)) < .55 ? .57 : brightness;
                for (int k = 0; k < 3; ++k) rgb[3 * j + k] = (uint8_t)(color[k] * light);
                labels[j] = id + 1;
            }
        }
    }
    free(depth);
    return 1;
}
