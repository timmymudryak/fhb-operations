"""Read the administrator's current backup selection at the start of each job."""
from pathlib import Path


def backup_mode(environment, path=Path("/etc/fhb/backup-mode")):
    try:
        selected = path.read_text().strip()
    except FileNotFoundError:
        selected = environment.get("FHB_CLOUD_MODE", "rehearsal")
    if selected not in ("primary", "rehearsal"):
        raise ValueError("Unrecognized Oracle backup mode")
    return selected
