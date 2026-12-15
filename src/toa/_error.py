class ToaError(Exception):
    """Base class for all toa-specific errors."""


class ConverterNotFoundError(ToaError):
    pass


class ConversionFailedError(ToaError):
    pass


class UnsupportedError(ToaError):
    pass


class FetchError(ToaError):
    """A remote resource (HTTP/FTP/...) could not be fetched."""


class StreamDetectionError(ToaError):
    """The type/encoding of a stream could not be determined."""


class InputTooLargeError(ToaError):
    """The input exceeds the configured ``max_bytes`` limit."""
