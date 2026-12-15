"""Hide credentials in log text. Never apply this to a live request."""
import re


def _letter(char: str) -> str:
    # A letter as itself or percent-encoded, however many times (%74, %2574, ...).
    return f"(?:{char}|%(?:25)*(?:{ord(char):02x}|{ord(char.upper()):02x}))"


# Any parameter whose decoded name ends in "token": token, challenge_token, ...
# The equals sign may be encoded too, as in a URL nested inside another parameter.
_CREDENTIAL = re.compile("(" + "".join(map(_letter, "token")) + r"(?:=|%(?:25)*3d))[^&\s]+", re.IGNORECASE)


def redact_credentials(text: str) -> str:
    return _CREDENTIAL.sub(r"\1[REDACTED]", text)
