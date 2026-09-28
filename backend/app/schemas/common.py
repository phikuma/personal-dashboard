from datetime import datetime
from typing import Annotated
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator


def valid_zone(value):
    if value is not None:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError("Invalid IANA timezone") from exc
    return value


Timezone = Annotated[str, AfterValidator(valid_zone)]
Name = Annotated[str, Field(min_length=1, max_length=500)]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")

    @model_validator(mode="after")
    def reject_nulls(self):
        for key in self.model_fields_set:
            field = type(self).model_fields[key]
            if getattr(self, key) is None and field.json_schema_extra == {"nonnullable": True}:
                raise ValueError(f"{key} cannot be null")
        return self


class Output(BaseModel):
    # Response fields with defaults are still always present, so mark them required in OpenAPI.
    model_config = ConfigDict(
        from_attributes=True, json_schema_serialization_defaults_required=True
    )


class EntityOut(Output):
    id: str
    created_at: datetime
    updated_at: datetime


class Move(Input):
    prev_id: str | None = None
    next_id: str | None = None


class Result(Output):
    ok: bool = True
