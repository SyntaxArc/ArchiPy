---
title: Protobuf DTOs
description: Generate a Python message, validate it with BaseProtobufDTO and check that all fields survive a round trip.
---

# Protobuf DTOs

Convert a generated Protobuf message into a Pydantic DTO and back. The final check compares
the entire message, including a timestamp and a default-valued boolean. No gRPC server is required.

## Overview

[`BaseProtobufDTO.from_proto()`](../../api_reference/models/dtos.md#archipy.models.dtos.base_protobuf_dto.BaseProtobufDTO.from_proto)
checks the message type and validates its fields with Pydantic. `to_proto()` converts the DTO’s JSON
representation into a new message of the class named by `_proto_class`.

## Prerequisites

In a Python 3.14+ project, install the runtime and a development copy of the Protobuf compiler.

```bash
uv add "archipy[grpc]"
uv add --dev protoc-wheel-0
```

If you already have a compatible `protoc` on your path, skip the second command.
For message conversion alone, `uv add archipy protobuf` supplies the runtime without the gRPC stack.

## Basic Usage

### 1. Define Your Protobuf Message

Save the following as `user.proto`. The `created_at` field holds whole seconds since the Unix epoch.

```protobuf
syntax = "proto3";

package user;

message User {
  string id = 1;
  string username = 2;
  string email = 3;
  string first_name = 4;
  string last_name = 5;
  bool is_active = 6;
  int64 created_at = 7;
}

message UserList {
  repeated User users = 1;
  int32 total_count = 2;
}
```

### 2. Generate Python Code

Run the compiler in the directory containing `user.proto`.

```bash
uv run protoc --python_out=. user.proto
```

You should now have `user_pb2.py` with both `User` and `UserList`. Regenerate this file whenever
you change the schema.

### 3. Create Your DTO

Save this as `user_dto.py` beside the generated module. Match the names in `user.proto`.
Keep `created_at` as an integer so the value written back to the message stays in seconds.

```python
# user_dto.py
from typing import ClassVar

from pydantic import Field

from archipy.models.dtos.base_protobuf_dto import BaseProtobufDTO
from user_pb2 import User as UserProto


class UserProtobufDTO(BaseProtobufDTO):
    """Validated fields of a user message."""

    _proto_class: ClassVar[type[UserProto]] = UserProto

    id: str = Field(min_length=1)
    username: str
    email: str
    first_name: str
    last_name: str
    is_active: bool
    created_at: int
```

### 4. Convert Between Formats

Save this as `round_trip.py`. Omitting `is_active` exercises the default value of a proto3 boolean.

```python
# round_trip.py
import logging

from user_dto import UserProtobufDTO
from user_pb2 import User

logging.basicConfig(level=logging.INFO, format="%(message)s")
logger = logging.getLogger(__name__)

original = User(
    id="42",
    username="ada",
    email="ada@example.com",
    first_name="Ada",
    last_name="Lovelace",
    created_at=1_700_000_000,
)
dto = UserProtobufDTO.from_proto(original)
assert dto.is_active is False
assert dto.created_at == 1_700_000_000
assert dto.to_proto() == original
logger.info("Round trip passed for user %s", dto.id)
```

Run `uv run python round_trip.py`. Expect `Round trip passed for user 42`.
Try changing the ID to an empty string. The `min_length` rule rejects the message before conversion back to Protobuf.

## Advanced Usage

### Custom Field Mapping

If your application needs a datetime, convert the timestamp at the boundary. A plain property keeps
the serialized field an integer and avoids adding an unknown field to the outgoing message.

```python
from datetime import UTC, datetime

from user_dto import UserProtobufDTO


class TimestampedUserDTO(UserProtobufDTO):
    """Expose the creation time as a UTC datetime."""

    @property
    def created_datetime(self) -> datetime:
        """Convert whole Unix seconds to UTC."""
        return datetime.fromtimestamp(self.created_at, tz=UTC)
```

### Nested DTOs

For a repeated message, use a list of the corresponding DTO. Pydantic validates each item.

```python
from typing import ClassVar

from archipy.models.dtos.base_protobuf_dto import BaseProtobufDTO
from user_dto import UserProtobufDTO
from user_pb2 import User, UserList


class UserListProtobufDTO(BaseProtobufDTO):
    """A page of users and its total count."""

    _proto_class: ClassVar[type[UserList]] = UserList

    users: list[UserProtobufDTO]
    total_count: int


page = UserList(users=[User(id="42", username="ada")], total_count=1)
result = UserListProtobufDTO.from_proto(page)
assert result.users[0].username == "ada"
assert result.to_proto() == page
```

### Error Handling

| Failure | Exception | Check |
|---|---|---|
| Construct a DTO without the Protobuf runtime | `ConfigurationError` | Install `protobuf` or `archipy[grpc]` |
| Convert without assigning `_proto_class` | `InternalError` | Map the DTO to its generated message class |
| Pass a different message type to `from_proto()` | `InvalidEntityTypeError` | Compare the input type with `_proto_class` |
| Pass a message that violates a DTO constraint | `pydantic.ValidationError` | Check the field path and the validation rule |

## Best Practices

- Use `ClassVar` for `_proto_class` so it stays out of the serialized payload.
- Give fields with explicit presence a default in the DTO if the sender may omit them.
- Check both directions after a schema change. A successful read alone can miss a write-side type mismatch.

## Integration with Services

### gRPC Service Example

For a generated unary method that takes and returns a `User`, convert at the service boundary.
The following function accepts the RPC callable so it can also run locally.

```python
from collections.abc import Callable

from user_dto import UserProtobufDTO
from user_pb2 import User


def create_user(request: UserProtobufDTO, rpc: Callable[[User], User]) -> UserProtobufDTO:
    """Validate the reply from a unary CreateUser call."""
    message = request.to_proto()
    assert isinstance(message, User)
    return UserProtobufDTO.from_proto(rpc(message))
```

Pass `stub.CreateUser` from your own generated service. The sample schema defines messages only.

## Testing

### Unit Tests

To check the conversion with Behave, install `uv add --dev "archipy[behave]"` and save the next two
files alongside your project’s Python modules, using the paths shown.

```gherkin
# features/user_message.feature
Feature: User messages

  Scenario: Preserve the creation timestamp
    Given a user created at 1700000000
    When I convert the message to a DTO and back
    Then the returned timestamp is 1700000000
```

```python
# features/steps/user_message_steps.py
from behave import given, then, when
from behave.runner import Context

from user_dto import UserProtobufDTO
from user_pb2 import User


@given("a user created at {seconds:d}")
def make_user(context: Context, seconds: int) -> None:
    """Create the input message."""
    context.user = User(id="42", created_at=seconds)


@when("I convert the message to a DTO and back")
def convert_user(context: Context) -> None:
    """Round-trip the generated message."""
    context.result = UserProtobufDTO.from_proto(context.user).to_proto()


@then("the returned timestamp is {seconds:d}")
def check_timestamp(context: Context, seconds: int) -> None:
    """Verify that the unit and value survived conversion."""
    assert context.result.created_at == seconds
```

Run `uv run python -m behave features/user_message.feature`. Expect one passing scenario.

## Troubleshooting

### Common Issues

- If Python cannot import `user_pb2`, run the compiler again from the directory containing `user.proto`.
- If a date fails on output, compare the field’s JSON representation with the schema. An ISO date string
  cannot populate the `int64` timestamp used here.

### Debug Tips

Inspect the field names with `UserProtobufDTO.model_fields.keys()` and `User.DESCRIPTOR.fields_by_name.keys()`.
Avoid logging message contents that may contain personal data.

## See Also

- [Base Protobuf DTO](../../api_reference/models/dtos.md#base-protobuf-dto)
- [Error handling](../error_handling.md)
- [BDD testing](../testing_strategy.md)
