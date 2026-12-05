"""Define a stop object."""

from typing import Self

from lxml import etree
from pydantic import BaseModel, Field

from ._parsing import (
    DateTimeStr,
    FloatStr,
    IntStr,
    TimeStr,
    YNBool,
    parse_xml_bytes,
    xpath_element,
    xpath_elements,
)

_VEHICLE_LOCATION_XPATH = etree.XPath("//*[local-name()='VehicleLocation']")
_STUDENT_STOP_XPATH = etree.XPath("//*[local-name()='StudentStop']")


class StudentStop(BaseModel):
    """Define a student stop."""

    name: str = Field(repr=False)
    latitude: FloatStr = Field(repr=False)
    longitude: FloatStr = Field(repr=False)
    start_time: TimeStr
    stop_type: str
    substitute_vehicle_name: str
    vehicle_name: str
    stop_id: str = Field(repr=False)
    arrival_time: TimeStr
    time_of_day_id: str
    vehicle_id: str = Field(repr=False)
    esn: str = Field(repr=False)
    tier_start_time: TimeStr
    bus_visibility_start_offset: IntStr

    @classmethod
    def from_element(cls, elem: etree._Element) -> Self:
        """Create from lxml element."""
        return cls(
            name=elem.get("Name", ""),
            latitude=elem.get("Latitude", "0"),
            longitude=elem.get("Longitude", "0"),
            start_time=elem.get("StartTime", "00:00:00"),
            stop_type=elem.get("StopType", ""),
            substitute_vehicle_name=elem.get("SubstituteVehicleName", ""),
            vehicle_name=elem.get("VehicleName", ""),
            stop_id=elem.get("StopId", ""),
            arrival_time=elem.get("ArrivalTime", "00:00:00"),
            time_of_day_id=elem.get("TimeOfDayId", ""),
            vehicle_id=elem.get("VehicleId", ""),
            esn=elem.get("Esn", ""),
            tier_start_time=elem.get("TierStartTime", "00:00:00"),
            bus_visibility_start_offset=elem.get("BusVisibilityStartOffset", "0"),
        )


class VehicleLocation(BaseModel):
    """Define a student vehicle location."""

    name: str = Field(repr=False)
    latitude: FloatStr = Field(repr=False)
    longitude: FloatStr = Field(repr=False)
    log_time: DateTimeStr
    ignition: YNBool
    latent: YNBool
    time_zone_offset: IntStr
    heading: str
    speed: IntStr
    address: str = Field(repr=False)
    message_code: IntStr
    display_on_map: YNBool

    @classmethod
    def from_element(cls, elem: etree._Element) -> Self:
        """Create from lxml element."""
        return cls(
            name=elem.get("Name", ""),
            latitude=elem.get("Latitude", "0"),
            longitude=elem.get("Longitude", "0"),
            log_time=elem.get("LogTime", ""),
            ignition=elem.get("Ignition", "N"),
            latent=elem.get("Latent", "N"),
            time_zone_offset=elem.get("TimeZoneOffset", "0"),
            heading=elem.get("Heading", ""),
            speed=elem.get("Speed", "0"),
            address=elem.get("Address", ""),
            message_code=elem.get("MessageCode", "0"),
            display_on_map=elem.get("DisplayOnMap", "N"),
        )


class StopResponse(BaseModel):
    """Define a stop object."""

    vehicle_location: VehicleLocation | None
    student_stops: list[StudentStop]

    @classmethod
    def from_root(cls, root: etree._Element) -> Self:
        """Create a new instance from a parsed XML root element."""
        vehicle_elem = xpath_element(root, _VEHICLE_LOCATION_XPATH)
        vehicle_location = (
            VehicleLocation.from_element(vehicle_elem)
            if vehicle_elem is not None
            else None
        )

        stop_elements = xpath_elements(root, _STUDENT_STOP_XPATH)
        student_stops = [StudentStop.from_element(e) for e in stop_elements]

        return cls(vehicle_location=vehicle_location, student_stops=student_stops)

    @classmethod
    def from_bytes(cls, response_bytes: bytes) -> Self:
        """Create a new instance from XML bytes."""
        return cls.from_root(parse_xml_bytes(response_bytes))

    @classmethod
    def from_text(cls, response_text: str) -> Self:
        """Create a new instance from text."""
        return cls.from_bytes(response_text.encode())
