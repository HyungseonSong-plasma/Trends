"""Trusted-fixture adapter; source IDs refer to Candidate detailed grouping."""
from core.contracts import TextFragment


def candidate_fragments(detail):
    if detail['format'] != 'physical-layout-candidate-1':
        raise ValueError('Unexpected detail format')
    return tuple(TextFragment((0, i, 0), tuple(line['bbox']))
                 for i, line in enumerate(detail['grouping']['lines']))
