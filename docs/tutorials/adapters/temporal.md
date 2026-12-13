---
title: Temporal Adapter Tutorial
description: Practical examples for using the ArchiPy Temporal adapter.
---

# Temporal Adapter Tutorial

This example demonstrates how to use the Temporal adapter for workflow orchestration and activity execution with proper
error handling and Python 3.14 type hints.

## Installation

```bash
uv add "archipy[temporalio]"
```

## Configuration

Configure the Temporal adapter via environment variables or a `TemporalConfig` object.

### Environment Variables

```bash
TEMPORAL__HOST=localhost
TEMPORAL__PORT=7233
TEMPORAL__NAMESPACE=default
TEMPORAL__TASK_QUEUE=my-task-queue
TEMPORAL__ENABLE_METRICS=false
TEMPORAL__CLIENT_IDENTITY=
TEMPORAL__API_KEY=
TEMPORAL__LAZY_CONNECT=false
TEMPORAL__KEEP_ALIVE__INTERVAL_MS=30000
TEMPORAL__KEEP_ALIVE__TIMEOUT_MS=15000
TEMPORAL__CLIENT_RETRY__MAX_RETRIES=10
TEMPORAL__CLIENT_RETRY__INITIAL_INTERVAL_MS=100
TEMPORAL__CLIENT_RETRY__MAX_INTERVAL_MS=5000
TEMPORAL__WORKER__GRACEFUL_SHUTDOWN_SECONDS=30
TEMPORAL__WORKER__MAX_CACHED_WORKFLOWS=1000
TEMPORAL__WORKER__DEBUG_MODE=false
TEMPORAL__WORKER__DISABLE_EAGER_ACTIVITY_EXECUTION=false
# TEMPORAL__TLS__CA_CERT=/path/to/ca.crt
# TEMPORAL__TLS__CLIENT_CERT=/path/to/client.crt
# TEMPORAL__TLS__CLIENT_KEY=/path/to/client.key
TEMPORAL__WORKFLOW__EXECUTION_TIMEOUT=300
TEMPORAL__WORKFLOW__RUN_TIMEOUT=60
TEMPORAL__ACTIVITY__START_TO_CLOSE_TIMEOUT=30
TEMPORAL__RETRY__MAXIMUM_ATTEMPTS=3
TEMPORAL__RETRY__BACKOFF_COEFFICIENT=2.0
TEMPORAL__RETRY__MAXIMUM_INTERVAL=60
TEMPORAL__RETRY__INITIAL_INTERVAL=1
```

!!! note
    `TEMPORAL__API_KEY` is for Temporal Cloud authentication. Local dev servers ignore it.

!!! warning
    Set `TLS.CLIENT_CERT` and `TLS.CLIENT_KEY` together for mutual TLS; one without the other is rejected with an
    `InvalidArgumentError`. `TLS.CA_CERT` alone gives server-only TLS, and `TLS.SERVER_NAME` overrides the name the
    certificate is checked against. TLS turns on by itself with `API_KEY`; `TLS.IS_ENABLED` forces it on or off. Keep
    `TEMPORAL__API_KEY` and the key file out of source control.

!!! warning
    The config validates the timeouts. When both are set, `WORKFLOW.RUN_TIMEOUT` must not exceed
    `WORKFLOW.EXECUTION_TIMEOUT`, and `KEEP_ALIVE.TIMEOUT_MS` must be lower than `KEEP_ALIVE.INTERVAL_MS`. Both workflow
    timeouts default to unbounded; set them only for workflows that must give up.
    Otherwise creating the config raises an `InvalidArgumentError`.

### Configuration Reference

| Variable                                  | Purpose                                         | Default      |
|-------------------------------------------|-------------------------------------------------|--------------|
| `CLIENT_IDENTITY`                         | Client identity visible on the Temporal server  | `None`       |
| `API_KEY`                                 | Temporal Cloud API key                          | `None`       |
| `LAZY_CONNECT`                            | Defer connection until first client use         | `false`      |
| `KEEP_ALIVE.INTERVAL_MS`                  | gRPC keep-alive ping interval                   | `30000`      |
| `KEEP_ALIVE.TIMEOUT_MS`                   | gRPC keep-alive timeout                         | `15000`      |
| `CLIENT_RETRY.*`                      | Client-side RPC retry backoff                   | SDK defaults |
| `WORKER.GRACEFUL_SHUTDOWN_SECONDS`        | Worker shutdown grace period                    | `30`         |
| `WORKER.MAX_CACHED_WORKFLOWS`             | In-memory workflow cache size                   | `1000`       |
| `WORKER.DEBUG_MODE`                       | Enable workflow sandbox debug mode              | `false`      |
| `WORKER.DISABLE_EAGER_ACTIVITY_EXECUTION` | Disable eager activity execution                | `false`      |
| `RETRY.INITIAL_INTERVAL`                  | Initial workflow/activity retry delay (seconds) | `1`          |
| `RETRY.NON_RETRYABLE_ERROR_TYPES`         | Error types excluded from retries               | `None`       |

### Direct Configuration

```python
from archipy.configs.config_template import TemporalConfig

config = TemporalConfig(
    HOST="localhost",
    PORT=7233,
    NAMESPACE="default",
    TASK_QUEUE="my-task-queue",
    WORKFLOW={"EXECUTION_TIMEOUT": 300, "RUN_TIMEOUT": 60},
    ACTIVITY={"START_TO_CLOSE_TIMEOUT": 30},
    RETRY={
        "MAXIMUM_ATTEMPTS": 3,
        "BACKOFF_COEFFICIENT": 2.0,
        "MAXIMUM_INTERVAL": 60,
        "INITIAL_INTERVAL": 1,
    },
    WORKER={"DEBUG_MODE": False},
    CLIENT_IDENTITY="my-service-client",
)
```

## Basic Usage

```python
import asyncio
import logging
import time

from temporalio import activity, workflow

from archipy.adapters.temporal import BaseActivity, BaseWorkflow, TemporalAdapter
from archipy.configs.config_template import TemporalConfig
from archipy.models.errors import ConfigurationError, InternalError

# Configure logging
logger = logging.getLogger(__name__)


# Define a simple workflow
class MyWorkflow(BaseWorkflow[dict, str]):
    """Simple workflow example."""

    @workflow.run
    async def run(self, workflow_input: dict[str, list[str]]) -> str:
        """Main workflow logic.

        Args:
            workflow_input: Input data for the workflow

        Returns:
            Result message from the workflow
        """
        self._log_workflow_event("workflow_started", {"input": workflow_input})

        # Execute an activity - configuration is automatically applied from TemporalConfig
        try:
            result = await self._execute_activity_with_retry(
                process_data_activity,
                workflow_input
                # start_to_close_timeout, heartbeat_timeout, retry_policy, task_queue
                # are automatically set from TemporalConfig if not provided
            )
        except Exception as e:
            self._log_workflow_event("activity_failed", {"error": str(e)})
            raise
        else:
            self._log_workflow_event("workflow_completed", {"result": result})
            return f"Workflow completed: {result}"


# Define a simple activity function
@activity.defn
async def process_data_activity(data: dict[str, list[str]]) -> str:
    """Process data in an activity.

    Args:
        data: Input data to process

    Returns:
        Processed result
    """
    logger.info(f"Processing {len(data)} items")
    time.sleep(1)  # Simulate processing

    return f"Processed {len(data)} items"


# Execute workflow
temporal = TemporalAdapter()

async def main() -> None:
    """Execute the workflow and handle cleanup."""
    try:
        # Execute workflow and wait for result
        result = await temporal.execute_workflow(
            MyWorkflow,
            {"items": ["a", "b", "c"]},
            workflow_id="my-workflow-123",
            task_queue="my-task-queue"
        )
    except InternalError as e:
        logger.error(f"Workflow execution failed: {e}")
        raise
    else:
        logger.info(f"Workflow result: {result}")
    finally:
        await temporal.close()


# Run the workflow
asyncio.run(main())
```

## Advanced Configuration Overrides

!!! tip
    Activities and workflows take their defaults from `TemporalConfig`: 30 seconds start-to-close, a 10 second heartbeat
    timeout and 3 retry attempts for activities. Pass explicit values only where one call needs something different.

```python
import asyncio
import logging
import random
from datetime import timedelta

from temporalio.common import RetryPolicy
from archipy.models.errors import InternalError

# Configure logging
logger = logging.getLogger(__name__)


class ConfigOverrideWorkflow(BaseWorkflow[dict, str]):
    """Workflow showing how to override default configurations."""

    @workflow.run
    async def run(self, workflow_input: dict[str, str]) -> str:
        """Workflow with custom timeouts and retry policies."""

        try:
            # Override activity timeout for a long-running activity
            long_result = await self._execute_activity_with_retry(
                long_running_activity,
                workflow_input,
                start_to_close_timeout=timedelta(minutes=10),  # Override default 30 seconds
                heartbeat_timeout=timedelta(seconds=30)  # Override default 10 seconds
            )
        except Exception as e:
            logger.error(f"Long running activity failed: {e}")
            raise

        try:
            # Override retry policy for a critical activity
            critical_result = await self._execute_activity_with_retry(
                critical_activity,
                workflow_input,
                retry_policy=RetryPolicy(
                    maximum_attempts=10,  # Override default 3 attempts
                    backoff_coefficient=1.5,  # Override default 2.0
                    maximum_interval=timedelta(seconds=30)  # Override default 60 seconds
                )
            )
        except Exception as e:
            logger.error(f"Critical activity failed after retries: {e}")
            raise

        try:
            # Use custom task queue
            special_result = await self._execute_activity_with_retry(
                special_activity,
                workflow_input,
                task_queue="special-workers"  # Override default task queue
            )
        except Exception as e:
            logger.error(f"Special activity failed: {e}")
            raise

        try:
            # Execute child workflow with custom timeout
            child_result = await self._execute_child_workflow(
                ChildWorkflow,
                {"parent_data": workflow_input},
                execution_timeout=timedelta(minutes=15)  # Override default 5 minutes
            )
        except Exception as e:
            logger.error(f"Child workflow failed: {e}")
            raise
        else:
            return f"All results: {long_result}, {critical_result}, {special_result}, {child_result}"


@activity.defn
async def long_running_activity(data: dict[str, str]) -> str:
    """Activity that takes a long time to complete."""
    logger.info("Starting long running activity")
    await asyncio.sleep(300)  # 5 minutes
    return f"Long work completed: {data}"


@activity.defn
async def critical_activity(data: dict[str, str]) -> str:
    """Critical activity that needs more retry attempts."""
    if random.random() < 0.8:  # 80% failure rate for demo  # noqa: S311
        logger.warning("Critical operation failed, will retry")
        raise Exception("Critical operation failed")
    return f"Critical work completed: {data}"


@activity.defn
async def special_activity(data: dict[str, str]) -> str:
    """Activity that runs on special workers."""
    logger.info("Processing on special worker")
    return f"Special work completed: {data}"


class ChildWorkflow(BaseWorkflow[dict, str]):
    """Child workflow with its own logic."""

    @workflow.run
    async def run(self, workflow_input: dict[str, dict[str, str]]) -> str:
        """Child workflow with its own logic."""
        logger.info(f"Child workflow processing: {workflow_input}")
        return f"Child workflow processed: {workflow_input['parent_data']}"
```

## Using Atomic Activities

!!! warning
    Activities are retried according to the retry policy (`RETRY.MAXIMUM_ATTEMPTS`, default `3`). Write them so that
    running more than once is safe, for example by checking for an existing record before creating one.

Activities can use atomic transactions for database operations:

```python
import logging
from datetime import timedelta

from archipy.adapters.temporal import AtomicActivity
from archipy.adapters.base.sqlalchemy.atomic import postgres_sqlalchemy_atomic
from archipy.models.errors import DatabaseConnectionError, DatabaseQueryError

# Configure logging
logger = logging.getLogger(__name__)


# Define an activity with atomic transaction support
class UserCreationActivity(AtomicActivity[dict, dict]):
    """Activity for creating users with atomic database transactions."""

    def __init__(self, user_service) -> None:
        """Initialize with your business logic service.

        Args:
            user_service: Service containing business logic and repository access
        """
        super().__init__(user_service, db_type="postgres")

    async def _do_execute(self, activity_input: dict[str, str]) -> dict[str, str]:
        """Create user with atomic transaction.

        Args:
            activity_input: User data to create

        Returns:
            Created user information

        Raises:
            DatabaseQueryError: If database operation fails
            DatabaseConnectionError: If database connection fails
        """
        try:
            # Execute business logic with atomic transaction
            user = await self._call_atomic_method("create_user", activity_input)

            # Additional database operations within the same transaction
            profile = await self._call_atomic_method(
                "create_user_profile",
                user.uuid,
                activity_input.get("profile", {})
            )
        except (DatabaseQueryError, DatabaseConnectionError) as e:
            self._log_activity_event("user_creation_failed", {
                "error": str(e),
                "input": activity_input
            })
            raise
        else:
            result = {
                "user_id": str(user.uuid),
                "username": user.username,
                "profile_id": str(profile.uuid)
            }
            logger.info(f"User created successfully: {user.username}")
            return result


# Use in workflow
class UserOnboardingWorkflow(BaseWorkflow[dict, dict]):
    """User onboarding workflow."""

    @workflow.run
    async def run(self, workflow_input: dict[str, dict[str, str]]) -> dict[str, dict[str, str] | bool]:
        """User onboarding workflow.

        Args:
            workflow_input: User registration data

        Returns:
            Onboarding result
        """
        self._log_workflow_event("onboarding_started")

        try:
            # Execute atomic user creation activity
            user_result = await self._execute_activity_with_retry(
                UserCreationActivity.execute_atomic,
                workflow_input["user_data"],
                start_to_close_timeout=timedelta(seconds=60)
            )
        except Exception as e:
            logger.error(f"User creation failed: {e}")
            raise
        else:
            logger.info(f"User created: {user_result['user_id']}")

        try:
            # Execute welcome email activity
            email_result = await self._execute_activity_with_retry(
                send_welcome_email_activity,
                {
                    "user_id": user_result["user_id"],
                    "email": workflow_input["user_data"]["email"]
                }
            )
        except Exception as e:
            logger.error(f"Welcome email failed: {e}")
            # Don't fail the workflow if email fails
            email_result = False

        self._log_workflow_event("onboarding_completed", {
            "user_id": user_result["user_id"]
        })

        return {
            "user": user_result,
            "email_sent": email_result
        }
```

### Activity Names

Every `BaseActivity` subclass inherits the same `execute` method, but Temporal needs one unique name per activity.
The first subclass keeps the bare name (`execute`, or `execute_atomic` for `AtomicActivity`) for backward
compatibility; every later subclass is registered as `<ClassName>.execute` (or `<ClassName>.execute_atomic`).
Register an instance with `activities=[MyActivity().as_activity()]` and call it from a workflow with the same bound
callable, or by its class-qualified name.

## Async Operations with Workers

!!! note
    On shutdown the worker waits up to `WORKER.GRACEFUL_SHUTDOWN_SECONDS` (default `30`) for running tasks to finish.

```python
import asyncio
import logging

from archipy.adapters.temporal import TemporalWorkerManager
from archipy.models.errors.temporal_errors import WorkerConnectionError, WorkerShutdownError

# Configure logging
logger = logging.getLogger(__name__)


async def run_worker() -> None:
    """Start a Temporal worker to execute workflows and activities."""
    worker_manager = TemporalWorkerManager()

    try:
        # Start worker with workflows and activities
        worker_handle = await worker_manager.start_worker(
            task_queue="my-task-queue",
            workflows=[MyWorkflow, UserOnboardingWorkflow],
            activities=[UserCreationActivity().as_activity(), process_data_activity, send_welcome_email_activity],
            max_concurrent_workflow_tasks=10,
            max_concurrent_activities=20
        )
    except WorkerConnectionError as e:
        logger.error(f"Failed to start worker: {e}")
        raise
    else:
        logger.info(f"Worker started: {worker_handle.identity}")

        try:
            # Keep worker running
            await worker_handle.wait_until_stopped()
        except Exception as e:  # wait_until_stopped re-raises the error that ended the worker's run loop
            logger.error(f"Worker stopped with an error: {e}")
            raise
        finally:
            # Graceful shutdown
            await worker_manager.shutdown_all_workers()


# Activity with business logic integration
@activity.defn
async def send_welcome_email_activity(data: dict[str, str]) -> bool:
    """Send welcome email activity.

    Args:
        data: Email data containing user_id and email

    Returns:
        True if email sent successfully
    """
    logger.info(f"Sending welcome email to {data['email']}")
    # This would integrate with your email service
    return True
```

## Error Handling

`BaseActivity` fails an activity at once (non-retryable) when it raises an ArchiPy error with a 4xx HTTP status,
because retrying the same input cannot succeed. Transient errors are exempt and follow the retry policy: HTTP 408,
425 and 429, plus `DatabaseDeadlockError`, `DatabaseSerializationError`, `DatabaseTimeoutError`,
`ConnectionTimeoutError`, `DeadlineExceededError`, `RateLimitExceededError` and `ResourceExhaustedError`. Override
`_is_non_retryable(error)` in your activity to change the rule.

A non-retryable failure carries only the error type: the original error, with its message and `additional_data`, is
not attached as the cause and so is not sent to the Temporal server. A retryable error is re-raised as is, so its
message is part of the activity failure. Set `REDACT_RETRYABLE_ERRORS = True` on your activity class to send only
the error type for those too.

`TemporalAdapter` maps Temporal client errors to ArchiPy errors without exposing the server message:
`NotFoundError` (missing workflow or schedule), `AlreadyExistsError` (duplicate workflow or schedule ID; for a
workflow its `additional_data` holds `run_id` and `first_run_id`), `UnavailableError`, `DeadlineExceededError`, and
`TemporalError` for any other RPC error. `wait_until_stopped()` raises the error that ended the worker's run loop;
`stop()` and `shutdown_all_workers()` raise `WorkerShutdownError`.

The Temporal `Runtime` is a process-wide singleton: once created, later requests with different metrics, Prometheus or
tag settings are ignored and logged as a warning. A worker's `stop(grace_period)` only changes how long the call
waits; the SDK's grace period for running activities is fixed when the worker starts.

```python
import asyncio
import logging

from archipy.models.errors import (
    DatabaseConnectionError,
    DatabaseQueryError,
    InternalError,
    NotFoundError,
)
from archipy.models.errors.temporal_errors import TemporalError, WorkerConnectionError, WorkerShutdownError

# Configure logging
logger = logging.getLogger(__name__)


async def robust_workflow_execution() -> None:
    """Example of proper error handling with Temporal operations."""
    temporal = TemporalAdapter()

    try:
        # Start workflow with error handling
        workflow_handle = await temporal.start_workflow(
            UserOnboardingWorkflow,
            {
                "user_data": {
                    "username": "john_doe",
                    "email": "john@example.com",
                    "profile": {"age": 30, "city": "New York"}
                }
            },
            workflow_id="user-onboarding-001",
            execution_timeout=300,  # 5 minutes
            run_timeout=120  # 2 minutes per run
        )
    except WorkerConnectionError as e:
        logger.error(f"Worker connection failed: {e}")
        raise
    except InternalError as e:
        logger.error(f"Failed to start workflow: {e}")
        raise
    else:
        logger.info(f"Workflow started: {workflow_handle.id}")

        try:
            # Wait for result with timeout
            result = await workflow_handle.result()
        except (DatabaseQueryError, DatabaseConnectionError) as e:
            logger.error(f"Database error in workflow: {e}")
            raise
        except TemporalError as e:
            logger.error(f"Temporal operation failed: {e}")
            raise
        except Exception as e:
            logger.error(f"Unexpected error: {e}")
            raise
        else:
            logger.info(f"User onboarded successfully: {result}")
    finally:
        # Always cleanup
        await temporal.close()


# Activity-level error handling
class RobustUserActivity(AtomicActivity[dict, dict]):
    """Activity with comprehensive error handling."""

    def __init__(self, user_service, db_type: str = "postgres") -> None:
        super().__init__(user_service, db_type)

    async def _do_execute(self, activity_input: dict[str, str]) -> dict[str, str]:
        """Execute with comprehensive error handling."""
        try:
            result = await self._call_atomic_method("process_user_data", activity_input)
        except DatabaseQueryError as e:
            self._log_activity_event("database_query_failed", {
                "error": str(e),
                "query_type": "user_creation"
            })
            # Re-raise to let Temporal handle retries
            raise
        except DatabaseConnectionError as e:
            self._log_activity_event("database_connection_failed", {
                "error": str(e)
            })
            # This might be retryable
            raise
        except NotFoundError as e:
            self._log_activity_event("resource_not_found", {
                "error": str(e)
            })
            # This is likely not retryable
            raise
        except Exception as e:
            self._log_activity_event("unexpected_error", {
                "error": str(e),
                "error_type": type(e).__name__
            })
            raise
        else:
            logger.info("Activity executed successfully")
            return result

    async def _handle_error(self, activity_input: dict[str, str], error: Exception) -> None:
        """Custom error handling for this activity."""
        # Log specific error details
        self._log_activity_event("activity_error_handler", {
            "error_type": type(error).__name__,
            "input_username": activity_input.get("username", "unknown"),
            "retry_attempt": getattr(error, "attempt_count", "unknown")
        })

        # Call parent error handler
        await super()._handle_error(activity_input, error)
```

## OpenTelemetry Metrics and Tracing

The Temporal adapter exports SDK metrics over OTLP and attaches Temporal's
`TracingInterceptor` when OpenTelemetry is enabled on `BaseConfig.OTEL`.

### Configuration

Enable OTel globally and flip Temporal's metrics flag:

```python
import logging

from archipy.adapters.temporal import TemporalAdapter, TemporalWorkerManager
from archipy.configs.base_config import BaseConfig
from archipy.configs.config_template import OpentelemetryConfig, TemporalConfig

logger = logging.getLogger(__name__)

config = BaseConfig()
config.OTEL = OpentelemetryConfig(
    IS_ENABLED=True,
    OTLP_ENDPOINT="http://localhost:4317",
    PROTOCOL="grpc",
    METRICS_ENABLED=True,
    TRACES_ENABLED=True,
    SERVICE_NAME="temporal-worker",
)
BaseConfig.set_global(config)

temporal_config = TemporalConfig(
    HOST="localhost",
    PORT=7233,
    NAMESPACE="default",
    TASK_QUEUE="my-task-queue",
    ENABLE_METRICS=True,  # Uses BaseConfig.OTEL endpoint via OpenTelemetryConfig
)

temporal_adapter = TemporalAdapter(temporal_config)
worker_manager = TemporalWorkerManager(temporal_config)

logger.info("Temporal adapter created with OTLP metrics and TracingInterceptor")
```

### Environment-Based Configuration

```bash
OTEL__IS_ENABLED=true
OTEL__OTLP_ENDPOINT=http://localhost:4317
OTEL__METRICS_ENABLED=true
OTEL__TRACES_ENABLED=true
TEMPORAL__ENABLE_METRICS=true
TEMPORAL__HOST=temporal.production.com
```

### What gets wired

| Feature | When                                                                | Mechanism                                                                                                 |
|---------|---------------------------------------------------------------------|-----------------------------------------------------------------------------------------------------------|
| Metrics | `TEMPORAL.ENABLE_METRICS` and `OTEL.IS_ENABLED` + `METRICS_ENABLED` | Temporal `Runtime` with `OpenTelemetryConfig` (OTLP URL/headers/protocol from `OTEL`)                     |
| Traces  | `OTEL.IS_ENABLED` and `TRACES_ENABLED`                              | `temporalio.contrib.opentelemetry.TracingInterceptor` on the client after `OtelUtils.init_otel_if_needed` |

### Exporter modes

The Temporal SDK core can only export over OTLP or serve its own Prometheus scrape endpoint, so it follows `OTEL.METRICS_EXPORTER` like this:

| `OTEL.METRICS_EXPORTER` | Temporal SDK metrics                                                                                       |
|-------------------------|------------------------------------------------------------------------------------------------------------|
| `otlp`                  | Exported over OTLP to `OTEL.OTLP_ENDPOINT`                                                                 |
| `pull`                  | Served on their own `/metrics` endpoint at `OTEL.METRICS_PULL_HOST:TEMPORAL.METRICS_PULL_PORT` (default 8201) |
| `pushgateway`           | Cannot be pushed. They still go over OTLP to `OTEL.OTLP_ENDPOINT`, and a warning is logged                |

`TEMPORAL.METRICS_PULL_PORT` must differ from `OTEL.METRICS_PULL_PORT`, because the app's own scrape server uses that one.
To get Temporal and app metrics into one Pushgateway, send Temporal's OTLP to an OpenTelemetry Collector that forwards to it.
The `Runtime` is created once per process, so the exporter mode and endpoint cannot change after the first connection.

### Available Metrics

When metrics are enabled, the Temporal SDK emits client and worker metrics to your OTLP
collector (same endpoint as the rest of the app). They come from the SDK core, so they carry the
resource `service.name=temporal-core-sdk` instead of your app's service name, and are exported about
every second. The series below are verified against a real Temporal server by the BDD suite:

#### Client-Side Metrics

- `temporal_request` / `temporal_request_latency` — client request counts and latency (label `operation`)
- `temporal_long_request` — long-polling request counts (label `operation`)

#### Worker-Side Metrics

- `temporal_worker_start` — workers started
- `temporal_worker_task_slots_available` / `temporal_worker_task_slots_used` — task slot gauges (label `worker_type`)
- `temporal_num_pollers` — active pollers (label `poller_type`)
- `temporal_sticky_cache_size` — sticky workflow cache size
- `temporal_workflow_completed` — completed workflows (labels `task_queue`, `workflow_type`)
- `temporal_workflow_task_execution_latency`, `temporal_workflow_endtoend_latency`,
  `temporal_workflow_task_schedule_to_start_latency` — workflow latency histograms
- `temporal_activity_task_received` — activity tasks received (label `activity_type`)
- `temporal_activity_execution_latency`, `temporal_activity_succeed_endtoend_latency` — activity latency histograms
- `temporal_activity_execution_failed` — failed activity executions (label `failure_reason`)

!!! tip
    Query these series in your OTLP backend / Grafana after the collector scrapes or
    receives OTLP — panel setup is backend-specific and isn't covered here.

### Complete Example with Metrics

```python
import asyncio
import logging

from temporalio import activity, workflow

from archipy.adapters.temporal import BaseWorkflow, TemporalAdapter, TemporalWorkerManager
from archipy.configs.base_config import BaseConfig
from archipy.configs.config_template import OpentelemetryConfig, TemporalConfig

logger = logging.getLogger(__name__)

config = BaseConfig()
config.OTEL = OpentelemetryConfig(
    IS_ENABLED=True,
    OTLP_ENDPOINT="http://localhost:4317",
    METRICS_ENABLED=True,
    TRACES_ENABLED=True,
)
BaseConfig.set_global(config)

temporal_config = TemporalConfig(
    HOST="localhost",
    PORT=7233,
    NAMESPACE="default",
    TASK_QUEUE="metrics-demo",
    ENABLE_METRICS=True,
)


class MetricsWorkflow(BaseWorkflow[str, str]):
    """Workflow with OTel metrics collection."""

    @workflow.run
    async def run(self, name: str) -> str:
        """Process with metrics tracking."""
        self._log_workflow_event("workflow_started", {"name": name})

        result = await self._execute_activity_with_retry(
            greet_activity,
            name,
        )

        self._log_workflow_event("workflow_completed", {"result": result})
        return result


@activity.defn
async def greet_activity(name: str) -> str:
    """Activity with metrics tracking."""
    logger.info("Processing greeting for %s", name)
    await asyncio.sleep(0.1)
    return f"Hello, {name}!"


async def main() -> None:
    """Run workflow with OTLP metrics collection."""
    temporal_adapter = TemporalAdapter(temporal_config)
    worker_manager = TemporalWorkerManager(temporal_config)

    try:
        await worker_manager.start_worker(
            task_queue="metrics-demo",
            workflows=[MetricsWorkflow],
            activities=[greet_activity],
        )
        logger.info("Worker started with OTLP metrics enabled")

        results = []
        for i in range(10):
            result = await temporal_adapter.execute_workflow(
                MetricsWorkflow,
                f"User{i}",
                workflow_id=f"metrics-workflow-{i}",
                task_queue="metrics-demo",
            )
            results.append(result)

        logger.info("Completed %d workflows; metrics exported via OTLP", len(results))

    finally:
        await worker_manager.shutdown_all_workers()
        await temporal_adapter.close()


if __name__ == "__main__":
    asyncio.run(main())
```

### Monitoring Best Practices

1. **Set Alerts**: Alert on high failure rates or latency in your OTLP backend
2. **Track Task Queues**: Monitor task queue depths and worker availability
3. **Workflow Duration**: Alert on workflows exceeding expected execution time
4. **Activity Failures**: Track activity failure patterns for debugging
5. **Worker Health**: Monitor worker task slot usage and availability
6. **Resource Usage**: Correlate Temporal metrics with system resource metrics

### Troubleshooting

If metrics or traces are missing:

1. Verify `OTEL.IS_ENABLED = True` and `METRICS_ENABLED` / `TRACES_ENABLED` as needed
2. Verify `ENABLE_METRICS = True` in `TemporalConfig` for SDK metrics
3. Confirm the OTLP collector is reachable at `OTEL.OTLP_ENDPOINT`
4. Ensure `temporalio` is installed (`archipy[temporalio]`)
5. Check logs for Runtime / TracingInterceptor initialization errors

The Temporal Runtime with OTLP is created lazily on first client connection using
`TemporalRuntimeManager` (singleton). Once created with metrics enabled, the Runtime cannot be
reconfigured in-process (Temporal SDK limitation).

## Temporal SDK Behaviour Notes

Recent `temporalio` releases (1.32 to 1.35) changed behaviour that shows up through the adapter:

- **UUIDs in workflows**: the workflow sandbox blocks the standard library `uuid.uuid7()`, which is not
  deterministic. Inside workflow code, call `workflow.uuid7()` from `temporalio`, which is replay-safe. The adapter
  still uses `uuid.uuid7()` outside workflows to generate a missing `workflow_id` in `start_workflow`.
- **Datetime search attributes**: datetime values passed as `search_attributes` must be timezone-aware, e.g.
  `datetime.now(UTC)`. Since `temporalio` 1.35 a naive datetime raises an error instead of being sent as is.
- **Schedule catchup window**: `SchedulePolicy.catchup_window` now defaults to the server value instead of one year.
  Pass `SchedulePolicy(catchup_window=timedelta(...))` to `create_schedule` when missed runs must be caught up over
  a set window.

## Best Practices

1. **Workflow Design**: Keep workflows as coordinators - let activities handle business logic
2. **Error Handling**: Use specific error types and proper error chains with `raise ... from e`
3. **Transactions**: Use `AtomicActivity` for database operations requiring consistency
4. **Testing**: Mock adapters and activities for unit testing
5. **Configuration**: Use environment-specific configurations for different deployments
6. **Monitoring**: Leverage workflow logging and OTel tracing/metrics
7. **Timeouts**: Set appropriate timeouts for workflows and activities
8. **Retries**: Configure retry policies based on error types and business requirements
9. **Metrics**: Enable `ENABLE_METRICS` with global `OTEL` for production observability

## See Also

- [Error Handling](../error_handling.md) — Exception handling patterns with proper chaining
- [Configuration Management](../config_management.md) — Temporal configuration setup
- [Observability](../observability.md) — OpenTelemetry OTLP traces and metrics
- [BDD Testing](../testing_strategy.md) — Testing workflow operations
- [SQLAlchemy Decorators](../helpers/decorators.md#sqlalchemy-transaction-decorators) — Atomic transaction usage
- BDD feature files — [`temporal_adapter.feature`](https://github.com/SyntaxArc/ArchiPy/blob/master/features/temporal_adapter.feature), [`temporal_adapter_apm.feature`](https://github.com/SyntaxArc/ArchiPy/blob/master/features/temporal_adapter_apm.feature), [`temporal_schedules_errors.feature`](https://github.com/SyntaxArc/ArchiPy/blob/master/features/temporal_schedules_errors.feature)
- [API Reference](../../api_reference/adapters/temporal.md) — Full Temporal adapter API documentation
