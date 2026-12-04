"""The fixed preamble put in front of every run's prompt."""

import hashlib
from dataclasses import dataclass
from pathlib import Path

PREAMBLE_PATH = Path("preamble.md")


class PreambleError(ValueError):
    """The preamble could not be loaded. Says which path."""

    def __init__(self, path: Path, message: str):
        super().__init__(f"preamble at {path}: {message}")
        self.path = path


@dataclass(frozen=True)
class Preamble:
    """The preamble text and the hash that says which text it is."""

    text: str
    # SHA-256 of the text encoded as UTF-8, as 64 lowercase hexadecimal characters.
    sha256: str

    def apply(self, prompt: str) -> str:
        """Return the preamble, a blank line, then the prompt unchanged."""
        return f"{self.text}\n\n{prompt}"


def load_preamble(path: Path = PREAMBLE_PATH) -> Preamble:
    """Load the preamble from a file. Raises PreambleError on any failure."""
    if not path.exists():
        raise PreambleError(path, "the file does not exist")
    if not path.is_file():
        raise PreambleError(path, "the path is not a file")
    try:
        raw = path.read_bytes().decode("utf-8")
    except UnicodeDecodeError as error:
        raise PreambleError(path, "the file is not UTF-8") from error
    text = raw.replace("\r\n", "\n").rstrip()
    if not text:
        raise PreambleError(path, "the file is empty")
    return Preamble(text, hashlib.sha256(text.encode("utf-8")).hexdigest())
