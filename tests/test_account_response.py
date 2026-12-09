"""Test the account response."""

from __future__ import annotations

from datetime import time

import pytest
from pydantic import ValidationError

from hcb_soap_client._parsing import MAX_RESPONSE_BYTES
from hcb_soap_client.account_response import (
    MAX_STUDENTS,
    MAX_TIME_OF_DAYS,
    AccountResponse,
    Student,
    TimeOfDay,
)
from tests import read_file


def test_account_response_from_dict() -> None:
    """Test parsing s1157.xml and looking up TimeOfDay entries."""
    response_text = read_file("s1157.xml")
    account_response = AccountResponse.from_text(response_text)
    assert account_response.account_id == "55503A65D2F448AC8DB5F8181B305281"
    expected_students = 2
    assert len(account_response.students) == expected_students
    assert isinstance(account_response.students, tuple)
    assert isinstance(account_response.times, tuple)
    assert isinstance(hash(account_response), int)
    assert account_response.students[0] == Student(
        student_id="DC90F9C55C6142519C9CC9EFA1847922",
        first_name="Test1",
        last_name="Student1",
    )
    assert account_response.students[1] == Student(
        student_id="5A2AECC78C2E43FD9CC03CCE55D9806D",
        first_name="Test2",
        last_name="Student2",
    )
    expected_times = 3
    assert len(account_response.times) == expected_times
    assert account_response.times[0] == TimeOfDay(
        id="55632A13-35C5-4169-B872-F5ABDC25DF6A",
        name="LookupItem_RouteTimeOfDayType_AM",
        begin_time=time(hour=0, minute=0, second=0),
        end_time=time(hour=10, minute=0, second=0),
    )
    assert account_response.times[1] == TimeOfDay(
        id="27AADCA0-6D7E-4247-A80F-7847C448EEED",
        name="LookupItem_RouteTimeOfDayType_MID",
        begin_time=time(hour=10, minute=0, second=0),
        end_time=time(hour=13, minute=30, second=0),
    )
    assert account_response.times[2] == TimeOfDay(
        id="6E7A050E-0295-4200-8EDC-3611BB5DE1C1",
        name="LookupItem_RouteTimeOfDayType_PM",
        begin_time=time(hour=13, minute=30, second=0),
        end_time=time(hour=23, minute=59, second=59),
    )

    assert account_response.get_time_of_day("AM") == account_response.times[0]
    assert account_response.get_time_of_day("mid") == account_response.times[1]
    assert (
        account_response.get_time_of_day("LookupItem_RouteTimeOfDayType_PM")
        == account_response.times[2]
    )
    assert account_response.get_time_of_day("   ") is None
    assert account_response.get_time_of_day("UNKNOWN") is None


def test_get_time_of_day_strips_whitespace_and_prefers_exact() -> None:
    """get_time_of_day strips XML names and prefers exact match over suffix."""
    suffix_entry = TimeOfDay(id="1", name="LookupItem_RouteTimeOfDayType_AM ")
    exact_entry = TimeOfDay(id="2", name=" AM ")
    account = AccountResponse(
        account_id="ACC1",
        students=(),
        times=(suffix_entry, exact_entry),
    )
    assert account.get_time_of_day("AM") == exact_entry

    account_suffix_only = AccountResponse(
        account_id="ACC1",
        students=(),
        times=(suffix_entry,),
    )
    assert account_suffix_only.get_time_of_day("AM") == suffix_entry


def test_account_response_redacts_pii_in_repr() -> None:
    """Ensure sensitive account and student fields are excluded from repr()."""
    account_response = AccountResponse.from_text(read_file("s1157.xml"))
    rendered = repr(account_response)
    assert "55503A65D2F448AC8DB5F8181B305281" not in rendered
    assert "Test1" not in rendered
    assert "Student1" not in rendered
    assert "DC90F9C55C6142519C9CC9EFA1847922" not in rendered


def test_account_response_immutable_and_forbids_extra() -> None:
    """Response models are deeply immutable and reject unexpected fields."""
    account_response = AccountResponse.from_text(read_file("s1157.xml"))
    with pytest.raises(ValidationError):
        account_response.account_id = "changed"
    with pytest.raises(ValidationError):
        Student.model_validate(
            {
                "student_id": "1",
                "first_name": "A",
                "last_name": "B",
                "extra_field": "nope",
            }
        )
    with pytest.raises(ValidationError):
        Student(student_id="   ", first_name="A", last_name="B")
    with pytest.raises(ValidationError):
        AccountResponse(account_id="   ", students=(), times=())


def test_account_response_from_text_handles_bom_utf16_and_size() -> None:
    """from_text handles BOM, non-UTF-8 declarations, non-str, and UTF-8 byte caps."""
    xml = (
        '\ufeff<?xml version="1.0" encoding="utf-16"?>'
        '<SynoviaApi xmlns="Synovia.Api">'
        '<Status Code="0" />'
        '<ParentLogin><Account ID="ACC1" />'
        '<LinkedStudents><Student EntityID="S1" FirstName="José" LastName="Gómez" />'
        "</LinkedStudents><TimeOfDays /></ParentLogin></SynoviaApi>"
    )
    account = AccountResponse.from_text(xml)
    assert account.account_id == "ACC1"
    assert account.students[0].first_name == "José"

    with pytest.raises(TypeError, match="must be a string"):
        AccountResponse.from_text(123)  # type: ignore[arg-type]

    with pytest.raises(ValueError, match="maximum allowed size"):
        AccountResponse.from_text("x" * (MAX_RESPONSE_BYTES + 1))

    # Multi-byte UTF-8 characters within char limit but exceeding byte limit
    with pytest.raises(ValueError, match="maximum allowed size"):
        AccountResponse.from_text("é" * (MAX_RESPONSE_BYTES // 2 + 1))


def test_account_response_enforces_collection_caps() -> None:
    """Reject excessive Student or TimeOfDay counts before model instantiation."""
    too_many_students = "".join(
        f'<Student EntityID="S{i}" />' for i in range(MAX_STUDENTS + 1)
    )
    with pytest.raises(ValueError, match="Too many Student"):
        AccountResponse.from_text(
            '<SynoviaApi xmlns="Synovia.Api"><Status Code="0" />'
            f'<ParentLogin><Account ID="ACC1" />'
            f"<LinkedStudents>{too_many_students}</LinkedStudents>"
            "</ParentLogin></SynoviaApi>"
        )

    too_many_times = "".join(
        f'<TimeOfDay ID="T{i}" Name="N{i}" />' for i in range(MAX_TIME_OF_DAYS + 1)
    )
    with pytest.raises(ValueError, match="Too many TimeOfDay"):
        AccountResponse.from_text(
            '<SynoviaApi xmlns="Synovia.Api"><Status Code="0" />'
            f'<ParentLogin><Account ID="ACC1" />'
            f"<TimeOfDays>{too_many_times}</TimeOfDays>"
            "</ParentLogin></SynoviaApi>"
        )


def test_account_response_rejects_invalid_envelopes() -> None:
    """Model deserialization enforces size, fault, status, payload, and account ID."""
    with pytest.raises(TypeError, match="must be bytes"):
        AccountResponse.from_bytes("<SynoviaApi />")  # type: ignore[arg-type]

    with pytest.raises(ValueError, match="Invalid XML"):
        AccountResponse.from_bytes(b"<unclosed")

    with pytest.raises(ValueError, match="Fault"):
        AccountResponse.from_text(
            '<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/">'
            "<s:Body><s:Fault /></s:Body></s:Envelope>"
        )

    with pytest.raises(ValueError, match="non-success status"):
        AccountResponse.from_text(
            '<SynoviaApi xmlns="Synovia.Api"><Status Code="1" /></SynoviaApi>'
        )

    with pytest.raises(ValueError, match="missing Status"):
        AccountResponse.from_text('<SynoviaApi xmlns="Synovia.Api" />')

    with pytest.raises(ValueError, match="missing Status"):
        AccountResponse.from_text(
            '<SynoviaApi xmlns="Synovia.Api">'
            '<Status Code="0" /><Status Code="1" /></SynoviaApi>'
        )

    with pytest.raises(ValueError, match="missing Status"):
        AccountResponse.from_text(
            '<SynoviaApi xmlns="Synovia.Api"><Status Code="" /></SynoviaApi>'
        )

    with pytest.raises(ValueError, match="Ambiguous SynoviaApi"):
        AccountResponse.from_text(
            '<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/">'
            '<s:Body><s1157Response xmlns="http://tempuri.org/"><s1157Result>'
            '<SynoviaApi xmlns="Synovia.Api"><Status Code="0" /></SynoviaApi>'
            '<SynoviaApi xmlns="Synovia.Api"><Status Code="0" /></SynoviaApi>'
            "</s1157Result></s1157Response></s:Body></s:Envelope>"
        )

    with pytest.raises(ValueError, match="Missing SynoviaApi"):
        AccountResponse.from_text("<Root />")

    with pytest.raises(ValueError, match="ParentLogin"):
        AccountResponse.from_text(
            '<SynoviaApi xmlns="Synovia.Api"><Status Code="0" /></SynoviaApi>'
        )

    with pytest.raises(ValueError, match="ParentLogin"):
        AccountResponse.from_text(
            '<SynoviaApi xmlns="Synovia.Api"><Status Code="0" />'
            "<ParentLogin /><ParentLogin /></SynoviaApi>"
        )

    with pytest.raises(ValueError, match="Ambiguous Account"):
        AccountResponse.from_text(
            '<SynoviaApi xmlns="Synovia.Api"><Status Code="0" />'
            '<ParentLogin><Account ID="1" /><Account ID="2" /></ParentLogin>'
            "</SynoviaApi>"
        )

    with pytest.raises(ValueError, match="maximum allowed size"):
        AccountResponse.from_bytes(b"x" * (MAX_RESPONSE_BYTES + 1))

    with pytest.raises(ValueError, match="account_id"):
        AccountResponse.from_text(
            '<SynoviaApi xmlns="Synovia.Api"><Status Code="0" />'
            '<ParentLogin><Account ID="" /></ParentLogin></SynoviaApi>'
        )
