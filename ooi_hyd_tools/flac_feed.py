"""
Publish 5-minute FLAC to S3 as each mseed lands on the raw data server.

Polls the raw data server, converts each new mseed with mseed_to_flac.convert_file and
uploads the FLAC under DEST in the server's own layout:

    DEST/CE02SHBP/LJ01D/HYDBBA106/YYYY/MM/DD/[addendum/]OO-HYEA2--YDH-<start>.flac

so a reader switches between DEST and the raw data server by changing its root URL. Recent
days are listed every poll; a slower sweep picks up addenda, which land up to a week late.
Retention is a bucket lifecycle rule, not this script.

    flac-feed --hyd-refdes CE02SHBP-LJ01D-11-HYDBBA106 --dest s3://ooi-hmb-data/flac
"""
import re
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import click
import fsspec

from ooi_hyd_tools.mseed_to_flac import convert_file
from ooi_hyd_tools.repair import own_files
from ooi_hyd_tools.utils import get_s3_kwargs, select_logger

RAW = "https://rawdata.oceanobservatories.org/files"
RECENT_DAYS = 2  # day-folder files land 1-2 min after their 5 min ends
SWEEP_DAYS = 8  # addenda land up to ~7 days late
SWEEP_EVERY = 60  # polls between sweeps: ~30 min at the default 30 s poll
MAX_TRIES = 3  # polls a file may fail to read before it's given up


def day_urls(http, refdes, day):
    """one day's mseed on the raw data server, addenda included"""
    folder = f"{RAW}/{refdes[:8]}/{refdes[9:14]}/{refdes[18:27]}/{day:%Y/%m/%d}"
    urls = []
    for d in (folder, f"{folder}/addendum"):
        try:
            # the server's links are ./NAME
            urls += [f["name"].replace("/./", "/") for f in http.ls(d) if f["name"].endswith(".mseed")]
        except FileNotFoundError:  # day not started yet, or no addenda
            pass
    return own_files(sorted(urls), refdes)


def window(name):
    """the 5-min window an mseed or FLAC name starts in, e.g. 2026-12-02T00:05"""
    t = re.search(r"\d{4}-\d\d-\d\dT\d\d:\d\d", Path(name).name)[0]
    return f"{t[:-2]}{int(t[-2:]) // 5 * 5:02d}"


def published(out, target):
    """windows already in target; a FLAC starting late is named from its data, not its mseed"""
    try:
        return {window(p) for p in out.ls(target, detail=False) if p.endswith(".flac")}
    except FileNotFoundError:
        return set()


def publish(url, refdes, out, target):
    """convert one mseed and upload its FLAC to target; None if it couldn't be read"""
    with tempfile.TemporaryDirectory() as tmp:
        paths = convert_file(url, refdes, tmp)
        for p in paths or []:
            out.put(str(p), f"{target}/{p.name}")
    return paths


@click.command()
@click.option("--hyd-refdes", required=True, multiple=True, help="e.g. CE02SHBP-LJ01D-11-HYDBBA106; repeat for more.")
@click.option("--dest", default="s3://ooi-hmb-data/flac", show_default=True, help="Where the FLAC go; a local folder for testing.")
@click.option("--poll-seconds", default=30, show_default=True)
def cli(hyd_refdes, dest, poll_seconds):
    """Convert each new mseed on the raw data server to FLAC and upload it, forever."""
    logger = select_logger()
    http = fsspec.filesystem("http", use_listings_cache=False, skip_instance_cache=True)
    out, root = fsspec.core.url_to_fs(dest, **(get_s3_kwargs() if dest.startswith("s3://") else {"auto_mkdir": True}))
    done, tries, listed, n = set(), {}, {}, 0
    while True:
        t0, days, seen, wrote = time.monotonic(), SWEEP_DAYS if n % SWEEP_EVERY == 0 else RECENT_DAYS, set(), 0
        try:
            now = datetime.now(timezone.utc)
            for refdes in hyd_refdes:
                for k in range(days):  # newest day first
                    for url in day_urls(http, refdes, now - timedelta(days=k)):
                        seen.add(url)
                        if url in done:
                            continue
                        target = f"{root}/{url.removeprefix(RAW + '/').rsplit('/', 1)[0]}"
                        if target not in listed:  # once per folder, to pick up after a restart
                            listed[target] = published(out, target)
                        if window(url) in listed[target]:
                            done.add(url)
                            continue
                        paths = publish(url, refdes, out, target)
                        if paths is None:
                            tries[url] = tries.get(url, 0) + 1
                            if tries[url] < MAX_TRIES:
                                continue
                            logger.warning(f"ISSUE {url}: unreadable on {MAX_TRIES} polls; skipped")
                        for p in paths or []:
                            logger.info(f"wrote {target}/{p.name}")
                        wrote += len(paths or [])
                        done.add(url)
            if days == SWEEP_DAYS:
                done &= seen
        except Exception:
            logger.exception("ISSUE poll failed")
        logger.info(f"poll {n}: {days} days, {len(seen)} mseed, {wrote} FLAC written in {time.monotonic() - t0:.0f}s")
        n += 1
        time.sleep(max(0.0, poll_seconds - (time.monotonic() - t0)))


if __name__ == "__main__":
    cli()
