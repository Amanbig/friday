"""Importing this package registers all built-in tools and previously generated ones."""
from friday.tools import builtin, memory_tools, selfext  # noqa: F401

selfext.load_generated()
