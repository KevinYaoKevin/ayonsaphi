"""Cellular modem (SIMCom SIM7600G-H, 4G + GPS) over its AT serial port.

Only standard 3GPP / SIMCom AT commands are used, so another modem
(e.g. Quectel RM520N-GL for 5G) needs only small changes in `_parse_*`.
"""

from __future__ import annotations

import logging
import random
import re
import threading
import time
from dataclasses import asdict, dataclass

log = logging.getLogger(__name__)


@dataclass
class ModemInfo:
    operator: str | None = None
    access_tech: str | None = None  # "LTE", "WCDMA", "GSM", "NR5G"...
    rssi_dbm: int | None = None
    signal_quality: str | None = None  # "excellent" | "good" | "fair" | "poor" | "none"
    lat: float | None = None
    lon: float | None = None
    gps_fix: bool = False

    def to_dict(self) -> dict:
        return asdict(self)


def csq_to_dbm(csq: int) -> int | None:
    """3GPP TS 27.007: 0 -> -113 dBm, 31 -> -51 dBm, 99 -> unknown."""
    if csq == 99 or csq < 0:
        return None
    return -113 + 2 * min(csq, 31)


def quality_label(dbm: int | None) -> str:
    if dbm is None:
        return "none"
    if dbm >= -70:
        return "excellent"
    if dbm >= -85:
        return "good"
    if dbm >= -100:
        return "fair"
    return "poor"


def parse_cgpsinfo(line: str) -> tuple[float, float] | None:
    """Parse `+CGPSINFO: 0519.8533,N,00401.0172,W,...` (ddmm.mmmm) to decimal degrees."""
    m = re.search(r"\+CGPSINFO:\s*([\d.]+),([NS]),([\d.]+),([EW])", line)
    if not m:
        return None
    lat_raw, ns, lon_raw, ew = m.groups()
    lat = int(float(lat_raw) // 100) + (float(lat_raw) % 100) / 60
    lon = int(float(lon_raw) // 100) + (float(lon_raw) % 100) / 60
    return (round(-lat if ns == "S" else lat, 6), round(-lon if ew == "W" else lon, 6))


class Modem:
    def read(self) -> ModemInfo:
        raise NotImplementedError


class SerialModem(Modem):
    def __init__(self, port: str, baudrate: int = 115200, gps_enabled: bool = True):
        import serial  # pyserial, only needed in hardware mode

        self.ser = serial.Serial(port, baudrate, timeout=1)
        self.lock = threading.Lock()
        self.gps_enabled = gps_enabled
        if gps_enabled:
            self._at("AT+CGPS=1")

    def _at(self, cmd: str, wait_s: float = 0.6) -> str:
        with self.lock:
            self.ser.reset_input_buffer()
            self.ser.write((cmd + "\r").encode())
            time.sleep(wait_s)
            return self.ser.read(self.ser.in_waiting or 1).decode(errors="ignore")

    def read(self) -> ModemInfo:
        info = ModemInfo()
        m = re.search(r"\+CSQ:\s*(\d+),", self._at("AT+CSQ"))
        if m:
            info.rssi_dbm = csq_to_dbm(int(m.group(1)))
        info.signal_quality = quality_label(info.rssi_dbm)
        m = re.search(r'\+COPS:\s*\d,\d,"([^"]+)"', self._at("AT+COPS?"))
        if m:
            info.operator = m.group(1)
        m = re.search(r"\+CPSI:\s*([A-Z0-9 ]+),", self._at("AT+CPSI?"))
        if m:
            info.access_tech = m.group(1).strip()
        if self.gps_enabled:
            pos = parse_cgpsinfo(self._at("AT+CGPSINFO"))
            if pos:
                info.lat, info.lon = pos
                info.gps_fix = True
        return info


class SimulatedModem(Modem):
    """Plausible values around Abidjan, with a small random drift."""

    def __init__(self, lat: float = 5.3484, lon: float = -4.0305, operator: str = "SIM-CI", seed: int | None = None):
        self.lat, self.lon, self.operator = lat, lon, operator
        self.rng = random.Random(seed)

    def read(self) -> ModemInfo:
        dbm = -65 - int(self.rng.random() * 30)
        return ModemInfo(
            operator=self.operator,
            access_tech="LTE",
            rssi_dbm=dbm,
            signal_quality=quality_label(dbm),
            lat=round(self.lat + self.rng.uniform(-1e-4, 1e-4), 6),
            lon=round(self.lon + self.rng.uniform(-1e-4, 1e-4), 6),
            gps_fix=True,
        )
