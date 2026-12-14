"""Mouse camera shared by the geometry and result canvases."""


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
