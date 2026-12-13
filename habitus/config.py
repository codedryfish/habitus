"""All deployment-specific choices live here or in habitus.local.toml."""

import os
import tomllib
from dataclasses import dataclass, field
from datetime import datetime
from ipaddress import ip_address, ip_network
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

PRIVATE = tuple(
    map(
        ip_network,
        (
            "127.0.0.0/8",
            "10.0.0.0/8",
            "172.16.0.0/12",
            "192.168.0.0/16",
            "100.64.0.0/10",
            "::1/128",
            "fc00::/7",
        ),
    )
)


def private_host(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        addr = ip_address(host)
        return any(addr in network for network in PRIVATE)
    except ValueError:
        return False


@dataclass(frozen=True)
class Config:
    data: Path = Path("data")
    render_dir: Path | None = None
    host: str = "127.0.0.1"
    port: int = 8765
    collection: str = ""
    city: str = "London"
    latitude: float = 51.5072
    longitude: float = -0.1276
    timezone: str = "Europe/London"
    currency: str = "GBP"
    refresh_minutes: int = 60
    weather_enabled: bool = True
    weather_timeout: float = 3
    vision_model: Path | None = None
    vision_python: Path | None = None
    vision_timeout: int = 150
    vision_idle_seconds: int = 60
    registers: dict[str, str] = field(
        default_factory=lambda: {
            "work": "Work",
            "social": "Social",
            "street": "Street",
            "home": "Home",
        }
    )
    rotation: dict[str, int] = field(
        default_factory=lambda: {"shoes": 2, "suit": 3, "outerwear": 2, "jacket": 2}
    )
    comfy_url: str = "http://127.0.0.1:8189"
    checkpoint: str = "sd_xl_base_1.0.safetensors"
    diffusers_model: str | None = None
    guidance: float = 6.0
    sample_width: int = 1024
    sample_height: int = 1024
    steps: int = 24
    base_seed: int = 42001
    render_timeout: int = 600

    @property
    def renders(self) -> Path:
        return self.render_dir or self.data / "renders"

    def now(self) -> datetime:
        return datetime.now(ZoneInfo(self.timezone))

    def __post_init__(self) -> None:
        url = urlsplit(self.comfy_url)
        if (
            url.scheme not in {"http", "https"}
            or not private_host(url.hostname or "")
            or url.username is not None
            or url.query
            or url.fragment
            or not url.port
        ):
            raise ValueError("ComfyUI requires a private IP or localhost and explicit port")
        if not private_host(self.host) or not 1 <= self.port <= 65535:
            raise ValueError("Bind only to loopback, LAN or Tailscale addresses")
        if not self.registers or not all(
            k.strip() and v.strip() for k, v in self.registers.items()
        ):
            raise ValueError("Configure at least one register with a label")
        if (
            min(self.rotation.values(), default=1) < 0
            or self.refresh_minutes < 1
            or not -90 <= self.latitude <= 90
            or not -180 <= self.longitude <= 180
            or len(self.currency) != 3
            or not (self.currency.isascii() and self.currency.isalpha() and self.currency.isupper())
            or min(
                self.weather_timeout,
                self.render_timeout,
                self.steps,
                self.vision_timeout,
                self.vision_idle_seconds,
            )
            <= 0
            or any(n % 8 or not 256 <= n <= 2048 for n in (self.sample_width, self.sample_height))
        ):
            raise ValueError("Invalid location, currency, timing or sample dimensions")
        self.now()


def load() -> Config:
    path = Path(os.getenv("HABITUS_CONFIG", "habitus.local.toml"))
    opts = (
        tomllib.loads(path.read_text()) if path.exists() or "HABITUS_CONFIG" in os.environ else {}
    )
    if "HABITUS_DATA" in os.environ:
        opts["data"] = os.environ["HABITUS_DATA"]
    for key in ("data", "render_dir", "vision_model", "vision_python"):
        if key in opts:
            opts[key] = Path(opts[key]).expanduser()
    return Config(**opts)
