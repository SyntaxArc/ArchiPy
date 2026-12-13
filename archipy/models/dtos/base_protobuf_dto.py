"""Base protobuf-backed DTO definitions."""

from typing import TYPE_CHECKING, Any, ClassVar, Self

from archipy.models.dtos.base_dtos import BaseDTO
from archipy.models.errors import ConfigurationError, InternalError, InvalidEntityTypeError

if TYPE_CHECKING:
    from google.protobuf.message import Message
else:
    Message = object

try:
    from google.protobuf.json_format import MessageToDict, ParseDict

    PROTOBUF_AVAILABLE = True
except ImportError:
    PROTOBUF_AVAILABLE = False


class BaseProtobufDTO(BaseDTO):
    """A base DTO that can be converted to and from a Protobuf message.

    Requires the `protobuf` package, included in `archipy[grpc]`. Subclasses set
    `_proto_class` to the corresponding generated message class.
    """

    _proto_class: ClassVar[type[Message] | None] = None

    def __init__(self, *args: Any, **kwargs: Any) -> None:  # noqa: ANN401
        """Initialize BaseProtobufDTO."""
        # Add a check at runtime when someone tries to use the class
        if not PROTOBUF_AVAILABLE:
            raise ConfigurationError(operation="import", reason="protobuf_extra_required")
        super().__init__(*args, **kwargs)

    @classmethod
    def from_proto(cls, request: Message) -> Self:
        """Validate a Protobuf message as this DTO.

        Args:
            request: An instance of the generated message class assigned to `_proto_class`.

        Returns:
            A validated DTO using the original Protobuf field names.

        Raises:
            InternalError: The DTO has no mapped message class.
            InvalidEntityTypeError: The message has a different type.
            ValidationError: A field fails Pydantic validation.
        """
        if cls._proto_class is None:
            raise InternalError(error_code="PROTO_CLASS_NOT_MAPPED", additional_data={"class_name": cls.__name__})

        if not isinstance(request, cls._proto_class):
            raise InvalidEntityTypeError(
                message=f"{cls.__name__}.from_proto expected a different type of request.",
                expected_type=cls._proto_class.__name__,
                actual_type=type(request).__name__,
            )

        input_data = MessageToDict(
            message=request,
            always_print_fields_with_no_presence=True,
            preserving_proto_field_name=True,
        )
        return cls.model_validate(input_data)

    def to_proto(self) -> Message:
        """Build a message from the JSON representation of this DTO.

        Returns:
            A new instance of the mapped Protobuf message class.

        Raises:
            InternalError: The DTO has no mapped message class.
            ParseError: The serialized data does not match the Protobuf schema.
        """
        if self._proto_class is None:
            raise InternalError(
                error_code="PROTO_CLASS_NOT_MAPPED",
                additional_data={"class_name": self.__class__.__name__},
            )

        return ParseDict(self.model_dump(mode="json"), self._proto_class())
