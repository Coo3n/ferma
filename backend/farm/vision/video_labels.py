"""Read the title and label near an observed touch with on-host Apple Vision."""
from __future__ import annotations

import base64
import functools
import json
from pathlib import Path
import subprocess
import sys
import threading

from ..vlm import video_steps

_SCRIPT = Path(__file__).with_suffix('.swift')
_GATE = threading.BoundedSemaphore(1)


@functools.lru_cache(maxsize=1)
def available():
    if sys.platform != 'darwin' or not _SCRIPT.is_file():
        return False
    try:
        # xcrun avoids opening an installer dialog on machines without Xcode tools.
        return subprocess.run(['/usr/bin/xcrun', '--find', 'swift'], timeout=4,
                              capture_output=True, check=False).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def recognize(images):
    if not available():
        raise RuntimeError
    batch = [base64.b64encode(img).decode('ascii') for img in images]
    if not _GATE.acquire(blocking=False):
        raise BlockingIOError
    try:
        result = subprocess.run(['/usr/bin/swift', str(_SCRIPT)], input=json.dumps(batch).encode(),
                                capture_output=True, check=True, timeout=45)
        lines = json.loads(result.stdout)
        if not isinstance(lines, list) or len(lines) != len(batch):
            raise RuntimeError
        return lines
    finally:
        _GATE.release()


def _unit(value):
    return type(value) in (float, int) and 0 <= value <= 1


def _valid_line(line):
    if (not isinstance(line, dict) or not isinstance(line.get('text'), str)
            or not all(_unit(line.get(k)) for k in ('x', 'y', 'w', 'h', 'confidence'))):
        return False
    # Vision returns the centre and size, not the top-left corner. Ignore
    # floating-point noise at the edge, never crop outside the source image.
    for centre, size in (('x', 'w'), ('y', 'h')):
        c, half = line[centre], line[size] / 2
        if not half or c - half < -1e-6 or c + half > 1 + 1e-6:
            return False
    return True


def _same_text(text):
    return ' '.join(text.casefold().replace('ё', 'е').split())


def identify(lines, x, y):
    """Prefer text on the same row. Side by side buttons must remain distinct."""
    if (not _unit(x) or not _unit(y) or not isinstance(lines, list) or len(lines) > 100
            or not all(_valid_line(line) for line in lines)):
        raise ValueError
    words = [line for line in lines if any(c.isalnum() for c in line['text'])]
    titles = [line for line in words if .078 <= line['y'] <= .23 and line['confidence'] >= .3]
    if not titles:
        return None
    title = max(titles, key=lambda line: line['h'])
    ambiguous_title = any(line is not title and line['h'] >= .85 * title['h'] for line in titles)

    def distance(line):
        dx = max(0., abs(line['x'] - x) - line['w']/2)
        return abs(line['y'] - y) * 5 + dx

    # Find the closest word before filtering by confidence. Discarding an
    # unreadable button first would promote its neighbour to a confident tap.
    targets = sorted((line for line in words if
                      abs(line['y']-y) <= max(.026, line['h']*.75)), key=distance)
    if (not targets or targets[0] is title or distance(targets[0]) > .23
            or targets[0]['confidence'] < .3):
        return None
    first = targets[0]
    unique = sum(_same_text(line['text']) == _same_text(first['text']) for line in words) == 1
    close = len(targets) > 1 and distance(targets[1]) - distance(first) < .055
    strong = unique and not close and not ambiguous_title and min(first['confidence'], title['confidence']) >= .5
    return title['text'], first, 'high' if strong else 'low'


def propose(frames):
    images, _, touches = video_steps.decode_frames(frames)
    if not touches:
        raise ValueError
    labels = recognize([images[i] for i in touches])
    rows, boxes = [], []
    for (index, (x, y)), lines in zip(touches.items(), labels):
        match = identify(lines, x, y)
        if not match:
            continue
        title, target, confidence = match
        rows.append(dict(frame=index, x=x, y=y, kind='tap', window=title,
                         element=target['text'], confidence=confidence))
        boxes.append([target[k] for k in ('x', 'y', 'w', 'h')])
    decoded = video_steps.decode_reply(json.dumps({'steps': rows}), len(images))
    for step, box in zip(decoded['steps'], boxes):
        step['label_box'] = box
    return decoded
