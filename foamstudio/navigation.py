"""Mouse camera shared by the geometry and result canvases."""


import math


class Camera:
    def __init__(self):
        self.reset()

    def reset(self):
        self.scale = 1.0
        self.offset = (0.0, 0.0)

    def pan(self, dx, dy):
        x, y = self.offset
        self.offset = x + dx, y + dy

    def zoom(self, x, y, centre, steps):
        new_scale = max(0.15, min(50.0, self.scale * 1.18 ** steps))
        ratio = new_scale / self.scale
        self.offset = tuple(
            cursor - origin - (cursor - origin - previous) * ratio
            for cursor, origin, previous in zip((x, y), centre, self.offset)
        )
        self.scale = new_scale


def wheel_steps(event):
    if event.num in (4, 5):
        return 1 if event.num == 4 else -1
    return max(-8, min(8, event.delta / 120)) if event.delta else 0


def drag_translation(dx, dy, scale, angle, elevation, plane="view"):
    """Map a screen drag (dy positive upwards) to world metres."""
    a, b = math.cos(angle), math.sin(angle)
    c, d = math.cos(elevation), math.sin(elevation)
    right, up = (a, b, 0), (-b*d, a*d, c)
    if plane == "view":
        return tuple((dx*r + dy*u) / scale for r, u in zip(right, up))
    axes = {"XY": (0, 1), "XZ": (0, 2), "YZ": (1, 2)}[plane]
    i, j = axes
    determinant = right[i]*up[j] - right[j]*up[i]
    if abs(determinant) < 1e-6:
        return (0., 0., 0.)
    result = [0., 0., 0.]
    result[i] = (dx*up[j] - dy*right[j]) / (scale*determinant)
    result[j] = (dy*right[i] - dx*up[i]) / (scale*determinant)
    return tuple(result)
