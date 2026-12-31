class SaxoException(Exception):
    pass


class EmptyResponseException(SaxoException):
    pass


class AssetNotFound(SaxoException):
    """No asset, or several, for a code. The message is meant to be shown."""


class OrderOutcomeUnknown(SaxoException):
    pass


class AnthropicException(Exception):
    pass


class OuinexException(Exception):
    pass


class DerivativesAccountNotConfigured(Exception):
    pass


class PositionNotFound(Exception):
    pass


class BreakEvenNotAllowed(Exception):
    pass


class BreakEvenInProgress(Exception):
    pass


class BreakEvenRejected(Exception):
    pass


class TelegramException(Exception):
    pass
