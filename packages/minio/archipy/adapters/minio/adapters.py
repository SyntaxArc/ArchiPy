"""MinIO adapter implementations for ArchiPy."""

__lazy_modules__ = ["archipy.configs.base_config"]

import contextlib
import logging
import urllib.parse
from collections.abc import Callable, Mapping
from typing import Any, BinaryIO, NoReturn, TypeVar, cast, override

import boto3
from botocore.client import Config
from botocore.exceptions import (
    BotoCoreError,
    ClientError,
    ConnectionClosedError,
    ConnectionError as BotocoreConnectionError,
    ConnectTimeoutError,
    EndpointConnectionError,
    ReadTimeoutError,
)

from archipy.adapters.minio.ports import (
    MinioBucketType,
    MinioLifecycleRuleType,
    MinioObjectType,
    MinioObjectVersionType,
    MinioPolicyType,
    MinioPort,
)
from archipy.configs.base_config import BaseConfig
from archipy.configs.config_template import MinioConfig
from archipy.helpers.decorators import ttl_cache
from archipy.models.errors import (
    AlreadyExistsError,
    ConfigurationError,
    ConnectionTimeoutError,
    InternalError,
    InvalidArgumentError,
    NetworkError,
    NotFoundError,
    PermissionDeniedError,
    ResourceExhaustedError,
    ServiceUnavailableError,
    StorageError,
)

# Type variables for decorators
T = TypeVar("T")  # Return type
F = TypeVar("F", bound=Callable[..., Any])  # Function type

logger = logging.getLogger(__name__)

CONNECTION_EXCEPTIONS = (
    ConnectionError,
    BotocoreConnectionError,
    EndpointConnectionError,
    ConnectTimeoutError,
    ReadTimeoutError,
    ConnectionClosedError,
)

DELETE_OBJECTS_BATCH_SIZE = 1000


MAX_PRESIGNED_EXPIRES = 604800  # SigV4 limit: 7 days


def _validate_presigned_expires(expires: int) -> None:
    """Reject expiry values outside 1..604800 seconds (outside try bodies, TRY301)."""
    if isinstance(expires, bool) or not isinstance(expires, int) or not 1 <= expires <= MAX_PRESIGNED_EXPIRES:
        _raise_invalid_argument("expires")


OBJECT_OPERATIONS = frozenset(
    {
        "copy_object",
        "get_object",
        "get_object_stream",
        "get_object_tags",
        "object_exists",
        "remove_object_tags",
        "remove_object_version",
        "set_object_tags",
        "stat_object",
        "presigned_get_object",
    },
)


def _raise_invalid_argument(argument_name: str) -> NoReturn:
    """Raise InvalidArgumentError outside try bodies (TRY301)."""
    raise InvalidArgumentError(argument_name=argument_name)


class MinioExceptionHandlerMixin:
    """Mixin class to handle boto3 S3 exceptions in a consistent way."""

    @classmethod
    def _handle_client_exception(cls, exception: ClientError, operation: str) -> NoReturn:
        """Handle ClientError exceptions and map them to appropriate application errors.

        Args:
            exception: The original ClientError exception from boto3
            operation: The name of the operation that failed

        Raises:
            Various application-specific errors based on the exception error code
        """
        error_code = exception.response.get("Error", {}).get("Code", "")

        # A bare 404 (e.g. from HEAD requests) is ambiguous: use the operation to tell objects from buckets
        if error_code == "404":
            resource_type = "object" if operation in OBJECT_OPERATIONS else "bucket"
            raise NotFoundError(resource_type=resource_type) from exception

        # Bucket existence errors
        if error_code == "NoSuchBucket":
            raise NotFoundError(resource_type="bucket") from exception

        # Object existence errors
        if error_code in ("NoSuchKey", "NoSuchObject"):
            raise NotFoundError(resource_type="object") from exception

        # Bucket ownership/existence errors
        if error_code in ("BucketAlreadyOwnedByYou", "BucketAlreadyExists"):
            raise AlreadyExistsError(resource_type="bucket") from exception

        # Permission errors
        if error_code in ("AccessDenied", "Forbidden", "403"):
            raise PermissionDeniedError(
                additional_data={"details": f"Permission denied for operation: {operation}"},
            ) from exception

        # Resource limit errors
        if error_code in ("QuotaExceeded", "LimitExceeded", "TooManyBuckets"):
            raise ResourceExhaustedError(resource_type="storage") from exception

        # Invalid parameter errors
        if error_code in ("InvalidArgument", "InvalidParameterValue", "InvalidRequest"):
            raise InvalidArgumentError(argument_name=operation) from exception

        # Default: general storage error
        raise StorageError(additional_data={"operation": operation, "error_code": error_code}) from exception

    @classmethod
    def _handle_connection_exception(cls, exception: Exception, _operation: str) -> NoReturn:
        """Handle connection-related exceptions.

        Args:
            exception: The original exception
            operation: The operation that failed

        Raises:
            ConnectionTimeoutError or NetworkError or ServiceUnavailableError
        """
        error_msg = str(exception).lower()

        if isinstance(exception, (ConnectTimeoutError, ReadTimeoutError)):
            raise ConnectionTimeoutError(service="S3") from exception

        if "timeout" in error_msg or "timed out" in error_msg:
            raise ConnectionTimeoutError(service="S3") from exception

        if isinstance(
            exception,
            (BotocoreConnectionError, EndpointConnectionError, ConnectionClosedError, ConnectionError),
        ):
            raise NetworkError(service="S3") from exception

        if "unavailable" in error_msg or "connection" in error_msg:
            raise ServiceUnavailableError(service="S3") from exception

        raise NetworkError(service="S3") from exception

    @classmethod
    def _handle_general_exception(cls, exception: Exception, component: str) -> NoReturn:
        """Handle general exceptions by converting them to appropriate application errors.

        Args:
            exception: The original exception
            component: The component/operation name for context

        Raises:
            InternalError: A wrapped version of the original exception
        """
        raise InternalError(additional_data={"component": component}) from exception


class MinioAdapter(MinioPort, MinioExceptionHandlerMixin):
    """Concrete implementation of the MinioPort interface using boto3."""

    def __init__(self, minio_configs: MinioConfig | None = None) -> None:
        """Initialize MinioAdapter with configuration.

        Args:
            minio_configs: Optional MinIO/S3 configuration. If None, global config is used.

        Raises:
            ConfigurationError: If there is an error in the configuration.
            InvalidArgumentError: If required parameters are missing.
            NetworkError: If there are network errors connecting to S3/MinIO server.
        """
        try:
            # Determine config source (explicit or from global config)
            if minio_configs is not None:
                self.configs = minio_configs
            else:
                # First get global config, then extract MINIO config
                global_config = BaseConfig.global_config()
                if not hasattr(global_config, "MINIO"):
                    _raise_invalid_argument("MINIO")
                minio_config = getattr(global_config, "MINIO", None)
                if not isinstance(minio_config, MinioConfig):
                    _raise_invalid_argument("MINIO")
                self.configs = minio_config

            # Ensure we have a valid endpoint value
            endpoint = str(self.configs.ENDPOINT or "")
            if not endpoint:
                _raise_invalid_argument("endpoint")

            use_ssl, endpoint = self._resolve_endpoint(self.configs, endpoint)

            # Construct endpoint URL with protocol
            protocol = "https" if use_ssl else "http"
            endpoint_url = f"{protocol}://{endpoint}"

            # Configure boto3 client with retry and timeout settings
            boto_config = Config(
                signature_version=self.configs.SIGNATURE_VERSION,
                s3={
                    "addressing_style": self.configs.ADDRESSING_STYLE,
                },
                retries={
                    "max_attempts": self.configs.RETRIES_MAX_ATTEMPTS,
                    "mode": self.configs.RETRIES_MODE,
                },
                connect_timeout=self.configs.CONNECT_TIMEOUT,
                read_timeout=self.configs.READ_TIMEOUT,
                max_pool_connections=self.configs.MAX_POOL_CONNECTIONS,
                request_checksum_calculation=self.configs.REQUEST_CHECKSUM_CALCULATION,
                response_checksum_validation=self.configs.RESPONSE_CHECKSUM_VALIDATION,
                client_cert=self._client_cert(self.configs),
                proxies=self.configs.PROXIES,
                proxies_config=cast("Any", self.configs.PROXIES_CONFIG),
                tcp_keepalive=self.configs.TCP_KEEPALIVE,
                user_agent_extra=self.configs.USER_AGENT_EXTRA,
                # Botocore 1.45.8 supports probe timing, but botocore-stubs 1.43.126 lacks these arguments.
                tcp_keepalive_idle=self.configs.TCP_KEEPALIVE_IDLE,  # ty: ignore[unknown-argument]
                tcp_keepalive_interval=self.configs.TCP_KEEPALIVE_INTERVAL,  # ty: ignore[unknown-argument]
                tcp_keepalive_count=self.configs.TCP_KEEPALIVE_COUNT,  # ty: ignore[unknown-argument]
            )

            # Create boto3 S3 client
            session = boto3.Session(profile_name=self.configs.PROFILE_NAME)
            self._client = session.client(
                "s3",
                endpoint_url=endpoint_url,
                aws_access_key_id=self.configs.ACCESS_KEY.get_secret_value() if self.configs.ACCESS_KEY else None,
                aws_secret_access_key=self.configs.SECRET_KEY.get_secret_value() if self.configs.SECRET_KEY else None,
                aws_session_token=self.configs.SESSION_TOKEN.get_secret_value() if self.configs.SESSION_TOKEN else None,
                region_name=self.configs.REGION,
                config=boto_config,
                verify=self._ssl_verify(self.configs),
            )
        except InvalidArgumentError:
            # Pass through our custom errors
            raise
        except ClientError as e:
            error_code = e.response.get("Error", {}).get("Code", "")
            if "configuration" in error_code.lower():
                raise ConfigurationError(operation="s3") from e
            else:
                raise InternalError(additional_data={"component": "S3"}) from e
        except (
            ConnectTimeoutError,
            ReadTimeoutError,
            BotocoreConnectionError,
            EndpointConnectionError,
            ConnectionClosedError,
            ConnectionError,
        ) as e:
            self._handle_connection_exception(e, "init")
        except (BotoCoreError, OSError, ValueError, TypeError) as e:
            raise InternalError(additional_data={"component": "S3"}) from e

    @staticmethod
    def _client_cert(configs: MinioConfig) -> str | tuple[str, str] | None:
        """Resolve the botocore ``client_cert`` argument.

        Args:
            configs (MinioConfig): MinIO configuration.

        Returns:
            str | tuple[str, str] | None: The certificate path, a (certificate, key) pair, or None when unset.
        """
        if not configs.CLIENT_CERT:
            return None
        if configs.CLIENT_KEY:
            return (configs.CLIENT_CERT, configs.CLIENT_KEY)
        return configs.CLIENT_CERT

    @staticmethod
    def _resolve_endpoint(configs: MinioConfig, endpoint: str) -> tuple[bool, str]:
        """Resolve TLS usage and the scheme-less endpoint, warning about insecure settings.

        An explicit http/https scheme in ENDPOINT wins over SECURE/USE_SSL (USE_SSL overrides SECURE).
        """
        use_ssl = configs.USE_SSL if configs.USE_SSL is not None else configs.SECURE
        if "://" in endpoint:
            parsed_endpoint = urllib.parse.urlsplit(endpoint)
            if parsed_endpoint.scheme not in ("http", "https") or not parsed_endpoint.netloc:
                _raise_invalid_argument("endpoint")
            use_ssl = parsed_endpoint.scheme == "https"
            endpoint = parsed_endpoint.netloc + parsed_endpoint.path.rstrip("/")

        hostname = urllib.parse.urlsplit(f"//{endpoint}").hostname or ""
        if not use_ssl and hostname not in ("localhost", "127.0.0.1", "::1"):
            logger.warning("MinIO endpoint %s is not using TLS; credentials are sent in clear text", hostname)
        if not configs.VERIFY_SSL:
            logger.warning("MinIO VERIFY_SSL is disabled; server certificates are not verified")
        return use_ssl, endpoint

    @staticmethod
    def _read_stream_body(response: Mapping[str, object], max_bytes: int | None) -> bytes:
        """Read and close a streaming response body, enforcing an optional size limit."""
        body = cast("BinaryIO", response["Body"])
        with contextlib.closing(body) as stream:
            if max_bytes is None:
                return stream.read()
            content_length = response.get("ContentLength")
            if isinstance(content_length, int) and content_length > max_bytes:
                raise ResourceExhaustedError(
                    resource_type="object",
                    additional_data={"max_bytes": max_bytes},
                )
            content: bytes = stream.read(max_bytes + 1)
            if len(content) > max_bytes:
                raise ResourceExhaustedError(
                    resource_type="object",
                    additional_data={"max_bytes": max_bytes},
                )
            return content

    @staticmethod
    def _ssl_verify(configs: MinioConfig) -> bool | str:
        """Resolve the boto3 ``verify`` argument.

        A CA bundle path replaces the default trust store; ``VERIFY_SSL=False`` still disables verification.

        Args:
            configs (MinioConfig): MinIO configuration.

        Returns:
            bool | str: The CA bundle path, or whether to verify SSL certificates.
        """
        if configs.VERIFY_SSL and configs.CA_BUNDLE:
            return configs.CA_BUNDLE
        return configs.VERIFY_SSL

    def clear_all_caches(self) -> None:
        """Clear all cached values."""
        for attr_name in dir(self):
            attr = getattr(self, attr_name)
            if hasattr(attr, "clear_cache"):
                attr.clear_cache()

    def _clear_cache_of(self, *method_names: str) -> None:
        """Clear the per-instance caches of the named cached methods."""
        for method_name in method_names:
            getattr(self, method_name).clear_cache()

    def _clear_object_caches(self) -> None:
        """Clear every cache whose result depends on object content, metadata or versions."""
        self._clear_cache_of("list_objects", "object_exists", "stat_object", "list_object_versions")

    def _clear_bucket_config_caches(self) -> None:
        """Clear every cache whose result depends on bucket policy or versioning."""
        self._clear_cache_of("get_bucket_policy", "get_bucket_versioning", "list_object_versions")

    @override
    @ttl_cache(ttl_seconds=300, maxsize=100, per_instance=True)
    def bucket_exists(self, bucket_name: str) -> bool:
        """Check if a bucket exists.

        Args:
            bucket_name: Name of the bucket to check.

        Returns:
            bool: True if bucket exists, False otherwise.

        Raises:
            InvalidArgumentError: If bucket_name is empty.
            ServiceUnavailableError: If the S3 service is unavailable.
            StorageError: If there's a storage-related error.
        """
        try:
            if not bucket_name:
                _raise_invalid_argument("bucket_name")
            self._client.head_bucket(Bucket=bucket_name)
        except InvalidArgumentError:
            # Pass through our custom errors
            raise
        except ClientError as e:
            error_code = e.response.get("Error", {}).get("Code", "")
            if error_code in ("NoSuchBucket", "404"):
                return False
            self._handle_client_exception(e, "bucket_exists")
            raise
        except CONNECTION_EXCEPTIONS as e:
            self._handle_connection_exception(e, "bucket_exists")
            raise
        except (BotoCoreError, OSError, ValueError, TypeError) as e:
            self._handle_general_exception(e, "bucket_exists")
            raise
        else:
            return True

    @override
    def make_bucket(self, bucket_name: str) -> None:
        """Create a new bucket.

        Args:
            bucket_name: Name of the bucket to create.

        Raises:
            InvalidArgumentError: If bucket_name is empty.
            AlreadyExistsError: If the bucket already exists.
            PermissionDeniedError: If permission to create bucket is denied.
            ServiceUnavailableError: If the S3 service is unavailable.
            StorageError: If there's a storage-related error.
        """
        try:
            if not bucket_name:
                _raise_invalid_argument("bucket_name")

            # Handle region-specific bucket creation
            create_bucket_config = {}
            if self.configs.REGION and self.configs.REGION != "us-east-1":
                create_bucket_config = {"CreateBucketConfiguration": {"LocationConstraint": self.configs.REGION}}

            if create_bucket_config:
                self._client.create_bucket(Bucket=bucket_name, **create_bucket_config)
            else:
                self._client.create_bucket(Bucket=bucket_name)

            self.clear_all_caches()
        except InvalidArgumentError:
            # Pass through our custom errors
            raise
        except ClientError as e:
            self._handle_client_exception(e, "make_bucket")
        except CONNECTION_EXCEPTIONS as e:
            self._handle_connection_exception(e, "make_bucket")
        except (BotoCoreError, OSError, ValueError, TypeError) as e:
            self._handle_general_exception(e, "make_bucket")

    @override
    def remove_bucket(self, bucket_name: str) -> None:
        """Remove a bucket.

        Args:
            bucket_name: Name of the bucket to remove.

        Raises:
            InvalidArgumentError: If bucket_name is empty.
            NotFoundError: If the bucket does not exist.
            PermissionDeniedError: If permission to delete bucket is denied.
            ServiceUnavailableError: If the S3 service is unavailable.
            StorageError: If there's a storage-related error.
        """
        try:
            if not bucket_name:
                _raise_invalid_argument("bucket_name")
            self._client.delete_bucket(Bucket=bucket_name)
            self.clear_all_caches()
        except InvalidArgumentError:
            # Pass through our custom errors
            raise
        except ClientError as e:
            self._handle_client_exception(e, "remove_bucket")
        except CONNECTION_EXCEPTIONS as e:
            self._handle_connection_exception(e, "remove_bucket")
        except (BotoCoreError, OSError, ValueError, TypeError) as e:
            self._handle_general_exception(e, "remove_bucket")

    @override
    @ttl_cache(ttl_seconds=300, maxsize=1, per_instance=True, copy_results=True)
    def list_buckets(self) -> list[MinioBucketType]:
        """List all buckets.

        Returns:
            list: List of buckets and their creation dates.

        Raises:
            PermissionDeniedError: If permission to list buckets is denied.
            ServiceUnavailableError: If the S3 service is unavailable.
            StorageError: If there's a storage-related error.
        """
        try:
            response = self._client.list_buckets()
        except ClientError as e:
            self._handle_client_exception(e, "list_buckets")
            raise
        except CONNECTION_EXCEPTIONS as e:
            self._handle_connection_exception(e, "list_buckets")
            raise
        except (BotoCoreError, OSError, ValueError, TypeError) as e:
            self._handle_general_exception(e, "list_buckets")
            raise
        else:
            # Convert buckets to MinioBucketType format
            buckets = response.get("Buckets", [])
            bucket_list: list[MinioBucketType] = [
                {"name": b["Name"], "creation_date": b["CreationDate"]} for b in buckets
            ]
            return bucket_list

    @override
    def put_object(
        self,
        bucket_name: str,
        object_name: str,
        file_path: str,
        tags: dict[str, str] | None = None,
    ) -> None:
        """Upload a file to a bucket.

        Args:
            bucket_name: Destination bucket name.
            object_name: Object name in the bucket.
            file_path: Local file path to upload.
            tags: Optional key-value tags to attach to the object. Tags can be used
                with bucket lifecycle rules to implement per-object TTL expiration.

        Raises:
            InvalidArgumentError: If any required parameter is empty.
            NotFoundError: If the bucket does not exist.
            PermissionDeniedError: If permission to upload is denied.
            ResourceExhaustedError: If storage limits are exceeded.
            ServiceUnavailableError: If the S3 service is unavailable.
            StorageError: If there's a storage-related error.
        """
        try:
            if not bucket_name or not object_name or not file_path:
                _raise_invalid_argument(
                    (
                        "bucket_name, object_name or file_path"
                        if not all([bucket_name, object_name, file_path])
                        else ("bucket_name" if not bucket_name else "object_name" if not object_name else "file_path")
                    ),
                )
            extra_args: dict[str, Any] = {}
            if tags:
                extra_args["Tagging"] = urllib.parse.urlencode(tags)
            self._client.upload_file(file_path, bucket_name, object_name, ExtraArgs=extra_args or None)
            self._clear_object_caches()
        except InvalidArgumentError:
            # Pass through our custom errors
            raise
        except ClientError as e:
            self._handle_client_exception(e, "put_object")
        except CONNECTION_EXCEPTIONS as e:
            self._handle_connection_exception(e, "put_object")
        except (BotoCoreError, OSError, ValueError, TypeError) as e:
            self._handle_general_exception(e, "put_object")

    @override
    def get_object(self, bucket_name: str, object_name: str, file_path: str) -> None:
        """Download an object to a file.

        Args:
            bucket_name: Source bucket name.
            object_name: Object name in the bucket.
            file_path: Local file path to save the object.

        Raises:
            InvalidArgumentError: If any required parameter is empty.
            NotFoundError: If the bucket or object does not exist.
            PermissionDeniedError: If permission to download is denied.
            ServiceUnavailableError: If the S3 service is unavailable.
            StorageError: If there's a storage-related error.
        """
        try:
            if not bucket_name or not object_name or not file_path:
                _raise_invalid_argument(
                    (
                        "bucket_name, object_name or file_path"
                        if not all([bucket_name, object_name, file_path])
                        else ("bucket_name" if not bucket_name else "object_name" if not object_name else "file_path")
                    ),
                )
            self._client.download_file(bucket_name, object_name, file_path)
        except InvalidArgumentError:
            # Pass through our custom errors
            raise
        except ClientError as e:
            self._handle_client_exception(e, "get_object")
        except CONNECTION_EXCEPTIONS as e:
            self._handle_connection_exception(e, "get_object")
        except (BotoCoreError, OSError, ValueError, TypeError) as e:
            self._handle_general_exception(e, "get_object")

    @override
    def remove_object(self, bucket_name: str, object_name: str) -> None:
        """Remove an object from a bucket.

        Args:
            bucket_name: Bucket name.
            object_name: Object name to remove.

        Raises:
            InvalidArgumentError: If any required parameter is empty.
            NotFoundError: If the bucket or object does not exist.
            PermissionDeniedError: If permission to remove is denied.
            ServiceUnavailableError: If the S3 service is unavailable.
            StorageError: If there's a storage-related error.
        """
        try:
            if not bucket_name or not object_name:
                _raise_invalid_argument(
                    (
                        "bucket_name or object_name"
                        if not all([bucket_name, object_name])
                        else "bucket_name"
                        if not bucket_name
                        else "object_name"
                    ),
                )
            self._client.delete_object(Bucket=bucket_name, Key=object_name)
            self._clear_object_caches()
        except InvalidArgumentError:
            # Pass through our custom errors
            raise
        except ClientError as e:
            self._handle_client_exception(e, "remove_object")
        except CONNECTION_EXCEPTIONS as e:
            self._handle_connection_exception(e, "remove_object")
        except (BotoCoreError, OSError, ValueError, TypeError) as e:
            self._handle_general_exception(e, "remove_object")

    @override
    def remove_objects(self, bucket_name: str, object_names: list[str]) -> None:
        """Remove multiple objects from a bucket.

        Deletion runs in batches of at most 1000 keys. Per-key failures are collected
        and raised as StorageError with the failed keys.

        Args:
            bucket_name: Bucket name.
            object_names: Object keys to delete.

        Raises:
            InvalidArgumentError: If bucket_name is empty or object_names is empty.
            NotFoundError: If the bucket does not exist.
            PermissionDeniedError: If permission to remove objects is denied.
            StorageError: If there's a storage-related error.
        """
        try:
            if not bucket_name:
                _raise_invalid_argument("bucket_name")
            if not object_names:
                _raise_invalid_argument("object_names")

            failed_keys: list[str] = []
            for batch_start in range(0, len(object_names), DELETE_OBJECTS_BATCH_SIZE):
                batch = object_names[batch_start : batch_start + DELETE_OBJECTS_BATCH_SIZE]
                delete_payload = {
                    "Objects": [{"Key": name} for name in batch],
                    "Quiet": True,
                }
                response = self._client.delete_objects(Bucket=bucket_name, Delete=delete_payload)
                failed_keys.extend(
                    str(error["Key"]) for error in response.get("Errors", []) if error.get("Key") is not None
                )
            self._clear_object_caches()
            if failed_keys:
                raise StorageError(additional_data={"failed_keys": failed_keys})
        except InvalidArgumentError:
            raise
        except ClientError as e:
            self._handle_client_exception(e, "remove_objects")
        except CONNECTION_EXCEPTIONS as e:
            self._handle_connection_exception(e, "remove_objects")
        except (BotoCoreError, OSError, ValueError, TypeError) as e:
            self._handle_general_exception(e, "remove_objects")

    @override
    @ttl_cache(ttl_seconds=300, maxsize=100, per_instance=True)
    def object_exists(self, bucket_name: str, object_name: str) -> bool:
        """Check if an object exists in a bucket.

        Args:
            bucket_name: Bucket name.
            object_name: Object key to check.

        Returns:
            bool: True if the object exists, False otherwise.

        Raises:
            InvalidArgumentError: If any required parameter is empty.
            PermissionDeniedError: If permission to check the object is denied.
            StorageError: If there's a storage-related error.
        """
        try:
            if not bucket_name or not object_name:
                _raise_invalid_argument(
                    (
                        "bucket_name or object_name"
                        if not all([bucket_name, object_name])
                        else "bucket_name"
                        if not bucket_name
                        else "object_name"
                    ),
                )
            self._client.head_object(Bucket=bucket_name, Key=object_name)
        except InvalidArgumentError:
            raise
        except ClientError as e:
            error_code = e.response.get("Error", {}).get("Code", "")
            if error_code in ("NoSuchKey", "NoSuchObject", "404"):
                return False
            self._handle_client_exception(e, "object_exists")
            raise
        except CONNECTION_EXCEPTIONS as e:
            self._handle_connection_exception(e, "object_exists")
            raise
        except (BotoCoreError, OSError, ValueError, TypeError) as e:
            self._handle_general_exception(e, "object_exists")
            raise
        else:
            return True

    @override
    @ttl_cache(ttl_seconds=300, maxsize=100, per_instance=True, copy_results=True)
    def list_objects(
        self,
        bucket_name: str,
        prefix: str = "",
        *,
        recursive: bool = False,
    ) -> list[MinioObjectType]:
        """List objects in a bucket.

        Args:
            bucket_name: Bucket name.
            prefix: Optional prefix to filter objects.
            recursive: Whether to list objects recursively.

        Returns:
            list: List of objects with metadata. A non-recursive listing also includes one entry per "folder"
                directly below the prefix, with a trailing "/" in ``object_name``, ``size`` 0 and
                ``is_prefix`` True.

        Raises:
            InvalidArgumentError: If bucket_name is empty.
            NotFoundError: If the bucket does not exist.
            PermissionDeniedError: If permission to list objects is denied.
            ServiceUnavailableError: If the S3 service is unavailable.
            StorageError: If there's a storage-related error.
        """
        try:
            if not bucket_name:
                _raise_invalid_argument("bucket_name")

            # Build list_objects_v2 parameters
            params = {"Bucket": bucket_name}
            if prefix:
                params["Prefix"] = prefix
            if not recursive:
                params["Delimiter"] = "/"

            # Handle pagination
            object_list: list[MinioObjectType] = []
            paginator = self._client.get_paginator("list_objects_v2")
            for page in paginator.paginate(**params):
                object_list.extend(
                    {
                        "object_name": obj["Key"],
                        "size": obj["Size"],
                        "last_modified": obj["LastModified"],
                        "is_prefix": False,
                    }
                    for obj in page.get("Contents", [])
                )
                # A non-recursive listing uses a delimiter, so S3 groups keys below a "folder" into CommonPrefixes.
                object_list.extend(
                    {
                        "object_name": common_prefix["Prefix"],
                        "size": 0,
                        "last_modified": None,
                        "is_prefix": True,
                    }
                    for common_prefix in page.get("CommonPrefixes", [])
                )
        except InvalidArgumentError:
            # Pass through our custom errors
            raise
        except ClientError as e:
            self._handle_client_exception(e, "list_objects")
            raise
        except CONNECTION_EXCEPTIONS as e:
            self._handle_connection_exception(e, "list_objects")
            raise
        except (BotoCoreError, OSError, ValueError, TypeError) as e:
            self._handle_general_exception(e, "list_objects")
            raise
        else:
            return object_list

    @override
    @ttl_cache(ttl_seconds=300, maxsize=100, per_instance=True, copy_results=True)
    def stat_object(self, bucket_name: str, object_name: str) -> MinioObjectType:
        """Get object metadata.

        Args:
            bucket_name: Bucket name.
            object_name: Object name to get stats for.

        Returns:
            dict: Object metadata including name, size, last modified date, etc.

        Raises:
            InvalidArgumentError: If any required parameter is empty.
            NotFoundError: If the bucket or object does not exist.
            PermissionDeniedError: If permission to get stats is denied.
            ServiceUnavailableError: If the S3 service is unavailable.
            StorageError: If there's a storage-related error.
        """
        try:
            if not bucket_name or not object_name:
                _raise_invalid_argument(
                    (
                        "bucket_name or object_name"
                        if not all([bucket_name, object_name])
                        else "bucket_name"
                        if not bucket_name
                        else "object_name"
                    ),
                )
            response = self._client.head_object(Bucket=bucket_name, Key=object_name)
        except InvalidArgumentError:
            # Pass through our custom errors
            raise
        except ClientError as e:
            self._handle_client_exception(e, "stat_object")
            raise
        except CONNECTION_EXCEPTIONS as e:
            self._handle_connection_exception(e, "stat_object")
            raise
        except (BotoCoreError, OSError, ValueError, TypeError) as e:
            self._handle_general_exception(e, "stat_object")
            raise
        else:
            # Convert response to MinioObjectType format
            return {
                "object_name": object_name,
                "size": response.get("ContentLength", 0),
                "last_modified": response.get("LastModified"),
                "content_type": response.get("ContentType"),
                "etag": response.get("ETag", "").strip('"'),
            }

    @override
    def presigned_get_object(self, bucket_name: str, object_name: str, expires: int = 3600) -> str:
        """Generate a presigned URL for downloading an object.

        Args:
            bucket_name: Bucket name.
            object_name: Object name to generate URL for.
            expires: URL expiry time in seconds, between 1 and 604800.

        Returns:
            str: Presigned URL for downloading the object.

        Raises:
            InvalidArgumentError: If any required parameter is empty.
            NotFoundError: If the bucket or object does not exist.
            PermissionDeniedError: If permission to generate URL is denied.
            ServiceUnavailableError: If the S3 service is unavailable.
            StorageError: If there's a storage-related error.
        """
        try:
            if not bucket_name or not object_name:
                _raise_invalid_argument(
                    (
                        "bucket_name or object_name"
                        if not all([bucket_name, object_name])
                        else "bucket_name"
                        if not bucket_name
                        else "object_name"
                    ),
                )
            _validate_presigned_expires(expires)
            url = self._client.generate_presigned_url(
                "get_object",
                Params={"Bucket": bucket_name, "Key": object_name},
                ExpiresIn=expires,
            )
        except InvalidArgumentError:
            # Pass through our custom errors
            raise
        except ClientError as e:
            self._handle_client_exception(e, "presigned_get_object")
            raise
        except CONNECTION_EXCEPTIONS as e:
            self._handle_connection_exception(e, "presigned_get_object")
            raise
        except (BotoCoreError, OSError, ValueError, TypeError) as e:
            self._handle_general_exception(e, "presigned_get_object")
            raise
        else:
            typed_url: str = url
            return typed_url

    @override
    def presigned_put_object(self, bucket_name: str, object_name: str, expires: int = 3600) -> str:
        """Generate a presigned URL for uploading an object.

        Args:
            bucket_name: Bucket name.
            object_name: Object name to generate URL for.
            expires: URL expiry time in seconds, between 1 and 604800.

        Returns:
            str: Presigned URL for uploading the object.

        Raises:
            InvalidArgumentError: If a parameter is empty or expires is outside 1..604800.
            ServiceUnavailableError: If the S3 service is unavailable.
            StorageError: If there's a storage-related error.
        """
        try:
            if not bucket_name or not object_name:
                _raise_invalid_argument(
                    (
                        "bucket_name or object_name"
                        if not all([bucket_name, object_name])
                        else "bucket_name"
                        if not bucket_name
                        else "object_name"
                    ),
                )
            _validate_presigned_expires(expires)
            url = self._client.generate_presigned_url(
                "put_object",
                Params={"Bucket": bucket_name, "Key": object_name},
                ExpiresIn=expires,
            )
        except InvalidArgumentError:
            # Pass through our custom errors
            raise
        except ClientError as e:
            self._handle_client_exception(e, "presigned_put_object")
            raise
        except CONNECTION_EXCEPTIONS as e:
            self._handle_connection_exception(e, "presigned_put_object")
            raise
        except (BotoCoreError, OSError, ValueError, TypeError) as e:
            self._handle_general_exception(e, "presigned_put_object")
            raise
        else:
            typed_url: str = url
            return typed_url

    @override
    def set_bucket_policy(self, bucket_name: str, policy: str) -> None:
        """Set bucket policy.

        Args:
            bucket_name: Bucket name.
            policy: JSON policy string.

        Raises:
            InvalidArgumentError: If any required parameter is empty.
            NotFoundError: If the bucket does not exist.
            PermissionDeniedError: If permission to set policy is denied.
            ServiceUnavailableError: If the S3 service is unavailable.
            StorageError: If there's a storage-related error.
        """
        try:
            if not bucket_name or not policy:
                _raise_invalid_argument(
                    (
                        "bucket_name or policy"
                        if not all([bucket_name, policy])
                        else "bucket_name"
                        if not bucket_name
                        else "policy"
                    ),
                )
            self._client.put_bucket_policy(Bucket=bucket_name, Policy=policy)
            self._clear_bucket_config_caches()
        except InvalidArgumentError:
            # Pass through our custom errors
            raise
        except ClientError as e:
            self._handle_client_exception(e, "set_bucket_policy")
        except CONNECTION_EXCEPTIONS as e:
            self._handle_connection_exception(e, "set_bucket_policy")
        except (BotoCoreError, OSError, ValueError, TypeError) as e:
            self._handle_general_exception(e, "set_bucket_policy")

    @override
    @ttl_cache(ttl_seconds=300, maxsize=100, per_instance=True, copy_results=True)
    def get_bucket_policy(self, bucket_name: str) -> MinioPolicyType:
        """Get bucket policy.

        Args:
            bucket_name: Bucket name.

        Returns:
            dict: Bucket policy information.

        Raises:
            InvalidArgumentError: If bucket_name is empty.
            NotFoundError: If the bucket does not exist.
            PermissionDeniedError: If permission to get policy is denied.
            ServiceUnavailableError: If the S3 service is unavailable.
            StorageError: If there's a storage-related error.
        """
        try:
            if not bucket_name:
                _raise_invalid_argument("bucket_name")
            response = self._client.get_bucket_policy(Bucket=bucket_name)
            policy = response.get("Policy", "{}")
        except InvalidArgumentError:
            # Pass through our custom errors
            raise
        except ClientError as e:
            self._handle_client_exception(e, "get_bucket_policy")
            raise
        except CONNECTION_EXCEPTIONS as e:
            self._handle_connection_exception(e, "get_bucket_policy")
            raise
        except (BotoCoreError, OSError, ValueError, TypeError) as e:
            self._handle_general_exception(e, "get_bucket_policy")
            raise
        else:
            # Convert policy to MinioPolicyType format
            policy_dict: MinioPolicyType = {"policy": policy}
            return policy_dict

    @override
    def copy_object(
        self,
        src_bucket_name: str,
        src_object_name: str,
        dest_bucket_name: str,
        dest_object_name: str,
    ) -> None:
        """Copy an object within or between buckets.

        Args:
            src_bucket_name: Source bucket name.
            src_object_name: Source object name.
            dest_bucket_name: Destination bucket name.
            dest_object_name: Destination object name.

        Raises:
            InvalidArgumentError: If any required parameter is empty.
            NotFoundError: If the source bucket or object does not exist.
            PermissionDeniedError: If permission to copy is denied.
            ServiceUnavailableError: If the S3 service is unavailable.
            StorageError: If there's a storage-related error.
        """
        try:
            if not src_bucket_name or not src_object_name or not dest_bucket_name or not dest_object_name:
                _raise_invalid_argument(
                    (
                        "src_bucket_name, src_object_name, dest_bucket_name or dest_object_name"
                        if not all(
                            [
                                src_bucket_name,
                                src_object_name,
                                dest_bucket_name,
                                dest_object_name,
                            ],
                        )
                        else (
                            "src_bucket_name"
                            if not src_bucket_name
                            else (
                                "src_object_name"
                                if not src_object_name
                                else ("dest_bucket_name" if not dest_bucket_name else "dest_object_name")
                            )
                        )
                    ),
                )
            # The dict form keeps the key literal (a string form parses "?versionId=" out of it) and
            # client.copy switches to managed multipart copy for objects above 5 GB.
            self._client.copy(
                CopySource={"Bucket": src_bucket_name, "Key": src_object_name},
                Bucket=dest_bucket_name,
                Key=dest_object_name,
            )
            self._clear_object_caches()
        except InvalidArgumentError:
            # Pass through our custom errors
            raise
        except ClientError as e:
            self._handle_client_exception(e, "copy_object")
        except CONNECTION_EXCEPTIONS as e:
            self._handle_connection_exception(e, "copy_object")
        except (BotoCoreError, OSError, ValueError, TypeError) as e:
            self._handle_general_exception(e, "copy_object")

    @override
    def put_object_stream(
        self,
        bucket_name: str,
        object_name: str,
        data: bytes | BinaryIO,
        length: int = -1,
        content_type: str = "application/octet-stream",
        tags: dict[str, str] | None = None,
    ) -> None:
        """Upload data from a bytes buffer or binary stream to a bucket.

        Unlike put_object which requires a local file path, this method accepts
        in-memory bytes or any binary stream, avoiding the need for a temporary file.

        Args:
            bucket_name: Destination bucket name.
            object_name: Object name in the bucket.
            data: Content to upload as raw bytes or a binary stream (BinaryIO).
            length: Content length in bytes. If -1, computed automatically for bytes;
                for streams, providing the exact length avoids buffering overhead.
            content_type: MIME type of the content. Defaults to "application/octet-stream".
            tags: Optional key-value tags to attach to the object. Tags can be used
                with bucket lifecycle rules to implement per-object TTL expiration.

        Raises:
            InvalidArgumentError: If bucket_name, object_name, or data is invalid.
            NotFoundError: If the bucket does not exist.
            PermissionDeniedError: If permission to upload is denied.
            ResourceExhaustedError: If storage limits are exceeded.
            ServiceUnavailableError: If the S3 service is unavailable.
            StorageError: If there's a storage-related error.
        """
        try:
            if not bucket_name or not object_name:
                _raise_invalid_argument(
                    (
                        "bucket_name or object_name"
                        if not all([bucket_name, object_name])
                        else "bucket_name"
                        if not bucket_name
                        else "object_name"
                    ),
                )

            kwargs: dict[str, Any] = {
                "Bucket": bucket_name,
                "Key": object_name,
                "Body": data,
                "ContentType": content_type,
            }

            if isinstance(data, bytes):
                kwargs["ContentLength"] = len(data) if length < 0 else length
            elif length >= 0:
                kwargs["ContentLength"] = length

            if tags:
                kwargs["Tagging"] = urllib.parse.urlencode(tags)

            self._client.put_object(**kwargs)
            self._clear_object_caches()
        except InvalidArgumentError:
            raise
        except ClientError as e:
            self._handle_client_exception(e, "put_object_stream")
        except CONNECTION_EXCEPTIONS as e:
            self._handle_connection_exception(e, "put_object_stream")
        except (BotoCoreError, OSError, ValueError, TypeError) as e:
            self._handle_general_exception(e, "put_object_stream")

    @override
    def get_object_stream(
        self,
        bucket_name: str,
        object_name: str,
        max_bytes: int | None = None,
    ) -> bytes:
        """Download an object and return its content as bytes.

        Unlike get_object which requires a local file path, this method returns
        the object content directly in memory, avoiding a temporary file.

        Args:
            bucket_name: Source bucket name.
            object_name: Object name in the bucket.
            max_bytes: Maximum number of bytes to read. None means no limit.

        Returns:
            bytes: The full content of the object.

        Raises:
            InvalidArgumentError: If any required parameter is invalid.
            NotFoundError: If the bucket or object does not exist.
            PermissionDeniedError: If permission to download is denied.
            ResourceExhaustedError: If the object is larger than max_bytes.
            ServiceUnavailableError: If the S3 service is unavailable.
            StorageError: If there's a storage-related error.
        """
        content: bytes = b""
        try:
            if not bucket_name or not object_name:
                _raise_invalid_argument(
                    (
                        "bucket_name or object_name"
                        if not all([bucket_name, object_name])
                        else "bucket_name"
                        if not bucket_name
                        else "object_name"
                    ),
                )
            if max_bytes is not None and max_bytes <= 0:
                _raise_invalid_argument("max_bytes")

            response = self._client.get_object(Bucket=bucket_name, Key=object_name)
            content = self._read_stream_body(response, max_bytes)
        except InvalidArgumentError:
            raise
        except ClientError as e:
            self._handle_client_exception(e, "get_object_stream")
            raise
        except CONNECTION_EXCEPTIONS as e:
            self._handle_connection_exception(e, "get_object_stream")
            raise
        except (BotoCoreError, OSError, ValueError, TypeError) as e:
            self._handle_general_exception(e, "get_object_stream")
            raise
        else:
            return content

    @override
    def set_object_tags(self, bucket_name: str, object_name: str, tags: dict[str, str]) -> None:
        """Set tags on an existing object, replacing any existing tags.

        Tags are key-value pairs that can be used with bucket lifecycle rules to
        implement TTL-based expiration. For example, tag an object with
        ``{"ttl-days": "7"}`` and create a matching lifecycle rule to auto-delete
        it after 7 days.

        Args:
            bucket_name: Bucket containing the object.
            object_name: Object name to tag.
            tags: Key-value mapping of tag names to values.

        Raises:
            InvalidArgumentError: If any required parameter is empty.
            NotFoundError: If the bucket or object does not exist.
            PermissionDeniedError: If permission to set tags is denied.
            StorageError: If there's a storage-related error.
        """
        try:
            if not bucket_name or not object_name:
                _raise_invalid_argument(
                    (
                        "bucket_name or object_name"
                        if not all([bucket_name, object_name])
                        else "bucket_name"
                        if not bucket_name
                        else "object_name"
                    ),
                )
            tag_set = [{"Key": k, "Value": v} for k, v in tags.items()]
            self._client.put_object_tagging(
                Bucket=bucket_name,
                Key=object_name,
                Tagging={"TagSet": tag_set},
            )
            self._clear_object_caches()
        except InvalidArgumentError:
            raise
        except ClientError as e:
            self._handle_client_exception(e, "set_object_tags")
        except CONNECTION_EXCEPTIONS as e:
            self._handle_connection_exception(e, "set_object_tags")
        except (BotoCoreError, OSError, ValueError, TypeError) as e:
            self._handle_general_exception(e, "set_object_tags")

    @override
    def remove_object_tags(self, bucket_name: str, object_name: str) -> None:
        """Remove all tags from an object.

        Args:
            bucket_name: Bucket containing the object.
            object_name: Object name whose tags to remove.

        Raises:
            InvalidArgumentError: If any required parameter is empty.
            NotFoundError: If the bucket or object does not exist.
            PermissionDeniedError: If permission to remove tags is denied.
            StorageError: If there's a storage-related error.
        """
        try:
            if not bucket_name or not object_name:
                _raise_invalid_argument(
                    (
                        "bucket_name or object_name"
                        if not all([bucket_name, object_name])
                        else "bucket_name"
                        if not bucket_name
                        else "object_name"
                    ),
                )
            self._client.delete_object_tagging(Bucket=bucket_name, Key=object_name)
            self._clear_object_caches()
        except InvalidArgumentError:
            raise
        except ClientError as e:
            self._handle_client_exception(e, "remove_object_tags")
        except CONNECTION_EXCEPTIONS as e:
            self._handle_connection_exception(e, "remove_object_tags")
        except (BotoCoreError, OSError, ValueError, TypeError) as e:
            self._handle_general_exception(e, "remove_object_tags")

    @override
    def get_object_tags(self, bucket_name: str, object_name: str) -> dict[str, str]:
        """Return the tags attached to an object.

        Args:
            bucket_name: Bucket containing the object.
            object_name: Object name whose tags to retrieve.

        Returns:
            dict[str, str]: Mapping of tag key to tag value. Empty dict if no tags.

        Raises:
            InvalidArgumentError: If any required parameter is empty.
            NotFoundError: If the bucket or object does not exist.
            PermissionDeniedError: If permission to get tags is denied.
            StorageError: If there's a storage-related error.
        """
        try:
            if not bucket_name or not object_name:
                _raise_invalid_argument(
                    (
                        "bucket_name or object_name"
                        if not all([bucket_name, object_name])
                        else "bucket_name"
                        if not bucket_name
                        else "object_name"
                    ),
                )
            response = self._client.get_object_tagging(Bucket=bucket_name, Key=object_name)
        except InvalidArgumentError:
            raise
        except ClientError as e:
            self._handle_client_exception(e, "get_object_tags")
            raise
        except CONNECTION_EXCEPTIONS as e:
            self._handle_connection_exception(e, "get_object_tags")
            raise
        except (BotoCoreError, OSError, ValueError, TypeError) as e:
            self._handle_general_exception(e, "get_object_tags")
            raise
        else:
            return {tag["Key"]: tag["Value"] for tag in response.get("TagSet", [])}

    @override
    def set_bucket_lifecycle(self, bucket_name: str, rules: list[MinioLifecycleRuleType]) -> None:
        """Set the lifecycle configuration for a bucket.

        Lifecycle rules control automatic expiration (TTL) of objects. Each rule is a
        dict that maps to the S3 ``LifecycleRule`` structure. A minimal expiration rule::

            {
                "ID": "expire-after-7-days",
                "Status": "Enabled",
                "Filter": {"Prefix": "uploads/"},
                "Expiration": {"Days": 7},
            }

        To expire only objects with a specific tag::

            {
                "ID": "expire-tagged-7days",
                "Status": "Enabled",
                "Filter": {"Tag": {"Key": "ttl-days", "Value": "7"}},
                "Expiration": {"Days": 7},
            }

        Args:
            bucket_name: Target bucket name.
            rules: List of lifecycle rule dicts (S3 ``LifecycleRule`` format).

        Raises:
            InvalidArgumentError: If bucket_name is empty or rules is empty.
            NotFoundError: If the bucket does not exist.
            PermissionDeniedError: If permission to set lifecycle is denied.
            StorageError: If there's a storage-related error.
        """
        try:
            if not bucket_name:
                _raise_invalid_argument("bucket_name")
            if not rules:
                _raise_invalid_argument("rules")
            self._client.put_bucket_lifecycle_configuration(
                Bucket=bucket_name,
                LifecycleConfiguration={"Rules": rules},
            )
        except InvalidArgumentError:
            raise
        except ClientError as e:
            self._handle_client_exception(e, "set_bucket_lifecycle")
        except CONNECTION_EXCEPTIONS as e:
            self._handle_connection_exception(e, "set_bucket_lifecycle")
        except (BotoCoreError, OSError, ValueError, TypeError) as e:
            self._handle_general_exception(e, "set_bucket_lifecycle")

    @override
    def get_bucket_lifecycle(self, bucket_name: str) -> list[MinioLifecycleRuleType]:
        """Return the lifecycle rules configured for a bucket.

        Args:
            bucket_name: Bucket name.

        Returns:
            list[MinioLifecycleRuleType]: List of lifecycle rule dicts, or an empty
                list if no lifecycle configuration is set.

        Raises:
            InvalidArgumentError: If bucket_name is empty.
            NotFoundError: If the bucket does not exist.
            PermissionDeniedError: If permission to get lifecycle is denied.
            StorageError: If there's a storage-related error.
        """
        try:
            if not bucket_name:
                _raise_invalid_argument("bucket_name")
            response = self._client.get_bucket_lifecycle_configuration(Bucket=bucket_name)
        except InvalidArgumentError:
            raise
        except ClientError as e:
            if e.response.get("Error", {}).get("Code", "") == "NoSuchLifecycleConfiguration":
                return []
            self._handle_client_exception(e, "get_bucket_lifecycle")
            raise
        except CONNECTION_EXCEPTIONS as e:
            self._handle_connection_exception(e, "get_bucket_lifecycle")
            raise
        except (BotoCoreError, OSError, ValueError, TypeError) as e:
            self._handle_general_exception(e, "get_bucket_lifecycle")
            raise
        else:
            rules: list[MinioLifecycleRuleType] = response.get("Rules", [])
            return rules

    @override
    def delete_bucket_lifecycle(self, bucket_name: str) -> None:
        """Delete the lifecycle configuration from a bucket.

        After this call the bucket has no lifecycle rules and objects will not be
        automatically expired.

        Args:
            bucket_name: Bucket name.

        Raises:
            InvalidArgumentError: If bucket_name is empty.
            NotFoundError: If the bucket does not exist.
            PermissionDeniedError: If permission to delete lifecycle is denied.
            StorageError: If there's a storage-related error.
        """
        try:
            if not bucket_name:
                _raise_invalid_argument("bucket_name")
            self._client.delete_bucket_lifecycle(Bucket=bucket_name)
        except InvalidArgumentError:
            raise
        except ClientError as e:
            self._handle_client_exception(e, "delete_bucket_lifecycle")
        except CONNECTION_EXCEPTIONS as e:
            self._handle_connection_exception(e, "delete_bucket_lifecycle")
        except (BotoCoreError, OSError, ValueError, TypeError) as e:
            self._handle_general_exception(e, "delete_bucket_lifecycle")

    @override
    def set_bucket_versioning(self, bucket_name: str, *, enabled: bool) -> None:
        """Enable or suspend versioning on a bucket.

        Args:
            bucket_name: Bucket name.
            enabled: If True, enable versioning; if False, suspend it.

        Raises:
            InvalidArgumentError: If bucket_name is empty.
            NotFoundError: If the bucket does not exist.
            PermissionDeniedError: If permission to set versioning is denied.
            StorageError: If there's a storage-related error.
        """
        try:
            if not bucket_name:
                _raise_invalid_argument("bucket_name")
            status = "Enabled" if enabled else "Suspended"
            self._client.put_bucket_versioning(
                Bucket=bucket_name,
                VersioningConfiguration={"Status": status},
            )
            self._clear_bucket_config_caches()
        except InvalidArgumentError:
            raise
        except ClientError as e:
            self._handle_client_exception(e, "set_bucket_versioning")
        except CONNECTION_EXCEPTIONS as e:
            self._handle_connection_exception(e, "set_bucket_versioning")
        except (BotoCoreError, OSError, ValueError, TypeError) as e:
            self._handle_general_exception(e, "set_bucket_versioning")

    @override
    @ttl_cache(ttl_seconds=300, maxsize=100, per_instance=True)
    def get_bucket_versioning(self, bucket_name: str) -> str:
        """Return the versioning status of a bucket.

        Args:
            bucket_name: Bucket name.

        Returns:
            str: Versioning status — ``Enabled``, ``Suspended``, or empty string if never configured.

        Raises:
            InvalidArgumentError: If bucket_name is empty.
            NotFoundError: If the bucket does not exist.
            PermissionDeniedError: If permission to get versioning is denied.
            StorageError: If there's a storage-related error.
        """
        try:
            if not bucket_name:
                _raise_invalid_argument("bucket_name")
            response = self._client.get_bucket_versioning(Bucket=bucket_name)
        except InvalidArgumentError:
            raise
        except ClientError as e:
            self._handle_client_exception(e, "get_bucket_versioning")
            raise
        except CONNECTION_EXCEPTIONS as e:
            self._handle_connection_exception(e, "get_bucket_versioning")
            raise
        except (BotoCoreError, OSError, ValueError, TypeError) as e:
            self._handle_general_exception(e, "get_bucket_versioning")
            raise
        else:
            status: str = response.get("Status", "")
            return status

    @override
    @ttl_cache(ttl_seconds=300, maxsize=100, per_instance=True, copy_results=True)
    def list_object_versions(
        self,
        bucket_name: str,
        prefix: str = "",
    ) -> list[MinioObjectVersionType]:
        """List all versions and delete markers for objects in a bucket.

        Args:
            bucket_name: Bucket name.
            prefix: Optional prefix to filter objects by.

        Returns:
            list[MinioObjectVersionType]: Version entries with keys, version IDs, and metadata.

        Raises:
            InvalidArgumentError: If bucket_name is empty.
            NotFoundError: If the bucket does not exist.
            PermissionDeniedError: If permission to list versions is denied.
            StorageError: If there's a storage-related error.
        """
        try:
            if not bucket_name:
                _raise_invalid_argument("bucket_name")

            params: dict[str, str] = {"Bucket": bucket_name}
            if prefix:
                params["Prefix"] = prefix

            version_list: list[MinioObjectVersionType] = []
            paginator = self._client.get_paginator("list_object_versions")
            for page in paginator.paginate(**params):
                version_list.extend(
                    {
                        "object_name": version["Key"],
                        "version_id": version["VersionId"],
                        "is_latest": version.get("IsLatest", False),
                        "is_delete_marker": False,
                        "size": version.get("Size", 0),
                        "last_modified": version.get("LastModified"),
                    }
                    for version in page.get("Versions", [])
                )
                version_list.extend(
                    {
                        "object_name": marker["Key"],
                        "version_id": marker["VersionId"],
                        "is_latest": marker.get("IsLatest", False),
                        "is_delete_marker": True,
                        "size": 0,
                        "last_modified": marker.get("LastModified"),
                    }
                    for marker in page.get("DeleteMarkers", [])
                )
        except InvalidArgumentError:
            raise
        except ClientError as e:
            self._handle_client_exception(e, "list_object_versions")
            raise
        except CONNECTION_EXCEPTIONS as e:
            self._handle_connection_exception(e, "list_object_versions")
            raise
        except (BotoCoreError, OSError, ValueError, TypeError) as e:
            self._handle_general_exception(e, "list_object_versions")
            raise
        else:
            return version_list

    @override
    def remove_object_version(self, bucket_name: str, object_name: str, version_id: str) -> None:
        """Permanently delete a specific object version.

        Args:
            bucket_name: Bucket name.
            object_name: Object key.
            version_id: Version ID to delete permanently.

        Raises:
            InvalidArgumentError: If any required parameter is empty.
            NotFoundError: If the bucket, object, or version does not exist.
            PermissionDeniedError: If permission to delete the version is denied.
            StorageError: If there's a storage-related error.
        """
        try:
            if not bucket_name or not object_name or not version_id:
                _raise_invalid_argument(
                    (
                        "bucket_name, object_name or version_id"
                        if not all([bucket_name, object_name, version_id])
                        else ("bucket_name" if not bucket_name else "object_name" if not object_name else "version_id")
                    ),
                )
            self._client.delete_object(Bucket=bucket_name, Key=object_name, VersionId=version_id)
            self._clear_object_caches()
        except InvalidArgumentError:
            raise
        except ClientError as e:
            self._handle_client_exception(e, "remove_object_version")
        except CONNECTION_EXCEPTIONS as e:
            self._handle_connection_exception(e, "remove_object_version")
        except (BotoCoreError, OSError, ValueError, TypeError) as e:
            self._handle_general_exception(e, "remove_object_version")
