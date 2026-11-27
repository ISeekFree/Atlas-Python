"""AtlasPY starter distribution and namespace package."""
from pkgutil import extend_path
__path__ = extend_path(__path__, __name__)
from .common import *
from .auth import JwtCodec, strip_bearer
from .web import AtlasWeb, WebSdk, SDK
__all__ = ['AtlasWeb', 'WebSdk', 'SDK', 'JwtCodec', 'strip_bearer']
