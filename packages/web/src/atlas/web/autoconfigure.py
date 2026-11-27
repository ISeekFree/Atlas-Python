"""Compatibility names for Atlas' Spring auto-configuration package."""

from .options import WebOptions as AtlasWebProperties
from .sdk import AtlasWeb


class AtlasWebAutoConfiguration:
    @staticmethod
    def install(app, options=None):
        return AtlasWeb(options).install(app)


__all__ = ["AtlasWebProperties", "AtlasWebAutoConfiguration"]
