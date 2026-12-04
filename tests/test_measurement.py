import pytest
from backend.measurement_service import process_telemetry
from tests.test_schemas import VALID
import json

@pytest.mark.asyncio
async def test_mismatched_device_rejected_before_database():
    with pytest.raises(ValueError, match='does not match'):
        await process_telemetry('another', json.dumps(VALID).encode())
