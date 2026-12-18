"""Pinned community-layout/1: local page bands, table-row proposals and continued paragraphs.

This knows geometry, never pattern vocabulary. Original tool order and every word
remain in the manifest. Tables and several columns still require layout review.
"""
from statistics import median

from app.extraction import layout

PROFILE = 'community-layout/1'
BAND_GAP = 2.5  # line heights of blank space separating independent horizontal areas


def margins(lines, margin, decoration):
    """An edge cell aligned with at least two body segments belongs to that row.

    A lone marginal note stays a margin; this never classifies the cell's wording.
    """
    kept = set(margin)
    for row in layout._rows([line for line in lines if line['id'] not in decoration]):
        if len(row) >= 3 and sum(line['id'] not in margin for line in row) >= 2:
            kept.difference_update(line['id'] for line in row)
    return kept


def _bands(body):
    if not body:
        return []
    typical = median(layout._height(line) for line in body)
    bands, bottom = [], None
    for row in layout._rows(body):
        if bands and min(line['bbox'][1] for line in row) - bottom <= BAND_GAP * typical:
            bands[-1].extend(row)
        else:
            bands.append(list(row))
        bottom = max(line['bbox'][3] for line in row)
    return bands


def _column(lines):
    """A table row stays together; paragraphs on either side remain separate."""
    groups, paragraph = [], []
    for row in layout._rows(lines):
        if len(row) > 1:
            groups.extend(layout._paragraphs(paragraph))
            paragraph.clear()
            groups.append(row)
        else:
            paragraph.extend(row)
    groups.extend(layout._paragraphs(paragraph))
    return groups


def _two_columns(body, gutter):
    # Full-width headings delimit bands, as in 1.0. Within each side, keep table
    # cells in visual row order rather than joining them to neighbouring prose.
    groups, band, spanning = [], [], []

    def close():
        left = [line for line in band if line['bbox'][2] <= gutter[0]]
        left_ids = {line['id'] for line in left}
        groups.extend(_column(left))
        groups.extend(_column([line for line in band if line['id'] not in left_ids]))
        band.clear()

    for line in sorted(body, key=lambda line: (line['bbox'][1], line['bbox'][0])):
        if line['bbox'][0] < gutter[1] and line['bbox'][2] > gutter[0]:
            close()
            spanning.append(line)
        else:
            if spanning:
                groups.extend(layout._paragraphs(spanning))
                spanning.clear()
            band.append(line)
    close()
    groups.extend(layout._paragraphs(spanning))
    return groups


def propose(body, words):
    sideways = layout._sideways(words)
    if sideways or layout._overlapping(words):
        reason = 'rotated_text' if sideways else 'overlapping_text'
        return layout._group_raw(body), 'raw', reason
    groups, reasons, columns = [], [], False
    rank = {line['id']: index for index, line in enumerate(body)}
    for band in _bands(body):
        left, right = min(line['bbox'][0] for line in band), max(line['bbox'][2] for line in band)
        narrow = [line for line in band if line['bbox'][2] - line['bbox'][0] <= layout.NARROW * (right - left)]
        gutters = layout._gutters(band, left, right)
        reason = None
        if len(gutters) >= 2 and len(narrow) >= layout.MOST_NARROW_SHARE * len(band):
            reason = 'many_columns_or_table'
        elif len(gutters) == 1 and len(narrow) >= layout.MOST_NARROW_SHARE * len(band):
            gutter = gutters[0]
            sides = [[line for line in narrow if line['bbox'][2] <= gutter[0]],
                     [line for line in narrow if line['bbox'][0] >= gutter[1]]]
            if min(map(len, sides)) >= layout.LEAST_PER_COLUMN:
                groups.extend(_two_columns(band, gutter))
                columns = True
                if any(layout._table_like(side) for side in sides):
                    reasons.append('table_like')
                continue
            reason = 'ambiguous_columns'
        elif layout._table_like(band):
            reason = 'table_like'
        if reason:
            reasons.append(reason)
            # Keep tool order within an ambiguous band. Join only consecutive
            # geometric neighbours; a line from another column breaks a paragraph.
            groups.extend(layout._paragraphs(sorted(band, key=lambda line: rank[line['id']])))
        else:
            groups.extend(_column(band))
    return groups, 'raw' if reasons else 'two_column' if columns else 'single', reasons[0] if reasons else None
