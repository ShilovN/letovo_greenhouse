import json
import pytest
from pydantic import ValidationError
from common.schemas import Telemetry, Status

VALID = {'device_id':'greenhouse_01', 'measurement_id':'550e8400-e29b-41d4-a716-446655440000', 'timestamp':1796316540, 'temperature':24.6, 'humidity':67.3, 'rssi':-54}

def test_valid():
    assert Telemetry.model_validate(VALID).humidity == 67.3

def test_invalid_json():
    with pytest.raises(ValidationError): Telemetry.model_validate_json('{')

@pytest.mark.parametrize('field,value', [('humidity',101), ('humidity',-1), ('temperature','24'), ('temperature',float('nan')), ('timestamp',True), ('rssi','-54')])
def test_invalid(field, value):
    with pytest.raises(ValidationError): Telemetry.model_validate({**VALID,field:value})

def test_null_timestamp_and_sensors():
    assert Telemetry.model_validate({**VALID,'timestamp':None,'temperature':None,'humidity':None}).timestamp is None

def test_status():
    with pytest.raises(ValidationError): Status.model_validate({'device_id':'greenhouse_01','status':'bad'})
