/// Sales order backlog at the FreshOpt as-of date (SC_Data.SalesOrder).
/// The shipped SalesOrderCube cannot classify unshipped orders as late (its lateness helper needs a
/// shipment), so this cube adds open units and an as-of backlog status.
Class FreshOpt.Cube.Backlog Extends %DeepSee.CubeDefinition [ DependsOn = FreshOpt.Cube.Util, ProcedureBlock ]
{

XData Cube [ XMLNamespace = "http://www.intersystems.com/deepsee" ]
{
<cube name="FreshOptBacklog" displayName="FreshOpt Order Backlog" sourceClass="SC.Data.SalesOrder" countMeasureName="Orders" defaultListing="Orders">
  <dimension name="backlogStatus" hasAll="false">
    <hierarchy name="H1">
      <level name="status" sourceExpression="##class(FreshOpt.Cube.Util).BacklogStatus(%source.uid, %source.committedShipDate)" />
    </hierarchy>
  </dimension>
  <dimension name="customer" hasAll="false">
    <hierarchy name="H1">
      <level name="name" sourceExpression="##class(SC.Core.Util.CubeUtil).getCustomerName(%source.customerId)" />
    </hierarchy>
  </dimension>
  <dimension name="orderStatus" hasAll="false">
    <hierarchy name="H1">
      <level name="orderStatus" sourceProperty="orderStatus" />
    </hierarchy>
  </dimension>
  <dimension name="committedShipDate" type="time" sourceProperty="committedShipDate" hasAll="false">
    <hierarchy name="H1">
      <level name="week" timeFunction="WeekYear" />
      <level name="day" timeFunction="DayMonthYear" />
    </hierarchy>
  </dimension>
  <measure name="OpenUnits" sourceExpression="##class(FreshOpt.Cube.Util).OpenUnits(%source.uid)" aggregate="SUM" />
  <measure name="OrderValue" sourceProperty="orderValue" aggregate="SUM" scale="2" />
  <measure name="DaysOverdue" sourceExpression="##class(FreshOpt.Cube.Util).DaysOverdue(%source.uid, %source.committedShipDate)" aggregate="MAX" />
  <listing name="Orders" fieldList="uid,customerId,orderStatus,orderPlacedDate,committedShipDate,committedDeliveryDate,orderValue" orderBy="committedShipDate" />
</cube>
}

}
