/// Humidity alerting on top of FreshOpt.Weather.Reading, raising SCO issues (SC_Data.Issue).
///
/// Rule (thresholds in ^FreshOpt.Config("humidity",...), defaults below):
///   level(rh) = critical if rh >= critical; high if rh >= high; else normal
///   alert     = level(current observed) or level(max forecast in the next horizonHours) is not normal
///   one open issue per location (issueCategory "Humidity"): created, then updated in place;
///   closed (resolutionType "noLongerValid") once current and forecast peak are both below high - hysteresis.
/// Severity: high 2, critical 3. Urgency: 3 if the condition is now or within 12 h, 2 within 24 h, else 1.
Class FreshOpt.Weather.Alerts
{

Parameter CATEGORY = "Humidity";

ClassMethod Cfg(key As %String, default As %String) As %String
{
    quit $get(^FreshOpt.Config("humidity", key), default)
}

ClassMethod Level(rh As %Numeric) As %String
{
    if rh = "" quit "unknown"
    if rh >= ..Cfg("critical", 90) quit "critical"
    if rh >= ..Cfg("high", 80) quit "high"
    quit "normal"
}

/// Current humidity situation for a location (no side effects). nowUtc defaults to the clock.
ClassMethod Status(locationId As %String = "LOC-WARE-001", nowUtc As %String = "") As %DynamicObject
{
    set:nowUtc="" nowUtc = $zdatetime($ztimestamp, 3, , 0)
    set horizon = ..Cfg("horizonHours", 48)
    set endUtc = $system.SQL.Functions.DATEADD("hh", horizon, nowUtc)
    set out = {"locationId": (locationId), "nowUtc": (nowUtc), "horizonHours": (+horizon),
               "thresholds": {"high": (+..Cfg("high", 80)), "critical": (+..Cfg("critical", 90)), "hysteresis": (+..Cfg("hysteresis", 5))},
               "current": null, "peak": null, "onset": null, "forecast": []}

    &sql(SELECT TOP 1 %ID, validAt, relativeHumidity, temperature, source INTO :id, :t, :rh, :temp, :src
         FROM FreshOpt_Weather.Reading WHERE locationId = :locationId AND kind = 'observed' AND validAt <= :nowUtc
         ORDER BY validAt DESC)
    if SQLCODE = 0 set out.current = {"readingId": (id), "validAt": (t), "relativeHumidity": (+rh), "temperature": (+temp), "source": (src), "level": (..Level(rh))}

    set rs = ##class(%SQL.Statement).%ExecDirect(, "SELECT %ID, validAt, relativeHumidity, temperature FROM FreshOpt_Weather.Reading WHERE locationId = ? AND kind = 'forecast' AND validAt > ? AND validAt <= ? ORDER BY validAt", locationId, nowUtc, endUtc)
    set peak = "", high = out.thresholds.high
    while rs.%Next() {
        do out.forecast.%Push({"validAt": (rs.validAt), "relativeHumidity": (+rs.relativeHumidity), "temperature": (+rs.temperature)})
        // onset: first forecast hour at or above the high threshold (drives urgency)
        if (out.onset = "") && (rs.relativeHumidity >= high) {
            set out.onset = {"validAt": (rs.validAt), "relativeHumidity": (+rs.relativeHumidity),
                             "inHours": ($number($system.SQL.Functions.DATEDIFF("mi", nowUtc, rs.validAt) / 60, 1))}
        }
        if (peak = "") || (rs.relativeHumidity > peak) {
            set peak = rs.relativeHumidity
            set out.peak = {"readingId": (rs.%Get("ID")), "validAt": (rs.validAt), "relativeHumidity": (+peak), "level": (..Level(peak)),
                            "inHours": ($number($system.SQL.Functions.DATEDIFF("mi", nowUtc, rs.validAt) / 60, 1))}
        }
    }
    set cur = $select($isobject(out.current): out.current.relativeHumidity, 1: "")
    set out.level = $select(..Rank(..Level(cur)) >= ..Rank(..Level(peak)): ..Level(cur), 1: ..Level(peak))
    set out.atRisk = ..AtRiskInventory(locationId)
    quit out
}

ClassMethod Rank(level As %String) As %Integer
{
    quit $case(level, "critical": 3, "high": 2, "normal": 1, : 0)
}

/// Humidity-sensitive stock on hand (unexpired as of the FreshOpt as-of date), by product category.
ClassMethod AtRiskInventory(locationId As %String) As %DynamicArray
{
    set cats = ..Cfg("categories", "Cookies,Candy,Chocolate")
    set asOf = ##class(FreshOpt.Inventory.Lots).AsOf() _ " 00:00:00"
    set out = []
    set rs = ##class(%SQL.Statement).%ExecDirect(, "SELECT %EXACT(p.productCategory) AS cat, %EXACT(i.productId) AS pid, %EXACT(p.name) AS pname, SUM(i.quantity) AS qty, COUNT(*) AS lots FROM SC_Data.ProductInventory i JOIN SC_Data.Product p ON p.uid = i.productId WHERE i.siteLocationId = ? AND i.quantity > 0 AND i.expirationDate > ? GROUP BY %EXACT(p.productCategory), %EXACT(i.productId), %EXACT(p.name) ORDER BY 1, 2", locationId, asOf)
    while rs.%Next() {
        continue:(","_cats_",")'[(","_rs.cat_",")
        do out.%Push({"category": (rs.cat), "productId": (rs.pid), "name": (rs.pname), "onHand": (+rs.qty), "lots": (+rs.lots)})
    }
    quit out
}

/// Evaluate and create/update/close the location's humidity issue. Returns {action, issueUid, level, ...}.
/// Serialised per location (the Business Service, POST /humidity/poll and setup can poll at the same time):
/// without the lock two callers could both see "no open issue" and both create one.
ClassMethod Evaluate(locationId As %String = "LOC-WARE-001", nowUtc As %String = "") As %DynamicObject
{
    lock +^FreshOpt.Lock("issue", locationId):30
    if '$test $$$ThrowStatus($$$ERROR($$$GeneralError, "humidity evaluation for "_locationId_" is busy"))
    try {
        set result = ..EvaluateLocked(locationId, nowUtc)
    } catch e {
        lock -^FreshOpt.Lock("issue", locationId)
        throw e
    }
    lock -^FreshOpt.Lock("issue", locationId)
    quit result
}

ClassMethod EvaluateLocked(locationId As %String, nowUtc As %String) As %DynamicObject [ Internal ]
{
    set st = ..Status(locationId, nowUtc)
    set cat = ..#CATEGORY
    &sql(SELECT TOP 1 %ID, uid INTO :issueId, :issueUid FROM SC_Data.Issue
         WHERE issueCategory = :cat AND impactedObjectId = :locationId AND status <> 'closed' ORDER BY recordCreatedTime DESC)
    set open = (SQLCODE = 0)
    set result = {"level": (st.level), "issueUid": null, "action": "none"}
    if open {  // one open issue per location: close any older duplicates (left by earlier unserialised polls)
        set rs = ##class(%SQL.Statement).%ExecDirect(, "SELECT %ID FROM SC_Data.Issue WHERE issueCategory = ? AND impactedObjectId = ? AND status <> 'closed' AND %ID <> ?", cat, locationId, issueId)
        while rs.%Next() {
            set dup = ##class(SC.Data.Issue).%OpenId(rs.%GetData(1), 4)
            continue:'$isobject(dup)
            set dup.status = "closed", dup.resolutionType = "noLongerValid", dup.closeTime = st.nowUtc
            set dup.resolutionUser = "FreshOpt.Weather", dup.resolutionNote = "Duplicate of "_issueUid_"."
            $$$ThrowOnError(dup.%Save())
        }
    }

    if (st.level = "high") || (st.level = "critical") {
        if open { set issue = ##class(SC.Data.Issue).%OpenId(issueId, 4), result.action = "updated" }
        else {
            set issue = ##class(SC.Data.Issue).%New(), result.action = "created"
            // timestamp + per-location sequence: unique even for polls within the same second
            set issue.uid = "HUM-" _ locationId _ "-" _ $translate(st.nowUtc, "-: ", "") _ "-" _ $increment(^FreshOpt.Seq("issue", locationId))
            set issue.issueCategory = cat, issue.status = "open", issue.source = "FreshOpt.Weather"
            set issue.triggerType = "externalEvent", issue.impactedObjectType = "Location", issue.impactedObjectId = locationId
            &sql(SELECT stateProvince INTO :region FROM SC_Data.Location WHERE uid = :locationId)
            set:SQLCODE=0 issue.issueRegion = region
        }
        do ..Fill(issue, st)
        $$$ThrowOnError(issue.%Save())
        set result.issueUid = issue.uid
    } elseif open {
        set clear = ..Cfg("high", 80) - ..Cfg("hysteresis", 5)
        set cur = $select($isobject(st.current): st.current.relativeHumidity, 1: 0)
        set pk = $select($isobject(st.peak): st.peak.relativeHumidity, 1: 0)
        set result.issueUid = issueUid
        if (cur < clear) && (pk < clear) {
            set issue = ##class(SC.Data.Issue).%OpenId(issueId, 4)
            set issue.status = "closed", issue.resolutionType = "noLongerValid", issue.closeTime = st.nowUtc
            set issue.resolutionUser = "FreshOpt.Weather"
            set issue.resolutionNote = "Humidity back to normal: current "_cur_"%, "_st.horizonHours_"h forecast peak "_pk_"% (clear below "_clear_"%)."
            $$$ThrowOnError(issue.%Save())
            set result.action = "closed"
        } else {
            set result.action = "kept-open (within hysteresis band)"
        }
    }
    set result.status = st
    quit result
}

/// Write description (<=128), severity/urgency and compact issueData (<=512) from a Status object.
ClassMethod Fill(issue As SC.Data.Issue, st As %DynamicObject)
{
    set cur = st.current, pk = st.peak
    set curLvl = $select($isobject(cur): cur.level, 1: "unknown")
    set now = ..Rank(curLvl) >= 2
    set issue.severity = $select(st.level = "critical": 3, 1: 2)
    if now {
        set issue.urgency = 3
        set desc = "Humidity "_cur.relativeHumidity_"% now at "_st.locationId
        if $isobject(pk) set desc = desc _ "; peak "_pk.relativeHumidity_"% in "_$fnumber(pk.inHours, "", 0)_"h"
    } else {
        // urgency from when humidity first reaches the high threshold, not from the peak
        set on = $select($isobject(st.onset): st.onset.inHours, 1: pk.inHours)
        set issue.urgency = $select(on <= 12: 3, on <= 24: 2, 1: 1)
        set desc = "Humidity >="_st.thresholds.high_"% at "_st.locationId_" from +"_$fnumber(on, "", 0)_"h, peak "_pk.relativeHumidity_"% at +"_$fnumber(pk.inHours, "", 0)_"h"
        if $isobject(cur) set desc = desc _ "; now "_cur.relativeHumidity_"%"
    }
    set issue.description = $extract(desc _ ". Protect cookies/candy.", 1, 128)
    set issue.triggerObjectId = $select(now: cur.readingId, 1: pk.readingId)
    // compact data: thresholds, current, peak, at-risk units by category
    set risk = {}
    set it = st.atRisk.%GetIterator()
    while it.%GetNext(, .r) { do risk.%Set(r.category, risk.%Get(r.category) + r.onHand) }
    set data = {"rh": ($select($isobject(cur): cur.relativeHumidity, 1: null)),
                "peak": ($select($isobject(pk): pk.relativeHumidity, 1: null)),
                "peakAt": ($select($isobject(pk): pk.validAt, 1: null)),
                "onsetAt": ($select($isobject(st.onset): st.onset.validAt, 1: null)),
                "hi": (st.thresholds.high), "crit": (st.thresholds.critical),
                "src": ($select($isobject(cur): cur.source, 1: null)), "atRiskUnits": (risk),
                "detail": ("/api/freshopt/v1/humidity/status?location="_st.locationId)}
    set issue.issueData = $extract(data.%ToJSON(), 1, 512)
}

}
