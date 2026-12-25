"""Tells a keyboard-type barcode scanner apart from a person typing."""


class KeyBurst:
    """Feed every key press; a scan is a run of fast characters finished by Enter."""

    def __init__(self, max_gap: float = 0.05, min_length: int = 4):
        self.max_gap = max_gap
        self.min_length = min_length
        self._chars: list[str] = []
        self._last = 0.0

    def feed(self, text: str, now: float) -> None:
        if now - self._last > self.max_gap:
            self._chars.clear()
        self._last = now
        if len(text) == 1 and text.isprintable():
            self._chars.append(text)
        elif text:
            self._chars.clear()

    def enter(self, now: float) -> str | None:
        """Call on Enter. Returns the scanned code, or None if a person pressed it."""
        code = "".join(self._chars)
        fast = now - self._last <= self.max_gap
        self._chars.clear()
        return code if fast and len(code) >= self.min_length else None
