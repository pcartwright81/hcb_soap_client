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
    xpath_attr,
    xpath_element,
    xpath_elements,
)

if TYPE_CHECKING:
    from lxml.etree import _Element

_PARENT_LOGIN_XPATH = etree.XPath("./api:ParentLogin", namespaces=NSMAP)
_ACCOUNT_ID_XPATH = etree.XPath("./api:Account/@ID", namespaces=NSMAP)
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
    students: list[Student]
    times: list[TimeOfDay]

    def get_time_of_day(self, name: str) -> TimeOfDay | None:
        """Return the first TimeOfDay matching name (exact or suffix)."""
        target = name.strip().lower()
        if not target:
            return None
        for entry in self.times:
            lowered = entry.name.lower()
            if lowered == target or lowered.endswith(f"_{target}"):
                return entry
        return None

    @classmethod
    def from_api_root(cls, api_root: _Element) -> Self:
        """Create a new instance from a validated SynoviaApi XML element."""
        parent_login = xpath_element(api_root, _PARENT_LOGIN_XPATH)
        if parent_login is None:
            msg = "Missing ParentLogin payload in API response."
            raise ValueError(msg)

        account_id = xpath_attr(parent_login, _ACCOUNT_ID_XPATH).strip()
        student_elements = xpath_elements(parent_login, _STUDENT_XPATH)
        students = [Student.from_element(e) for e in student_elements]
        time_elements = xpath_elements(parent_login, _TIME_OF_DAY_XPATH)
        times = [TimeOfDay.from_element(e) for e in time_elements]

        return cls(account_id=account_id, students=students, times=times)
