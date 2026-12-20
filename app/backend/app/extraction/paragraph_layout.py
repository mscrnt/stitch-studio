"""Pinned community-layout/3: continued row values beside smaller side notes.

Geometry only. Lines and original tool order never change. Existing ambiguity
is retained even when separating a smaller side paragraph improves grouping.
"""
from bisect import bisect_left
from statistics import median

from app.extraction import column_layout,community_layout,layout

PROFILE='community-layout/3'
NOTE_START=.55
NOTE_WIDTH=.35
NOTE_HEIGHT=.88
NOTE_LINES=2
ANCHOR_TOLERANCE=.75
MIN_COLUMN_HEIGHTS=4
FONT_REFERENCE=.1
CONTINUATION_HEIGHT=1.2
ROW_OVERLAP=.25


def _side_notes(body):
    if not body:return []
    left=min(l['bbox'][0] for l in body);right=max(l['bbox'][2] for l in body);width=right-left
    reference=[l for l in body if l['bbox'][0]<=left+FONT_REFERENCE*width]
    usual=median(layout._height(l) for l in reference)
    candidates=[l for l in body if l['bbox'][0]>=left+NOTE_START*width
                and l['bbox'][2]-l['bbox'][0]<=NOTE_WIDTH*width and layout._height(l)<=NOTE_HEIGHT*usual]
    # Sorting before clustering avoids one all-pairs search per line.
    lanes=[]
    for line in sorted(candidates,key=lambda l:l['bbox'][0]):
        if lanes and line['bbox'][0]-lanes[-1][0]['bbox'][0]<=usual:lanes[-1].append(line)
        else:lanes.append([line])
    return [group for lane in lanes for group in layout._paragraphs(sorted(lane,key=lambda l:(l['bbox'][1],l['bbox'][0])))
            if len(group)>=NOTE_LINES]


def _continued(groups):
    if not groups:return []
    firsts=[layout._rows(group)[0] for group in groups]
    usual=median(layout._height(line) for group in groups for line in group)
    values=sorted(row[1]['bbox'][0] for row in firsts if len(row)>1)
    clusters=[]
    for start in values:
        if clusters and start-clusters[-1][0]<=ANCHOR_TOLERANCE*usual:clusters[-1].append(start)
        else:clusters.append([start])
    anchors=sorted(median(cluster) for cluster in clusters if len(cluster)>=2)
    def near(start,own):
        tolerance=ANCHOR_TOLERANCE*usual
        if abs(start-own)<=tolerance:return True
        index=bisect_left(anchors,start)
        return any(abs(start-anchors[i])<=tolerance for i in (index-1,index) if 0<=i<len(anchors))
    made=[];active=None;last=None
    for group,row in zip(groups,firsts):
        first=row[0]
        if active and len(row)==1:
            label,value=active
            gap=first['bbox'][1]-last['bbox'][3]
            a,b=layout._height(first),layout._height(last)
            similar=max(a,b)<=CONTINUATION_HEIGHT*max(min(a,b),1e-6)
            overlap=min(first['bbox'][2],value['bbox'][2])>max(first['bbox'][0],value['bbox'][0])
            if (similar and -ROW_OVERLAP*max(a,b)<=gap<=layout.PARAGRAPH_GAP*max(a,b) and overlap
                and first['bbox'][0]>=label['bbox'][2]+usual and near(first['bbox'][0],value['bbox'][0])):
                made[-1].extend(group);last=max(group,key=lambda l:l['bbox'][3]);continue
        made.append(list(group));active=(row[0],row[1]) if len(row)>1 else None
        last=max(group,key=lambda l:l['bbox'][3])
    return made


def _main_groups(body):
    groups=[];kind='single';reason=None
    for band in community_layout._bands(body):
        gutters=column_layout._gutters(band)
        narrow=False
        if len(gutters)==1:
            a,b=gutters[0]
            sides=([l for l in band if l['bbox'][2]<=a],[l for l in band if l['bbox'][0]>=b])
            usual=median(layout._height(l) for l in band)
            narrow=any(max(l['bbox'][2] for l in side)-min(l['bbox'][0] for l in side)<MIN_COLUMN_HEIGHTS*usual for side in sides)
        if narrow:
            groups.extend(community_layout._column(band));reason=reason or 'ambiguous_columns'
        else:
            found,local_kind,local_reason=column_layout.propose(band,[])
            groups.extend(found)
            if local_kind=='two_column':kind='two_column'
            reason=reason or local_reason
    return groups,'raw' if reason else kind,reason


def propose(body,words):
    original,kind,reason=column_layout.propose(body,words)
    # Turned or overlapping text has no proven continuation direction.
    if reason in ('rotated_text','overlapping_text'):return original,kind,reason
    notes=_side_notes(body)
    if not notes:
        found,main_kind,main_reason=_main_groups(body)
        reason=reason or main_reason
        return _continued(found),'raw' if reason else main_kind,reason
    note_ids={line['id'] for group in notes for line in group}
    main=[line for line in body if line['id'] not in note_ids]
    main_groups,main_kind,main_reason=_main_groups(main)
    reason=reason or main_reason
    return _continued(main_groups)+notes,'raw' if reason else 'two_column',reason
