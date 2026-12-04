from uuid import UUID
from pydantic import BaseModel, ConfigDict, Field, StrictInt, field_validator
import math

class Telemetry(BaseModel):
    model_config = ConfigDict(extra='forbid')
    device_id: str = Field(min_length=1, max_length=64, pattern=r'^[a-zA-Z0-9_-]+$')
    measurement_id: UUID
    timestamp: StrictInt | None
    temperature: float | None
    humidity: float | None
    rssi: StrictInt = Field(ge=-150, le=0)

    @field_validator('temperature', 'humidity', mode='before')
    @classmethod
    def numeric(cls, value):
        if value is not None and (isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value)):
            raise ValueError('must be a finite number or null')
        return value

    @field_validator('temperature')
    @classmethod
    def temp_range(cls, value):
        if value is not None and not -80 <= value <= 100:
            raise ValueError('temperature outside supported range')
        return value

    @field_validator('humidity')
    @classmethod
    def humidity_range(cls, value):
        if value is not None and not 0 <= value <= 100:
            raise ValueError('humidity outside 0..100')
        return value

    @field_validator('timestamp')
    @classmethod
    def timestamp_range(cls, value):
        if value is not None and not 0 <= value <= 253402300799:
            raise ValueError('timestamp out of range')
        return value

class Status(BaseModel):
    model_config = ConfigDict(extra='forbid')
    device_id: str
    status: str

    @field_validator('status')
    @classmethod
    def valid_status(cls, value):
        if value not in ('online', 'offline'):
            raise ValueError('invalid status')
        return value
