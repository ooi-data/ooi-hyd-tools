from datetime import datetime
from pathlib import Path

import fsspec
from prefect import task

from ooi_hyd_tools.utils import get_s3_kwargs, select_logger

OOI_DATA_BUCKET = "s3://ooi-hmb-data"
OOI_VIZ_BUCKET = "s3://ooi-rca-qaqc-prod"


@task
def sync_png_nc_to_s3(hyd_refdes, date, flag, local_dir=Path("./output")):
    """upload a day's .nc and .png, or the seismometer plots. FLAC reach S3 through flac-feed."""
    logger = select_logger()
    instrument = hyd_refdes[-9:]
    day = datetime.strptime(date, "%Y/%m/%d")
    year = day.year
    fs_kwargs = get_s3_kwargs()
    s3_fs = fsspec.filesystem("s3", **fs_kwargs)

    if "obs" not in flag:
        # name this run's products rather than globbing output/, which accumulates across
        # runs - a glob re-uploads other days and files the current instrument never wrote
        stem = f"{instrument}_{day.strftime('%Y%m%d')}"

        nc = local_dir / f"{stem}.nc"
        if nc.is_file():
            s3_uri = f"{OOI_DATA_BUCKET}/hmb/{year}/{instrument}/{nc.name}"
            logger.info(f"Uploading {nc} to {s3_uri}")
            s3_fs.put(str(nc), s3_uri)

        png = local_dir / f"{stem}.png"
        if png.is_file():
            s3_uri = f"{OOI_VIZ_BUCKET}/spectrograms/{year}/{instrument}/{png.name}"
            logger.info(f"Uploading {png} to {s3_uri}")
            s3_fs.put(str(png), s3_uri)

    elif "obs" in flag:
        obs_png_files = local_dir.rglob("*OBS*.png")  # recursive glob for subdirs
        for fp in obs_png_files:
            if fp.is_file():
                s3_uri = f"{OOI_VIZ_BUCKET}/QAQC_plots/{hyd_refdes[:8]}/{fp.name}"
                logger.info(f"Uploading {fp} to {s3_uri}")
                s3_fs.put(str(fp), s3_uri)
