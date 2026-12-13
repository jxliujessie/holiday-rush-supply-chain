/// Lot selection over SCO inventory (SC_Data.ProductInventory).
/// FEFO with a ship-life guard: the next lot to pack is the in-stock lot with the earliest
/// expiration date that is still more than GuardDays days after the as-of date.
Class FreshOpt.Inventory.Lots
{

/// Snapshot date of the contest dataset; used when no as-of date is given and
/// ^FreshOpt.Config("asOf") is not set. Set ^FreshOpt.Config("asOf")="TODAY" for live use.
Parameter DEFAULTASOF = "2026-12-11";

/// Ship-life guard in days ("expiring too soon to ship (within the next 3 weeks)").
Parameter DEFAULTGUARDDAYS = 21;

/// Resolve the as-of date (YYYY-MM-DD) from an explicit value, config, or the snapshot default.
ClassMethod AsOf(asOf As %String = "") As %String
{
    if asOf = "" set asOf = $get(^FreshOpt.Config("asOf"), ..#DEFAULTASOF)
    if $zconvert(asOf, "U") = "TODAY" set asOf = $zdate($horolog, 3)
    // Validate; throws on a bad date
    set h = $zdateh(asOf, 3, , , , , , , -1)
    if h = -1 $$$ThrowStatus($$$ERROR($$$GeneralError, "asOf must be YYYY-MM-DD or TODAY"))
    quit $zdate(h, 3)
}

/// Returns a %DynamicObject:
/// { item, asOf, guardDays, shipLifeCutoff, lot: {...} | null, reason, counts: {lots, expired, tooSoon, empty, eligible} }
/// Throws if the item is not an SCO product.
ClassMethod NextExpiring(item As %String, asOf As %String = "", guardDays As %Integer = "", location As %String = "") As %DynamicObject
{
    set asOf = ..AsOf(asOf)
    set:guardDays="" guardDays = ..#DEFAULTGUARDDAYS
    if (guardDays '= +guardDays) || (guardDays < 0) $$$ThrowStatus($$$ERROR($$$GeneralError, "guardDays must be a non-negative integer"))
    set asOfTs = asOf _ " 00:00:00"
    set cutoffTs = $zdate($zdateh(asOf, 3) + guardDays, 3) _ " 00:00:00"

    set rs = ##class(%SQL.Statement).%ExecDirect(, "SELECT COUNT(*) FROM SC_Data.Product WHERE uid = ?", item)
    do rs.%Next()
    if rs.%GetData(1) = 0 $$$ThrowStatus($$$ERROR($$$GeneralError, "unknown item "_item))

    set out = {"item": (item), "asOf": (asOf), "guardDays": (+guardDays), "shipLifeCutoff": (cutoffTs), "lot": null}
    set counts = {"lots": 0, "expired": 0, "tooSoon": 0, "empty": 0, "eligible": 0}

    set sql = "SELECT uid, lotNumber, quantity, quantityUom, expirationDate, siteLocationId FROM SC_Data.ProductInventory WHERE productId = ?"
    set args = 1, args(1) = item
    if location '= "" set sql = sql _ " AND siteLocationId = ?", args = 2, args(2) = location
    set sql = sql _ " ORDER BY expirationDate, uid"
    set rs = ##class(%SQL.Statement).%ExecDirect(, sql, args...)
    if rs.%SQLCODE < 0 $$$ThrowStatus($$$ERROR($$$SQLError, rs.%SQLCODE, rs.%Message))
    while rs.%Next() {
        do counts.%Set("lots", counts.lots + 1)
        set exp = rs.expirationDate, qty = rs.quantity
        if qty '> 0 { do counts.%Set("empty", counts.empty + 1) continue }
        if (exp = "") || (exp ']] asOfTs) { do counts.%Set("expired", counts.expired + 1) continue }
        if exp ']] cutoffTs { do counts.%Set("tooSoon", counts.tooSoon + 1) continue }
        do counts.%Set("eligible", counts.eligible + 1)
        if out.lot = "" {
            set days = $system.SQL.Functions.DATEDIFF("s", asOfTs, exp) / 86400
            set out.lot = {
                "uid": (rs.uid), "lotNumber": (rs.lotNumber), "quantity": (+qty), "unitOfMeasure": (rs.quantityUom),
                "expirationDate": (exp), "daysToExpiry": ($number(days, 2)), "siteLocationId": (rs.siteLocationId)
            }
        }
    }
    set out.counts = counts
    set out.reason = $select(out.lot '= "": "earliest-expiring in-stock lot beyond the ship-life cutoff",
                             counts.lots = 0: "no inventory for this item",
                             1: "no lot in stock expires after the ship-life cutoff")
    quit out
}

/// Per-component packing view at the as-of date:
/// [{productId, name, category, onHand, shippable, tooSoon, expired, lowerThreshold, belowMin,
///   backlogNeed (units the open sales-order backlog needs, via BOM), backlogCovered, nextLot}]
ClassMethod PartsSummary(location As %String = "LOC-WARE-001", asOf As %String = "") As %DynamicArray
{
    set asOf = ..AsOf(asOf)
    // backlog component need: open units per sales order line (ordered - shipped, floored at 0),
    // summed per finished product, times the BOM quantity of each component
    set rs = ##class(%SQL.Statement).%ExecDirect(, "SELECT %EXACT(salesOrderLineId) AS lid, SUM(quantityShipped) AS shipped FROM SC_Data.SalesShipmentLine GROUP BY %EXACT(salesOrderLineId)")
    while rs.%Next() { set:rs.lid'="" shipped(rs.lid) = rs.shipped }
    set rs = ##class(%SQL.Statement).%ExecDirect(, "SELECT uid, %EXACT(productId) AS pid, quantity FROM SC_Data.SalesOrderLine")
    while rs.%Next() {
        set open = rs.quantity - $get(shipped(rs.uid), 0)
        set:open>0 open(rs.pid) = $get(open(rs.pid)) + open
    }
    set rs = ##class(%SQL.Statement).%ExecDirect(, "SELECT %EXACT(productId) AS pid, %EXACT(itemId) AS iid, quantity FROM SC_Data.BOM")
    while rs.%Next() {
        set n = $get(open(rs.pid)) * rs.quantity
        set:n>0 need(rs.iid) = $get(need(rs.iid)) + n
    }
    set out = []
    set rs = ##class(%SQL.Statement).%ExecDirect(, "SELECT %EXACT(p.uid) AS pid, %EXACT(p.name) AS pname, %EXACT(p.productCategory) AS cat, t.quantityLowerThreshold AS lo FROM SC_Data.Product p LEFT JOIN SC_Data.InventoryThreshold t ON t.productId = p.uid AND t.siteLocationId = ? WHERE p.type = 'Part' ORDER BY p.uid", location)
    while rs.%Next() {
        set row = {"productId": (rs.pid), "name": (rs.pname), "category": (rs.cat), "onHand": 0, "shippable": 0, "tooSoon": 0, "expired": 0,
                   "lowerThreshold": ($select(rs.lo = "": null, 1: +rs.lo)), "backlogNeed": (+$get(need(rs.pid)))}
        set lots = ##class(%SQL.Statement).%ExecDirect(, "SELECT quantity, expirationDate FROM SC_Data.ProductInventory WHERE productId = ? AND siteLocationId = ?", rs.pid, location)
        while lots.%Next() {
            set q = +lots.quantity, row.onHand = row.onHand + q
            set s = ##class(FreshOpt.Cube.Util).ExpiryStatus(lots.expirationDate, q)
            set key = $case(s, "tooSoonToShip": "tooSoon", : s)
            if s '= "empty" do row.%Set(key, row.%Get(key) + q)
        }
        set row.belowMin = $select(row.lowerThreshold = "": 0, 1: row.shippable < row.lowerThreshold)
        do row.%Set("belowMin", row.belowMin, "boolean")
        do row.%Set("backlogCovered", row.shippable >= row.backlogNeed, "boolean")
        set nxt = ..NextExpiring(rs.pid, asOf, , location)
        set row.nextLot = nxt.lot
        do out.%Push(row)
    }
    quit out
}

/// SQL entry point (returns the JSON text), e.g.
/// SELECT FreshOpt_Inventory.Lots_NextExpiringJSON('PART003','2026-12-11',21,'')
ClassMethod NextExpiringJSON(item As %String, asOf As %String = "", guardDays As %Integer = "", location As %String = "") As %String(MAXLEN="") [ SqlProc ]
{
    // SQL '' arrives as $c(0)
    set:asOf=$char(0) asOf = ""
    set:guardDays=$char(0) guardDays = ""
    set:location=$char(0) location = ""
    try {
        return ..NextExpiring(item, asOf, guardDays, location).%ToJSON()
    } catch e {
        return {"error": (e.DisplayString())}.%ToJSON()
    }
}

}
