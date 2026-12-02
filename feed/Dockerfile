# Slim image for flac-feed; build from the repo root:
#   docker build --platform linux/amd64 -f feed/Dockerfile -t ooi-hyd-feed .
# (amd64: obspy has no linux arm wheel)
FROM python:3.11-slim

# installed, not copied, so the FLAC header can carry the package version
COPY pyproject.toml README.md LICENSE /app/
COPY ooi_hyd_tools/*.py /app/ooi_hyd_tools/
RUN pip install --no-cache-dir /app "s3fs>2024.6.0"
ENTRYPOINT ["flac-feed"]
