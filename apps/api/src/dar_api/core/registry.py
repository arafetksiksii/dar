"""Imports every module's models so Alembic sees all tables. Add a line here for each new module."""

from dar_api.core.models import Base
from dar_api.modules.agencies import models as agencies  # noqa: F401
from dar_api.modules.agent import models as agent  # noqa: F401
from dar_api.modules.audit import models as audit  # noqa: F401
from dar_api.modules.automation import models as automation  # noqa: F401
from dar_api.modules.compliance import models as compliance  # noqa: F401
from dar_api.modules.conversations import models as conversations  # noqa: F401
from dar_api.modules.customers import models as customers  # noqa: F401
from dar_api.modules.finance import models as finance  # noqa: F401
from dar_api.modules.listings import models as listings  # noqa: F401
from dar_api.modules.memory import models as memory  # noqa: F401
from dar_api.modules.properties import models as properties  # noqa: F401
from dar_api.modules.rentals import models as rentals  # noqa: F401
from dar_api.modules.settings import models as settings  # noqa: F401
from dar_api.modules.viewings import models as viewings  # noqa: F401

__all__ = ["Base"]
