"""Platform adapters for live price fetch."""

from adapters.base import PlatformAdapter, ProductData
from adapters.zepto import ZeptoAdapter
from adapters.blinkit import BlinkitAdapter
from adapters.instamart import InstamartAdapter

ALL_ADAPTERS: list[type[PlatformAdapter]] = [
    ZeptoAdapter,
    BlinkitAdapter,
    InstamartAdapter,
]

__all__ = [
    "PlatformAdapter",
    "ProductData",
    "ZeptoAdapter",
    "BlinkitAdapter",
    "InstamartAdapter",
    "ALL_ADAPTERS",
]
