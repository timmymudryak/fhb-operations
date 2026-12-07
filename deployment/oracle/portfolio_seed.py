"""Prepare the December 3 native-write exclusions from the private verified report."""
import json
from pathlib import Path
import sys
from uuid import UUID

from daily_evidence import atomic

BASELINE_SHA256 = "c18d86df811a6a39e0ef6cbd044de2c391328e5ef51e570bda22413987afc437"

VERIFIED_FIELDS = {"list_price","asking_price","mao","novation_mao","property_beds","property_baths",
                   "property_sqft","property_year_built","custom_fields.mortgage","custom_fields.property_condition",
                   "custom_fields.reason_for_selling","custom_fields.time_to_sell"}


def exclusions(private_report):
    record = json.loads(private_report.read_bytes())
    if (record.get("fields") != 148 or record.get("matched") != 148 or record.get("leads") != 112
            or record.get("unresolved_transactions") != []):
        raise ValueError("Incomplete December 3 saved readback")
    pairs = set()
    for lid, check in record["verified"].items():
        if str(UUID(lid)) != lid or not check["read_at"] or not check["match"]:
            raise ValueError("Unverified record in historical ledger")
        for field, confirmed in check["match"].items():
            if field not in VERIFIED_FIELDS or confirmed is not True:
                raise ValueError("Unverified historical exclusion")
            pairs.add((lid,field))
    if len(pairs) != 148 or len({lid for lid,_ in pairs}) != 112:
        raise ValueError("Incomplete December 3 baseline")
    return [list(pair) for pair in sorted(pairs)]


if __name__ == "__main__":
    rows = exclusions(Path(sys.argv[1]))
    target = Path(sys.argv[2])
    if target.exists() and json.loads(target.read_text()) != rows:
        raise ValueError("Existing portfolio exclusions differ")
    atomic(target,rows)
    if json.loads(target.read_bytes()) != rows:
        raise RuntimeError("Historical exclusions failed readback")
    print("Verified exclusions for 148 fields on 112 leads")
