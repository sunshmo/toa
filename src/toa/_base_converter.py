from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import BinaryIO

from .utils import InputInfo, OutputInfo


class ConversionResult:
    """
    Conversion result
    """

    def __init__(
        self,
        content: str,
    ) -> None:
        self.content = content

@dataclass(kw_only=True, frozen=True)
class ConverterInfo:
    name: str
    description: str | None


@dataclass
class BaseConverter(ABC):
    def __init__(self) -> None:
        super().__init__()

    @property
    @abstractmethod
    def check_dependencies(self) -> bool:
        """
        Returns a boolean value. Returns True if there are no external dependencies;
        otherwise, the conversion will throw an error.
        """
        raise NotImplementedError(
            "Subclasses must implement the property to check dependencies."
        )

    @property
    @abstractmethod
    def suffixes(self) -> list[str]:
        """extensions are supported (Format: ['.txt', '.md'])"""
        raise NotImplementedError("file extensions are supported for conversion")

    @property
    @abstractmethod
    def mime_types(self) -> list[str]:
        """
        The format is ['text/markdown', 'application/pdf'].
        """
        raise NotImplementedError("MIME types are supported for conversion")

    @abstractmethod
    def convert(
        self,
        input_stream: BinaryIO,
        input_info: InputInfo,
        output_info: OutputInfo | None = None,
        **kwargs,
    ) -> ConversionResult:
        """
        The core logic of the conversion needs to be overridden by the subclass.

        Args:
            input_stream: Converting paths, file streams, and remote addresses into accessible streams.
            input_info: stream information
            output_info: output information
        """
        raise NotImplementedError("Subclasses must implement the convert method.")

    def __repr__(self):
        return f"<{self.__class__.__name__} suffixes={self.suffixes}>"

    def __eq__(self, other):
        if self is other:
            return True
        if self.__class__ != other.__class__:
            return False
        return self.suffixes == other.suffixes

    def __hash__(self):
        return hash((self.__class__, tuple(self.suffixes)))

    def __getitem__(self, item: str):
        return getattr(self, item)
