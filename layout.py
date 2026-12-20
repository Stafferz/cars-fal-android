"""Adjust 1.3.4d Flash placements and track lighting for the 1600x720 viewport.

The sprite numbers and native UI names below are specific to the three inputs
validated in build.py. Keep the 3D projection and the input surface untouched.
"""
import io
import struct
import zipfile


def matrix(data, transform):
    # SWF MATRIX fields are MSB first. Scale and skew are signed 16.16
    # numbers. Translation is in twentieths of a pixel (twips).
    bits = ''.join(f'{v:08b}' for v in data[:32])
    pos = 0

    def read(n, signed=False):
        nonlocal pos
        num = int(bits[pos:pos+n] or '0', 2)
        pos += n
        return num - (1 << n) if signed and n and num >> (n-1) else num

    def pair():
        n = read(5)
        return read(n, True), read(n, True)

    def pack(a, b):
        n = max((i if i >= 0 else ~i).bit_length() for i in (a, b)) + 1
        if n > 31:
            raise ValueError('SWF matrix overflow')
        mask = (1 << n) - 1
        return f'{n:05b}{a & mask:0{n}b}{b & mask:0{n}b}'

    sx, sy = pair() if read(1) else (65536, 65536)
    rx, ry = pair() if read(1) else (0, 0)
    x, y = pair()
    kx, ky, x, y = transform(sx / 65536, x, y)
    ax, ay = round(sx*kx), round(sy*ky)
    encoded = '1'+pack(ax, ay) if (ax, ay) != (65536, 65536) else '0'
    encoded += '1'+pack(round(rx*ky), round(ry*kx)) if rx or ry else '0'
    encoded += pack(round(x), round(y))
    encoded += '0' * (-len(encoded) % 8)
    return int(encoded, 2).to_bytes(len(encoded)//8, 'big'), (pos+7)//8


def scale(k, dy=0, dx=0):
    return lambda s, x, y: (k, k, x*k + dx, y*k + dy)


def challenger(s, x, y):
    # All 500 frames move the portrait, arrow and touch target together.
    # 0.80 * 0.80 = 0.64, so the portrait stays round inside marker_layer.
    return .64, .80, x*.64, y*.80 - 2040*s


def marker_paths(data):
    # Native UI lookups use dotted instance paths. Replace only the matching
    # strings, without moving any other data or code in libCars.so.
    prefix = b'mc_challengers.challenge%d'
    relative = b'challenge0.btn_race.info.mask'
    if data.count(prefix) != 8 or data.count(relative) != 1:
        raise ValueError('Unexpected challenger names')
    return data.replace(prefix, b'mc_challengers.y.marker_%d').replace(
        relative, b'y.marker_0.btn_race.info.mask')


def marker_layer(body):
    # Keep the stage's own resize pass from resetting the correction.
    # Sprite 249 remains the container seen by the game. Its new child
    # converts UI positions relative to a 16:9 canvas to the 20:9 surface.
    if body[2:4] != b'\x01\x00' or body.count(b'challenge') != 5:
        raise ValueError('Unexpected challenger container')
    frames = body[2:4]
    for i in range(5):
        depth = 1 + 2*i
        place = struct.pack('<BHH', 38, depth, 248) + b'\0' + f'marker_{i}\0'.encode()
        frames += struct.pack('<H', 26 << 6 | len(place)) + place
    frames += b'\x40\0\0\0'  # ShowFrame, End
    child = struct.pack('<H', 284) + frames
    transform, _ = matrix(b'\0', lambda s, x, y: (1, .80, 0, 165))
    place = struct.pack('<BHH', 38, 1, 284) + transform + b'y\0'
    parent = body[:4] + struct.pack('<H', 26 << 6 | len(place)) + place + b'\x40\0\0\0'
    return struct.pack('<HI', 39 << 6 | 63, len(child)) + child, parent


def task(s, x, y):
    # The quest card slides in from the right, with its origin on that edge.
    return .89, .89, x - 730, y


# Transform the animated placements inside the controls, because the engine
# recomputes root transforms on opening a dialog or moving the camera.
RULES = {
    'tycoon.swf': {
        248: challenger,
        263: lambda s, x, y: (.80, .80, x, 1390 + (y-1000)*.82),  # left tasks
        122: scale(.86, -310), 76: scale(.90, 760),
        75: lambda s, x, y: (1, 1, x, y-450),
    },
    'dialog_bubble.swf': dict.fromkeys((
        378, 383, 391, 469, 575, 581, 644, 661, 676, 692, 697,
        707, 724, 735, 738, 748, 771, 773, 779, 790, 801), scale(.81)) | {450: task},
    'settings.swf': {242: scale(.80, 790)},
    'social.swf': {
        275: scale(.80),  # first-launch welcome, age and terms
        # Preserve stage coordinates of controls parked outside the dialog.
        274: lambda s, x, y: (1, 1, x / .80, y),
    },
    'grandprix.swf': {
        411: task, 375: scale(.82), 390: scale(.82, -540),
        427: scale(.83), 461: scale(.83), 472: scale(.82),
        525: scale(.83), 537: scale(.83), 583: scale(.83),
    },
    'garage.swf': {186: scale(.83), 236: scale(.83), 244: scale(.83)},
    'IAP.swf': {121: scale(.82), 200: scale(.82)},
}


def edit_movie(filename, data):
    if data[:3] != b'FWS' or data[8] != 128 or int.from_bytes(data[4:8], 'little') != len(data):
        raise ValueError(filename)
    rules = RULES[filename]
    hits = dict.fromkeys(rules, 0)

    def tags(blob, sprite=0):
        result = bytearray()
        pos = 0
        while pos < len(blob):
            word, = struct.unpack_from('<H', blob, pos)
            pos += 2
            kind, size = word >> 6, word & 63
            if size == 63:
                size, = struct.unpack_from('<I', blob, pos)
                pos += 4
            body = blob[pos:pos+size]
            pos += size
            if len(body) != size:
                raise ValueError(f'Truncated SWF tag in {filename}')
            if kind == 39:  # DefineSprite
                child, = struct.unpack_from('<H', body)
                if child == 249 and filename == 'tycoon.swf':
                    layer, body = marker_layer(body)
                    result += layer
                if child in rules:
                    body = body[:4] + tags(body[4:], child)
            if kind == 26 and body[0] & 4:  # PlaceObject2 with a matrix
                depth, = struct.unpack_from('<H', body, 1)
                rule = rules.get(sprite)
                if sprite == 75 and depth != 6:  # adjust the timer only
                    rule = None
                if sprite == 274 and depth not in (5, 19):
                    rule = None
                if sprite in (411, 450):  # keep the car on the left at full size
                    if depth == 1:
                        rule = lambda s, x, y: (.93, .89, x+160, y)
                    elif depth != (5 if sprite == 411 else 3):
                        rule = None
                if rule:
                    idx = 5 if body[0] & 2 else 3
                    new, used = matrix(body[idx:], rule)
                    body = body[:idx] + new + body[idx+used:]
                    hits[sprite] += 1
            if len(body) < 63 and (kind in (26, 1, 0, 39) or word & 63 != 63):
                result += struct.pack('<H', kind << 6 | len(body))
            else:
                result += struct.pack('<HI', kind << 6 | 63, len(body))
            result += body
        return bytes(result)

    out = data[:21]+tags(data[21:])
    if not all(hits.values()) or hits.get(248, 500) != 500 or len(out) > len(data):
        raise ValueError((filename, hits, len(out)-len(data)))
    # Old loaders require the original archive size and no ZIP comments.
    return (out[:4]+struct.pack('<I', len(out))+out[8:]).ljust(len(data), b'\0')


def update_bar(path, edits):
    old_size = path.stat().st_size
    result = io.BytesIO()
    with zipfile.ZipFile(path) as src, zipfile.ZipFile(result, 'w') as dst:
        if edits.keys() - set(src.namelist()):
            raise ValueError(path)
        for entry in src.infolist():
            original = src.read(entry)
            change = edits.get(entry.filename)
            content = change(original) if change else original
            if len(content) != len(original) or entry.compress_type != zipfile.ZIP_STORED:
                raise ValueError(f'Unexpected resource size or compression: {entry.filename}')
            dst.writestr(entry, content)
    if len(result.getvalue()) != old_size:
        raise ValueError(path)
    path.write_bytes(result.getvalue())


def patch(folder):
    update_bar(folder/'swfs.bar', {
        name: (lambda b, n=name: edit_movie(n, b)) for name in RULES
    })
    # Track previews always use daylight. Keep the town's own night models,
    # lamps, and road geometry and reuse the day versions of just these assets.
    for base, names in [
        ('Roads', ('road_noline_d.tga', 'road_dirt02_d.tga', 'road_gravel_d.tga')),
        ('Buildings', ('bdg_us_start.bdae',)),
    ]:
        with zipfile.ZipFile(folder/(base+'_day.bar')) as day:
            update_bar(folder/(base+'_night.bar'), {
                name: (lambda old, n=name: day.read(n).ljust(len(old), b'\0')) for name in names
            })
