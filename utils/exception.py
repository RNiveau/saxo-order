class SaxoException(Exception):
    pass


class EmptyResponseException(SaxoException):
    pass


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
