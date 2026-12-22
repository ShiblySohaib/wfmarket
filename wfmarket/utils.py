import json


class InvalidInput(ValueError):
    """Raised with a message that is safe to show to the user."""


def request_data(request):
    """Return the body of a JSON or form request as a dict-like object."""
    if request.content_type and "application/json" in request.content_type:
        try:
            data = json.loads(request.body.decode("utf-8") or "{}")
        except (json.JSONDecodeError, UnicodeDecodeError):
            raise InvalidInput("The request was not valid JSON.")
        if not isinstance(data, dict):
            raise InvalidInput("The request must be a JSON object.")
        return data
    return request.POST


def whole_number(value, label, minimum=0, maximum=2_000_000_000):
    """Parse a whole number; blank becomes None."""
    if value is None or value == "":
        return None
    try:
        number = int(str(value).replace(",", "").strip())
    except ValueError:
        raise InvalidInput(f"{label} must be a whole number.")
    if number < minimum:
        raise InvalidInput(f"{label} can't be lower than {minimum}.")
    if number > maximum:
        raise InvalidInput(f"{label} can't be higher than {maximum:,}.")
    return number
