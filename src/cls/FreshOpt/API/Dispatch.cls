/// FreshOpt REST API, mounted at /api/freshopt/v1 in the SCO namespace.
///
/// GET /lots/next-expiring?item=PART003[&asOf=2026-12-11|TODAY][&guardDays=21][&location=LOC-WARE-001]
///   200 {item, asOf, guardDays, shipLifeCutoff, lot{uid,lotNumber,quantity,expirationDate,daysToExpiry,...}|null, reason, counts}
///   400 missing/invalid parameter, 404 unknown item
/// GET /items/:item/next-expiring-lot   same, item in the path
/// GET /inventory/parts[?location=..][&asOf=..]  per component: shippable vs min, backlog need (BOM), next lot
/// GET /plans/latest | /plans/:runId    optimizer run (params, solver stats, evaluation) + recommended actions
/// POST /plans                           store a plan document from freshopt.opt (needs a write-capable SCO role)
/// POST /plans/run[?scenarios=12&evaluate=100]  run the optimizer in IRIS (Embedded Python) and store the plan
/// GET /humidity/status[?location=LOC-WARE-001]   current, 48h forecast, peak, level, at-risk stock, open issue
/// POST /humidity/poll[?location=...]              poll the weather feed now and evaluate the alert
/// GET /health                           {status, version, asOf}
Class FreshOpt.API.Dispatch Extends %CSP.REST
{

Parameter CONTENTTYPE = "application/json";

Parameter CHARSET = "utf-8";

Parameter HandleCorsRequest = 1;

/// Keep equal to <Version> in module.xml (checked by tests/test_sco_integration.py)
Parameter VERSION = "0.4.0";

XData UrlMap [ XMLNamespace = "http://www.intersystems.com/urlmap" ]
{
<Routes>
  <Route Url="/health" Method="GET" Call="Health" />
  <Route Url="/lots/next-expiring" Method="GET" Call="NextExpiringQuery" />
  <Route Url="/items/:item/next-expiring-lot" Method="GET" Call="NextExpiring" />
  <Route Url="/inventory/parts" Method="GET" Call="InventoryParts" />
  <Route Url="/humidity/status" Method="GET" Call="HumidityStatus" />
  <Route Url="/plans/run" Method="POST" Call="PlanRun" />
  <Route Url="/plans/latest" Method="GET" Call="PlanGet" />
  <Route Url="/plans/:runId" Method="GET" Call="PlanGet" />
  <Route Url="/plans" Method="POST" Call="PlanStore" />
  <Route Url="/humidity/poll" Method="POST" Call="HumidityPoll" />
</Routes>
}

ClassMethod Health() As %Status
{
    write {"status": "ok", "version": (..#VERSION), "asOf": (##class(FreshOpt.Inventory.Lots).AsOf())}.%ToJSON()
    quit $$$OK
}

ClassMethod NextExpiringQuery() As %Status
{
    quit ..NextExpiring($get(%request.Data("item", 1)))
}

ClassMethod NextExpiring(item As %String) As %Status
{
    if item = "" quit ..Fail(400, "query parameter 'item' is required")
    try {
        set res = ##class(FreshOpt.Inventory.Lots).NextExpiring(item,
            $get(%request.Data("asOf", 1)), $get(%request.Data("guardDays", 1)), $get(%request.Data("location", 1)))
        write res.%ToJSON()
    } catch e {
        set msg = $system.Status.GetOneErrorText(e.AsStatus())
        return ..Fail($select(msg["unknown item": 404, 1: 400), $piece(msg, ": ", 2, *))
    }
    quit $$$OK
}

ClassMethod InventoryParts() As %Status
{
    try {
        set res = {"asOf": (##class(FreshOpt.Inventory.Lots).AsOf($get(%request.Data("asOf", 1)))),
                   "parts": (##class(FreshOpt.Inventory.Lots).PartsSummary($get(%request.Data("location", 1), "LOC-WARE-001"), $get(%request.Data("asOf", 1))))}
        write res.%ToJSON()
    } catch e {
        return ..Fail(400, $system.Status.GetOneErrorText(e.AsStatus()))
    }
    quit $$$OK
}

ClassMethod PlanGet(runId As %String = "") As %Status
{
    set:runId="latest" runId = ""
    set res = ##class(FreshOpt.Plan.Run).Get(runId)
    if res = "" quit ..Fail(404, "no optimizer run"_$select(runId = "": " yet", 1: " "_runId))
    write res.%ToJSON()
    quit $$$OK
}

ClassMethod PlanStore() As %Status
{
    if '..CanWrite() quit ..Fail(403, "storing plans needs %All, SC_SC_API_CRUD, SC_SC_Developer or SC_SC_Sys_Admin")
    try {
        set doc = {}.%FromJSON(%request.Content)
        set id = ##class(FreshOpt.Plan.Run).Store(doc)
        set %response.Status = "201 Created"
        write {"runId": (id)}.%ToJSON()
    } catch e {
        return ..Fail(400, $system.Status.GetOneErrorText(e.AsStatus()))
    }
    quit $$$OK
}

ClassMethod PlanRun() As %Status
{
    if '..CanWrite() quit ..Fail(403, "running the optimizer needs %All, SC_SC_API_CRUD, SC_SC_Developer or SC_SC_Sys_Admin")
    set n = $get(%request.Data("scenarios", 1), 12), ev = $get(%request.Data("evaluate", 1), 100)
    if (n '= +n) || (n < 1) || (n > 50) || (ev '= +ev) || (ev < 0) || (ev > 500) quit ..Fail(400, "scenarios must be 1-50, evaluate 0-500")
    try {
        set id = ##class(FreshOpt.Opt.Runner).Run(n, ev)
        set %response.Status = "201 Created"
        write ##class(FreshOpt.Plan.Run).Get(id).%ToJSON()
    } catch e {
        set msg = $system.Status.GetOneErrorText(e.AsStatus())
        return ..Fail($select(msg["in progress": 409, 1: 500), msg)
    }
    quit $$$OK
}

ClassMethod CanWrite() As %Boolean
{
    for r = "%All", "SC_SC_API_CRUD", "SC_SC_Developer", "SC_SC_Sys_Admin" {
        if $listfind($listfromstring($roles), r) return 1
    }
    quit 0
}

ClassMethod HumidityStatus() As %Status
{
    set loc = $get(%request.Data("location", 1), "LOC-WARE-001")
    try {
        set st = ##class(FreshOpt.Weather.Alerts).Status(loc)
        set cat = ##class(FreshOpt.Weather.Alerts).#CATEGORY
        do st.%Set("openIssue", "", "null")
        &sql(SELECT TOP 1 uid, description, severity, urgency, recordCreatedTime INTO :uid, :d, :sev, :urg, :t
             FROM SC_Data.Issue WHERE issueCategory = :cat AND impactedObjectId = :loc AND status <> 'closed' ORDER BY recordCreatedTime DESC)
        if SQLCODE = 0 set st.openIssue = {"uid": (uid), "description": (d), "severity": (sev), "urgency": (urg), "createdAt": (t)}
        write st.%ToJSON()
    } catch e {
        return ..Fail(400, $system.Status.GetOneErrorText(e.AsStatus()))
    }
    quit $$$OK
}

ClassMethod HumidityPoll() As %Status
{
    set loc = $get(%request.Data("location", 1), "LOC-WARE-001")
    set res = {}.%FromJSON(##class(FreshOpt.Weather.Feed).PollNow(loc, ""))
    if res.error '= "" quit ..Fail(502, res.error)
    do res.alert.%Remove("status")
    write res.%ToJSON()
    quit $$$OK
}

ClassMethod Fail(code As %Integer, message As %String) As %Status
{
    set %response.Status = code _ " " _ $case(code, 400: "Bad Request", 403: "Forbidden", 404: "Not Found", 409: "Conflict", 500: "Internal Server Error", 502: "Bad Gateway", : "Error")
    write {"error": (message)}.%ToJSON()
    quit $$$OK
}

}
