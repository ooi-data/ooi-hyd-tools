# Accessing RCA broadband hydrophone FLAC on S3

## Where the data is

Each 5-minute mseed file on the [OOI raw data server](https://rawdata.oceanobservatories.org/files)
is converted to FLAC as it lands and published, in the server's own layout, to a public bucket
in `us-west-2`:

```
s3://ooi-hmb-data/flac/{SITE}/{NODE}/{INSTRUMENT}/{YYYY}/{MM}/{DD}/
    OO-{STATION}--YDH-{YYYY-MM-DDTHH:MM:SS.ffffff}Z.flac     5-minute files
    addendum/OO-...Z.flac                                     data that reached the server late
```

For example `s3://ooi-hmb-data/flac/CE02SHBP/LJ01D/HYDBBA106/2026/12/02/`. Swapping the root
for `https://rawdata.oceanobservatories.org/files` gives the matching mseed folder, so a
reader written against one works against the other.

- **Retention:** the last 30 days. Older files are deleted automatically.
- **Latency:** a file appears within a minute of its mseed reaching the raw data server. How
  long that takes is up to OOI's data pipeline: normally minutes, but up to a day or more when
  data is routed through `addendum/`, which can also fill in older days for up to a week.
- **Instruments:** currently `CE02SHBP-LJ01D-11-HYDBBA106`, Oregon Shelf, 80 m (station
  `HYEA2`).

Reads are anonymous and free from within AWS `us-west-2`:

```bash
aws s3 ls --no-sign-request s3://ooi-hmb-data/flac/CE02SHBP/LJ01D/HYDBBA106/2026/12/02/addendum/
aws s3 sync --no-sign-request s3://ooi-hmb-data/flac/CE02SHBP/LJ01D/HYDBBA106/2026/12/02/ ./local_dir/
```

```python
import fsspec

fs = fsspec.filesystem("s3", anon=True)
fs.ls("ooi-hmb-data/flac/CE02SHBP/LJ01D/HYDBBA106/2026/12/02")
```

Hybrid millidecade spectrograms for the full archive are at
`s3://ooi-hmb-data/hmb/{YYYY}/{INSTRUMENT}/{INSTRUMENT}_{YYYYMMDD}.nc`. Each records the
calibration it was built with in `calibration_*` global attributes and has all 1,440 minutes
of the day, NaN where there's no audio.

## Audio format

| property | value |
| --- | --- |
| container | FLAC, lossless |
| bit depth | 24-bit signed PCM |
| sample rate | 64 kHz (Nyquist 32 kHz); the header is authoritative |
| channels | 1 |
| nominal length | 300 s = 19,200,000 samples |

The 24-bit sample values **are the raw ADC counts**, full scale +/-2^23 corresponding to
+/-3 V at the ADC input.

## Reading it

```python
import soundfile as sf

x, sr = sf.read("OO-HYEA2--YDH-2026-12-02T03:00:00.000000Z.flac")   # float64, 1.0 == full scale
volts = x * 3                                                       # ADC full scale is +/-3 V
```

Then apply the hydrophone sensitivity in dB re 1 V/uPa to get pressure. Calibration files
are committed in the repository at `metadata/cals/{refdes}_{deployment}.nc`, one per
instrument per deployment, holding the manufacturer sheet values.

If you read with `dtype="int32"` instead of float, libsndfile left-justifies into the 32-bit
word and you get `count << 8`. Shift right by 8 to recover counts. The float path above
avoids this entirely.

## Timing

**Each name is the time of the file's first sample, to the microsecond**, after correcting
the raw data's timing jitter. The header carries the same start and the provenance:

```python
with sf.SoundFile("OO-HYEA2--YDH-2026-12-02T03:00:00.000000Z.flac") as f:
    print(f.date)      # 2026-12-02T03:00:00.000000Z
    print(f.comment)   # refdes=... start=... npts=... sampling_rate=... counts=...
```

- **A complete file keeps its mseed's name**, on the 5-minute grid.
- **A file whose data starts late is named from where the data begins**, e.g.
  `...T00:01:12.100000Z.flac` from the `T00:00:00` mseed. Common in `addendum/`.
- **A real break in recording gives one FLAC per unbroken stretch**, so a 5-minute window can
  hold more than one file.

## Coverage varies

Not every 5 minutes is there. Naval data diversions remove whole stretches, and files in
`addendum/` often cover only part of their window. A window can have files in both the day
folder and `addendum/`; together they hold everything that reached the server. The sample
count of each file (`f.frames`, or `npts` in the comment) gives its length.

## Questions

Open an issue at <https://github.com/ooi-data/ooi-hyd-tools>.
