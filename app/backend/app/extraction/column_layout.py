"""Pinned community-layout/2: unequal columns and source rows beside captions.

A few spanning lines may cross a genuine column gutter. A strip containing only
short labels is not another column. The geometry knows no pattern vocabulary;
every line remains present, and tables still require reading-order review.
"""
from bisect import bisect_left, bisect_right
from statistics import median

from app.extraction import community_layout, layout

PROFILE = 'community-layout/2'
MOST_CROSSING_SHARE = .15
LEAST_COLUMN_SHARE = .10


def _gutters(lines):
    """Supported whitespace intervals in O(n log n), including unequal columns."""
    left = min(line['bbox'][0] for line in lines)
    right = max(line['bbox'][2] for line in lines)
    least = max(median(layout._height(line) for line in lines), 4.)
    by_end = sorted(lines, key=lambda line: line['bbox'][2])
    by_start = sorted(lines, key=lambda line: line['bbox'][0])
    ends = [line['bbox'][2] for line in by_end]
    starts = [line['bbox'][0] for line in by_start]
    prefix_left, reach = [], right
    for line in by_end:
        reach = min(reach, line['bbox'][0])
        prefix_left.append(reach)
    suffix_right, reach = [0.] * len(lines), left
    for index in range(len(lines) - 1, -1, -1):
        reach = max(reach, by_start[index]['bbox'][2])
        suffix_right[index] = reach
    edges = sorted(set(starts + ends))
    found = []
    for a, b in zip(edges, edges[1:]):
        if b - a < least:
            continue
        nleft, first_right = bisect_right(ends, a), bisect_left(starts, b)
        nright = len(lines) - first_right
        if min(nleft, nright) < layout.LEAST_PER_COLUMN:
            continue
        if len(lines) - nleft - nright > MOST_CROSSING_SHARE * len(lines):
            continue
        if min(ends[nleft - 1] - prefix_left[nleft - 1],
               suffix_right[first_right] - starts[first_right]) < LEAST_COLUMN_SHARE * (right - left):
            continue
        found.append((a, b))
    return found


def propose(body, words):
    if not body:
        return [], 'single', None
    if layout._sideways(words) or layout._overlapping(words):
        return community_layout.propose(body, words)
    groups, reasons, columns = [], [], False
    for band in community_layout._bands(body):
        gutters = _gutters(band)
        reason = None
        if len(gutters) == 1:
            gutter = gutters[0]
            groups.extend(community_layout._two_columns(band, gutter))
            columns = True
            sides = ([line for line in band if line['bbox'][2] <= gutter[0]],
                     [line for line in band if line['bbox'][0] >= gutter[1]])
            if any(layout._table_like(side) for side in sides):
                reason = 'table_like'
        else:
            # Preserve aligned source rows even when their meaning/order needs
            # review. Unlike the tool order, this cannot strand labels in one
            # region and put their values several regions later.
            groups.extend(community_layout._column(band))
            if len(gutters) > 1:
                reason = 'many_columns_or_table'
            else:
                _, old_layout, reason = community_layout.propose(band, [])
                if old_layout == 'two_column' and reason is None:
                    reason = 'ambiguous_columns'
        if reason:
            reasons.append(reason)
    return groups, 'raw' if reasons else 'two_column' if columns else 'single', reasons[0] if reasons else None
