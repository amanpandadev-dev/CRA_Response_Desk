class DeskError(Exception):
    """An expected refusal. The message is written for the person who sees it."""

    status = 400

    def __init__(self, message: str, code: str = "invalid"):
        super().__init__(message)
        self.message, self.code = message, code


class NotFound(DeskError):
    status = 404

    def __init__(self, what: str = "That record"):
        super().__init__(f"{what} was not found.", "not_found")


class Denied(DeskError):
    status = 403

    def __init__(self, message: str = "Your role does not allow this."):
        super().__init__(message, "denied")


class Conflict(DeskError):
    status = 409

    def __init__(self, message: str):
        super().__init__(message, "conflict")
