import os
from pathlib import Path
import boto3
from config import (
    BACKUP_DATA_DIR,
    BRONZE_DATASETS,
    R2_ACCESS_KEY_ID,
    R2_BRONZE_PREFIX,
    R2_BUCKET_NAME,
    R2_ENDPOINT_URL,
    R2_SECRET_ACCESS_KEY,
)


def _get_r2_settings() -> dict[str, str]:
    """Read R2 settings from environment first, falling back to config defaults."""
    return {
        "endpoint_url": os.getenv("R2_ENDPOINT_URL", R2_ENDPOINT_URL).strip(),
        "access_key_id": os.getenv("R2_ACCESS_KEY_ID", R2_ACCESS_KEY_ID).strip(),
        "secret_access_key": os.getenv("R2_SECRET_ACCESS_KEY", R2_SECRET_ACCESS_KEY).strip(),
        "bucket_name": os.getenv("R2_BUCKET_NAME", R2_BUCKET_NAME).strip(),
        "prefix": os.getenv("R2_BRONZE_PREFIX", R2_BRONZE_PREFIX).strip(),
    }


def is_r2_configured() -> bool:
    """Return True when all required Cloudflare R2 S3 credentials and bucket are set."""
    cfg = _get_r2_settings()
    return all(
        cfg[k]
        for k in ("endpoint_url", "access_key_id", "secret_access_key", "bucket_name")
    )


def get_r2_client():
    """Create a boto3 S3 client pointed at Cloudflare R2."""
    cfg = _get_r2_settings()
    if not all(
        cfg[k]
        for k in ("endpoint_url", "access_key_id", "secret_access_key", "bucket_name")
    ):
        raise RuntimeError(
            "Cloudflare R2 is not configured. Set R2_ENDPOINT_URL, "
            "R2_ACCESS_KEY_ID, R2_SECRET_ACCESS_KEY, and R2_BUCKET_NAME."
        )
    return boto3.client(
        "s3",
        endpoint_url=cfg["endpoint_url"],
        aws_access_key_id=cfg["access_key_id"],
        aws_secret_access_key=cfg["secret_access_key"],
        region_name="auto",
    )


def r2_object_key(filename: str, prefix: str | None = None) -> str:
    """Build the S3 object key for a Bronze dataset archive."""
    resolved_prefix = (
        _get_r2_settings()["prefix"] if prefix is None else prefix.strip()
    ).strip("/")
    clean_name = filename.lstrip("/")
    return f"{resolved_prefix}/{clean_name}" if resolved_prefix else clean_name


def upload_bronze_file(local_path: Path, dataset_name: str, client=None) -> str:
    """Upload a local Bronze archive to Cloudflare R2 and return its r2:// URI."""
    if dataset_name not in BRONZE_DATASETS:
        raise ValueError(f"Unknown dataset: {dataset_name}")

    cfg = _get_r2_settings()
    bucket = cfg["bucket_name"]
    s3 = client or get_r2_client()
    filename = BRONZE_DATASETS[dataset_name]["filename"]
    key = r2_object_key(filename, prefix=cfg["prefix"])

    s3.upload_file(str(local_path), bucket, key)
    size_mb = Path(local_path).stat().st_size / (1024 * 1024)
    uri = f"r2://{bucket}/{key}"
    print(f"[r2] uploaded {Path(local_path).name} ({size_mb:.2f} MB) -> {uri}")
    return uri


def download_bronze_file(
    dataset_name: str, dest_dir: Path = BACKUP_DATA_DIR, client=None
) -> Path:
    """Download a Bronze archive from Cloudflare R2 atomically into dest_dir."""
    if dataset_name not in BRONZE_DATASETS:
        raise ValueError(f"Unknown dataset: {dataset_name}")

    cfg = _get_r2_settings()
    bucket = cfg["bucket_name"]
    s3 = client or get_r2_client()
    filename = BRONZE_DATASETS[dataset_name]["filename"]
    key = r2_object_key(filename, prefix=cfg["prefix"])

    dest_dir.mkdir(parents=True, exist_ok=True)
    target_path = dest_dir / filename
    tmp_path = dest_dir / f"{filename}.tmp"

    try:
        s3.download_file(bucket, key, str(tmp_path))
        tmp_path.replace(target_path)
        size_mb = target_path.stat().st_size / (1024 * 1024)
        print(f"[r2] downloaded {key} ({size_mb:.2f} MB) -> {target_path.name}")
        return target_path
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink()
        raise
