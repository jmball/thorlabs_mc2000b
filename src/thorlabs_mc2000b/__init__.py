"""Control a Thorlabs MC2000B optical chopper."""

from importlib.metadata import PackageNotFoundError, version

from .mc2000b import (
    MC2000B,
    Blade,
    BladeGeometry,
    ReferenceInputMode,
    ReferenceOutputMode,
)

try:
    __version__ = version("thorlabs_mc2000b")
except PackageNotFoundError:
    __version__ = "0.0.0"

__all__ = [
    "Blade",
    "BladeGeometry",
    "MC2000B",
    "ReferenceInputMode",
    "ReferenceOutputMode",
    "__version__",
]
