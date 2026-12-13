/// One optimizer run (FreshOpt.Opt): parameters, solver statistics, evaluation summary, and its actions.
Class FreshOpt.Plan.Run Extends %Persistent
{

Property runId As %String(MAXLEN = 64) [ Required ];

Property createdAt As %TimeStamp [ InitialExpression = {$zdatetime($ztimestamp, 3, , 0)} ];

Property asOf As %Date;

Property source As %String(MAXLEN = 32);

Property status As %String(MAXLEN = 64);

Property objective As %Numeric(SCALE = 2);

Property solveSeconds As %Numeric(SCALE = 2);

Property nScenarios As %Integer;

/// JSON: Params of the run
Property params As %String(MAXLEN = "");

/// JSON: plan totals + evaluation vs baselines (if run)
Property summary As %String(MAXLEN = "");

Index RunIdIdx On runId [ Unique ];

Index CreatedIdx On createdAt;

/// Store a plan document (the JSON written by freshopt.opt) and its actions. Returns the run id.
ClassMethod Store(doc As %DynamicObject) As %String
{
    tstart
    try {
        set run = ..%New()
        set run.runId = $select(doc.runId '= "": doc.runId, 1: "OPT-" _ $translate($zdatetime($ztimestamp, 3, , 3), "-: .", "") _ "-" _ $increment(^FreshOpt.Seq("plan")))
        set run.asOf = $zdateh(doc.asOf, 3), run.source = doc.source, run.status = doc.status
        set run.objective = doc.objective, run.solveSeconds = doc."solve_seconds", run.nScenarios = doc."n_scenarios"
        set run.params = $select($isobject(doc.params): doc.params.%ToJSON(), 1: "")
        set run.summary = $select($isobject(doc.summary): doc.summary.%ToJSON(), 1: "")
        $$$ThrowOnError(run.%Save())
        set seq = 0
        set it = doc."po_changes".%GetIterator()
        while it.%GetNext(, .x) {
            continue:x.reduceQty'>0
            set a = ##class(FreshOpt.Plan.Action).%New(), a.run = run, a.seq = $increment(seq)
            set a.actionType = "reducePO", a.part = x.part, a.supplier = x.supplier, a.po = x.po, a.poLine = x.poLine
            set a.dueDate = $zdateh(doc.asOf, 3) + x.requestedDay, a.qty = x.reduceQty, a.openQty = x.openQty
            $$$ThrowOnError(a.%Save())
        }
        set it = doc."new_orders".%GetIterator()
        while it.%GetNext(, .x) {
            set a = ##class(FreshOpt.Plan.Action).%New(), a.run = run, a.seq = $increment(seq)
            set a.actionType = "newPO", a.part = x.part, a.supplier = x.supplier
            set a.orderDate = $zdateh(doc.asOf, 3) + x.orderDay, a.dueDate = a.orderDate + x.leadDays, a.qty = x.qty
            $$$ThrowOnError(a.%Save())
        }
        tcommit
    } catch e {
        trollback
        throw e
    }
    quit run.runId
}

/// Latest run (or the given one) with its actions, as JSON for the API and dashboard.
ClassMethod Get(runId As %String = "") As %DynamicObject
{
    if runId = "" {
        &sql(SELECT TOP 1 %ID INTO :id FROM FreshOpt_Plan.Run ORDER BY createdAt DESC, %ID DESC)
    } else {
        &sql(SELECT %ID INTO :id FROM FreshOpt_Plan.Run WHERE runId = :runId)
    }
    if SQLCODE '= 0 quit ""
    set run = ..%OpenId(id)
    set out = {"runId": (run.runId), "createdAt": (run.createdAt), "asOf": ($zdate(run.asOf, 3)), "source": (run.source),
               "status": (run.status), "objective": (+run.objective), "solveSeconds": (+run.solveSeconds),
               "nScenarios": (+run.nScenarios), "actions": []}
    set out.params = $select(run.params '= "": {}.%FromJSON(run.params), 1: {})
    set out.summary = $select(run.summary '= "": {}.%FromJSON(run.summary), 1: {})
    set rs = ##class(%SQL.Statement).%ExecDirect(, "SELECT actionType, part, supplier, po, poLine, orderDate, dueDate, qty, openQty FROM FreshOpt_Plan.Action WHERE run = ? ORDER BY seq", id)
    while rs.%Next() {
        do out.actions.%Push({"type": (rs.actionType), "part": (rs.part), "supplier": (rs.supplier), "po": (rs.po),
            "poLine": (rs.poLine), "orderDate": ($select(rs.orderDate = "": "", 1: $zdate(rs.orderDate, 3))),
            "dueDate": ($select(rs.dueDate = "": "", 1: $zdate(rs.dueDate, 3))), "qty": (+rs.qty),
            "openQty": ($select(rs.openQty = "": "", 1: +rs.openQty))})
    }
    quit out
}

Storage Default
{
<Data name="RunDefaultData">
<Value name="1">
<Value>%%CLASSNAME</Value>
</Value>
<Value name="2">
<Value>runId</Value>
</Value>
<Value name="3">
<Value>createdAt</Value>
</Value>
<Value name="4">
<Value>asOf</Value>
</Value>
<Value name="5">
<Value>source</Value>
</Value>
<Value name="6">
<Value>status</Value>
</Value>
<Value name="7">
<Value>objective</Value>
</Value>
<Value name="8">
<Value>solveSeconds</Value>
</Value>
<Value name="9">
<Value>nScenarios</Value>
</Value>
<Value name="10">
<Value>params</Value>
</Value>
<Value name="11">
<Value>summary</Value>
</Value>
</Data>
<DataLocation>^FreshOpt.Plan.RunD</DataLocation>
<DefaultData>RunDefaultData</DefaultData>
<IdLocation>^FreshOpt.Plan.RunD</IdLocation>
<IndexLocation>^FreshOpt.Plan.RunI</IndexLocation>
<StreamLocation>^FreshOpt.Plan.RunS</StreamLocation>
<Type>%Storage.Persistent</Type>
}

}
