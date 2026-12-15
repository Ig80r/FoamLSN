// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once

#include <algorithm>
#include <array>
#include <cmath>
#include <vector>

namespace FoamLSN
{
struct Point2
{
    double x, y;
};

inline double dot(Point2 a, Point2 b)
{
    return a.x*b.x + a.y*b.y;
}

inline double cross(Point2 a, Point2 b)
{
    return a.x*b.y - a.y*b.x;
}

inline double area(const std::vector<Point2>& polygon)
{
    double sum = 0;
    for (std::size_t i = 1; i + 1 < polygon.size(); ++i)
    {
        const Point2 a{polygon[i].x - polygon[0].x, polygon[i].y - polygon[0].y};
        const Point2 b{polygon[i+1].x - polygon[0].x, polygon[i+1].y - polygon[0].y};
        sum += cross(a, b);
    }
    return 0.5*std::abs(sum);
}

inline double circleOverlap(const std::vector<Point2>& polygon, Point2 centre, double radius)
{
    const auto relative = [centre, radius](Point2 p)
    {
        return Point2{(p.x-centre.x)/radius, (p.y-centre.y)/radius};
    };
    double sum = 0;
    for (std::size_t i = 0; i < polygon.size(); ++i)
    {
        const Point2 a = relative(polygon[i]);
        const Point2 b = relative(polygon[(i+1) % polygon.size()]);
        const Point2 d{b.x-a.x, b.y-a.y};
        const double lengthSquared = dot(d, d);
        if (lengthSquared == 0)
        {
            continue;
        }
        std::array<double, 4> cuts{{0, 1}};
        std::size_t size = 2;
        const double perpendicular = cross(a, d);
        const double discriminant = lengthSquared - perpendicular*perpendicular;
        if (discriminant > 0)
        {
            const double projection = -dot(a, d);
            const double root = std::sqrt(discriminant);
            for (double end : {projection-root, projection+root})
            {
                const double t = end/lengthSquared;
                if (t > 0 && t < 1)
                {
                    cuts[size++] = t;
                }
            }
        }
        std::sort(cuts.begin(), cuts.begin() + size);
        const auto at = [a, d](double t) { return Point2{a.x+t*d.x, a.y+t*d.y}; };
        for (std::size_t j = 1; j < size; ++j)
        {
            const Point2 p = at(cuts[j-1]);
            const Point2 q = at(cuts[j]);
            const Point2 mid = at((cuts[j-1]+cuts[j])/2);
            // Green's theorem gives a triangle inside the disk and a sector outside.
            sum += dot(mid, mid) < 1 ? cross(p, q) : std::atan2(cross(p, q), dot(p, q));
        }
    }
    return 0.5*std::abs(sum)*radius*radius;
}
}
