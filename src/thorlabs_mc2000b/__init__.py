"""Control a Thorlabs MC2000B optical chopper."""

from importlib.metadata import PackageNotFoundError, version

from .mc2000b import MC2000B

try:
    __version__ = version("thorlabs_mc2000b")
except PackageNotFoundError:
    __version__ = "0.0.0"

__all__ = ["MC2000B", "__version__"]
