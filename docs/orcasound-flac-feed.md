# Near-real-time FLAC feed for Orcasound

OOI RCA publishes the Oregon Shelf broadband hydrophone (HYDBBA106) as 5-minute FLAC files to
a public S3 bucket as they reach the OOI raw data server. Other hydrophones can be added the
same way. This page covers what an Orcasound node needs to read them.
Converting to the stream format is on the Orcasound side.

CI (OOI's data management team) plans to write the same FLAC next to the mseed on the raw data
server. The bucket uses the same layout and names, so a reader built on
[fsspec](https://filesystem-spec.readthedocs.io) changes only its root URL when that happens.

## Where the files are

| | |
| --- | --- |
| root, now | `s3://ooi-hmb-data/flac` (public, anonymous, `us-west-2`) |
| root, once CI writes FLAC | `https://rawdata.oceanobservatories.org/files` |
| path | `{root}/{SITE}/{NODE}/{INSTRUMENT}/{YYYY}/{MM}/{DD}/[addendum/]{name}.flac` |
| name | `OO-{STATION}--YDH-{YYYY-MM-DDTHH:MM:SS.ffffff}Z.flac`, the UTC time of the first sample |
| strptime | `OO-HYEA2--YDH-%Y-%m-%dT%H:%M:%S.%fZ.flac` |
| retention | 30 days, then deleted; we can adjust this if a longer window helps |
| cost | free to read from AWS `us-west-2` |

| instrument | path | station | site, depth | published |
| --- | --- | --- | --- | --- |
| `CE02SHBP-LJ01D-11-HYDBBA106` | `CE02SHBP/LJ01D/HYDBBA106` | `HYEA2` | Oregon Shelf, 80 m | yes |
| `CE04OSBP-LJ01C-11-HYDBBA105` | `CE04OSBP/LJ01C/HYDBBA105` | `HYEA1` | Oregon Offshore, 600 m | on request |
| `RS01SLBS-LJ01A-09-HYDBBA102` | `RS01SLBS/LJ01A/HYDBBA102` | `HYVM1` | Slope Base, 2,900 m | on request |
| `RS03AXBS-LJ03A-09-HYDBBA302` | `RS03AXBS/LJ03A/HYDBBA302` | `AXVM1` | Axial Base, 2,600 m | on request |

## Audio

| | |
| --- | --- |
| format | FLAC, 24-bit signed PCM, mono |
| sample rate | 64 kHz; read it from the header, which is authoritative |
| length | up to 300 s (19,200,000 samples); often less, see below |
| values | raw ADC counts, full scale +/-2^23 (+/-3 V); not calibrated pressure |
| size | ~26 MB per full 5 min, ~7.5 GB a day per instrument |

The header comment carries the provenance, e.g.
`refdes=CE02SHBP-LJ01D-11-HYDBBA106 start=2026-12-02T03:00:00.000000Z npts=4614400
sampling_rate=64000 counts=int24_left_justified`. The timing jitter and packet gaps in the
raw mseed are already corrected, so each file is one continuous stretch of audio starting
exactly at its name's time.

## How files arrive

**Timing.** Files land in one of two folders:

- **Day folder:** the normal path. A file reaches the raw data server 1–2 minutes after its 5
  minutes end, and S3 within a minute of that (~20 s typical), in order.
- **`addendum/`:** data that reached shore late, anywhere from ~17 h to ~7 days behind, out of
  order. When OOI's live path is down, everything comes this way, for days at a time.

**Contents.** Use each file's name (or `f.date` in its header) for its start and its sample
count for its length. Don't assume 300 s or one file per window:

- A file can cover only part of its 5 minutes. One whose data starts late is named from where
  the data begins, e.g. `...T00:01:12.100000Z.flac` for the window starting `T00:00:00`.
- A real break in recording splits a window into one file per unbroken stretch.
- A window can have files in both the day folder and `addendum/`; together they hold
  everything that reached shore.

**Gaps.** Navy data diversions remove stretches of hours to days, with no files.

**Files don't change.** Each is written once, complete (S3 uploads are atomic), so a listed
file is safe to read.

## Finding new files

List today's and yesterday's day folders and their `addendum/` every minute or two, and
read anything you haven't seen. To pick up late addenda, sweep the last 8 days every half hour
or so. There's no manifest or notification: the listing is the source of truth.

```python
from datetime import datetime, timedelta, timezone

import fsspec
import soundfile as sf

ROOT = "s3://ooi-hmb-data/flac"  # later: https://rawdata.oceanobservatories.org/files
INSTRUMENT = "CE02SHBP/LJ01D/HYDBBA106"
fs, root = fsspec.core.url_to_fs(ROOT, **({"anon": True} if ROOT.startswith("s3") else {}))


def new_files(seen, days=2):
    """FLAC for the last `days` days not in `seen`, oldest first"""
    today = datetime.now(timezone.utc).date()
    found = []
    for k in range(days):
        day = f"{root}/{INSTRUMENT}/{today - timedelta(days=k):%Y/%m/%d}"
        for folder in (day, f"{day}/addendum"):
            try:
                found += [p for p in fs.ls(folder, detail=False) if p.endswith(".flac")]
            except FileNotFoundError:  # day not started, or no addenda
                pass
    return sorted((p for p in found if p not in seen), key=lambda p: p.rsplit("/", 1)[-1])


seen = set()
for p in new_files(seen):
    with fs.open(p) as fh:
        x, sr = sf.read(fh, dtype="float32")
    seen.add(p)
```

The same code reads the raw data server once CI writes FLAC there. That server's listings
return links in the form `.../addendum/./OO-...flac`, which open fine.

## Status and contact

The feed runs as a single service at OOI RCA, with alarms if it stops, fails, or publishes
nothing for 36 h. A 36 h silence is more often OOI's data path or a Navy diversion than the
feed itself. For questions, more instruments, or problems, contact the OOI RCA data team or
open an issue at <https://github.com/ooi-data/ooi-hyd-tools>.

For reading the files in general, including converting counts to pressure, see
[data-access.md](data-access.md).
