"""Text-only patches, validated as a set against the original content."""
from planner import need
def expand(change,prior):
    if isinstance(change,str):
        need('\x00' not in change and len(change.encode())<=256000,'edit_size')
        return change
    need(isinstance(prior,str) and prior and isinstance(change,list) and 1<=len(change)<=16,'edit_list')
    intervals=[]
    for part in change:
        need(isinstance(part,dict) and set(part)=={'find','replace'},'edit_fields')
        token,value=part['find'],part['replace']
        need(isinstance(token,str) and token and isinstance(value,str),'edit_value')
        left=prior.find(token)
        need(left>=0 and prior.rfind(token)==left,'unique_fragment')
        need(token!=value,'edit_value')
        intervals.append((left,left+len(token),value))
    pos=0;chunks=[]
    for left,right,value in sorted(intervals):
        need(left>=pos,'overlap')
        chunks.extend([prior[pos:left],value]);pos=right
    result=''.join(chunks)+prior[pos:]
    need(result!=prior and result.strip() and '\x00' not in result and len(result.encode())<=256000,'edit_result')
    return result
