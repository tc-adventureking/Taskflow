"""Compact historical receipts. Exclude opaque diagnostics from user summaries."""
from result_view import compact_result
import re
def receipt(row):
    view=compact_result(row)
    if isinstance(row,dict):
        text=row.get('diagnostic')
        if isinstance(text,str):
            # Suppress arbitrary statements. Keep short status labels.
            if (re.fullmatch(r'[a-z\u4e00-\u9fff ]{2,60}',text)
                and not re.search(r'password|secret|bearer|token|key|credential|授权|令牌|密钥',text,re.I)):
                view['diagnostic']=text
            else:view['diagnostic']='[redacted]'
    return view
