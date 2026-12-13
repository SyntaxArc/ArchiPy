---
title: Operating a User Service
description: Size PostgreSQL pools, bound retries, trace requests and drain FastAPI workers during rollout.
---

# Operating a User Service

Use the [user service](../getting-started/complete_user_example.md) as a staging exercise.
Use separate databases and credentials for each environment.

## Budget connections per worker

Suppose PostgreSQL has 60 connections available to this service. Two replicas with two workers each
and one extra replica during rollout can run six pools. With one engine per worker, the following
settings cap demand at 6 × (8 + 2) = 60. Budget separately for migrations and background jobs.

```bash
export POSTGRES_SQLALCHEMY__POOL__SIZE=8
export POSTGRES_SQLALCHEMY__POOL__MAX_OVERFLOW=2
export POSTGRES_SQLALCHEMY__POOL__TIMEOUT=3
export UVICORN__TIMEOUT_GRACEFUL_SHUTDOWN=25
```

Pool timeout limits the wait for a connection. Set a separate statement timeout at the database.
Load-test a rolling deployment and compare peak sessions with the budget.

## Trace a slow lookup

Install `uv add "archipy[otel,otel-sqlalchemy,otel-redis]"` alongside the service extras.
With a local OTLP collector listening on port 4317, set these variables before starting the process.

```bash
export OTEL__IS_ENABLED=true
export OTEL__SERVICE_NAME=user-service
export OTEL__OTLP_ENDPOINT=http://localhost:4317
export OTEL__TRACES_ENABLED=true
```

Follow the [instrumentation setup](observability.md) for your drivers. Register a fresh user and
request it twice. Look for a SQL lookup on the first read and a Redis hit on the second.
If both reads query PostgreSQL, inspect the cache key and TTL before increasing the pool size.

## Bound retries

Retry a transient read failure only when the request deadline allows another attempt.
For a two-second deadline, two 700 ms attempts and one 100 ms delay leave 500 ms for other work.
Apply the [retry decorator](../community/deprecations.md#decorators) outside the transaction so each
attempt gets a fresh session. Avoid stacking driver and application retries. If a registration times
out after commit, a retry can create a conflict. Use a stored idempotency key before retrying writes.

## Drain a worker

Remove the worker from readiness, allow the load balancer to stop routing new work, then send SIGTERM.
Allow more than the configured 25 seconds before forced termination. In the application lifespan teardown,
close owned Redis clients, dispose owned engines and flush telemetry. Test with an in-flight lookup and
check that it completes, database sessions drop and the final trace arrives.

## Troubleshooting

| Symptom | Check | Fix |
|---|---|---|
| `ModuleNotFoundError: configs` | Check the working directory and `PYTHONPATH`. | Run from the project root with `PYTHONPATH=my_app` for the user service. |
| `AttributeError` on `FAST_API` | Check the section name. | Use `FASTAPI.SERVE_PORT` and `UVICORN.RELOAD`. |
| PostgreSQL reports relation `users` does not exist | Check the database selected by the DSN. | Run `uv run python manage.py init-db` in the disposable demo or apply migrations in staging. |
| Redis connection refused | Check the host from the service's network namespace. | Set `REDIS__MASTER_HOST` to the Redis service name inside Docker. |
| HTTP 422 mentions `args` and `kwargs` | Inspect the route dependency signature. | Wrap the provider in a zero-argument callable as in the [router](../getting-started/complete_user_example.md#fastapi-service). |
| HTTP 409 on registration | Check whether the username already exists. | Use a fresh username and email for a new demo account. |
