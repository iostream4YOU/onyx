"""Tools the agent can call. Importing this package registers all of them."""

from onyx.tools.registry import REGISTRY, Risk, Tool, ToolOutput, ToolRegistry, tool  # noqa: F401


def load_all() -> ToolRegistry:
    # Imported for their side effect of registering tools.
    from onyx.tools import (  # noqa: F401
        alarms,
        apps,
        attachments,
        contacts,
        display,
        files,
        maps,
        media,
        memory_tools,
        messaging,
        notes,
        organizer,
        screen,
        shell,
        shortcuts,
        skills_tools,
        system,
        ui,
        undo_tools,
        web,
        workspace,
    )

    return REGISTRY
