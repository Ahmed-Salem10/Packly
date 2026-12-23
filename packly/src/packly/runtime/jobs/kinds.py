"""Import every module that registers job kinds (Phase 3).

Workers and the enqueue path both call :func:`load_all` so the registry is
complete before any job is claimed or enqueued.
"""

import importlib

KIND_MODULES: tuple[str, ...] = (
    "packly.runtime.jobs.maintenance",
    "packly.runtime.email.service",
    "packly.modules.files.lifecycle",
    "packly.modules.verification.reconcile",  # Phase 4, Step 4.5
    "packly.modules.sourcing.closing",  # Phase 5, Step 5.2
    "packly.modules.sourcing.reminders",  # Phase 5, Step 5.5
    "packly.modules.accounts.reminders",
)


def load_all() -> None:
    for module in KIND_MODULES:
        importlib.import_module(module)
