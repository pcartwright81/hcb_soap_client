"""Class for the account info."""

from __future__ import annotations

from typing import TYPE_CHECKING, Self

from lxml import etree
from pydantic import BaseModel, Field

from ._parsing import TimeStr, _XmlModel, xpath_attr, xpath_elements

if TYPE_CHECKING:
    from lxml.etree import _Element

_ACCOUNT_ID_XPATH = etree.XPath("//*[local-name()='Account']/@ID")
_STUDENT_XPATH = etree.XPath("//*[local-name()='Student']")
_TIME_OF_DAY_XPATH = etree.XPath("//*[local-name()='TimeOfDay']")


class Student(BaseModel):
    """Info for the student."""

    student_id: str = Field(repr=False)
    first_name: str = Field(repr=False)
    last_name: str = Field(repr=False)

    @classmethod
    def _from_element(cls, elem: _Element) -> Self:
        """Create from lxml element."""
        return cls(
            student_id=elem.get("EntityID", ""),
            first_name=elem.get("FirstName", ""),
            last_name=elem.get("LastName", ""),
        )


class TimeOfDay(BaseModel):
    """The time of day list."""

    id: str
    name: str
    begin_time: TimeStr
    end_time: TimeStr

    @classmethod
    def _from_element(cls, elem: _Element) -> Self:
        """Create from lxml element."""
        return cls.model_validate(
            {
                "id": elem.get("ID", ""),
                "name": elem.get("Name", ""),
                "begin_time": elem.get("BeginTime", "00:00:00"),
                "end_time": elem.get("EndTime", "00:00:00"),
            }
        )


class AccountResponse(_XmlModel):
    """Parent account info."""

    account_id: str = Field(min_length=1, repr=False)
    students: list[Student]
    times: list[TimeOfDay]

    @classmethod
    def _from_root(cls, root: _Element) -> Self:
        """Create a new instance from a parsed XML root element."""
        account_id = xpath_attr(root, _ACCOUNT_ID_XPATH).strip()
        student_elements = xpath_elements(root, _STUDENT_XPATH)
        students = [Student._from_element(e) for e in student_elements]  # noqa: SLF001
        time_elements = xpath_elements(root, _TIME_OF_DAY_XPATH)
        times = [TimeOfDay._from_element(e) for e in time_elements]  # noqa: SLF001

        return cls(account_id=account_id, students=students, times=times)
