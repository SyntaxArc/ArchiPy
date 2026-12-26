---
title: MinIO Adapter Tutorial
description: Practical examples for using the ArchiPy MinIO adapter.
---

# MinIO Adapter Tutorial

The Minio adapter provides a clean interface for interacting with MinIO and S3-compatible object storage services.

## Installation

```bash
uv add "archipy[minio]"
```

## Configuration

Configure the MinIO adapter via environment variables or a `MinioConfig` object.

### Environment Variables

Supply `MINIO__ACCESS_KEY` and `MINIO__SECRET_KEY` through the process environment or a secret store.
Put the endpoint settings in `.env`. The local example assumes a development server on port 9000.

```bash
MINIO__ENDPOINT=localhost:9000
MINIO__SECURE=false
MINIO__REGION=us-east-1
```

`ENDPOINT` may be a bare `host:port` (TLS follows `SECURE`/`USE_SSL`) or carry an `http://` or `https://` scheme, which
then wins over those settings. Other schemes raise `InvalidArgumentError`. The adapter logs a warning when TLS is off
for a non-local host or `VERIFY_SSL` is disabled. Credentials are excluded from the config `repr`.

### Direct Configuration

```python
import os

from archipy.configs.config_template import MinioConfig

config = MinioConfig(
    ENDPOINT="localhost:9000",
    ACCESS_KEY=os.environ["MINIO__ACCESS_KEY"],
    SECRET_KEY=os.environ["MINIO__SECRET_KEY"],
    SECURE=False,
)
```

### Client Certificate, Proxy, Keep-Alive and Profile

All of these are optional; unset keeps the previous behavior.

| Setting            | Purpose                                                                                        |
|--------------------|------------------------------------------------------------------------------------------------|
| `CLIENT_CERT`      | Client certificate (PEM) for TLS client authentication                                         |
| `CLIENT_KEY`       | Private key for `CLIENT_CERT`; omit when the key is in the certificate file                    |
| `PROXIES`          | Proxy URLs by protocol, e.g. `{"https": "http://proxy:3128"}`; may hold credentials            |
| `PROXIES_CONFIG`   | Extra botocore proxy settings, e.g. `proxy_ca_bundle`                                          |
| `TCP_KEEPALIVE`    | Enable the TCP keep-alive socket option                                                        |
| `TCP_KEEPALIVE_IDLE` | Idle seconds before the first probe |
| `TCP_KEEPALIVE_INTERVAL` | Seconds between probes |
| `TCP_KEEPALIVE_COUNT` | Unanswered probes before dropping the connection |
| `USER_AGENT_EXTRA` | Text appended to the `User-Agent` header                                                       |
| `PROFILE_NAME`     | Shared AWS profile; profiles with `role_arn` assume a role through STS. Explicit keys override it |

Set `MINIO__TCP_KEEPALIVE=true` to enable probes. Each timing or count option accepts a positive integer. Leave it unset to keep the system default.

```bash
MINIO__PROFILE_NAME=staging
MINIO__CLIENT_CERT=/etc/ssl/client.pem
MINIO__CLIENT_KEY=/etc/ssl/client.key
MINIO__PROXIES='{"https": "http://proxy:3128"}'
```

## Basic Usage

### Initializing the Adapter

```python
from archipy.adapters.minio.adapters import MinioAdapter
from archipy.configs.base_config import BaseConfig

# Use global configuration
BaseConfig.set_global(BaseConfig())
minio = MinioAdapter()
```

For the direct configuration above, use `MinioAdapter(config)`.

### Bucket Operations

```python
import logging

from archipy.adapters.minio.adapters import MinioAdapter
from archipy.models.errors import AlreadyExistsError, InternalError, NotFoundError, PermissionDeniedError

# Configure logging
logger = logging.getLogger(__name__)

minio = MinioAdapter()

# Check if bucket exists and create if needed
try:
    if not minio.bucket_exists("my-bucket"):
        # Create bucket
        minio.make_bucket("my-bucket")
except AlreadyExistsError as e:
    logger.warning(f"Bucket already exists: {e}")
except PermissionDeniedError as e:
    logger.error(f"Permission denied to create bucket: {e}")
    raise
except InternalError as e:
    logger.error(f"Failed to check/create bucket: {e}")
    raise
else:
    logger.info("Bucket created successfully")

# List all buckets
try:
    buckets = minio.list_buckets()
except InternalError as e:
    logger.error(f"Failed to list buckets: {e}")
    raise
else:
    for bucket in buckets:
        logger.info(f"Bucket: {bucket['name']}, Created: {bucket['creation_date']}")

# Remove bucket
try:
    minio.remove_bucket("my-bucket")
except NotFoundError as e:
    logger.warning(f"Bucket not found: {e}")
except PermissionDeniedError as e:
    logger.error(f"Permission denied to remove bucket: {e}")
    raise
except InternalError as e:
    logger.error(f"Failed to remove bucket: {e}")
    raise
else:
    logger.info("Bucket removed successfully")
```

### Working with Objects

```python
import logging

# Configure logging
logger = logging.getLogger(__name__)

# Upload a file
minio.put_object("my-bucket", "document.pdf", "/path/to/local/document.pdf")

# Download an object
minio.get_object("my-bucket", "document.pdf", "/path/to/download/document.pdf")

# List objects in a bucket
objects = minio.list_objects("my-bucket", prefix="documents/", recursive=True)
for obj in objects:
    logger.info(f"Object: {obj['object_name']}, Size: {obj['size']} bytes")

# A non-recursive listing also returns the "folders" directly below the prefix
for entry in minio.list_objects("my-bucket", prefix="documents/"):
    kind = "folder" if entry["is_prefix"] else "object"
    logger.info(f"{kind}: {entry['object_name']}")

# Download into memory; max_bytes raises ResourceExhaustedError for larger objects
data = minio.get_object_stream("my-bucket", "document.pdf", max_bytes=10 * 1024 * 1024)

# Get object metadata
metadata = minio.stat_object("my-bucket", "document.pdf")
logger.info(f"Content type: {metadata['content_type']}")
logger.info(f"Last modified: {metadata['last_modified']}")

# Remove an object
minio.remove_object("my-bucket", "document.pdf")

# Check if an object exists (cached for 5 minutes)
if minio.object_exists("my-bucket", "document.pdf"):
    logger.info("Object is present")

# Batch delete multiple objects
minio.remove_objects("my-bucket", ["doc1.pdf", "doc2.pdf", "doc3.pdf"])
```

### Generating Presigned URLs

!!! warning
    Anyone holding a presigned URL can use it until it expires. Keep the expiry short and do not log or share URLs
    outside the intended client.

!!! note
    Presigning is a local computation: it does not check that the bucket or object exists or that the credentials may
    access it. Such errors only surface when the URL is used.

```python
import logging

# Configure logging
logger = logging.getLogger(__name__)

# Generate a presigned URL for downloading (valid for 1 hour by default)
download_url = minio.presigned_get_object("my-bucket", "document.pdf")
logger.info(f"Download URL: {download_url}")

# Generate a presigned URL for uploading (expiry 1 to 604800 seconds, otherwise InvalidArgumentError)
upload_url = minio.presigned_put_object("my-bucket", "new-document.pdf", expires=7200)  # 2 hours
logger.info(f"Upload URL: {upload_url}")
```

### Object Tags

```python
import logging

logger = logging.getLogger(__name__)

tags = {"ttl-days": "7", "env": "production"}
minio.set_object_tags("my-bucket", "document.pdf", tags)

current_tags = minio.get_object_tags("my-bucket", "document.pdf")
logger.info(f"Tags: {current_tags}")

minio.remove_object_tags("my-bucket", "document.pdf")
```

### Object Versioning

```python
import logging

logger = logging.getLogger(__name__)

minio.set_bucket_versioning("my-bucket", enabled=True)
status = minio.get_bucket_versioning("my-bucket")
logger.info(f"Versioning status: {status}")

minio.put_object("my-bucket", "report.pdf", "/path/to/report-v1.pdf")
minio.put_object("my-bucket", "report.pdf", "/path/to/report-v2.pdf")

versions = minio.list_object_versions("my-bucket", prefix="report.pdf")
for version in versions:
    logger.info(
        f"Key={version['object_name']} version_id={version['version_id']} "
        f"latest={version['is_latest']}",
    )

# Permanently delete a specific version (not a delete marker)
minio.remove_object_version("my-bucket", "report.pdf", versions[0]["version_id"])
```

### Managing Bucket Policies

```python
import logging
import json

# Configure logging
logger = logging.getLogger(__name__)

# Set a read-only policy for a bucket
policy = {
    "Version": "2012-10-17",
    "Statement": [
        {
            "Effect": "Allow",
            "Principal": {"AWS": "*"},
            "Action": ["s3:GetObject"],
            "Resource": [f"arn:aws:s3:::my-bucket/*"]
        }
    ]
}
minio.set_bucket_policy("my-bucket", json.dumps(policy))

# Get bucket policy
policy_info = minio.get_bucket_policy("my-bucket")
logger.info(f"Bucket policy: {policy_info['policy']}")
```

## Error Handling

The MinioAdapter uses ArchiPy's domain-specific exceptions for consistent error handling:

```python
import logging
from archipy.models.errors import (
    AlreadyExistsError,
    InternalError,
    InvalidArgumentError,
    NotFoundError,
    PermissionDeniedError,
)

# Configure logging
logger = logging.getLogger(__name__)

try:
    minio.make_bucket("existing-bucket")
except AlreadyExistsError as e:
    logger.warning(f"Bucket already exists: {e}")
except PermissionDeniedError as e:
    logger.error(f"Permission denied to create bucket: {e}")
    raise
except InvalidArgumentError as e:
    logger.error(f"Invalid argument: {e}")
    raise
except InternalError as e:
    logger.error(f"Internal error: {e}")
    raise
```

Connect and read timeouts (`ConnectionTimeoutError`) and connection failures (`NetworkError`) are raised as their own errors, not `InternalError`.

## Performance Optimization

The MinioAdapter includes TTL caching for frequently accessed operations:

!!! note
    Cached results can be up to 5 minutes old. After you change a bucket or object outside the adapter, call
    `clear_all_caches()` to read fresh values.
    Caches are per adapter instance. Writes made through the adapter clear every cache they affect (object
    listing, existence and stat, versions, bucket policy and versioning), and cached lists and dicts are returned
    as copies, so mutating a result never changes later reads.

```python
# Check if bucket exists (cached for 5 minutes)
minio.bucket_exists("my-bucket")

# List buckets (cached for 5 minutes)
minio.list_buckets()

# Clear all caches if needed
minio.clear_all_caches()
```

## Integration with Web Applications

### FastAPI Example

```python
import logging
import os
import tempfile

from fastapi import FastAPI, File, UploadFile, HTTPException
from fastapi.responses import RedirectResponse

from archipy.adapters.minio.adapters import MinioAdapter
from archipy.models.errors import InternalError, NotFoundError, PermissionDeniedError

# Configure logging
logger = logging.getLogger(__name__)

app = FastAPI()
minio = MinioAdapter()

@app.post("/upload/{bucket_name}")
async def upload_file(bucket_name: str, file: UploadFile) -> dict[str, str]:
    try:
        # Save uploaded file to temporary location
        with tempfile.NamedTemporaryFile(delete=False) as temp:
            content = await file.read()
            temp.write(content)
            temp_path = temp.name

        # Upload to MinIO
        try:
            minio.put_object(bucket_name, file.filename, temp_path)
        except InternalError as e:
            logger.error(f"Failed to upload file: {e}")
            raise HTTPException(status_code=500, detail=str(e)) from e
        else:
            logger.info(f"File {file.filename} uploaded to {bucket_name}")
            return {"message": f"File {file.filename} uploaded successfully"}
        finally:
            os.unlink(temp_path)  # Clean up temp file
    except HTTPException:
        raise
    except (OSError, InternalError) as e:
        logger.error(f"Unexpected error during upload: {e}")
        raise HTTPException(status_code=500, detail=str(e)) from e

@app.get("/download/{bucket_name}/{object_name}")
async def download_file(bucket_name: str, object_name: str) -> RedirectResponse:
    try:
        # Generate presigned URL
        url = minio.presigned_get_object(bucket_name, object_name, expires=3600)
    except NotFoundError as e:
        logger.error(f"File not found: {e}")
        raise HTTPException(status_code=404, detail="File not found") from e
    except PermissionDeniedError as e:
        logger.error(f"Permission denied: {e}")
        raise HTTPException(status_code=403, detail="Permission denied") from e
    except InternalError as e:
        logger.error(f"Internal error: {e}")
        raise HTTPException(status_code=500, detail=str(e)) from e
    else:
        logger.info(f"Generated download URL for {object_name}")
        return RedirectResponse(url)
```

## See Also

- [Error Handling](../error_handling.md) — Exception handling patterns with proper chaining
- [Configuration Management](../config_management.md) — MinIO configuration setup
- [BDD Testing](../testing_strategy.md) — Testing MinIO operations
- BDD feature files — [`minio_adapter.feature`](https://github.com/SyntaxArc/ArchiPy/blob/master/features/minio_adapter.feature), [`minio_adapter_apm.feature`](https://github.com/SyntaxArc/ArchiPy/blob/master/features/minio_adapter_apm.feature)
- [API Reference](../../api_reference/adapters/minio.md) — Full MinIO adapter API documentation
