"""Run a named, deployment-trusted unittest. Candidate input is JSON only."""
import sys,unittest,json,importlib.util,contextlib,io,os
def check():
    path,case=sys.argv[1:]
    spec=importlib.util.spec_from_file_location('contract',path)
    module=importlib.util.module_from_spec(spec)
    module.INPUT=json.loads(sys.stdin.buffer.read())
    with contextlib.redirect_stdout(io.StringIO()),contextlib.redirect_stderr(io.StringIO()):
        spec.loader.exec_module(module)
        tests=unittest.defaultTestLoader.loadTestsFromModule(module)
        def flatten(suite):
            for t in suite:
                if isinstance(t,unittest.TestSuite):yield from flatten(t)
                elif t.id()=='contract.'+case:yield t
        selected=list(flatten(tests))
        if len(selected)!=1:return 'missing_test'
        result=unittest.TestResult()
        selected[0].run(result)
        if not result.testsRun:return 'zero_tests'
        if result.skipped or result.expectedFailures:return 'skipped'
        if result.errors:return 'unexecutable'
        if result.failures or not result.wasSuccessful():return 'failed'
        return 'passed'
if __name__=='__main__':
    try:status=check()
    except BaseException:status='unexecutable'
    print(json.dumps(dict(status=status,pid=os.getpid())))
