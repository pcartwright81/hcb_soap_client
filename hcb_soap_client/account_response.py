"""Class for the account info."""

from __future__ import annotations

from typing import TYPE_CHECKING, Annotated, Self

from lxml import etree
from pydantic import Field, StringConstraints

from ._parsing import (
    NSMAP,
    ImmutableModel,
    OptionalTimeStr,
    XmlModel,
    xpath_elements,
)

if TYPE_CHECKING:
    from lxml.etree import _Element

MAX_STUDENTS = 100
MAX_TIME_OF_DAYS = 50

_PARENT_LOGIN_XPATH = etree.XPath("./api:ParentLogin", namespaces=NSMAP)
_ACCOUNT_XPATH = etree.XPath("./api:Account", namespaces=NSMAP)
_STUDENT_XPATH = etree.XPath("./api:LinkedStudents/api:Student", namespaces=NSMAP)
_TIME_OF_DAY_XPATH = etree.XPath("./api:TimeOfDays/api:TimeOfDay", namespaces=NSMAP)

NonEmptyStr = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class Student(ImmutableModel):
    """Info for the student."""

    student_id: NonEmptyStr = Field(repr=False)
    first_name: str = Field(repr=False)
    last_name: str = Field(repr=False)

    @classmethod
    def from_element(cls, elem: _Element) -> Self:
        """Create from lxml element."""
        return cls(
            student_id=elem.get("EntityID", ""),
            first_name=elem.get("FirstName", ""),
            last_name=elem.get("LastName", ""),
        )


class TimeOfDay(ImmutableModel):
    """The time of day list."""

    id: NonEmptyStr
    name: str
    begin_time: OptionalTimeStr = None
    end_time: OptionalTimeStr = None

    @classmethod
    def from_element(cls, elem: _Element) -> Self:
        """Create from lxml element."""
        return cls.model_validate(
            {
                "id": elem.get("ID", ""),
                "name": elem.get("Name", ""),
                "begin_time": elem.get("BeginTime", ""),
                "end_time": elem.get("EndTime", ""),
            }
        )


class AccountResponse(XmlModel):
    """Parent account info."""

    account_id: NonEmptyStr = Field(repr=False)
    students: tuple[Student, ...]
    times: tuple[TimeOfDay, ...]

    def get_time_of_day(self, name: str) -> TimeOfDay | None:
        """Return the first TimeOfDay matching name (preferring exact over suffix)."""
        target = name.strip().lower()
        if not target:
            return None
        suffix = f"_{target}"
        suffix_match: TimeOfDay | None = None
        for entry in self.times:
            lowered = entry.name.strip().lower()
            if lowered == target:
                return entry
            if suffix_match is None and lowered.endswith(suffix):
                suffix_match = entry
        return suffix_match

    @classmethod
    def from_api_root(cls, api_root: _Element) -> Self:
        """Create a new instance from a validated SynoviaApi XML element."""
        parent_logins = xpath_elements(api_root, _PARENT_LOGIN_XPATH)
        if len(parent_logins) != 1:
            msg = "Missing or ambiguous ParentLogin payload in API response."
            raise ValueError(msg)
        parent_login = parent_logins[0]

        account_elems = xpath_elements(parent_login, _ACCOUNT_XPATH)
        if len(account_elems) > 1:
            msg = "Ambiguous Account elements in API response."
            raise ValueError(msg)
        account_id = account_elems[0].get("ID", "").strip() if account_elems else ""
        student_elements = xpath_elements(parent_login, _STUDENT_XPATH)
        if len(student_elements) > MAX_STUDENTS:
            msg = "Too many Student elements in API response."
            raise ValueError(msg)
        students = tuple(Student.from_element(e) for e in student_elements)

        time_elements = xpath_elements(parent_login, _TIME_OF_DAY_XPATH)
        if len(time_elements) > MAX_TIME_OF_DAYS:
            msg = "Too many TimeOfDay elements in API response."
            raise ValueError(msg)
        times = tuple(TimeOfDay.from_element(e) for e in time_elements)

        return cls(account_id=account_id, students=students, times=times)
