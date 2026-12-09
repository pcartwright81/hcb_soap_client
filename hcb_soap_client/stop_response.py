"""Define a stop object."""

from __future__ import annotations

from typing import TYPE_CHECKING, Self

from lxml import etree
from pydantic import BaseModel, Field

from ._parsing import (
    FloatStr,
    IntStr,
    OptionalDateTimeStr,
    TimeStr,
    YNBool,
    _XmlModel,
    xpath_element,
    xpath_elements,
)

if TYPE_CHECKING:
    from lxml.etree import _Element

_VEHICLE_LOCATION_XPATH = etree.XPath("//*[local-name()='VehicleLocation']")
_STUDENT_STOP_XPATH = etree.XPath("//*[local-name()='StudentStop']")


class StudentStop(BaseModel):
    """Define a student stop."""

    name: str = Field(repr=False)
    latitude: FloatStr = Field(ge=-90.0, le=90.0, repr=False)
    longitude: FloatStr = Field(ge=-180.0, le=180.0, repr=False)
    start_time: TimeStr
    stop_type: str
    substitute_vehicle_name: str = Field(repr=False)
    vehicle_name: str = Field(repr=False)
    stop_id: str = Field(repr=False)
    arrival_time: TimeStr
    time_of_day_id: str
    vehicle_id: str = Field(repr=False)
    esn: str = Field(repr=False)
    tier_start_time: TimeStr
    bus_visibility_start_offset: IntStr

    @classmethod
    def _from_element(cls, elem: _Element) -> Self:
        """Create from lxml element."""
        return cls.model_validate(
            {
                "name": elem.get("Name", ""),
                "latitude": elem.get("Latitude", "0"),
                "longitude": elem.get("Longitude", "0"),
                "start_time": elem.get("StartTime", "00:00:00"),
                "stop_type": elem.get("StopType", ""),
                "substitute_vehicle_name": elem.get("SubstituteVehicleName", ""),
                "vehicle_name": elem.get("VehicleName", ""),
                "stop_id": elem.get("StopId", ""),
                "arrival_time": elem.get("ArrivalTime", "00:00:00"),
                "time_of_day_id": elem.get("TimeOfDayId", ""),
                "vehicle_id": elem.get("VehicleId", ""),
                "esn": elem.get("Esn", ""),
                "tier_start_time": elem.get("TierStartTime", "00:00:00"),
                "bus_visibility_start_offset": elem.get(
                    "BusVisibilityStartOffset", "0"
                ),
            }
        )


class VehicleLocation(BaseModel):
    """Define a student vehicle location."""

    name: str = Field(repr=False)
    latitude: FloatStr = Field(ge=-90.0, le=90.0, repr=False)
    longitude: FloatStr = Field(ge=-180.0, le=180.0, repr=False)
    log_time: OptionalDateTimeStr = None
    ignition: YNBool
    latent: YNBool
    time_zone_offset: IntStr
    heading: str
    speed: IntStr
    address: str = Field(repr=False)
    message_code: IntStr
    display_on_map: YNBool

    @classmethod
    def _from_element(cls, elem: _Element) -> Self:
        """Create from lxml element."""
        return cls.model_validate(
            {
                "name": elem.get("Name", ""),
                "latitude": elem.get("Latitude", "0"),
                "longitude": elem.get("Longitude", "0"),
                "log_time": elem.get("LogTime", ""),
                "ignition": elem.get("Ignition", "N"),
                "latent": elem.get("Latent", "N"),
                "time_zone_offset": elem.get("TimeZoneOffset", "0"),
                "heading": elem.get("Heading", ""),
                "speed": elem.get("Speed", "0"),
                "address": elem.get("Address", ""),
                "message_code": elem.get("MessageCode", "0"),
                "display_on_map": elem.get("DisplayOnMap", "N"),
            }
        )


class StopResponse(_XmlModel):
    """Define a stop object."""

    vehicle_location: VehicleLocation | None
    student_stops: list[StudentStop]

    @classmethod
    def _from_root(cls, root: _Element) -> Self:
        """Create a new instance from a parsed XML root element."""
        vehicle_elem = xpath_element(root, _VEHICLE_LOCATION_XPATH)
        vehicle_location = (
            VehicleLocation._from_element(vehicle_elem)  # noqa: SLF001
            if vehicle_elem is not None
            else None
        )

        stop_elements = xpath_elements(root, _STUDENT_STOP_XPATH)
        student_stops = [
            StudentStop._from_element(e)  # noqa: SLF001
            for e in stop_elements
        ]

        return cls(vehicle_location=vehicle_location, student_stops=student_stops)
