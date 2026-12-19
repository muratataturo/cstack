"""cstack gateway: dual-factor pairing auth, demo seeder, loopback HTTP + SSE server, cockpit UI."""

from cstack.gateway.auth import PairingAuth
from cstack.gateway.demo import DemoRuntime, build_demo_runtime
from cstack.gateway.server import CstackGateway, build_snapshot

__all__ = [
    "CstackGateway",
    "DemoRuntime",
    "PairingAuth",
    "build_demo_runtime",
    "build_snapshot",
]
