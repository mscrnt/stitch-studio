"""Typed source fragments and conservative, source-preserving statement patches."""
import hashlib

from pydantic import BaseModel,ConfigDict,Field,model_validator


class Changed(ValueError):pass


class Fragment(BaseModel):
    model_config=ConfigDict(strict=True,extra='forbid')
    statement_target:str=Field(min_length=1,max_length=120)
    statement_sha256:str=Field(pattern=r'^[0-9a-f]{64}$')
    statement_text:str=Field(min_length=1,max_length=65536)
    start:int=Field(ge=0)
    end:int=Field(gt=0)

    @model_validator(mode='after')
    def source_bounds(self):
        if not self.start<self.end<=len(self.statement_text) or hashlib.sha256(self.statement_text.encode()).hexdigest()!=self.statement_sha256:
            raise ValueError('source_fragment')
        return self

    def bind(self,unit):
        if self.statement_text[self.start:self.end]!=unit['text'] or hashlib.sha256(unit['text'].encode()).hexdigest()!=unit['target_sha256']:
            raise Changed('source_fragment')
        return self


def patch(current,changes,maximum=2000):
    """Changes are (bound Fragment, replacement). Edited or ambiguous spans refuse."""
    first=changes[0][0];original=first.statement_text;positions=[]
    for source,replacement in changes:
        if (source.statement_target,source.statement_sha256,source.statement_text)!=(first.statement_target,first.statement_sha256,original):
            raise Changed('source_fragment')
        text=original[source.start:source.end]
        if current==original:start,end=source.start,source.end
        else:
            # Never guess which occurrence an earlier edit moved or replaced.
            if original.count(text)!=1 or current.count(text)!=1:raise Changed('edited_fragment')
            start=current.index(text);end=start+len(text)
        positions.append((start,end,replacement))
    positions.sort(key=lambda p:p[0])
    if any(left[1]>right[0] for left,right in zip(positions,positions[1:])):raise Changed('overlapping_fragments')
    result=current
    for start,end,replacement in reversed(positions):result=result[:start]+replacement+result[end:]
    if len(result)>maximum:raise Changed('statement_too_long')
    return result
