/// Runs the FreshOpt optimizer inside IRIS through Embedded Python (same code as `python -m freshopt.opt`),
/// reading SC_Data in-process and storing the plan in FreshOpt.Plan.*.
/// Needs highspy and the freshopt package in ^FreshOpt.Config("opt","pythonPath") (FreshOpt.Setup.InstallPython).
Class FreshOpt.Opt.Runner
{

ClassMethod PythonPath() As %String
{
    quit $get(^FreshOpt.Config("opt", "pythonPath"), "/home/irisowner/freshopt-python")
}

/// Solve (and evaluate) and return the plan document as JSON text.
ClassMethod Solve(nScenarios As %Integer = 12, nEval As %Integer = 100, path As %String = "") As %String [ Language = python ]
{
    import sys, json
    if path not in sys.path:
        sys.path.insert(0, path)
    from freshopt.opt.data import tables_from_iris
    from freshopt.opt.model import Params
    from freshopt.opt.__main__ import make_plan
    plan = make_plan(tables_from_iris(), Params(n_scenarios=int(nScenarios)), "iris-embedded", int(nEval), log=lambda *a: None)
    return json.dumps(plan, default=float)
}

/// Run, store, and return the stored run id. One run at a time.
ClassMethod Run(nScenarios As %Integer = 12, nEval As %Integer = 100) As %String
{
    lock +^FreshOpt.Lock("opt"):0
    if '$test $$$ThrowStatus($$$ERROR($$$GeneralError, "an optimizer run is already in progress"))
    try {
        set json = ..Solve(nScenarios, nEval, ..PythonPath())
        set id = ##class(FreshOpt.Plan.Run).Store({}.%FromJSON(json))
    } catch e {
        lock -^FreshOpt.Lock("opt")
        throw e
    }
    lock -^FreshOpt.Lock("opt")
    quit id
}

/// SQL entry point: SELECT FreshOpt_Opt.Runner_RunSQL(12, 100)
ClassMethod RunSQL(nScenarios As %Integer = 12, nEval As %Integer = 100) As %String [ SqlProc ]
{
    try {
        return ..Run(nScenarios, nEval)
    } catch e {
        return "ERROR " _ $system.Status.GetOneErrorText(e.AsStatus())
    }
}

}
