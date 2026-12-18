"""Actor-free chart material passed to a chosen audience. No database or app imports."""
import copy

from app.charts import document

SCHEMA, VERSION = 'stitch-chart-transfer', 1
PROVENANCE = {'conversion': 'reviewed_before_transfer'}
PLACEHOLDER = 'Correction reviewed before transfer.'


def explanations_of(value, allowed=None):
    if value is None:
        return {}
    document._need(isinstance(value, dict) and len(value) <= document.MOST_CORRECTIONS, 'explanations_invalid', 'explanations')
    result = {}
    for key, text in value.items():
        document._need(isinstance(key, str) and len(key) <= 20 and (allowed is None or key in allowed), 'explanations_invalid', 'explanations')
        document._text(text, document.MOST_NOTE, 'explanations', empty=True)
        if text.strip():
            result[key] = text.strip()
    return result


def _projection(doc, explanations):
    review = copy.deepcopy(doc['review'])
    review['notes'], review['outdated'] = '', 0
    for cell in review['cells']:
        cell['note'] = PLACEHOLDER
    made = document.derive(doc['detection'], review, doc['profile'])
    document._need(made['summary']['approvable'], 'document_invalid', 'summary')
    allowed = {f"{cell['row']}:{cell['column']}" for cell in review['cells']}
    chosen = explanations_of(explanations, allowed)
    return {**made, 'schema': SCHEMA, 'provenance': dict(PROVENANCE), 'explanations': chosen}


def project(doc, explanations=None):
    if not isinstance(doc, dict):
        raise document.Invalid('schema_invalid')
    if doc.get('schema') == SCHEMA:
        validate(doc)
        return _projection(doc, explanations)
    document.validate(doc)
    return _projection(doc, explanations)


def validate(value):
    document._keys(value, document._TOP | {'provenance', 'explanations'}, set(), 'transfer')
    document._need(value['schema'] == SCHEMA and document._integer(value['version'], 1, 1)
                   and value['provenance'] == PROVENANCE, 'schema_invalid', 'transfer')
    document._check_derived(value)
    # All public review fields must already be scrubbed. Re-derivation compares
    # every source reference, corrected cell, repeat, count and diagnostic.
    expected = _projection(value, value['explanations'])
    document._need(document.encode(value) == document.encode(expected), 'document_mismatch', 'transfer')
    document._need(value['detection']['preview'] is not None, 'document_invalid', 'preview')
    return value


encode = document.encode
