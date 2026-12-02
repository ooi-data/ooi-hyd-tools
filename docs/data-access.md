# Accessing RCA broadband hydrophone FLAC on S3

## Where the data is

```
s3://ooi-hmb-data/flac/{YYYY}/{INSTRUMENT}/{YYYY_MM_DD}/
    {INSTRUMENT}_{YYYYMMDD}_{HHMMSS}.flac        5-minute files, 288 per full day
    {INSTRUMENT}_{YYYYMMDD}_manifest.json        one per day, written last
```

Hybrid millidecade spectrogram products for the same days, if useful as a reference:

```
s3://ooi-hmb-data/hmb/{YYYY}/{INSTRUMENT}/{INSTRUMENT}_{YYYYMMDD}.nc
```

Each `.nc` records the calibration it was built with in `calibration_*` global attributes -
`calibration_file` names the cal for that day, and `calibration_placeholder` is present only
when a stand-in cal was used. Products made before October 2026 do not carry them.

From v1.12 every `.nc` has all 1,440 minutes, NaN where there's no audio. On the few days
recorded partly at another sample rate, that audio is resampled to 64 kHz for the spectrogram
and the `resampled` attribute says so; bands above a lower rate's Nyquist are NaN.


```bash
aws s3 sync s3://ooi-hmb-data/flac/2024/HYDBBA105/2024_11_03/ ./local_dir/
aws s3 ls   s3://ooi-hmb-data/flac/2024/HYDBBA105/          # list available days
```

## Audio format

| property | value |
| --- | --- |
| container | FLAC, lossless |
| bit depth | 24-bit signed PCM |
| sample rate | 64 kHz (Nyquist 32 kHz) |
| channels | 1 |
| nominal length | 300 s = 19,200,000 samples |

The 24-bit sample values **are the raw ADC counts**, full scale +/-2^23 corresponding to
+/-3 V at the ADC input.

## Reading it

```python
import soundfile as sf

x, sr = sf.read("HYDBBA105_20241103_000000.flac")   # float64, 1.0 == full scale
volts = x * 3                                        # ADC full scale is +/-3 V
```

Then apply the hydrophone sensitivity in dB re 1 V/uPa to get pressure. Calibration files
are committed in the repository at `metadata/cals/{refdes}_{deployment}.nc`, one per
instrument per deployment, holding the manufacturer sheet values. The same day's spectrogram
`.nc` names the right one in its `calibration_file` attribute.

If you read with `dtype="int32"` instead of float, libsndfile left-justifies into the 32-bit
word and you get `count << 8`. Shift right by 8 to recover counts. The float path above
avoids this entirely.

## Timing 

**Filenames carry whole seconds only.** The exact start, including sub-second, is in the file
header and in the manifest.

```python
with sf.SoundFile("HYDBBA105_20241103_000000.flac") as f:
    print(f.date)      # e.g. 2024-11-03T00:00:00.014000Z  - authoritative
    print(f.comment)   # refdes=... start=... npts=... sampling_rate=... counts=...
```

The manifest's `files` array gives the same information for a whole day.

**Files are not always on a 5-minute grid.** When a recording resumes mid-window, the file is
named from its true start, so you will see names like `..._030615.flac`.

## Coverage varies by day 

Not every day is complete. Coverage across a delivered month ranges from roughly 50% to 100% due to naval data diversion. The manifest reports
this per day:

```json
{
  "refdes": "CE04OSBP-LJ01C-11-HYDBBA105",
  "date": "2024-11-03",
  "written_by": "ooi-hyd-tools 1.7.1",
  "counts": "int24_left_justified",
  "sampling_rates": [64000],
  "source_mseed_files": 288,
  "files_written": 288,
  "seconds_written": 86400.0,
  "day_coverage_pct": 100.0,
  "collisions": [],
  "stubs": [],
  "approximate_timing": [],
  "files": [{"name": "...", "start": "...", "npts": 19200000, "sampling_rate": 64000}]
}
```

- **The manifest is written after all audio for that day**, so its presence means the day
  finished uploading. A day prefix without one is incomplete.
- **A few days mix sampling rates**, so `sampling_rates` lists every rate in the day and each
  `files` entry carries its own. Manifests from before v1.8.2 have a single `sampling_rate`
  instead, which can be wrong on those days; the file header is always right.
- **Pieces under 20 ms aren't written.** From v1.12, `stubs` lists these slivers by start and
  length. Copies downloaded earlier may include them as millisecond-long FLAC; they're safe to
  ignore.
- **Timing is approximate in some 2023 files.** From 2023-06-07 to 2023-10-05 the raw data
  carries one timestamp per file. Where recording was partial, the file's start is right but
  its gaps can't be located, so later samples may sit early. From v1.12 these are listed in
  `approximate_timing` and carry `timing=approximate` in the header comment.

## Current delivery

```
CE04OSBP-LJ01C-11-HYDBBA105    Oregon Offshore, 600 m     2024-11-01 .. 2024-12-01
CE02SHBP-LJ01D-11-HYDBBA106    Oregon Shelf,     80 m     2024-11-01 .. 2024-12-01
62 instrument-days, 17,857 FLAC files
```

## Questions

Open an issue at <https://github.com/ooi-data/ooi-hyd-tools>.
