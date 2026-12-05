"""Class for the account info."""

from typing import Self

from lxml import etree
from pydantic import BaseModel, Field

from ._parsing import TimeStr, parse_xml_bytes, xpath_attr, xpath_elements

_ACCOUNT_ID_XPATH = etree.XPath("//*[local-name()='Account']/@ID")
_STUDENT_XPATH = etree.XPath("//*[local-name()='Student']")
_TIME_OF_DAY_XPATH = etree.XPath("//*[local-name()='TimeOfDay']")


class Student(BaseModel):
    """Info for the student."""

    student_id: str = Field(repr=False)
    first_name: str = Field(repr=False)
    last_name: str = Field(repr=False)

    @classmethod
    def from_element(cls, elem: etree._Element) -> Self:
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
    def from_element(cls, elem: etree._Element) -> Self:
        """Create from lxml element."""
        return cls(
            id=elem.get("ID", ""),
            name=elem.get("Name", ""),
            begin_time=elem.get("BeginTime", "00:00:00"),
            end_time=elem.get("EndTime", "00:00:00"),
        )


class AccountResponse(BaseModel):
    """Parent account info."""

    account_id: str = Field(repr=False)
    students: list[Student]
    times: list[TimeOfDay]

    @classmethod
    def from_root(cls, root: etree._Element) -> Self:
        """Create a new instance from a parsed XML root element."""
        account_id = xpath_attr(root, _ACCOUNT_ID_XPATH)
        student_elements = xpath_elements(root, _STUDENT_XPATH)
        students = [Student.from_element(e) for e in student_elements]
        time_elements = xpath_elements(root, _TIME_OF_DAY_XPATH)
        times = [TimeOfDay.from_element(e) for e in time_elements]

        return cls(account_id=account_id, students=students, times=times)

    @classmethod
    def from_bytes(cls, response_bytes: bytes) -> Self:
        """Create a new instance from XML bytes."""
        return cls.from_root(parse_xml_bytes(response_bytes))

    @classmethod
    def from_text(cls, response_text: str) -> Self:
        """Create a new instance from text."""
        return cls.from_bytes(response_text.encode())
