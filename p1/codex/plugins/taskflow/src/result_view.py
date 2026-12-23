"""Positive field projection. Never relay stack traces or arbitrary diagnostics."""
import re
def compact_result(result):
    if not isinstance(result,dict):return {}
    def take(data,keys):
        return {k:data[k] for k in keys.split() if k in data and (type(data[k]) in (str,int,bool,float) or
            isinstance(data[k],list) and all(type(x) in (str,int,float) for x in data[k]))}
    view=take(result,'run version status revision task node ticket final file files next concerns')
    sub={'after':'seq','validation':'ok code tests','preflight':'ok','budgetLive':'credits partial',
         'candidate':'folder digest hostHelper','workspace':'folder files','progress':'elapsedSeconds targetCredits charges',
         'managerPhase':'status model effort cost seconds','integration':'ok code tests filesOnly','diagnostic':'ok code tests filesOnly'}
    for name,keys in sub.items():
        data=result.get(name)
        if not isinstance(data,dict):continue
        out=take(data,keys)
        if name in ('integration','diagnostic') and data.get('ok') is False and data.get('summary'):
            out['summary']='[redacted]'
            for line in reversed(str(data['summary']).splitlines()):
                error=re.match(r'([A-Za-z]{1,64}(?:Error|Exception)):',line)
                if error:
                    out['exceptionType']=error[1];break
        if out:view[name]=out
    return view
