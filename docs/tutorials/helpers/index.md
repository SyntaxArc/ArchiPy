---
title: Helper Tutorials
description: Choose a helper by task and find its examples, settings and API reference.
---

# Helper Tutorials

Start with the behavior you want to add. Each example links to the API for its arguments and return types.

## Available Helpers

| Task | Example | API |
|---|---|---|
| Retry a transient failure | [Retry decorator](decorators.md#retry-decorator) | [Retry policy](../../api_reference/helpers/decorators.md#retry) |
| Cache a result in one process | [Cache hits and invalidation](../cache.md) | [`ttl_cache`](../../api_reference/helpers/decorators.md#cache) |
| Commit or roll back a transaction | [Transaction decorators](decorators.md#sqlalchemy-transaction-decorators) | [SQLAlchemy atomic decorators](../../api_reference/adapters/base.md#atomic-transaction-decorators) |
| Map exceptions to API responses | [Error handling](../error_handling.md) | [Error helpers](../../api_reference/helpers/errors.md) |
| Limit gRPC calls | [Server interceptors](interceptors.md#rate-limiting-interceptor) | [Rate limiting](../../api_reference/helpers/interceptors.md#rate_limit) |
| Reuse an instance | [Singleton metaclass](metaclasses.md) | [`Singleton`](../../api_reference/helpers/metaclasses.md#singleton) |
| Normalize text or work with dates | [Utilities](utils.md) | [Utility classes](../../api_reference/helpers/utils.md) |
| Trace requests and jobs | [Observability](../observability.md) | [Tracing](../../api_reference/helpers/decorators.md#tracing) |

## See Also

- [Installation](../../getting-started/installation.md) for optional dependencies
- [Tutorials](../index.md) for application patterns and integrations
