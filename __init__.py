"""Developer organisation plugin registration.

The first package slice exposes dashboard and Desktop read-only surfaces only;
it deliberately registers no model tools or lifecycle hooks.
"""

from __future__ import annotations

__version__ = "0.1.1"


def register(ctx):
    """Register no agent capabilities; host UI manifests own the surfaces."""

    return None
