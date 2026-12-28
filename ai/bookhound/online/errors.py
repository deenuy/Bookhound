"""Typed failures. `code` is for logs and tests, `message` is what the reader sees, and says what to do next."""


class OnlineError(Exception):
    code = "unavailable"
    status = 503
    default = "Something went wrong while searching online. Try again in a few minutes."

    def __init__(self, message: str = ""):
        self.message = message or self.default
        super().__init__(self.message)


class Disabled(OnlineError):
    code = "disabled"
    status = 403
    default = "Online search is turned off on this library. The owner can turn it on in the settings file."


class NotSetUp(OnlineError):
    code = "not_set_up"
    status = 403
    default = "This source is not set up. Add its address or key to the settings file to use it."


class Timeout(OnlineError):
    code = "timeout"
    default = "The source took too long to answer. The other sources are shown."


class RateLimited(OnlineError):
    code = "rate_limited"
    status = 429
    default = "The source asked us to slow down. Try again in a few minutes."

    def __init__(self, message: str = "", retry_after: float = 60):
        super().__init__(message)
        self.retry_after = retry_after


class Unavailable(OnlineError):
    code = "unavailable"
    default = "The source could not be reached. Try again later."


class Blocked(OnlineError):
    """An address that is not on the list, or a private one. The request is never sent."""
    code = "blocked"
    default = "A link pointed somewhere Bookhound does not fetch from, so it was skipped."


class BadResponse(OnlineError):
    code = "bad_response"
    default = "The source sent an answer that could not be read."


class TooLarge(OnlineError):
    code = "too_large"
    default = "The answer was larger than the limit, so it was not read."


class BadType(OnlineError):
    code = "bad_type"
    default = "The file was not a safe image type, so it was not used."


class BadQuery(OnlineError):
    code = "bad_query"
    status = 400
    default = "Type a title, an author or an ISBN to search."
