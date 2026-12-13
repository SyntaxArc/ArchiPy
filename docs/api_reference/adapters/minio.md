---
title: MinIO
description: API reference for the MinIO adapter ports and implementations.
---

# MinIO

The `minio` adapter provides integration with MinIO (and S3-compatible object storage) for uploading, downloading, and
managing binary objects.

[MinIO tutorial](../../tutorials/adapters/minio.md) · [`MinioConfig`](../configs.md#archipy.configs.config_template.MinioConfig)

## Ports

Abstract port interface defining the MinIO adapter contract for object storage operations.

::: archipy.adapters.minio.ports

## Adapters

Concrete MinIO adapter wrapping **boto3** with ArchiPy conventions for S3-compatible object storage operations.

::: archipy.adapters.minio.adapters
