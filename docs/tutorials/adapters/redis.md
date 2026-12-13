---
title: Redis Adapter Tutorial
description: Practical examples for using the ArchiPy Redis adapter, including caching, pub/sub, RediSearch, and vector search.
---

# Redis Adapter Tutorial

Write a temporary key, check its value and expiry, then delete it. Run the sync or async example
against a development Redis server. The [search examples](#redisearch) also require Redis Search.

## Installation

```bash
uv add "archipy[redis]"
```

This installs the Python client and ArchiPy adapter. If you need a local server, start one with
Docker in a second terminal. Stop it with Ctrl+C when finished.

```bash
docker run --rm -p 127.0.0.1:6379:6379 redis:8-alpine
```

## Configuration

The examples use the defaults for a standalone Redis server at `localhost:6379`.
Skip to [Basic Usage](#basic-usage) if you started the local container.

### Environment Variables

For a different server, put the connection settings in a local `.env` file or export them before
starting Python. Supply `REDIS__PASSWORD` through your environment or a secret store if required.

```bash
REDIS__MASTER_HOST=localhost
REDIS__PORT=6379
REDIS__DATABASE=0
REDIS__MAX_CONNECTIONS=50
```

### Direct Configuration

To configure just one client, pass `redis_config` to its constructor.

```python
from archipy.adapters.redis.adapters import RedisAdapter
from archipy.configs.config_template import RedisConfig

config = RedisConfig(
    MASTER_HOST="localhost",
    PORT=6379,
    PASSWORD=None,
    DATABASE=0,
)
with RedisAdapter(redis_config=config) as redis:
    redis.ping()
```

### TLS and ACL users

Managed Redis often requires TLS and an ACL user. The settings apply to standalone, cluster and sentinel modes.

```bash
REDIS__USERNAME=app-user
REDIS__TLS__IS_ENABLED=true
REDIS__TLS__CA_CERTS=/certs/ca.pem
REDIS__TLS__CERTFILE=/certs/client.pem   # mTLS only, requires TLS.KEYFILE
REDIS__TLS__KEYFILE=/certs/client.key
REDIS__TLS__CHECK_HOSTNAME=true
```

`TLS.CERTFILE` and `TLS.KEYFILE` must be set together. `TLS.CA_CERTS` and `TLS.CERTFILE` require `TLS.IS_ENABLED=true`.
In sentinel mode the TLS settings also apply to the sentinel nodes.

In sentinel mode `DATABASE` and `HEALTH_CHECK_INTERVAL` also apply to the master and replica connections. Earlier
versions ignored them, so a sentinel setup with a non-zero `DATABASE` now selects that database instead of database 0.

### Retries, keepalive and client name

All settings are optional; unset ones keep the redis-py defaults. They apply to standalone, cluster and sentinel modes.

```bash
REDIS__RETRY__ATTEMPTS=3          # retries per command with exponential backoff
REDIS__RETRY__BACKOFF_BASE=0.008  # base delay in seconds
REDIS__RETRY__BACKOFF_CAP=0.512   # maximum delay in seconds
REDIS__RETRY__ON_TIMEOUT=true     # also retry on socket timeouts
REDIS__SOCKET_KEEPALIVE=true     # detect dead peers behind NAT
REDIS__CLIENT_NAME=my-service    # shown in CLIENT LIST
REDIS__SENTINEL__USERNAME=sentinel-user  # sentinel ACL user, used with SENTINEL.PASSWORD
```

`RETRY.ON_TIMEOUT` adds `TimeoutError` to the retried errors. The backoff settings take effect once `RETRY.ATTEMPTS` is set.

`PASSWORD` and `SENTINEL.PASSWORD` are hidden from the config `repr`. A warning is logged when a password is set without
`TLS.IS_ENABLED` or when `TLS.CHECK_HOSTNAME` is disabled. `SENTINEL.NODES` entries must be `host:port` and `CLUSTER.NODES` ports
must be numeric; malformed entries raise `ConfigurationError`.

### Protocol negotiation, Unix sockets, and cluster refresh

Set `RedisConfig(PROTOCOL=None)` to negotiate RESP3 and allow redis-py to fall back to RESP2 when a
server rejects `HELLO`. The default is explicit RESP3.

Use `REDIS__UNIX_SOCKET_PATH` for a standalone Unix socket connection. Set
`REDIS__RETRY__FAIL_FAST_MISSING_SOCKET=true` to skip backoff for a missing socket.
Set `REDIS__CLUSTER__TOPOLOGY_REFRESH_MIN_INTERVAL` in seconds to control the minimum time between
error-triggered cluster topology refreshes. The redis-py default applies when the option is unset.

## Basic Usage

Save the example for your client using the filename in its first line. Each run uses a unique key with a 60-second expiry.
The context manager closes the client even if an operation fails.

=== "Sync"

    ```python
    # redis_demo.py
    import logging
    from uuid import uuid4

    from archipy.adapters.redis.adapters import RedisAdapter
    from archipy.configs.base_config import BaseConfig

    logging.basicConfig(level=logging.INFO, format="%(message)s")
    logger = logging.getLogger(__name__)
    BaseConfig.set_global(BaseConfig())

    key = f"tutorial:{uuid4().hex}"
    with RedisAdapter() as redis:
        redis.set(key, "ready", ex=60)
        logger.info("Value %s", redis.get(key))
        logger.info("TTL %s", redis.ttl(key))
        redis.delete(key)
        logger.info("After deletion %s", redis.get(key))
    ```

=== "Async"

    ```python
    # async_redis_demo.py
    import asyncio
    import logging
    from uuid import uuid4

    from archipy.adapters.redis.adapters import AsyncRedisAdapter
    from archipy.configs.base_config import BaseConfig

    logging.basicConfig(level=logging.INFO, format="%(message)s")
    logger = logging.getLogger(__name__)


    async def main() -> None:
        """Check a short-lived Redis key and remove it."""
        BaseConfig.set_global(BaseConfig())
        key = f"tutorial:{uuid4().hex}"
        async with AsyncRedisAdapter() as redis:
            await redis.set(key, "ready", ex=60)
            logger.info("Value %s", await redis.get(key))
            logger.info("TTL %s", await redis.ttl(key))
            await redis.delete(key)
            logger.info("After deletion %s", await redis.get(key))


    asyncio.run(main())
    ```

Run `uv run python redis_demo.py` for the sync client or `uv run python async_redis_demo.py`
for the async client.

Expect a positive TTL of at most 60 seconds. A missing key returns `None`.

```text
Value ready
TTL 60
After deletion None
```

If the connection fails, check `REDIS__MASTER_HOST` and `REDIS__PORT` from the process running the script.
A containerized application needs the Redis service address on its own network.
Later snippets assume you have already called `BaseConfig.set_global(BaseConfig())`.

### Closing the adapter

Outside a context manager, call `close()` or `await close()` to release the write, read-only and
RediSearch clients and their connection pools.

Sentinel adapters close their data clients and Sentinel discovery pools when the adapter closes. Async standalone
and cluster clients use redis-py’s automatic RESP3 maintenance notifications on supported deployments.
The Redis Open Source test image lacks this server capability. See [Redis smart client handoffs](https://redis.io/docs/latest/develop/clients/sch/).

### Async iteration

On the async adapter, `scan_iter()` and `sscan_iter()` can be iterated directly with `async for key in
redis.scan_iter(match="user:*")`. The older `async for key in await redis.scan_iter(...)` form still works.

## Caching Patterns

### Server-assisted client-side caching

The sync standalone and cluster adapters accept redis-py's `CacheConfig`. Use explicit RESP3 and
Redis 7.4 or newer. The tracking mode controls which reads Redis tracks, and a predicate can
further limit cache eligibility.

```python
from redis.cache import CacheConfig, TrackingMode

from archipy.adapters.redis.adapters import RedisAdapter

with RedisAdapter(
    cache_config=CacheConfig(
        tracking_mode=TrackingMode.OPTIN,
        cache_predicate=lambda command, keys: command == "GET" and keys[0].startswith("products:"),
    ),
) as redis:
    product = redis.get("products:42")
```

`TrackingMode.OPTOUT` also tracks eligible cached reads. `TrackingMode.PLAIN` is the default.
The sync adapter accepts a `MetadataResolver` to customize command eligibility and cluster
routing. The async cluster adapter accepts an `AsyncMetadataResolver` for routing.

### Function Result Caching

This example uses JSON-compatible arguments and results. A stable digest lets separate workers
look up the same arguments. Include the tenant or user ID in the arguments for scoped data.

```python
import hashlib
import json
import logging
import time
from collections.abc import Callable
from functools import wraps
from typing import Any, TypeVar, cast

from archipy.adapters.redis.adapters import RedisAdapter
from archipy.models.errors import CacheError

# Configure logging
logger = logging.getLogger(__name__)

T = TypeVar("T", bound=Callable[..., Any])

redis = RedisAdapter()


def cache_result(key_prefix: str, ttl: int = 300) -> Callable[[T], T]:
    """Decorator to cache function results in Redis.

    Args:
        key_prefix: Prefix for the Redis cache key.
        ttl: Time-to-live in seconds (default: 5 minutes).

    Returns:
        Decorated function with Redis caching.
    """

    def decorator(func: T) -> T:
        @wraps(func)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            payload = json.dumps([args, kwargs], sort_keys=True, separators=(",", ":"))
            digest = hashlib.sha256(payload.encode()).hexdigest()
            cache_key = f"{key_prefix}:{func.__module__}:{func.__qualname__}:{digest}"

            try:
                cached = redis.get(cache_key)
            except CacheError:
                logger.warning("Cache read failed")
                return func(*args, **kwargs)

            if cached is not None:
                return json.loads(cached)

            result = func(*args, **kwargs)
            try:
                redis.set(cache_key, json.dumps(result), ex=ttl)
            except CacheError:
                logger.warning("Cache write failed")
            return result

        return cast(T, wrapper)

    return decorator


@cache_result("api", ttl=60)
def expensive_api_call(item_id: int) -> dict[str, str | int]:
    """Simulate an expensive API call.

    Args:
        item_id: ID of the item to fetch.

    Returns:
        Item data dictionary.
    """
    logger.info("Executing expensive operation...")
    time.sleep(1)
    return {"id": item_id, "name": f"Item {item_id}", "data": "Some data"}


# First call executes the function
result1 = expensive_api_call(123)
logger.info(f"First call: {result1}")

# Second call returns the cached result
result2 = expensive_api_call(123)
logger.info(f"Second call (cached): {result2}")
```

## Advanced Redis Features

### List batches, set cardinality, and streams

These operations require Redis 8.10+. They are available on both adapters. Use the same hash tag
for keys in a multi-key list, set, or stream operation on Redis Cluster.

```python
redis_adapter.rpush("{tasks}:ready", "a", "b", "c")
redis_adapter.lmovem("{tasks}:ready", "{tasks}:running", count=2, ordering="BULK")
redis_adapter.blmovem("{tasks}:ready", "{tasks}:running", timeout_seconds=1)
redis_adapter.sunioncard(["{tasks}:pending", "{tasks}:active"], limit=100)
redis_adapter.sdiffcard(["{tasks}:pending", "{tasks}:active"])

redis_adapter.xread({"{events}:new": "0-0"}, max_count=100, max_size=65536)
redis_adapter.xreadgroup("workers", "worker-1", {"{events}:new": ">"}, max_count=100)
```

`MAXCOUNT` and `MAXSIZE` apply to the whole stream reply. `MAXSIZE` still permits one oversized entry.
Create the consumer group before calling `xreadgroup`. Stream reply shapes follow the configured RESP version.

The stream-limit and RediSearch integration scenarios run against real Redis.

### Member expiration, sorted set moves, and maintenance

Both adapters expose the redis-py 8.2 command families. The Redis server must support the
command you call. The ArchiPy container suite uses Redis 8.12.

| Capability | Adapter methods |
| --- | --- |
| Set-member expiration | `saddex`, `sexpire`, `spexpire`, `sexpireat`, `spexpireat`, `sttl`, `spttl`, `sexpiretime`, `spexpiretime`, `spersist` |
| Sorted-set moves | `zmove`, `bzmove`, `zmovemember` |
| Bitmap positions and key eviction flags | `bitrangeintarray`, `bless_get`, `bless_set`, `bless_clear`, `bless_scan` |
| Client list | `client_list_iter`, with optional type or client IDs |
| Count-Min Sketch counter widths | `cms_initbydim`, `cms_initbyprob` with `cell_size` in bytes |
| Server backup | `backup_start`, `backup_status`, `backup_list`, `backup_seal`, `backup_abort`, `backup_cleanup` |

Use a shared cluster hash tag for the source and destination of a sorted-set move. Set-member expiration
methods return one status per requested member. An async call to `client_list_iter` is awaited once and
returns an ordinary iterator.

Backups are managed per Redis node. Connect directly to the node you intend to back up. Start the
backup, check `backup_status` for the `incrementing` state, then seal and copy the files returned by
`backup_list` before cleanup.

### Experimental hash fieldsets

redis-py 8.1.0 exposes experimental `HIMPORT` fieldsets on Redis 8.10+. The upstream API can change.
Use the same adapter client to prepare the fieldset, write values in field order, and discard the fieldset.
Await these calls when using the async adapter.

```python
client = redis_adapter.client
client.himport_prepare("profile", ["name", "region"])
try:
    client.himport_set("profile:42", "profile", ["Avery", "west"])
finally:
    client.himport_discard("profile")
```

### Publish/Subscribe

For shard channels in Redis Cluster, call `spublish` on the adapter and `ssubscribe` on its Pub/Sub handle.

The `publish` and `pubsub` methods are available through the port interface:

```python
import logging
import threading
import time

from archipy.adapters.redis.adapters import RedisAdapter
from archipy.models.errors import CacheError

# Configure logging
logger = logging.getLogger(__name__)


def subscribe_thread() -> None:
    try:
        subscriber = RedisAdapter()
        pubsub = subscriber.pubsub()

        def message_handler(message: dict[str, str]) -> None:
            if message["type"] == "message":
                logger.info(f"Received message: {message['data']}")

        pubsub.subscribe(**{"channel:notifications": message_handler})
        pubsub.run_in_thread(sleep_time=0.5)
        time.sleep(10)
        pubsub.close()
    except CacheError as e:
        logger.error(f"Redis subscription error: {e}")
        raise


try:
    thread = threading.Thread(target=subscribe_thread)
    thread.start()
    time.sleep(1)

    redis = RedisAdapter()
    for i in range(5):
        redis.publish("channel:notifications", f"Notification {i}")
        time.sleep(1)

    thread.join()
except CacheError as e:
    logger.error(f"Redis publisher error: {e}")
    raise
```

### Pipeline for Multiple Operations

Use `get_pipeline()` to batch commands and reduce round-trips:

```python
import logging

from archipy.adapters.redis.adapters import RedisAdapter
from archipy.models.errors import CacheError

# Configure logging
logger = logging.getLogger(__name__)

try:
    redis = RedisAdapter()

    # Batch set operations
    pipe = redis.get_pipeline()
    pipe.set("stats:visits", 0)
    pipe.set("stats:unique_users", 0)
    pipe.set("stats:conversion_rate", "0.0")
    pipe.execute()

    # Batch increment operations
    pipe = redis.get_pipeline()
    pipe.incrby("stats:visits")
    pipe.incrby("stats:unique_users")
    results: list[int] = pipe.execute()
    logger.info(f"Visits: {results[0]}, Unique users: {results[1]}")
except CacheError as e:
    logger.error(f"Redis pipeline error: {e}")
    raise
```

### Increment a Counter

```python
import logging

from archipy.adapters.redis.adapters import RedisAdapter
from archipy.models.errors import CacheError

# Configure logging
logger = logging.getLogger(__name__)

redis = RedisAdapter()

try:
    redis.set("page_views", "0")
    redis.incrby("page_views")           # increment by 1
    redis.incrby("page_views", amount=5) # increment by 5
    count = redis.get("page_views")
    logger.info(f"Page views: {count}")
except CacheError as e:
    logger.error(f"Counter error: {e}")
    raise
```

### INCREX Window Counter

Redis 8.8 adds the `INCREX` command — a generalized increment with optional bounds and conditional expiration.
ArchiPy exposes it as `increx()` on both sync and async adapters. It is the primitive behind the
[gRPC rate-limit interceptor](../helpers/interceptors.md#rate-limiting-interceptor). For FastAPI HTTP
limits, use [`fastapi-redis-sdk`](https://github.com/redis/fastapi-redis-sdk).

!!! warning
    Redis **8.8+** is required. The test container image in `.env.test` is `redis:8.8.0-alpine`.
    `fakeredis` does not implement `INCREX`; use a real Redis 8.8 instance to exercise this command.

`increx` returns a two-element list: `[new_value, actual_increment_applied]`. When `actual_increment_applied` is
`0`, the increment was rejected or clamped at the bound.

=== "Sync"

    ```python
    import logging

    from archipy.adapters.redis.adapters import RedisAdapter
    from archipy.models.errors import CacheError

    logger = logging.getLogger(__name__)

    redis = RedisAdapter()

    try:
        new_value, applied = redis.increx(
            "rate:api:user-1",
            byint=1,
            ubound=5,
            saturate=True,
            px=60_000,
            enx=True,
        )
        logger.info(f"Counter: {new_value}, applied: {applied}")
    except CacheError as e:
        logger.error(f"INCREX failed: {e}")
        raise
    ```

=== "Async"

    ```python
    import asyncio
    import logging

    from archipy.adapters.redis.adapters import AsyncRedisAdapter
    from archipy.models.errors import CacheError

    logger = logging.getLogger(__name__)


    async def main() -> None:
        redis = AsyncRedisAdapter()
        try:
            new_value, applied = await redis.increx(
                "rate:api:user-1",
                byint=1,
                ubound=5,
                saturate=True,
                px=60_000,
                enx=True,
            )
            logger.info(f"Counter: {new_value}, applied: {applied}")
        except CacheError as e:
            logger.error(f"INCREX failed: {e}")
            raise


    asyncio.run(main())
    ```

#### Parameters

| Parameter           | Description                                                          |
|---------------------|----------------------------------------------------------------------|
| `byint` / `byfloat` | Increment step (mutually exclusive; defaults to 1)                   |
| `lbound` / `ubound` | Lower and upper bounds on the resulting value                        |
| `saturate`          | Clamp to the bound instead of rejecting when out of range            |
| `ex` / `px`         | Relative expiry in seconds or milliseconds                           |
| `exat` / `pxat`     | Absolute expiry timestamp                                            |
| `persist`           | Remove any existing expiration                                       |
| `enx`               | Set expiration only when the key has no TTL (preserves window start) |

## RediSearch

ArchiPy exposes RediSearch through index-bound handles returned by `search_index()`. Each handle covers index
management, document upserts, full-text search, vector KNN, vector range queries, hybrid search, aggregations, and
aliases.

!!! warning
    RediSearch requires **Redis 8+** (query engine built into Redis Open Source). The adapter uses a
    dedicated binary-safe client (`decode_responses=False`) for vector fields. Cluster and standalone modes are
    supported; sentinel mode is not. On cluster, use hash-tagged key prefixes (for example `{products}:`) so indexed
    documents share a slot.

### Create an Index

Define the schema with DTO field configs, then create a HASH or JSON index with a key prefix:

```python
import logging

from archipy.adapters.redis.adapters import RedisAdapter
from archipy.models.dtos.redis.search.index_schema_dto import (
    IndexSchemaDTO,
    TagFieldConfig,
    TextFieldConfig,
    VectorFieldConfig,
)
from archipy.models.types.redis_search_types import (
    RedisIndexType,
    VectorAlgorithm,
    VectorCompression,
    VectorDistanceMetric,
    VectorType,
)

logger = logging.getLogger(__name__)

redis = RedisAdapter()
handle = redis.search_index("products")

schema = IndexSchemaDTO(
    fields=[
        TextFieldConfig(name="title"),
        TagFieldConfig(name="category"),
        VectorFieldConfig(
            name="embedding",
            dim=3,
            distance_metric=VectorDistanceMetric.COSINE,
            algorithm=VectorAlgorithm.HNSW,
        ),
    ],
    index_type=RedisIndexType.HASH,
)

handle.create_index(schema, prefix="product:")
logger.info("RediSearch index created")
```

For JSON documents, set `index_type=RedisIndexType.JSON`. Field names are mapped to JSON paths (`$.title`, etc.)
automatically.

#### SVS-VAMANA and HNSW tuning

`VectorFieldConfig` supports `FLAT`, `HNSW`, and `SVS-VAMANA` algorithms. Optional index-time attributes are
validated per algorithm — HNSW accepts `m`, `ef_construction`, and `ef_runtime`; SVS-VAMANA accepts `compression`,
`construction_window_size`, `graph_max_degree`, `search_window_size`, `training_threshold`, and `reduce`.

```python
import logging

from archipy.adapters.redis.adapters import RedisAdapter
from archipy.models.dtos.redis.search.index_schema_dto import (
    IndexSchemaDTO,
    TextFieldConfig,
    VectorFieldConfig,
)
from archipy.models.types.redis_search_types import (
    RedisIndexType,
    VectorAlgorithm,
    VectorCompression,
    VectorDistanceMetric,
    VectorType,
)

logger = logging.getLogger(__name__)

redis = RedisAdapter()
handle = redis.search_index("products-svs")

schema = IndexSchemaDTO(
    fields=[
        TextFieldConfig(name="title"),
        VectorFieldConfig(
            name="embedding",
            dim=128,
            distance_metric=VectorDistanceMetric.COSINE,
            algorithm=VectorAlgorithm.SVS_VAMANA,
            vector_type=VectorType.FLOAT32,
            compression=VectorCompression.LVQ8,
            graph_max_degree=32,
        ),
    ],
    index_type=RedisIndexType.HASH,
)

handle.create_index(schema, prefix="product:")
logger.info("SVS-VAMANA index created")
```

### Cluster indexes

On Redis Cluster, configure `RedisConfig.MODE=RedisMode.CLUSTER` and use **hash-tagged** key prefixes and document IDs
so indexed keys share a slot (for example `{products}:` and `{products}:1`). The adapter builds a binary-safe cluster
client for RediSearch automatically; sentinel mode is not supported.

```python
from archipy.adapters.redis.adapters import RedisAdapter
from archipy.configs.config_template import RedisConfig, RedisMode
from archipy.models.dtos.redis.search.index_schema_dto import (
    IndexSchemaDTO,
    TextFieldConfig,
    VectorFieldConfig,
)
from archipy.models.types.redis_search_types import RedisIndexType, VectorAlgorithm, VectorDistanceMetric

cluster_schema = IndexSchemaDTO(
    fields=[
        TextFieldConfig(name="title"),
        VectorFieldConfig(name="embedding", dim=3, algorithm=VectorAlgorithm.HNSW),
    ],
    index_type=RedisIndexType.HASH,
)

redis = RedisAdapter(
    redis_config=RedisConfig(
        MODE=RedisMode.CLUSTER,
        CLUSTER={"NODES": ["127.0.0.1:7000", "127.0.0.1:7001", "127.0.0.1:7002"]},
    ),
)
handle = redis.search_index("cluster-products")
handle.create_index(cluster_schema, prefix="{products}:")
```

!!! tip
    See [Redis scalable query best practices](https://redis.io/docs/latest/develop/ai/search-and-query/best-practices/scalable-query-best-practices/)
    for cluster sizing and `SHARD_K_RATIO` guidance.

### Upsert Documents

HASH documents store scalar fields in a Redis hash and pack vectors as float32 bytes:

```python
import logging

from archipy.adapters.redis.adapters import RedisAdapter
from archipy.models.dtos.redis.search.document_dto import HashDocumentUpsertDTO

logger = logging.getLogger(__name__)

redis = RedisAdapter()
handle = redis.search_index("products")

handle.upsert_hash(
    "product:1",
    {"title": "Redis Guide", "category": "books"},
    vector_field="embedding",
    vector=[1.0, 0.0, 0.0],
)

handle.upsert_hash_dto(
    HashDocumentUpsertDTO(
        doc_id="product:2",
        fields={"title": "Python Guide", "category": "books"},
        vector_field="embedding",
        vector=[0.0, 1.0, 0.0],
    ),
)
logger.info("HASH documents indexed")
```

`upsert_hash` merges the supplied fields into the existing hash with one atomic `HSET`.

JSON documents store the full payload at a JSON path (default `$`):

```python
import logging

from archipy.adapters.redis.adapters import RedisAdapter
from archipy.models.dtos.redis.search.document_dto import JsonDocumentUpsertDTO

logger = logging.getLogger(__name__)

redis = RedisAdapter()
handle = redis.search_index("products-json")

handle.upsert_json(
    "json:1",
    {"title": "JSON Book", "category": "books", "embedding": [0.0, 0.0, 1.0]},
)

handle.upsert_json_dto(
    JsonDocumentUpsertDTO(
        doc_id="json:2",
        payload={"title": "Another Book", "embedding": [0.5, 0.5, 0.0]},
    ),
)
logger.info("JSON documents indexed")
```

Use `pack_vector()` and `unpack_vector()` from `archipy.adapters.redis.search` when you need to convert embeddings
outside the adapter:

```python
from archipy.adapters.redis.search import pack_vector, unpack_vector

blob = pack_vector([1.0, 0.0, 0.0])
vector = unpack_vector(blob, dim=3)
```

### Vector KNN Search

Build a KNN query with `SearchQueryDTO.from_knn()`:

```python
import logging

from archipy.adapters.redis.adapters import RedisAdapter
from archipy.models.dtos.redis.search.search_query_dto import SearchQueryDTO

logger = logging.getLogger(__name__)

redis = RedisAdapter()
handle = redis.search_index("products")

result = handle.search(
    SearchQueryDTO.from_knn(
        [0.9, 0.1, 0.0],
        k=1,
        return_fields=["title"],
    ),
)

top_hit = result.hits[0]
logger.info(f"Top hit: {top_hit.doc_id} — {top_hit.fields.get('title')} (score={top_hit.score})")
```

### Vector Range Search

Find documents within a semantic distance radius with `SearchQueryDTO.from_range()`:

```python
import logging

from archipy.adapters.redis.adapters import RedisAdapter
from archipy.models.dtos.redis.search.search_query_dto import SearchQueryDTO

logger = logging.getLogger(__name__)

redis = RedisAdapter()
handle = redis.search_index("products")

result = handle.search(
    SearchQueryDTO.from_range(
        [0.95, 0.05, 0.0],
        radius=0.5,
        return_fields=["title"],
        score_field="vector_distance",
        limit=10,
    ),
)

logger.info(f"Range hits: {result.total}")
```

Combine a tag filter with the range clause via `filter_expr`:

```python
result = handle.search(
    SearchQueryDTO.from_range(
        [0.95, 0.05, 0.0],
        radius=0.5,
        filter_expr="@category:{books}",
        return_fields=["title", "category"],
    ),
)
```

By default the filter is intersected with the range (`filter_mode="and"`): only documents that match the filter and lie
within the radius are returned. Pass `filter_mode="or"` to also return documents that match only the filter.

### Runtime Query Parameters

Pass per-query tuning through `VectorQueryRuntimeDTO` on KNN, range, and hybrid builders. Supported fields include
`ef_runtime`, `epsilon`, `batch_size`, `search_window_size`, `hybrid_policy`, `use_search_history`,
`search_buffer_capacity`, and cluster-only `shard_k_ratio`.

```python
import logging

from archipy.adapters.redis.adapters import RedisAdapter
from archipy.models.dtos.redis.search.search_query_dto import (
    SearchQueryDTO,
    VectorQueryRuntimeDTO,
)

logger = logging.getLogger(__name__)

redis = RedisAdapter()
handle = redis.search_index("products")

result = handle.search(
    SearchQueryDTO.from_knn(
        [0.9, 0.1, 0.0],
        k=5,
        return_fields=["title"],
        runtime=VectorQueryRuntimeDTO(
            ef_runtime=100,
            shard_k_ratio=0.5,  # cluster: tune per-shard candidate pool
        ),
    ),
)

logger.info(f"KNN hits with runtime tuning: {result.total}")
```

### Full-Text and Hybrid Search

Full-text search uses a `SearchQueryDTO` with a text query string. Hybrid search combines full-text and vector KNN.
The adapter emits a combined `FT.SEARCH` query (`(text)=>[KNN ...]`) so hybrid works on standalone, JSON, and cluster
deployments.

```python
import logging

from archipy.adapters.redis.adapters import RedisAdapter
from archipy.models.dtos.redis.search.search_query_dto import SearchQueryDTO

logger = logging.getLogger(__name__)

redis = RedisAdapter()
handle = redis.search_index("products")

text_result = handle.search(
    SearchQueryDTO(query="@title:database", return_fields=["title"], limit=5),
)

hybrid_result = handle.search(
    SearchQueryDTO.from_hybrid(
        "database",
        [0.8, 0.2, 0.0],
        k=3,
        return_fields=["title"],
    ),
)

logger.info(f"Text hits: {text_result.total}, hybrid hits: {len(hybrid_result.hits)}")
```

Set `text_scorer` (for example `"BM25"` or `"TFIDF"`) on `SearchQueryDTO` or `from_hybrid()` to choose the full-text
scoring function; it is sent to RediSearch as `SCORER`, and an unknown name is rejected by the server.

Use `handle.hybrid_search(query, explain_score=True)` with a redis-py `HybridQuery` when you need
the native `FT.HYBRID` score explanation. The returned `HybridResult` contains score details using
Redis's response shape for the selected protocol. The async Search handle exposes the same method.

### Aggregations

Group and count documents with `AggregationDTO`:

```python
import logging

from archipy.adapters.redis.adapters import RedisAdapter
from archipy.models.dtos.redis.search.aggregation_dto import AggregationDTO

logger = logging.getLogger(__name__)

redis = RedisAdapter()
handle = redis.search_index("products")

agg = handle.aggregate(
    AggregationDTO(
        query="*",
        group_by=["category"],
        reduce_function="COUNT",
        reduce_field="count",
    ),
)

logger.info(f"Aggregation rows: {agg['rows']}")
```

Use `COLLECT` to return field values for each group on Redis 8.10+. `collect_fields` selects which fields to collect.
Omit it to collect all fields. `collect_sort_by`, `collect_sort_direction`, and `collect_limit` select and order entries
within each group. `COLLECT` is a preview feature and can require `search-enable-unstable-features` on the server.

```python
by_category = handle.aggregate(
    AggregationDTO(
        group_by=["category"],
        reduce_function="COLLECT",
        reduce_field="titles",
        collect_fields=["title"],
        collect_sort_by="title",
        collect_limit=(0, 10),
    ),
)
```

### Schema Changes, Aliases, and Index Lifecycle

```python
import logging

from archipy.adapters.redis.adapters import RedisAdapter
from archipy.models.dtos.redis.search.index_schema_dto import NumericFieldConfig

logger = logging.getLogger(__name__)

redis = RedisAdapter()
handle = redis.search_index("products")

handle.alter_schema_add(NumericFieldConfig(name="price"))
handle.add_alias("products-view")
handle.update_alias("products-view")

indexes = redis.list_search_indexes()
logger.info(f"Indexes: {indexes}")

handle.drop_index(delete_documents=True)
handle.delete_alias("products-view")
```

Call `handle.list_aliases()` to list the aliases assigned to that index on Redis 8.10+.

### Untrusted Input and Escaping

`SearchQueryDTO.query`, `filter_expr` and `AggregationDTO.query` are raw RediSearch syntax and are **not** escaped. Never
interpolate user input into them. Use `SearchQueryDTO.from_text()` for plain user text, or escape pieces yourself with
`escape_text`, `escape_tag` and `quote_phrase`:

```python
from archipy.models.dtos.redis.search import SearchQueryDTO, escape_tag, quote_phrase

query = SearchQueryDTO.from_text(user_text)  # every term is escaped and ANDed
tagged = SearchQueryDTO.from_knn([0.1, 0.2, 0.3], filter_expr=f"@category:{{{escape_tag(user_category)}}}")
hybrid = SearchQueryDTO.from_hybrid(quote_phrase(user_text), [0.1, 0.2, 0.3])
```

Identifier-like fields (`vector_field`, `score_field`, `return_fields`, `group_by`, `sort_by`, `reduce_field`,
`collect_fields`) are validated to letters, digits, `_`, `.`, `$` and `-` (with an optional leading `@`), and
`sort_direction` must be `ASC` or `DESC`; anything else raises a Pydantic `ValidationError`.

### Asynchronous RediSearch

The async adapter exposes the same handle API with `await`:

```python
import asyncio
import logging

from archipy.adapters.redis.adapters import AsyncRedisAdapter
from archipy.models.dtos.redis.search.search_query_dto import SearchQueryDTO

logger = logging.getLogger(__name__)


async def main() -> None:
    redis = AsyncRedisAdapter()
    handle = redis.search_index("products")

    await handle.upsert_hash(
        "product:1",
        {"title": "Async Redis"},
        vector_field="embedding",
        vector=[1.0, 0.0, 0.0],
    )

    result = await handle.search(
        SearchQueryDTO.from_knn([0.9, 0.1, 0.0], k=1, return_fields=["title"]),
    )
    logger.info(f"Async search hits: {result.total}")


asyncio.run(main())
```

### Document Retrieval and Deletion

```python
import logging

from archipy.adapters.redis.adapters import RedisAdapter

logger = logging.getLogger(__name__)

redis = RedisAdapter()
handle = redis.search_index("products")

document = handle.get_document("product:1")
logger.info(f"Document title: {document.get('title')}")

handle.delete_document("product:1", delete_actual_document=True)
```

## Error Handling

The Redis adapter (and the RediSearch handles) map `redis.exceptions.RedisError` failures to `CacheError`. The raised
error is also an instance of the original redis-py type (for example `ConnectionError` or `ResponseError`), so existing
`except redis.exceptions.*` handlers keep working; the original exception is available as `__cause__`. Lazy results
such as `scan_iter`, pipelines and pub/sub objects are not wrapped.

```python
import logging

from archipy.adapters.redis.adapters import RedisAdapter
from archipy.models.errors import CacheError

logger = logging.getLogger(__name__)

try:
    redis = RedisAdapter()
    redis.set("session:1", "active", ex=3600)
    value = redis.get("session:1")
except CacheError as e:
    logger.error(f"Redis operation failed: {e}")
    raise
else:
    logger.info(f"Session value: {value}")
```

## Testing

In the ArchiPy repository, test Redis code against a real Redis started by `testcontainers` (tag the feature `@needs-redis`; the image comes from
`REDIS__IMAGE` in `.env.test`). `RedisMock` and `fakeredis` are secondary options for logic-only scenarios; they do
not reproduce every command. A cluster-mode `RedisMock` answers `cluster_info`, `cluster_nodes`,
`cluster_slots` and the CRC16 `cluster_key_slot`, so cluster logic can be tested without a cluster. See [BDD Testing](../testing_strategy.md).

## See Also

- [Error Handling](../error_handling.md) — Exception handling patterns with proper chaining
- [Configuration Management](../config_management.md) — Redis configuration setup
- [Cache Decorator](../helpers/decorators.md#cache-decorator) — TTL cache decorator usage
- [Interceptors - Rate Limiting](../helpers/interceptors.md#rate-limiting-interceptor) — gRPC rate limiting with
  `INCREX`; FastAPI via `fastapi-redis-sdk`
- [BDD Testing](../testing_strategy.md) — RediSearch scenarios in `features/redis_adapter.feature` (container and
  cluster)
- BDD feature files — [`redis_adapter.feature`](https://github.com/SyntaxArc/ArchiPy/blob/master/features/redis_adapter.feature), [`redis_adapter_apm.feature`](https://github.com/SyntaxArc/ArchiPy/blob/master/features/redis_adapter_apm.feature)
- [API Reference](../../api_reference/adapters/redis.md) — Full Redis adapter API documentation
