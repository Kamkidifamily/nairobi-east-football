"""Local operator tool: generate an auditable pinned evidence JSON from reviewed official CSV.

Validation uses the existing verified_evidence gate. This does not independently
verify the source or assert API-Football membership; the reviewer must do that.
"""
import argparse
import hashlib
import json
import os
import tempfile
from pathlib import Path

from fastapi import HTTPException
from app.football_roster import official_rows, verified_evidence


def build_evidence(csv_path, output_path, source_url, reviewer, verified_on,
                   competition_id, provider_league_id, provider_season, confirmed):
    if not confirmed:
        raise ValueError('Explicit independent official-registration review attestation required')
    output_path = Path(output_path)
    if output_path.exists():
        raise ValueError('Output exists; choose a new path (pinned evidence must be immutable)')
    rows = official_rows(Path(csv_path).read_text(encoding='utf-8-sig'))
    evidence = {
        'source_url': source_url, 'evidence_type': 'official_registration_roster',
        'season': '2026/27', 'competition_id': competition_id,
        'provider_league_id': provider_league_id, 'provider_season': provider_season,
        'season_verified': True, 'registration_roster_verified': True,
        'complete_roster_verified': True, 'verified_by': reviewer,
        'verified_on': verified_on, 'registered_teams': [r['name'] for r in rows],
    }
    raw = (json.dumps(evidence, ensure_ascii=False, indent=2, sort_keys=True) + '\n').encode('utf-8')
    digest = hashlib.sha256(raw).hexdigest()
    # Validate the exact bytes/digest with the application's existing gate;
    # isolate environment changes to this process and never persist credentials.
    with tempfile.TemporaryDirectory() as temp:
        test_path = Path(temp) / 'candidate.json'
        test_path.write_bytes(raw)
        old_path = os.environ.get('NEF_ROSTER_VERIFIED_EVIDENCE_PATH')
        old_hash = os.environ.get('NEF_ROSTER_VERIFIED_EVIDENCE_SHA256')
        try:
            os.environ['NEF_ROSTER_VERIFIED_EVIDENCE_PATH'] = str(test_path)
            os.environ['NEF_ROSTER_VERIFIED_EVIDENCE_SHA256'] = digest
            verified_evidence(rows, competition_id, provider_league_id, provider_season)
        except HTTPException as exc:
            raise ValueError('Candidate failed existing verified_evidence validation') from exc
        finally:
            for key, prior in [('NEF_ROSTER_VERIFIED_EVIDENCE_PATH', old_path),
                               ('NEF_ROSTER_VERIFIED_EVIDENCE_SHA256', old_hash)]:
                if prior is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = prior
    with output_path.open('xb') as dest:
        dest.write(raw)
    return digest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--csv', required=True, type=Path, help='Reviewed one-column team_name roster CSV')
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--source-url', required=True, help='Official https fkfnairobieast.co.ke/registrations/ or /rosters/ URL')
    parser.add_argument('--reviewer', required=True)
    parser.add_argument('--reviewed-on', required=True, help='ISO date YYYY-MM-DD')
    parser.add_argument('--competition-id', required=True, type=int)
    parser.add_argument('--provider-league-id', required=True, type=int)
    parser.add_argument('--provider-season', required=True, type=int)
    parser.add_argument('--confirm-reviewed-registration-roster', action='store_true',
                        help='I independently confirmed this official 2026/27 complete registration roster')
    args = parser.parse_args()
    try:
        digest = build_evidence(args.csv, args.output, args.source_url,
            args.reviewer, args.reviewed_on, args.competition_id, args.provider_league_id,
            args.provider_season, args.confirm_reviewed_registration_roster)
    except (ValueError, OSError, HTTPException) as exc:
        parser.error(str(exc))
    print('Evidence path:', args.output.resolve())
    print('SHA-256:', digest)
    print('Pin both values in NEF_ROSTER_VERIFIED_EVIDENCE_PATH and NEF_ROSTER_VERIFIED_EVIDENCE_SHA256.')
    print('A provider roster still must match this verified list exactly; this file does not grant enrollment.')


if __name__ == '__main__':
    main()
