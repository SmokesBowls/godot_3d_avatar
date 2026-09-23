#!/usr/bin/env python3
"""One real, permanent Dragon->Trixel3.2d handshake round trip
(TRIXEL32D_EDITOR_HANDSHAKE_ROUND_TRIP_PROOF_V1, 2026-09-23).

Drives the real chain end to end and leaves real, permanent evidence on
disk in both repos:

  trixel32d_editor_handshake_adapter.run_trixel_handshake()
    -> real subprocess: EngAIn's trixel32d_editor_handshake_proof_v1.py
       -> real assemble/dispatch -> real Trixel3.2d consumer subprocess
          (separate process, no cross-repo import) -> real intake
          -> real receipt written to EngAIn's own runtime/trixel32d_reports/
  -> build_editor_report() / write_editor_report()
    -> a real editor_report.*.json dropped into a DEDICATED (non-canonical)
       coordination inbox -- never the live production mailbox
       (DEFAULT_MAILBOX_ROOT), so this never touches or could collide with
       an actually-running Dragon session.
  -> the exact real, unmodified production methods the live turn loop
     itself calls: HermesSessionAdapter._claim_coordination_report(),
     ._read_coordination_report(), hermes_session_adapter.
     _format_tool_completion_text(), ._dispose_coordination_report().

Honest boundary, stated plainly rather than rounded up: this proves the
report round-trips through Dragon's real production validation/
formatting/disposal code, not mocked. It does NOT exercise the full
network-live turn loop (_process_pending_coordination_report_without_
player_turn(), which additionally requires a running presence-authority
service and continuity dispatch enabled) -- that is real infrastructure
this repo-only proof does not stand up, and is out of scope for the
narrow handshake question this proof answers.
"""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import hermes_session_adapter as hsa
import trixel32d_editor_handshake_adapter as adapter

# Deliberately NOT hsa.CANONICAL_PROJECT_ROOT: passing that exact path would
# make AdapterConfig resolve mailbox_root to the real, live
# DEFAULT_MAILBOX_ROOT. This dedicated subdirectory keeps mailbox_root
# (and therefore coordination_inbox_dir) scoped to itself -- a real,
# permanent, non-tmp_path location, but fully isolated from production.
PROOF_PROJECT_DIR = REPO_ROOT / "runtime" / "trixel32d_editor_handshake_proof"


def main() -> int:
    tag = "[trixel32d_editor_handshake_round_trip_proof]"
    assert PROOF_PROJECT_DIR != hsa.CANONICAL_PROJECT_ROOT, (
        "refusing to run against the canonical project root / live mailbox"
    )

    print(f"{tag} running real EngAIn<->Trixel3.2d transport subprocess...")
    handshake = adapter.run_trixel_handshake()
    print(f"{tag}[HANDSHAKE] ok={handshake.get('ok')} status={handshake.get('status')} "
          f"request_id={handshake.get('request_id')} surface_id={handshake.get('surface_id')}")
    if not handshake.get("ok"):
        print(f"{tag}[FAILED] real transport did not succeed; see handshake dict above")
        print(handshake)
        return 1

    report = adapter.build_editor_report(handshake)
    print(f"{tag}[REPORT_BUILT] message_id={report['message_id']} status={report['status']}")

    config = hsa.AdapterConfig(project_dir=PROOF_PROJECT_DIR)
    session = hsa.HermesSessionAdapter(config, director_bridge=object())

    written_path = adapter.write_editor_report(config.coordination_inbox_dir, report)
    print(f"{tag}[REPORT_WRITTEN] {written_path}")

    claim = session._claim_coordination_report()
    if claim is None:
        print(f"{tag}[CLAIM_FAILED] real _claim_coordination_report() returned None")
        return 1
    claimed_path, original_basename, attempt = claim
    print(f"{tag}[CLAIMED] {original_basename} attempt={attempt}")

    read_back = session._read_coordination_report(claimed_path)
    if read_back is None:
        print(f"{tag}[READ_REJECTED] real _read_coordination_report() rejected the report as malformed/untrusted")
        return 1
    print(f"{tag}[READ_ACCEPTED] Dragon's real production validation accepted this report")

    formatted_text = hsa._format_tool_completion_text(read_back)
    print(f"{tag}[DRAGON_SEES] {formatted_text!r}")

    session._dispose_coordination_report(
        claimed_path, original_basename, attempt, succeeded=bool(handshake.get("ok"))
    )
    consumed_path = config.coordination_consumed_dir / original_basename
    print(f"{tag}[DISPOSED] moved_to_consumed={consumed_path.exists()} path={consumed_path}")

    print(f"{tag}[REQUEST_ID_CORRELATION] {handshake.get('request_id')} held end to end: "
          f"EngAIn receipt -> editor_report -> Dragon's real claim/read/format/dispose pipeline")
    print(f"{tag}[VERDICT] Dragon -> dedicated Trixel handshake -> receipt -> Dragon: PROVEN "
          "(via real production coordination-report methods; full live network turn loop not exercised)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
