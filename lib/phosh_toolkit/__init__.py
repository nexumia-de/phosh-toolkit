"""Shared runtime code of the Phosh apps (phosh-toolkit
docs/decisions/code-reuse.md). Apps pull this package into their Flatpak
pinned to a toolkit tag; see docs/toolkit-usage.md."""

# Not the toolkit's version: that is the tag an app pins in its manifest
# and workflows (docs/toolkit-usage.md), which this file cannot know.
# The name stays, with the value it always had, for code that imports it.
VERSION = "0.1.0"
