"""Check finished MP4 delivery files.

Usage: python tools/deliver_check.py FILE_OR_FOLDER ... --preset web|shorts|preview
       python tools/deliver_check.py --selftest

Web is 1920x1080, shorts 1080x1920, preview any size. Video must be
H.264, yuv420p, even sized and CFR; a transfer tag other than bt709, or no
bt709 matrix tag, is a warning. Audio must be AAC at 48 kHz. The
default integrated loudness is -14.5 +/- 1 LUFS: finished films measured
around this value with the -14 LUFS voice and music bed. True peak must be
at most -1 dBTP. These limits can be overridden. Faststart is a warning.
Duration uses scene frame totals; the 0.09 s voice tail is already included
in those frames. AAC packet rounding permits another 1024/48000 seconds.
The video stream's length is compared, not the container's (that of the
longest stream); audio that ends more than a frame from the video is a warning.
CFR allows each frame step a tenth of a frame of time-base rounding.
--frames takes only a tools/clock.py frames file; for any other, --seconds.
This checks technical delivery, not picture quality or subjective sound.
"""
import argparse
import datetime
import hashlib
import json
import math
import os
from pathlib import Path
import re
import struct
import subprocess
import sys
import tempfile
from fractions import Fraction

FF = os.environ.get('FFMPEG', 'ffmpeg')
FP = os.environ.get('FFPROBE', 'ffprobe')


def run(args):
    p = subprocess.run(args, capture_output=True, text=True, encoding='utf-8', errors='replace')
    if p.returncode:
        raise ValueError(f'{args[0]} failed: {p.stderr[-500:].strip()}')
    return p.stdout, p.stderr


def faststart(path):
    with open(path, 'rb') as f:
        while True:
            h = f.read(8)
            if len(h) < 8:
                return False
            size, kind = struct.unpack('>I4s', h)
            if kind == b'moov':
                return True
            if kind == b'mdat':
                return False
            if size == 1:
                h = f.read(8)
                if len(h) != 8:
                    return False
                size = struct.unpack('>Q', h)[0]
                header = 16
            else:
                header = 8
            if size < header:
                return False
            f.seek(size - header, 1)


def check(path, a):
    issues = []
    def add(name, msg, data, severity='error'):
        issues.append(dict(key=hashlib.sha1((name + path.name).encode('utf-8')).hexdigest()[:12],
                           check=name, severity=severity, message=msg, data=data))
    raw, _ = run([FP, '-v', 'error', '-show_streams', '-show_format', '-of', 'json', str(path)])
    info = json.loads(raw)
    vs = [s for s in info['streams'] if s['codec_type'] == 'video']
    aud = [s for s in info['streams'] if s['codec_type'] == 'audio']
    if not vs:
        add('video', 'No video stream', {})
        return issues
    v = vs[0]
    w, h = v['width'], v['height']
    size = {'web': (1920, 1080), 'shorts': (1080, 1920)}.get(a.preset)
    if v.get('codec_name') != 'h264' or v.get('pix_fmt') != 'yuv420p' or w % 2 or h % 2 or (size and (w, h) != size):
        add('video', 'Video codec, pixel format or dimensions do not match preset', {'codec': v.get('codec_name'), 'pix_fmt': v.get('pix_fmt'), 'width': w, 'height': h})
    if v.get('color_transfer') not in (None, 'unknown', 'bt709'):
        # PNG frames carry an sRGB tag, and ffmpeg hands it on to the film unless the filter says otherwise (2026-12-26).
        add('colour', 'Colour transfer tag is not bt709: end the filter with setparams=color_trc=bt709', {'transfer': v.get('color_transfer')}, 'warning')
    if v.get('color_space') != 'bt709':
        # Untagged, a film of 720 lines or more is read as bt709, while ffmpeg turned its RGB pictures into bt601: blues and reds
        # shift by up to 8 levels. A file tagged bt709 but converted with bt601 looks right here; only a picture can tell.
        add('matrix', 'Colour matrix is not tagged bt709: make it from the pictures with scale=out_color_matrix=bt709:out_range=tv,'
            'format=yuv420p,setparams=color_primaries=bt709:color_trc=bt709:colorspace=bt709', {'matrix': v.get('color_space')}, 'warning')
    try:
        rate = Fraction(v['avg_frame_rate'])
        nominal = Fraction(v['r_frame_rate'])
        if rate <= 0 or nominal <= 0:
            raise ValueError('zero frame rate')
        raw, _ = run([FP, '-v', 'error', '-select_streams', 'v:0', '-show_entries', 'packet=pts_time', '-of', 'csv=p=0', str(path)])
        pts = sorted(float(x.strip().split(',')[0]) for x in raw.splitlines() if x.strip())
        # Timestamps are rounded to the stream's time base, so one interval can be a fraction of a millisecond off and the
        # average rate (frames / duration) then differs from the nominal one in the fourth digit: the Shorts of two
        # finished films did (30 fps, one step 0.65 ms short). A variable rate, a dropped or a doubled frame moves a step
        # by far more than a tenth of a frame.
        step = 1 / float(nominal)
        bad = len(pts) < 2 or any(abs((b - c) - step) > step * 0.1 for c, b in zip(pts, pts[1:]))
        drift = abs(float(rate) - float(nominal)) / float(nominal) > 0.005
        if drift or bad or (a.fps and abs(float(nominal) - a.fps) > 0.001):
            add('fps', 'Frame rate is variable or does not match', {'avg': str(rate), 'nominal': str(nominal), 'timestamps': len(pts), 'uneven': bad})
    except (ValueError, KeyError, ZeroDivisionError) as e:
        add('fps', 'Cannot verify frame rate', {'reason': str(e)})
        rate = Fraction(24)
    expected = a.seconds
    if a.frames:
        with open(a.frames, encoding='utf-8-sig') as f:
            frames = json.load(f)
        if not isinstance(frames.get('scenes'), dict) or not frames.get('fps'):
            # An older film's own frames file (scene ids at the top level, no fps) does not say how its cut was put
            # together, so its total is not the film's length: give --seconds instead.
            raise ValueError(f'{a.frames} is not a tools/clock.py frames file ({{"fps", "scenes", "sets"}}); use --seconds')
        expected = sum(frames['scenes'].values()) / frames['fps']
    # The frames are the film's length; the container's duration is that of its longest stream (the audio, when it runs on).
    duration = float(v.get('duration') or info['format']['duration'])
    slack = 1 / float(rate) + 1024 / 48000  # a frame, and one AAC packet
    if expected is not None and abs(duration - expected) > slack:
        add('duration', 'Duration differs from expected', {'actual': duration, 'expected': expected})
    if aud and aud[0].get('duration') and abs(float(aud[0]['duration']) - duration) > slack:
        add('av_length', 'Audio and video end at different times', {'video': duration, 'audio': float(aud[0]['duration'])},
            'warning')
    if not aud:
        if not a.silent_ok:
            add('audio', 'No audio stream', {})
    else:
        s = aud[0]
        if s.get('codec_name') != 'aac' or s.get('sample_rate') != '48000':
            add('audio', 'Audio must be AAC at 48000 Hz', {'codec': s.get('codec_name'), 'sample_rate': s.get('sample_rate')})
        _, log = run([FF, '-hide_banner', '-nostats', '-i', str(path), '-map', '0:a:0', '-af', 'ebur128=peak=true', '-f', 'null', '-'])
        m = re.search(r'Integrated loudness:.*?I:\s*([-\d.]+) LUFS.*?True peak:.*?Peak:\s*([-\d.]+) dBFS', log, re.S)
        if not m:
            add('loudness', 'Could not measure loudness and true peak', {})
        else:
            loud, peak = map(float, m.groups())
            if abs(loud - a.lufs) > a.lufs_tolerance:
                add('loudness', 'Integrated loudness outside tolerance', {'lufs': loud, 'target': a.lufs})
            if peak > a.true_peak:
                add('true_peak', 'True peak exceeds limit', {'dbtp': peak, 'limit': a.true_peak})
    if not faststart(path):
        add('faststart', 'moov not found before mdat', {}, 'warning')
    mb = path.stat().st_size / 1_000_000
    if a.max_mb is not None and mb > a.max_mb:
        add('size', 'File exceeds size limit', {'mb': mb, 'limit_mb': a.max_mb})
    return issues


def selftest(a):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for name, size, filt, volume in [('good', '1920x1080', 'null', '0.27'), ('odd', '1919x1079', 'null', '0.27'), ('vfr', '1920x1080', "select='not(eq(mod(n,5),0))'", '0.27'), ('loud', '1920x1080', 'null', '1')]:
            path = root / (name + '.mp4')
            codec = 'yuv444p' if name == 'odd' else 'yuv420p'
            run([FF, '-v', 'error', '-y', '-f', 'lavfi', '-i', f'testsrc=size={size}:rate=10:duration=2', '-f', 'lavfi', '-i', f'sine=frequency=1000:sample_rate=48000:duration=2,volume={volume}*8', '-vf', filt, '-fps_mode', 'vfr', '-c:v', 'libx264', '-preset', 'ultrafast', '-pix_fmt', codec, '-c:a', 'aac', '-movflags', '+faststart', str(path)])
            issues = check(path, a)
            checks = {i['check'] for i in issues if i['severity'] == 'error'}
            passed = not checks if name == 'good' else ({'video'} <= checks if name == 'odd' else {'fps'} <= checks if name == 'vfr' else {'true_peak'} <= checks)
            print(f'{name}: {"PASS" if passed else "FAIL"} {sorted(checks)}')
            if not passed:
                return 1
        tagged = root / 'srgb.mp4'
        run([FF, '-v', 'error', '-y', '-i', str(root / 'good.mp4'), '-c', 'copy', '-bsf:v', 'h264_metadata=transfer_characteristics=13', str(tagged)])
        if 'colour' not in {i['check'] for i in check(tagged, a)} or 'colour' in {i['check'] for i in check(root / 'good.mp4', a)}:
            print('srgb: FAIL')
            return 1
        print('srgb: PASS')
        right = root / 'bt709.mp4'
        run([FF, '-v', 'error', '-y', '-i', str(root / 'good.mp4'), '-c', 'copy', '-bsf:v', 'h264_metadata=matrix_coefficients=1', str(right)])
        if 'matrix' not in {i['check'] for i in check(root / 'good.mp4', a)} or 'matrix' in {i['check'] for i in check(right, a)}:
            print('matrix: FAIL')
            return 1
        print('matrix: PASS')
    return 0


def main(argv=None):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    p = argparse.ArgumentParser()
    p.add_argument('paths', nargs='*')
    p.add_argument('--preset', choices=['web', 'shorts', 'preview'], default='web')
    p.add_argument('--fps', type=float)
    d = p.add_mutually_exclusive_group()
    d.add_argument('--seconds', type=float)
    d.add_argument('--frames')
    p.add_argument('--silent-ok', action='store_true')
    p.add_argument('--lufs', type=float, default=-14.5)
    p.add_argument('--lufs-tolerance', type=float, default=1.0)
    p.add_argument('--true-peak', type=float, default=-1.0)
    p.add_argument('--max-mb', type=float)
    p.add_argument('--format', choices=['table', 'json'], default='table')
    p.add_argument('--selftest', action='store_true')
    a = p.parse_args(argv)
    try:
        if a.selftest:
            return selftest(a)
        if not a.paths:
            raise ValueError('provide at least one file or folder')
        paths = []
        for item in a.paths:
            path = Path(item)
            if not path.exists():
                raise ValueError(f'missing file: {path}')
            paths.extend(sorted(path.glob('*.mp4')) if path.is_dir() else [path])
        if not paths:
            raise ValueError('no MP4 files found')
        all_issues = []
        rows = []
        for path in paths:
            issues = check(path, a)
            for i in issues:
                i['data']['file'] = str(path)
            all_issues.extend(issues)
            rows.append((str(path), 'FAIL' if any(i['severity'] == 'error' for i in issues) else 'PASS', '; '.join(i['message'] for i in issues) or '-'))
        if a.format == 'json':
            print(json.dumps({'schema': 'blueprint/issues@1', 'source': 'deliver_check', 'generated': datetime.datetime.now(datetime.timezone.utc).isoformat(), 'issues': all_issues}, ensure_ascii=False, indent=2))
        else:
            print('FILE | RESULT | ISSUES')
            for row in rows:
                print(' | '.join(row))
        return int(any(i['severity'] == 'error' for i in all_issues))
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as e:
        print(f'error: {e}', file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
