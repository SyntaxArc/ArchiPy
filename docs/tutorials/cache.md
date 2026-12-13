---
title: Caching
description: In-process TTL caching with the ttl_cache decorator and the cache extra.
---

# Caching

Call a function twice, clear its cache and call it again. You’ll see which calls run the function
and which reuse a stored value. This exercise runs in one process with no external service.
Use [Redis](adapters/redis.md) when workers need to share entries.

## Installation

```bash
uv add "archipy[cache]"
```

Without the extra, applying `ttl_cache` raises `ConfigurationError` with a hint to install `archipy[cache]`.

## Basic Usage

Save this as `cache_demo.py`. The function logs each time it computes a rate.

```python
# cache_demo.py
import logging

from archipy.helpers.decorators import ttl_cache

logging.basicConfig(level=logging.INFO, format="%(message)s")
logger = logging.getLogger(__name__)


@ttl_cache(ttl_seconds=60, maxsize=100)
def get_exchange_rate(currency: str) -> float:
    """Cache a sample exchange rate for 60 seconds."""
    logger.info("Fetching rate for %s", currency)
    return 1.0


get_exchange_rate("EUR")  # runs the function
get_exchange_rate("EUR")  # served from the cache
get_exchange_rate.clear_cache()
get_exchange_rate("EUR")
```

```bash
uv run python cache_demo.py
```

Expect two lines saying `Fetching rate for EUR`. The first call fills the cache. The second call
uses the stored value. Clearing the cache forces the third call to compute the rate again.

The [`ttl_cache` decorator](../api_reference/helpers/decorators.md#cache) accepts these arguments.

| Argument      | Default | Meaning                                                                       |
|---------------|---------|-------------------------------------------------------------------------------|
| `ttl_seconds` | `300`   | Lifetime in seconds or a zero-argument callable that supplies it  |
| `maxsize`     | `100`   | Entry limit. A full cache evicts the least recently used entry               |
| `per_instance` | `False` | Give each instance its own method cache |
| `copy_results` | `False` | Return a deep copy on both cache hits and misses |

## Async Functions

`async def` functions work with the same decorator. The awaited value is cached:

```python
import logging

from archipy.helpers.decorators import ttl_cache

logger = logging.getLogger(__name__)


@ttl_cache(ttl_seconds=30)
async def load_profile(user_id: str) -> dict[str, str]:
    """Load a profile; the awaited result is cached for 30 seconds."""
    logger.info("Loading profile %s", user_id)
    return {"id": user_id}
```

## Methods

By default, instances share a cache and `self` is excluded from the key. This is safe when all
instances charge the same price for a SKU.

```python
import logging

from archipy.helpers.decorators import ttl_cache

logger = logging.getLogger(__name__)


class PriceService:
    """Looks up prices."""

    @ttl_cache(ttl_seconds=60, maxsize=50)
    def price_of(self, sku: str) -> float:
        """Return the price of a SKU."""
        logger.info("Computing price for %s", sku)
        return 9.99


first = PriceService()
second = PriceService()
first.price_of("A1")
second.price_of("A1")  # served from the cache
first.price_of.clear_cache()
```

### Isolate state and mutable results

Use `per_instance=True` if the result depends on instance data, such as a store’s price list.
Use `copy_results=True` if callers might mutate a returned list or dictionary.

```python
from archipy.helpers.decorators import ttl_cache


class Store:
    """Prices in cents for one store."""

    def __init__(self, price: int) -> None:
        self.price = price

    @ttl_cache(per_instance=True, copy_results=True)
    def quote(self, sku: str) -> dict[str, int]:
        """Return a caller-owned quote for this store."""
        return {sku: self.price}


first = Store(100)
second = Store(200)
quote = first.quote("A1")
quote["A1"] = 0
assert first.quote("A1") == {"A1": 100}
assert second.quote("A1") == {"A1": 200}

first.price = 150
first.quote.clear_cache()
assert first.quote("A1") == {"A1": 150}
```

Changing instance data does not invalidate existing entries. Here `clear_cache()` affects only
the first store. Deep copies cost time and memory, so prefer immutable results when possible.

## Config-Driven TTL

`ttl_seconds` accepts a callable. It is evaluated once, when the decorator is applied:

```python
from archipy.helpers.decorators import ttl_cache


def lookup_ttl() -> int:
    """Return the TTL; read it from your own config section."""
    return 120


@ttl_cache(ttl_seconds=lookup_ttl)
def expensive_lookup(key: str) -> str:
    """Cache with a TTL resolved once at import time."""
    return key.upper()
```

## Behavior

- Exceptions are not cached; the next call runs the function again.
- `None` results are cached like any other value.
- Argument types are part of the key: `f(1)` and `f(1.0)` are separate entries.
- Unhashable arguments (for example a `list`) bypass the cache and run the function.
- Cache access is guarded by a lock, so threads can share one decorated function.
- Concurrent misses can run the same function more than once. The lock protects cache access only.
- The cache lives in the process. It is not shared between workers and is lost on restart.

The `cache` extra includes `cachetools` for `ttl_cache` and `async-lru` for the [async SQLAlchemy count cache](adapters/sqlalchemy.md#count-cache).

## Tests

The behavior above is covered by the `features/cache_decorator.feature` scenarios (basic caching, TTL expiry, maxsize,
instance methods, `clear_cache`).

## See Also

- [Decorators](helpers/decorators.md) - Other decorators
- [Redis Adapter](adapters/redis.md) - Cache shared across processes
- [SQLAlchemy Search Totals](adapters/sqlalchemy.md) - The count cache built on the `cache` extra
- [Installation](../getting-started/installation.md) - All extras
