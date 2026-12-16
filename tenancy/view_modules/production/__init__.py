"""View Produksi Baglog per fase."""

from .mixing import mixing_home as mixing_home
from .logging import logging_home as logging_home
from .sterilization import sterilization_home as sterilization_home
from .inoculation import inoculation_home as inoculation_home
from .overhead import production_overhead as production_overhead
from .overhead import production_overhead_close as production_overhead_close
from .harvest import harvest_home as harvest_home

__all__ = [
    "mixing_home", "logging_home", "sterilization_home", "inoculation_home",
    "production_overhead", "production_overhead_close", "harvest_home",
]
