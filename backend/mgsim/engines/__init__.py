from .base import Capabilities, EngineAdapter, EngineUnavailable
from .pandapower_adapter import PandapowerAdapter
from .powerfactory_adapter import PowerFactoryAdapter

ENGINES: dict[str, EngineAdapter] = {
    "pandapower": PandapowerAdapter(),
    "powerfactory": PowerFactoryAdapter(),
}

__all__ = ["Capabilities", "EngineAdapter", "EngineUnavailable", "ENGINES"]
