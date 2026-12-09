"""Test the stop response."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, time

import pytest
from lxml import etree

from hcb_soap_client import StopResponse, VehicleLocation
from hcb_soap_client._parsing import (
    parse_datetime_str,
    parse_float_str,
    parse_int_str,
    parse_optional_datetime_str,
    parse_optional_float_str,
    parse_optional_time_str,
    parse_soap_envelope,
    parse_time_str,
    parse_xml_bytes,
    parse_yn_bool,
    xpath_elements,
)
from hcb_soap_client.stop_response import MAX_STUDENT_STOPS
from tests import read_file


def test_stop_response_from_dict_am() -> None:
    """Test parsing AM stop response."""
    response_text = read_file("s1158_AM.xml")

    stop_response = StopResponse.from_text(response_text)
    assert isinstance(stop_response.student_stops, tuple)
    assert isinstance(hash(stop_response), int)
    assert stop_response.vehicle_location is not None
    assert stop_response.vehicle_location.name == "20-05"
    assert stop_response.vehicle_location.latitude == 34.7902536
    assert stop_response.vehicle_location.longitude == -86.782654999999991
    assert stop_response.vehicle_location.log_time == datetime(2024, 10, 31, 7, 0)
    assert not stop_response.vehicle_location.ignition
    assert not stop_response.vehicle_location.latent
    assert stop_response.vehicle_location.time_zone_offset == -1
    assert stop_response.vehicle_location.heading == "E"
    assert stop_response.vehicle_location.speed == 35
    assert stop_response.vehicle_location.address == "Endeavor Elementary School"
    assert stop_response.vehicle_location.message_code == 2
    assert not stop_response.vehicle_location.display_on_map
    assert len(stop_response.student_stops) == 2
    assert stop_response.student_stops[0].name == "Endeavor Elementary School (AM)"
    assert stop_response.student_stops[0].latitude == 34.790386
    assert stop_response.student_stops[0].longitude == -86.784177
    assert stop_response.student_stops[0].start_time == time(7, 0, 0)
    assert stop_response.student_stops[0].stop_type == "School"
    assert stop_response.student_stops[0].substitute_vehicle_name == ""
    assert stop_response.student_stops[0].vehicle_name == "20-05"
    assert (
        stop_response.student_stops[0].stop_id == "275FD0B6-3836-4FAE-A185-14C0C1ED861D"
    )
    assert stop_response.student_stops[0].arrival_time == time(6, 0, 0)
    assert (
        stop_response.student_stops[0].time_of_day_id
        == "55632A13-35C5-4169-B872-F5ABDC25DF6A"
    )
    assert (
        stop_response.student_stops[0].vehicle_id
        == "546DE805-C8DF-4464-B6FE-9DB2D05BA9DD"
    )
    assert stop_response.student_stops[0].esn == "123456"
    assert stop_response.student_stops[0].tier_start_time == time(5, 42, 0)
    assert stop_response.student_stops[0].bus_visibility_start_offset == 0
    assert stop_response.student_stops[1].name == "Circle K (AM)"
    assert stop_response.student_stops[1].latitude == 34.807730
    assert stop_response.student_stops[1].longitude == -86.749860
    assert stop_response.student_stops[1].start_time == time(7, 0, 0)
    assert stop_response.student_stops[1].stop_type == "Stop"
    assert stop_response.student_stops[1].substitute_vehicle_name == ""
    assert stop_response.student_stops[1].vehicle_name == "20-05"
    assert (
        stop_response.student_stops[1].stop_id == "CBD14468-96E3-4648-9DBA-F0B8687A02BC"
    )
    assert stop_response.student_stops[1].arrival_time == time(6, 5, 0)
    assert (
        stop_response.student_stops[1].time_of_day_id
        == "55632A13-35C5-4169-B872-F5ABDC25DF6A"
    )
    assert (
        stop_response.student_stops[1].vehicle_id
        == "546DE805-C8DF-4464-B6FE-9DB2D05BA9DD"
    )
    assert stop_response.student_stops[1].esn == "123456"
    assert stop_response.student_stops[1].tier_start_time == time(5, 42, 0)
    assert stop_response.student_stops[1].bus_visibility_start_offset == 0


def test_stop_response_from_dict_pm() -> None:
    """Test parsing PM stop response."""
    response_text = read_file("s1158_PM.xml")
    stop_response = StopResponse.from_text(response_text)
    assert stop_response.vehicle_location is not None
    assert stop_response.vehicle_location.name == "20-05"
    assert stop_response.vehicle_location.latitude == 34.7902536
    assert stop_response.vehicle_location.longitude == -86.782654999999991
    assert stop_response.vehicle_location.log_time == datetime(2024, 10, 31, 7, 0)
    assert not stop_response.vehicle_location.ignition
    assert not stop_response.vehicle_location.latent
    assert stop_response.vehicle_location.time_zone_offset == -1
    assert stop_response.vehicle_location.heading == "E"
    assert stop_response.vehicle_location.speed == 35
    assert stop_response.vehicle_location.address == "Endeavor Elementary School"
    assert stop_response.vehicle_location.message_code == 2
    assert not stop_response.vehicle_location.display_on_map
    assert len(stop_response.student_stops) == 2
    assert stop_response.student_stops[0].name == "Endeavor Elementary School PM"
    assert stop_response.student_stops[0].latitude == 34.790386
    assert stop_response.student_stops[0].longitude == -86.784177
    assert stop_response.student_stops[0].start_time == time(7, 0, 0)
    assert stop_response.student_stops[0].stop_type == "School"
    assert stop_response.student_stops[0].substitute_vehicle_name == ""
    assert stop_response.student_stops[0].vehicle_name == "20-05"
    assert (
        stop_response.student_stops[0].stop_id == "9A361D75-F0BA-4F7D-94ED-BE6838BFAA6B"
    )
    assert stop_response.student_stops[0].arrival_time == time(6, 0, 0)
    assert (
        stop_response.student_stops[0].time_of_day_id
        == "6E7A050E-0295-4200-8EDC-3611BB5DE1C1"
    )
    assert (
        stop_response.student_stops[0].vehicle_id
        == "546DE805-C8DF-4464-B6FE-9DB2D05BA9DD"
    )
    assert stop_response.student_stops[0].esn == "123456"
    assert stop_response.student_stops[0].tier_start_time == time(5, 42, 0)
    assert stop_response.student_stops[0].bus_visibility_start_offset == 0
    assert stop_response.student_stops[1].name == "Circle K (PM)"
    assert stop_response.student_stops[1].latitude == 34.807730
    assert stop_response.student_stops[1].longitude == -86.749860
    assert stop_response.student_stops[1].start_time == time(7, 0, 0)
    assert stop_response.student_stops[1].stop_type == "Stop"
    assert stop_response.student_stops[1].substitute_vehicle_name == ""
    assert stop_response.student_stops[1].vehicle_name == "20-05"
    assert (
        stop_response.student_stops[1].stop_id == "D67ADB46-0D81-4E9F-9520-B5569098A9D2"
    )
    assert stop_response.student_stops[1].arrival_time == time(6, 5, 0)
    assert (
        stop_response.student_stops[1].time_of_day_id
        == "6E7A050E-0295-4200-8EDC-3611BB5DE1C1"
    )
    assert (
        stop_response.student_stops[1].vehicle_id
        == "546DE805-C8DF-4464-B6FE-9DB2D05BA9DD"
    )
    assert stop_response.student_stops[1].esn == "123456"
    assert stop_response.student_stops[1].tier_start_time == time(5, 42, 0)
    assert stop_response.student_stops[1].bus_visibility_start_offset == 0


def test_vehicle_location_empty_attrs_and_roundtrip() -> None:
    """Empty/blank attributes become None for coords/times and round-trip cleanly."""
    xml = (
        '<SynoviaApi xmlns="Synovia.Api"><Status Code="0" />'
        "<GetStudentStopsAndScans><GetStudentStops>"
        '<VehicleLocation Name="20-05" Latitude="  " Longitude="" '
        'LogTime="" Ignition="Y" Latent="Yes" '
        'TimeZoneOffset=" " Heading=" N " Speed="" Address="Main St" '
        'MessageCode="" DisplayOnMap="true" />'
        '<StudentStops><StudentStop Name="Stop 1" Latitude="" Longitude="" '
        'StartTime="" ArrivalTime="07:00:00.500" TierStartTime="06:30" '
        'StopType="Stop" SubstituteVehicleName="20-99" VehicleName="20-05" '
        'StopId="1" TimeOfDayId="AM" VehicleId="V1" Esn="E1" '
        'BusVisibilityStartOffset=" " /></StudentStops>'
        "</GetStudentStops></GetStudentStopsAndScans></SynoviaApi>"
    )
    stop_response = StopResponse.from_text(xml)
    assert stop_response.vehicle_location is not None
    loc = stop_response.vehicle_location
    assert loc.latitude is None
    assert loc.longitude is None
    assert loc.log_time is None
    assert loc.time_zone_offset == 0
    assert loc.heading == "N"
    assert loc.speed == 0
    assert loc.message_code == 0
    assert loc.ignition is True
    assert loc.latent is True
    assert loc.display_on_map is True

    assert len(stop_response.student_stops) == 1
    assert stop_response.student_stops[0].latitude is None
    assert stop_response.student_stops[0].longitude is None
    assert stop_response.student_stops[0].start_time is None
    assert stop_response.student_stops[0].arrival_time == time(7, 0, 0, 500000)
    assert stop_response.student_stops[0].tier_start_time == time(6, 30, 0)
    assert stop_response.student_stops[0].bus_visibility_start_offset == 0

    # Round-trip through model_dump() must preserve booleans and optional fields
    restored = VehicleLocation.model_validate(loc.model_dump())
    assert restored == loc
    assert restored.ignition is True
    assert restored.display_on_map is True
    assert restored.log_time is None
    assert restored.latitude is None


def test_stop_response_missing_container_and_multiple_vehicles(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Missing/ambiguous GetStudentStops raise ValueError; multiple vehicles warn."""
    with pytest.raises(ValueError, match="GetStudentStops"):
        StopResponse.from_text(
            '<SynoviaApi xmlns="Synovia.Api"><Status Code="0" /></SynoviaApi>'
        )

    with pytest.raises(ValueError, match="GetStudentStops"):
        StopResponse.from_text(
            '<SynoviaApi xmlns="Synovia.Api"><Status Code="0" />'
            "<GetStudentStopsAndScans><GetStudentStops /><GetStudentStops />"
            "</GetStudentStopsAndScans></SynoviaApi>"
        )

    xml_empty = (
        '<SynoviaApi xmlns="Synovia.Api"><Status Code="0" />'
        "<GetStudentStopsAndScans><GetStudentStops /></GetStudentStopsAndScans>"
        "</SynoviaApi>"
    )
    empty = StopResponse.from_text(xml_empty)
    assert empty.vehicle_location is None
    assert empty.student_stops == ()

    xml_multi = (
        '<SynoviaApi xmlns="Synovia.Api"><Status Code="0" />'
        "<GetStudentStopsAndScans><GetStudentStops>"
        '<VehicleLocation Name="V1" /><VehicleLocation Name="V2" />'
        "</GetStudentStops></GetStudentStopsAndScans></SynoviaApi>"
    )
    with caplog.at_level(logging.WARNING):
        multi = StopResponse.from_text(xml_multi)
    assert multi.vehicle_location is not None
    assert multi.vehicle_location.name == "V1"
    assert "Multiple VehicleLocation" in caplog.text

    too_many_stops = "<StudentStop />" * (MAX_STUDENT_STOPS + 1)
    with pytest.raises(ValueError, match="Too many StudentStop"):
        StopResponse.from_text(
            '<SynoviaApi xmlns="Synovia.Api"><Status Code="0" />'
            "<GetStudentStopsAndScans><GetStudentStops>"
            f"<StudentStops>{too_many_stops}</StudentStops>"
            "</GetStudentStops></GetStudentStopsAndScans></SynoviaApi>"
        )


def test_stop_response_redacts_pii_in_repr() -> None:
    """Ensure sensitive stop and vehicle fields are excluded from repr()."""
    stop_response = StopResponse.from_text(read_file("s1158_AM.xml"))
    rendered = repr(stop_response)
    assert "Endeavor Elementary School" not in rendered
    assert "34.7902536" not in rendered
    assert "-86.782654999999991" not in rendered
    assert "275FD0B6-3836-4FAE-A185-14C0C1ED861D" not in rendered
    assert "20-05" not in rendered


def test_stop_response_rejects_out_of_range_and_partial_coords() -> None:
    """Out-of-range values and half-missing coordinate pairs fail validation."""
    with pytest.raises(ValueError, match="latitude"):
        StopResponse.from_text(
            '<SynoviaApi xmlns="Synovia.Api"><Status Code="0" />'
            "<GetStudentStopsAndScans><GetStudentStops>"
            '<VehicleLocation Latitude="95.0" Longitude="0" />'
            "</GetStudentStops></GetStudentStopsAndScans></SynoviaApi>"
        )
    with pytest.raises(ValueError, match="longitude"):
        StopResponse.from_text(
            '<SynoviaApi xmlns="Synovia.Api"><Status Code="0" />'
            "<GetStudentStopsAndScans><GetStudentStops><StudentStops>"
            '<StudentStop Latitude="0" Longitude="-190.0" />'
            "</StudentStops></GetStudentStops></GetStudentStopsAndScans></SynoviaApi>"
        )
    with pytest.raises(ValueError, match="both be set"):
        StopResponse.from_text(
            '<SynoviaApi xmlns="Synovia.Api"><Status Code="0" />'
            "<GetStudentStopsAndScans><GetStudentStops>"
            '<VehicleLocation Latitude="34.79" Longitude="" />'
            "</GetStudentStops></GetStudentStopsAndScans></SynoviaApi>"
        )
    with pytest.raises(ValueError, match="both be set"):
        StopResponse.from_text(
            '<SynoviaApi xmlns="Synovia.Api"><Status Code="0" />'
            "<GetStudentStopsAndScans><GetStudentStops><StudentStops>"
            '<StudentStop Latitude="" Longitude="-86.78" />'
            "</StudentStops></GetStudentStops></GetStudentStopsAndScans></SynoviaApi>"
        )
    with pytest.raises(ValueError, match="speed"):
        StopResponse.from_text(
            '<SynoviaApi xmlns="Synovia.Api"><Status Code="0" />'
            "<GetStudentStopsAndScans><GetStudentStops>"
            '<VehicleLocation Speed="-5" />'
            "</GetStudentStops></GetStudentStopsAndScans></SynoviaApi>"
        )
    with pytest.raises(ValueError, match="time_zone_offset"):
        StopResponse.from_text(
            '<SynoviaApi xmlns="Synovia.Api"><Status Code="0" />'
            "<GetStudentStopsAndScans><GetStudentStops>"
            '<VehicleLocation TimeZoneOffset="20" />'
            "</GetStudentStops></GetStudentStopsAndScans></SynoviaApi>"
        )


def test_parsing_edge_cases_and_xxe_hardening() -> None:
    """Verify time, bool, numeric, datetime, XML DTD hardening, and XPath helpers."""
    # Time parsing
    assert parse_time_str(time(7, 30, 0)) == time(7, 30, 0)
    assert parse_time_str("07:30") == time(7, 30, 0)
    assert parse_time_str("07:30:15.250") == time(7, 30, 15, 250000)
    assert parse_optional_time_str(None) is None
    assert parse_optional_time_str("   ") is None
    assert parse_optional_time_str("07:30") == time(7, 30, 0)
    for bad_time in (
        "",
        "   ",
        "12",
        "99:99",
        "07:30:00+02:00",
        time(7, 30, tzinfo=UTC),
        123,
        datetime(2024, 1, 1),
    ):
        with pytest.raises(ValueError, match="Invalid time format"):
            parse_time_str(bad_time)

    # Boolean parsing
    assert parse_yn_bool(True) is True  # noqa: FBT003
    assert parse_yn_bool("Y") is True
    assert parse_yn_bool("yes") is True
    assert parse_yn_bool("1") is True
    assert parse_yn_bool("N") is False
    assert parse_yn_bool("false") is False
    assert parse_yn_bool("") is False
    for bad_bool in ("YELLOW", "maybe", 1, None):
        with pytest.raises(ValueError, match="Invalid boolean value"):
            parse_yn_bool(bad_bool)

    # Numeric parsing (sanitized errors, bounded digits, no underscores)
    assert parse_int_str("") == 0
    assert parse_int_str("  ") == 0
    assert parse_int_str("-42") == -42
    assert parse_int_str(42) == 42
    for bad_int in (True, None, 3.14, "PRIVATE_INT", "1_000", "9" * 20, 10**20):
        with pytest.raises(ValueError, match="Invalid integer value") as int_exc:
            parse_int_str(bad_int)
        assert "PRIVATE_INT" not in str(int_exc.value)

    assert parse_optional_float_str(None) is None
    assert parse_optional_float_str("  ") is None
    assert parse_optional_float_str("3.5") == 3.5
    assert parse_float_str(3) == 3.0
    for bad_float in ("", "  ", True, None, "PRIVATEFLOAT", "1_0.5"):
        with pytest.raises(ValueError, match="Invalid float value") as flt_exc:
            parse_float_str(bad_float)
        assert "PRIVATEFLOAT" not in str(flt_exc.value)
    for non_finite in ("nan", "inf", 10**400):
        with pytest.raises(ValueError, match="Non-finite"):
            parse_float_str(non_finite)


def test_datetime_xxe_and_xpath_helpers() -> None:
    """Verify locale-independent datetime parsing, XXE/method checks, and XPath."""
    # Datetime parsing (locale-independent AM/PM, 24h US, and ISO)
    dt = datetime(2024, 10, 31, 7, 0, 0)
    assert parse_datetime_str(dt) == dt
    assert parse_datetime_str("10/31/2024 7:00:00 AM") == dt
    assert parse_datetime_str("10/31/2024 12:00:00 AM") == datetime(2024, 10, 31, 0, 0)
    assert parse_datetime_str("10/31/2024 12:30:00 PM") == datetime(
        2024, 10, 31, 12, 30
    )
    assert parse_datetime_str("10/31/2024 1:15:00 PM") == datetime(2024, 10, 31, 13, 15)
    assert parse_datetime_str("10/31/2024 14:30:00") == datetime(2024, 10, 31, 14, 30)
    assert parse_datetime_str("2024-10-31T07:00:00") == dt
    assert parse_optional_datetime_str(None) is None
    assert parse_optional_datetime_str("  ") is None
    assert parse_optional_datetime_str("2024-10-31 07:00:00") == dt
    for bad_dt in (
        "",
        "1",
        "x" * 100,
        "20241031",
        "2024-W01-1",
        "2024-10-31T99:99:99",
        "10/31/2024 0:00:00 AM",
        "10/31/2024 13:00:00 PM",
        "02/30/2024 7:00:00 AM",
        "10/31/2024\n7:00:00 AM",
        (
            "\u0661\u0660/\u0663\u0661/\u0662\u0660\u0662\u0664 "
            "\u0667:\u0660\u0660:\u0660\u0660 AM"
        ),
        "not-a-date",
        123,
        None,
    ):
        with pytest.raises(ValueError, match="Invalid datetime format"):
            parse_datetime_str(bad_dt)
    for aware_dt in (
        datetime(2024, 10, 31, 7, 0, tzinfo=UTC),
        "2024-10-31T07:00:00Z",
        "2024-10-31T07:00:00+02:00",
    ):
        with pytest.raises(ValueError, match="Timezone-aware"):
            parse_datetime_str(aware_dt)

    # DOCTYPE / XXE declarations and invalid SOAP method names are rejected
    xxe_xml = (
        b'<!DOCTYPE foo [<!ENTITY secret "EXPANDED">]>'
        b"<Root><Item>&secret;</Item></Root>"
    )
    with pytest.raises(ValueError, match="DOCTYPE"):
        parse_xml_bytes(xxe_xml)

    envelope_bytes = read_file("s1100.xml").encode()
    with pytest.raises(ValueError, match="Invalid SOAP method name"):
        parse_soap_envelope(envelope_bytes, expected_method="s1100/..")

    # XPath helpers handle missing / non-list results safely
    root = parse_xml_bytes(b"<Root><Item>ok</Item></Root>")
    assert xpath_elements(root, etree.XPath("count(//Item)")) == []
