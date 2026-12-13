/// Source-expression helpers for FreshOpt cubes. All "as of" logic uses the FreshOpt as-of date
/// (FreshOpt.Inventory.Lots.AsOf(): dataset snapshot 2026-12-11 unless configured otherwise).
Class FreshOpt.Cube.Util
{

/// Ordered minus shipped units for a sales order (from SC_Data lines and shipment lines).
ClassMethod OpenUnits(salesOrderId As %String) As %Numeric
{
    &sql(SELECT SUM(quantity) INTO :ordered FROM SC_Data.SalesOrderLine WHERE salesOrderId = :salesOrderId)
    &sql(SELECT SUM(quantityShipped) INTO :shipped FROM SC_Data.SalesShipmentLine WHERE salesOrderId = :salesOrderId)
    set open = +$get(ordered) - +$get(shipped)
    quit $select(open < 0: 0, 1: open)
}

/// shipped | late | dueIn7d | onTrack  (late = open units and committed ship date before the as-of date)
ClassMethod BacklogStatus(salesOrderId As %String, committedShipDate As %TimeStamp) As %String
{
    if ..OpenUnits(salesOrderId) = 0 quit "shipped"
    set asOf = ##class(FreshOpt.Inventory.Lots).AsOf()
    set d = $zdateh($piece(committedShipDate, " ", 1), 3, , , , , , , "")
    if d = "" quit "unknown"
    set days = d - $zdateh(asOf, 3)
    quit $select(days < 0: "late", days < 7: "dueIn7d", 1: "onTrack")
}

/// Whole days the committed ship date is overdue at the as-of date (0 if not late / shipped).
ClassMethod DaysOverdue(salesOrderId As %String, committedShipDate As %TimeStamp) As %Integer
{
    if ..BacklogStatus(salesOrderId, committedShipDate) '= "late" quit 0
    quit $zdateh(##class(FreshOpt.Inventory.Lots).AsOf(), 3) - $zdateh($piece(committedShipDate, " ", 1), 3)
}

/// empty | expired | tooSoonToShip | shippable, using the Task 2 rule (guard days after the as-of date).
ClassMethod ExpiryStatus(expirationDate As %TimeStamp, quantity As %Numeric) As %String
{
    if quantity '> 0 quit "empty"
    set asOf = ##class(FreshOpt.Inventory.Lots).AsOf() _ " 00:00:00"
    set guard = ##class(FreshOpt.Inventory.Lots).#DEFAULTGUARDDAYS
    set cutoff = $zdate($zdateh($piece(asOf, " ", 1), 3) + guard, 3) _ " 00:00:00"
    if (expirationDate = "") || (expirationDate ']] asOf) quit "expired"
    if expirationDate ']] cutoff quit "tooSoonToShip"
    quit "shippable"
}

}
