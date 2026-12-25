"""Barcode scanners: the kind that types like a keyboard, and the kind on a serial port."""

from PySide6.QtCore import QIODevice, QObject, Signal
from PySide6.QtSerialPort import QSerialPort, QSerialPortInfo


class KeyBurst:
    """Tells a scanner apart from a person typing. Feed every key press; a scan is a run of fast characters finished by Enter."""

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


class CodeSplitter:
    """Cuts a stream of bytes into codes. Scanners end each with CR, LF or both."""

    def __init__(self):
        self._rest = b""

    def feed(self, data: bytes) -> list[str]:
        *done, self._rest = (self._rest + data).replace(b"\r", b"\n").split(b"\n")
        self._rest = self._rest[-200:]  # noise on the line must not pile up
        return [code for part in done if (code := part.decode("ascii", "ignore").strip())]


class SerialScanner(QObject):
    code = Signal(str)
    lost = Signal(str)  # why, for the user

    def __init__(self, parent=None):
        super().__init__(parent)
        self._port = QSerialPort(self)
        self._port.setBaudRate(9600)
        self._port.readyRead.connect(self._read)
        self._port.errorOccurred.connect(self._failed)
        self._splitter = CodeSplitter()

    @staticmethod
    def ports() -> list[str]:
        # macOS lists every port twice; the cu. one is for programs that open it themselves.
        names = [p.portName() for p in QSerialPortInfo.availablePorts()]
        return [n for n in names if not n.startswith("tty.")]

    def open(self, name: str) -> None:
        self.close()
        self._splitter = CodeSplitter()
        if name:
            self._port.setPortName(name)
            self._port.open(QIODevice.ReadOnly)  # a failure arrives in _failed

    def close(self) -> None:
        if self._port.isOpen():
            self._port.close()

    def _read(self) -> None:
        for code in self._splitter.feed(bytes(self._port.readAll())):
            self.code.emit(code)

    def _failed(self, error) -> None:
        if error in (QSerialPort.NoError, QSerialPort.TimeoutError):
            return
        text = f"The scanner on {self._port.portName()} isn't available: {self._port.errorString()}."
        self.close()
        self.lost.emit(text)
