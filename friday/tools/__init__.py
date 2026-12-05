"""Importing this package registers all built-in tools and previously generated ones."""
from friday.tools import builtin, computer, everyday, memory_tools, screen_tools, selfext, skill_tools  # noqa: F401

selfext.load_generated()
