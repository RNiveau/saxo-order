class SaxoException(Exception):
    pass


class EmptyResponseException(SaxoException):
    pass


class AnthropicException(Exception):
    pass


class OuinexException(Exception):
    pass


class DerivativesAccountNotConfigured(Exception):
    pass
