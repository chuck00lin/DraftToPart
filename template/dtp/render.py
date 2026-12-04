"""Small PNG renders of a design, so an agent can look at what it built.

Pure numpy z-buffer rasterizer with flat shading; no extra dependencies. These
images are for checking shape and placement at a glance, not for presentation.
"""
import struct
import zlib

import numpy as np

VIEWS = {
    # name: (view direction pointing from the camera into the scene, up vector)
    'iso': ((-1.0, 1.0, -0.8), (0.0, 0.0, 1.0)),
    'front': ((0.0, 1.0, 0.0), (0.0, 0.0, 1.0)),
    'right': ((-1.0, 0.0, 0.0), (0.0, 0.0, 1.0)),
    'top': ((0.0, 0.0, -1.0), (0.0, 1.0, 0.0)),
}
BACKGROUND = (238, 240, 242)


def _hex(color):
    color = color.lstrip('#')
    return np.array([int(color[i:i + 2], 16) for i in (0, 2, 4)], dtype=float)


def _png(path, image):
    height, width, _ = image.shape
    raw = b''.join(b'\x00' + image[row].tobytes() for row in range(height))

    def chunk(kind, data):
        return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data) & 0xffffffff)
    path.write_bytes(b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', width, height, 8, 2, 0, 0, 0))
                     + chunk(b'IDAT', zlib.compress(raw, 6)) + chunk(b'IEND', b''))


def _mesh(shape):
    vertices, triangles = shape.tessellate(0.1, 0.3)
    v = np.array([[p.X, p.Y, p.Z] for p in vertices], dtype=float)
    return v, np.array(triangles, dtype=int).reshape(-1, 3)


def render(evaluation, path, view='iso', width=640, height=480):
    from .geometry import PALETTE
    direction, up = (np.array(x, dtype=float) for x in VIEWS[view])
    forward = direction / np.linalg.norm(direction)
    right = np.cross(forward, up)
    right /= np.linalg.norm(right)
    true_up = np.cross(right, forward)
    light = -forward + 0.6 * true_up - 0.3 * right
    light /= np.linalg.norm(light)

    meshes = []
    for index, (name, shape) in enumerate(evaluation.parts.items()):
        role = evaluation.model.role(name)
        color = evaluation.model.colors.get(name, '#9aa7b0' if role != 'printed' else PALETTE[index % len(PALETTE)])
        v, t = _mesh(shape)
        if len(t):
            meshes.append((v, t, _hex(color), 0.45 if role != 'printed' else 1.0))
    if not meshes:
        raise ValueError('nothing to render')
    every = np.vstack([m[0] for m in meshes])
    screen = np.stack([every @ right, every @ true_up], axis=1)
    low, high = screen.min(axis=0), screen.max(axis=0)
    scale = 0.9 * min(width / max(high[0] - low[0], 1e-9), height / max(high[1] - low[1], 1e-9))
    center = (low + high) / 2

    image = np.empty((height, width, 3), dtype=float)
    image[:] = BACKGROUND
    depth = np.full((height, width), np.inf)
    for vertices, triangles, color, alpha in sorted(meshes, key=lambda m: -m[3]):  # opaque first
        px = (vertices @ right - center[0]) * scale + width / 2
        py = height / 2 - (vertices @ true_up - center[1]) * scale
        pz = vertices @ forward
        for a, b, c in triangles:
            normal = np.cross(vertices[b] - vertices[a], vertices[c] - vertices[a])
            length = np.linalg.norm(normal)
            if length < 1e-12:
                continue
            normal /= length
            if normal @ forward > 0:
                normal = -normal
            shade = 0.35 + 0.65 * max(0.0, float(normal @ light))
            xs, ys = np.array([px[a], px[b], px[c]]), np.array([py[a], py[b], py[c]])
            x0, x1 = max(int(np.floor(xs.min())), 0), min(int(np.ceil(xs.max())), width - 1)
            y0, y1 = max(int(np.floor(ys.min())), 0), min(int(np.ceil(ys.max())), height - 1)
            if x0 > x1 or y0 > y1:
                continue
            gx, gy = np.meshgrid(np.arange(x0, x1 + 1) + 0.5, np.arange(y0, y1 + 1) + 0.5)
            area = (xs[1] - xs[0]) * (ys[2] - ys[0]) - (xs[2] - xs[0]) * (ys[1] - ys[0])
            if abs(area) < 1e-12:
                continue
            w1 = ((gx - xs[0]) * (ys[2] - ys[0]) - (xs[2] - xs[0]) * (gy - ys[0])) / area
            w2 = ((xs[1] - xs[0]) * (gy - ys[0]) - (gx - xs[0]) * (ys[1] - ys[0])) / area
            w0 = 1 - w1 - w2
            inside = (w0 >= -1e-6) & (w1 >= -1e-6) & (w2 >= -1e-6)
            z = w0 * pz[a] + w1 * pz[b] + w2 * pz[c]
            region = depth[y0:y1 + 1, x0:x1 + 1]
            visible = inside & (z < region - 1e-6)
            if alpha >= 1.0:
                region[visible] = z[visible]
                image[y0:y1 + 1, x0:x1 + 1][visible] = color * shade
            else:
                block = image[y0:y1 + 1, x0:x1 + 1]
                block[visible] = block[visible] * (1 - alpha) + color * shade * alpha
    # Darken silhouette and crease edges a little using the depth buffer.
    finite = np.where(np.isfinite(depth), depth, np.nan)
    edge = np.zeros_like(depth, dtype=bool)
    span = np.nanmax(finite) - np.nanmin(finite) if np.isfinite(np.nanmax(finite)) else 1.0
    for axis in (0, 1):
        delta = np.abs(np.diff(np.nan_to_num(finite, nan=np.nanmax(finite) + span), axis=axis))
        mask = delta > span * 0.02
        if axis == 0:
            edge[1:, :] |= mask
        else:
            edge[:, 1:] |= mask
    image[edge] *= 0.45
    _png(path, np.clip(image, 0, 255).astype(np.uint8))
    return path


def render_views(evaluation, folder, views=('iso', 'front', 'right', 'top')):
    folder.mkdir(parents=True, exist_ok=True)
    return [render(evaluation, folder / f'{view}.png', view) for view in views]
