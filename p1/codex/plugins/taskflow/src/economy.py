"""Reconcile measured, archived manager and per-node partitions on a copy."""
from live_budget import snapshot,number

def host_cost(state):
    row=state.get('managerPhase')
    if not isinstance(row,dict) or number(row.get('credits')) is None:return None
    return dict(credits=row['credits'],closed=row.get('closed') is True)

def refresh_budget(state,manager=...):
    if manager is ...:manager=host_cost(state)
    summary=snapshot(state,manager)
    state['budgetLive']=summary
    return dict(summary)

def ledger(state,manager):
    state['charges']=refresh_budget(state,manager)
    return dict(state['charges'])

