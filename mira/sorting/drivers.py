"""Actuator drivers: what happens when the engine decides "this goes in bin 2".

A driver has one method, `send(command) -> DriverResult`. `SimulatedDriver` needs no hardware. The others talk to
a real device and import their libraries only when used (`pyserial` for serial, `gpiozero` for Raspberry Pi pins).
They never raise for a device problem: they return `DriverResult(ok=False, detail=...)` so the sorting loop goes on
and the failure is logged.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class Command:
    action: str  # "sort"
    bin: str
    class_name: str | None = None
    track_id: int | None = None
    confidence: float | None = None
    frame_index: int | None = None

    def to_dict(self) -> dict:
        return {
            "action": self.action,
            "bin": self.bin,
            "class_name": self.class_name,
            "track_id": self.track_id,
            "confidence": None if self.confidence is None else round(self.confidence, 4),
            "frame_index": self.frame_index,
        }


@dataclass(frozen=True)
class DriverResult:
    ok: bool
    detail: str = ""
    duration_ms: float = 0.0


class Driver(Protocol):
    name: str

    def send(self, command: Command) -> DriverResult: ...

    def close(self) -> None: ...


class SimulatedDriver:
    """Records every command and pretends to take `delay_s` seconds. Nothing is moved."""

    name = "simulated"

    def __init__(self, delay_s: float = 0.0, fail_every: int = 0):
        self.delay_s = max(0.0, delay_s)
        self.fail_every = fail_every
        self.sent: list[Command] = []

    def send(self, command: Command) -> DriverResult:
        self.sent.append(command)
        if self.delay_s:
            time.sleep(self.delay_s)
        if self.fail_every and len(self.sent) % self.fail_every == 0:
            return DriverResult(False, "simulated failure", self.delay_s * 1000)
        return DriverResult(True, f"simulated: {command.bin}", self.delay_s * 1000)

    def close(self) -> None:
        return None


class HttpDriver:
    """POSTs the command as JSON to a URL, for a controller that exposes a small HTTP API."""

    name = "http"

    def __init__(self, url: str, timeout_s: float = 2.0):
        if not url.lower().startswith(("http://", "https://")):
            raise ValueError("The URL must start with http:// or https://")
        self.url = url
        self.timeout_s = timeout_s

    def send(self, command: Command) -> DriverResult:
        started = time.perf_counter()
        body = json.dumps(command.to_dict()).encode("utf-8")
        request = urllib.request.Request(
            self.url, data=body, headers={"Content-Type": "application/json", "User-Agent": "mira-ai"}, method="POST"
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout_s) as response:  # noqa: S310 - user-chosen URL
                ok = 200 <= response.status < 300
                detail = f"HTTP {response.status}"
        except urllib.error.HTTPError as exc:
            ok, detail = False, f"HTTP {exc.code}"
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            ok, detail = False, str(exc)
        return DriverResult(ok, detail, (time.perf_counter() - started) * 1000)

    def close(self) -> None:
        return None


class SerialDriver:
    """Writes one text line per command, for example `SORT bin_2`, to a serial port (an Arduino or similar)."""

    name = "serial"

    def __init__(self, port: str, baudrate: int = 115200, template: str = "SORT {bin}\n", serial_module=None):
        if serial_module is None:
            try:
                import serial  # pyserial
            except ImportError as exc:
                raise RuntimeError("The serial driver needs pyserial. Install it with: pip install pyserial") from exc
            serial_module = serial
        self.template = template
        self._port = serial_module.Serial(port, baudrate, timeout=1)

    def send(self, command: Command) -> DriverResult:
        started = time.perf_counter()
        try:
            self._port.write(self.template.format(bin=command.bin, class_name=command.class_name or "").encode("ascii"))
            self._port.flush()
        except Exception as exc:  # a device problem must not stop the sorting loop
            return DriverResult(False, str(exc), (time.perf_counter() - started) * 1000)
        return DriverResult(True, f"wrote {command.bin}", (time.perf_counter() - started) * 1000)

    def close(self) -> None:
        try:
            self._port.close()
        except Exception:
            pass


class GpioDriver:
    """Pulses one Raspberry Pi pin per bin for `pulse_s` seconds (a relay, a solenoid or a servo trigger)."""

    name = "gpio"

    def __init__(self, pins: dict[str, int], pulse_s: float = 0.3, device_factory=None):
        if device_factory is None:
            try:
                import gpiozero
            except ImportError as exc:
                raise RuntimeError("The GPIO driver needs gpiozero. Install it with: pip install gpiozero") from exc
            device_factory = gpiozero.DigitalOutputDevice
        self.pulse_s = pulse_s
        self._devices = {bin_name: device_factory(pin) for bin_name, pin in pins.items()}

    def send(self, command: Command) -> DriverResult:
        device = self._devices.get(command.bin)
        if device is None:
            return DriverResult(False, f"no pin configured for {command.bin}")
        started = time.perf_counter()
        try:
            device.on()
            time.sleep(self.pulse_s)
            device.off()
        except Exception as exc:
            return DriverResult(False, str(exc), (time.perf_counter() - started) * 1000)
        return DriverResult(True, f"pulsed {command.bin}", (time.perf_counter() - started) * 1000)

    def close(self) -> None:
        for device in self._devices.values():
            try:
                device.close()
            except Exception:
                pass


def parse_driver(spec: str) -> Driver:
    """Build a driver from a short text: `simulated`, `http:URL`, `serial:PORT[:BAUD]` or `gpio:bin_1=17,bin_2=27`."""
    kind, _, rest = spec.partition(":")
    kind = kind.strip().lower()
    if kind in ("", "simulated", "sim"):
        return SimulatedDriver()
    if kind == "http":
        return HttpDriver(rest)
    if kind == "serial":
        port, _, baud = rest.partition(":")
        # a Windows port such as COM3 has no colon; a path such as /dev/ttyUSB0 neither
        return SerialDriver(port, int(baud) if baud else 115200)
    if kind == "gpio":
        pins: dict[str, int] = {}
        for item in rest.split(","):
            name, _, pin = item.partition("=")
            if not name or not pin.isdigit():
                raise ValueError("GPIO pins look like gpio:bin_1=17,bin_2=27")
            pins[name.strip()] = int(pin)
        return GpioDriver(pins)
    raise ValueError(f"Unknown driver '{spec}'. Use simulated, http:URL, serial:PORT or gpio:bin_1=17,bin_2=27.")
