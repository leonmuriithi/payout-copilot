class NotFound(Exception):
    pass


class Conflict(Exception):
    pass


class ValidationFailed(ValueError):
    pass


class BudgetExceeded(Exception):
    pass


class CopilotUnavailable(Exception):
    pass
