"""Define a stop object."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Self

from lxml import etree
from pydantic import Field, model_validator

from ._parsing import (
    NSMAP,
    ImmutableModel,
    IntStr,
    OptionalDateTimeStr,
    OptionalFloatStr,
    OptionalTimeStr,
    XmlModel,
    YNBool,
    xpath_elements,
)

if TYPE_CHECKING:
    from lxml.etree import _Element

_LOGGER = logging.getLogger(__name__)

MAX_STUDENT_STOPS = 500

_GET_STOPS_XPATH = etree.XPath(
    "./api:GetStudentStopsAndScans/api:GetStudentStops", namespaces=NSMAP
)
_VEHICLE_LOCATION_XPATH = etree.XPath("./api:VehicleLocation", namespaces=NSMAP)
_STUDENT_STOP_XPATH = etree.XPath(
    "./api:StudentStops/api:StudentStop", namespaces=NSMAP
)


class _CoordinateModel(ImmutableModel):
    """Base model enforcing complete latitude/longitude coordinate pairs."""

    latitude: OptionalFloatStr = Field(default=None, ge=-90.0, le=90.0, repr=False)
    longitude: OptionalFloatStr = Field(default=None, ge=-180.0, le=180.0, repr=False)

    @model_validator(mode="after")
    def _validate_coordinate_pair(self) -> Self:
        """Ensure latitude and longitude are either both present or both None."""
        if (self.latitude is None) != (self.longitude is None):
            msg = "latitude and longitude must either both be set or both be None."
            raise ValueError(msg)
        return self


class StudentStop(_CoordinateModel):
    """Define a student stop."""

    name: str = Field(repr=False)
    start_time: OptionalTimeStr = None
    stop_type: str
    substitute_vehicle_name: str = Field(repr=False)
    vehicle_name: str = Field(repr=False)
    stop_id: str = Field(repr=False)
    arrival_time: OptionalTimeStr = None
    time_of_day_id: str
    vehicle_id: str = Field(repr=False)
    esn: str = Field(repr=False)
    tier_start_time: OptionalTimeStr = None
    bus_visibility_start_offset: IntStr

    @classmethod
    def from_element(cls, elem: _Element) -> Self:
        """Create from lxml element."""
        return cls.model_validate(
            {
                "name": elem.get("Name", ""),
                "latitude": elem.get("Latitude", ""),
                "longitude": elem.get("Longitude", ""),
                "start_time": elem.get("StartTime", ""),
                "stop_type": elem.get("StopType", ""),
                "substitute_vehicle_name": elem.get("SubstituteVehicleName", ""),
                "vehicle_name": elem.get("VehicleName", ""),
                "stop_id": elem.get("StopId", ""),
                "arrival_time": elem.get("ArrivalTime", ""),
                "time_of_day_id": elem.get("TimeOfDayId", ""),
                "vehicle_id": elem.get("VehicleId", ""),
                "esn": elem.get("Esn", ""),
                "tier_start_time": elem.get("TierStartTime", ""),
                "bus_visibility_start_offset": elem.get(
                    "BusVisibilityStartOffset", "0"
                ),
            }
        )


class VehicleLocation(_CoordinateModel):
    """Define a student vehicle location."""

    name: str = Field(repr=False)
    log_time: OptionalDateTimeStr = None
    ignition: YNBool
    latent: YNBool
    time_zone_offset: IntStr = Field(ge=-12, le=14)
    heading: str
    speed: IntStr = Field(ge=0)
    address: str = Field(repr=False)
    message_code: IntStr
    display_on_map: YNBool

    @classmethod
    def from_element(cls, elem: _Element) -> Self:
        """Create from lxml element."""
        return cls.model_validate(
            {
                "name": elem.get("Name", ""),
                "latitude": elem.get("Latitude", ""),
                "longitude": elem.get("Longitude", ""),
                "log_time": elem.get("LogTime", ""),
                "ignition": elem.get("Ignition", "N"),
                "latent": elem.get("Latent", "N"),
                "time_zone_offset": elem.get("TimeZoneOffset", "0"),
                "heading": elem.get("Heading", "").strip(),
                "speed": elem.get("Speed", "0"),
                "address": elem.get("Address", ""),
                "message_code": elem.get("MessageCode", "0"),
                "display_on_map": elem.get("DisplayOnMap", "N"),
            }
        )


class StopResponse(XmlModel):
    """Define a stop object."""

    vehicle_location: VehicleLocation | None
    student_stops: tuple[StudentStop, ...]

    @classmethod
    def from_api_root(cls, api_root: _Element) -> Self:
        """Create a new instance from a validated SynoviaApi XML element."""
        stops_containers = xpath_elements(api_root, _GET_STOPS_XPATH)
        if len(stops_containers) != 1:
            msg = "Missing or ambiguous GetStudentStops payload in API response."
            raise ValueError(msg)
        stops_container = stops_containers[0]

        vehicle_elems = xpath_elements(stops_container, _VEHICLE_LOCATION_XPATH)
        if len(vehicle_elems) > 1:
            _LOGGER.warning(
                "Multiple VehicleLocation elements received (%d); using first.",
                len(vehicle_elems),
            )
        vehicle_location = (
            VehicleLocation.from_element(vehicle_elems[0]) if vehicle_elems else None
        )

        stop_elements = xpath_elements(stops_container, _STUDENT_STOP_XPATH)
        if len(stop_elements) > MAX_STUDENT_STOPS:
            msg = "Too many StudentStop elements in API response."
            raise ValueError(msg)
        student_stops = tuple(StudentStop.from_element(e) for e in stop_elements)

        return cls(vehicle_location=vehicle_location, student_stops=student_stops)
