"""
Listen to an OOI broadband hydrophone from the terminal, close behind real time.

Plays the newest 5-min file on the raw data server, then each later one as it lands, repaired
(repair.py) and laid on a silent 5 min so gaps stay gaps. While the next file hasn't landed it
plays silence. The status line shows the UTC and Pacific time of the audio being heard.

    ooi-listen CE02SHBP-LJ01D-11-HYDBBA106
    ooi-listen RS01SLBS-LJ01A-09-HYDBBA102 --start 2026-11-12T08:00

Levels are counts with a fixed gain and a soft limiter, for listening, not calibrated pressure.
"""
import subprocess
import threading
import time
from datetime import datetime, timedelta, timezone
from queue import Empty, Queue
from zoneinfo import ZoneInfo

import aiohttp
import click
import fsspec
import numpy as np
import obspy as obs
from loguru import logger

from ooi_hyd_tools.flac_feed import day_urls, window
from ooi_hyd_tools.repair import NOMINAL_SECONDS, MseedRepair

SR = 64000  # OOI broadband rate
FULL_SCALE = 2**23  # 24-bit counts
# to ~-25 dBFS RMS; 2024-11-03 12:00 RMS: shelf -52, offshore -72, axial -76, slope -76 dBFS
GAIN_DB = {"HYDBBA106": 25, "HYDBBA105": 45, "HYDBBA302": 50, "HYDBBA102": 50}
CHUNK = SR // 4  # samples per write, so a late file is noticed within 0.25 s
POLL_SECONDS = 30
PACIFIC = ZoneInfo("America/Los_Angeles")


def audio(url, t0, gain):
    """the file's 5 min on a silent buffer, gained for listening"""
    buf = np.zeros(NOMINAL_SECONDS * SR, dtype=np.float32)
    for tr in MseedRepair()._deal_with_gaps_and_overlaps(url) or []:
        a = max(0, round((tr.stats.starttime - obs.UTCDateTime(t0)) * SR))
        n = min(len(tr.data), len(buf) - a)
        if n > 0:
            buf[a : a + n] = tr.data[:n]
    # soft limit: loud events (ships, axial impulses up to -4 dBFS raw) compress instead of clipping
    return np.tanh(buf * gain).astype(np.float32)


def windows(http, refdes, days):
    """{5-min window start: url} over days, the main folder's file where both have one"""
    found = {}
    for d in days:
        for u in day_urls(http, refdes, d):
            found.setdefault(datetime.fromisoformat(window(u)), u)
    return found


def fetch(refdes, t, gain, q):
    """queue (start, audio) for each file from t on, waiting for those not yet on the server"""
    http = fsspec.filesystem("http", use_listings_cache=False, skip_instance_cache=True)
    while True:
        try:
            today = datetime.now(timezone.utc).date()
            days = [d for d in (t.date(), t.date() + timedelta(days=1)) if d <= today]
            found = windows(http, refdes, days)
            later = sorted(w for w in found if w >= t)
            if later:
                q.put((later[0], audio(found[later[0]], later[0], gain)))  # blocks while one plays
                t = later[0] + timedelta(seconds=NOMINAL_SECONDS)
            elif days[-1] < today:  # nothing for two days: look further on
                t = datetime.combine(days[-1] + timedelta(days=1), datetime.min.time())
            else:
                time.sleep(POLL_SECONDS)
        except (OSError, aiohttp.ClientError) as e:  # server hiccup: retry, playing silence meanwhile
            print(f"\n  {type(e).__name__}: {e}; retrying in {POLL_SECONDS}s")
            time.sleep(POLL_SECONDS)


def show(ffplay, segments, name):
    """redraw the status line from ffplay's playback clock, seconds of audio played"""
    buf = b""
    while chunk := ffplay.stderr.read1(256):
        *lines, buf = (buf + chunk).split(b"\r")
        clock = next((float(f[0]) for ln in reversed(lines) if (f := ln.split()) and f[0] != b"nan"), None)
        if clock is None:
            continue
        offset, t0 = next((s for s in reversed(segments) if s[0] <= clock), segments[0])  # clock starts just below 0
        if t0 is None:
            text = "waiting for the next file"
        else:
            t = (t0 + timedelta(seconds=clock - offset)).replace(tzinfo=timezone.utc)
            pt = t.astimezone(PACIFIC)
            text = f"{t:%a %b %d  %H:%M:%S} UTC  \033[2m│\033[0m  {pt:%a %b %d  %-I:%M:%S %p} {pt:%Z}"
        print(f"\r\033[K  \033[1m{name}\033[0m  \033[2m│\033[0m  {text}", end="", flush=True)


@click.command()
@click.argument("hyd_refdes")
@click.option("--gain-db", type=float, default=None, help="Listening gain; defaults per instrument to ~-25 dBFS RMS.")
@click.option("--start", default=None, help="Play from this data time (YYYY-MM-DDTHH:MM, UTC) instead of the newest file.")
def listen(hyd_refdes, gain_db, start):
    """Play HYD_REFDES from the raw data server with ffplay, showing the time of the audio."""
    logger.disable("ooi_hyd_tools")  # repair's per-file notes would break the status line
    gain = 10 ** ((gain_db if gain_db is not None else GAIN_DB.get(hyd_refdes[-9:], 40)) / 20) / FULL_SCALE
    if start:
        t = datetime.fromisoformat(start)
        t = t.replace(minute=t.minute - t.minute % 5, second=0, microsecond=0)
    else:
        today = datetime.now(timezone.utc).date()
        http = fsspec.filesystem("http", use_listings_cache=False, skip_instance_cache=True)
        t = max(windows(http, hyd_refdes, (today - timedelta(days=1), today)))

    q = Queue(maxsize=1)
    threading.Thread(target=fetch, args=(hyd_refdes, t, gain, q), daemon=True).start()
    ffplay = subprocess.Popen(
        ["ffplay", "-nodisp", "-hide_banner", "-loglevel", "error", "-stats",
         "-probesize", "32", "-analyzeduration", "0",
         "-f", "f32le", "-ar", str(SR), "-ch_layout", "mono", "-i", "pipe:0"],
        stdin=subprocess.PIPE, stderr=subprocess.PIPE,
    )  # fmt: skip
    # never let ffplay run dry, or its clock runs on without audio: silence fills any wait
    segments = []  # (seconds into playback, data time there; None while waiting)
    threading.Thread(target=show, args=(ffplay, segments, hyd_refdes[-9:]), daemon=True).start()
    played = 0.0
    try:
        while True:
            try:
                t0, a = q.get_nowait()
                segments.append((played, t0))
            except Empty:
                a = np.zeros(CHUNK, dtype=np.float32)
                if not segments or segments[-1][1] is not None:
                    segments.append((played, None))
            for i in range(0, len(a), CHUNK):
                ffplay.stdin.write(a[i : i + CHUNK].tobytes())
            played += len(a) / SR
    except (KeyboardInterrupt, BrokenPipeError):
        ffplay.terminate()
    print()


if __name__ == "__main__":
    listen()
