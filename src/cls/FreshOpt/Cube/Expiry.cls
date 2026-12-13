/// Inventory lots by ship-life status at the FreshOpt as-of date (SC_Data.ProductInventory),
/// using the Task 2 rule: shippable only if the lot expires more than 21 days after the as-of date.
/// (The shipped ProductInventoryCube uses a 7-day window against the server clock.)
Class FreshOpt.Cube.Expiry Extends %DeepSee.CubeDefinition [ DependsOn = FreshOpt.Cube.Util, ProcedureBlock ]
{

XData Cube [ XMLNamespace = "http://www.intersystems.com/deepsee" ]
{
<cube name="FreshOptExpiry" displayName="FreshOpt Inventory Expiry" sourceClass="SC.Data.ProductInventory" countMeasureName="Lots" defaultListing="Lots">
  <dimension name="expiryStatus" hasAll="false">
    <hierarchy name="H1">
      <level name="status" sourceExpression="##class(FreshOpt.Cube.Util).ExpiryStatus(%source.expirationDate, %source.quantity)" />
    </hierarchy>
  </dimension>
  <dimension name="product" hasAll="false">
    <hierarchy name="H1">
      <level name="category" sourceExpression="##class(SC.Core.Util.CubeUtil).getProductCategory(%source.productId)" />
      <level name="productId" sourceProperty="productId" />
    </hierarchy>
  </dimension>
  <dimension name="site" hasAll="false">
    <hierarchy name="H1">
      <level name="siteLocationId" sourceProperty="siteLocationId" />
    </hierarchy>
  </dimension>
  <measure name="Units" sourceProperty="quantity" aggregate="SUM" />
  <listing name="Lots" fieldList="uid,productId,siteLocationId,quantity,expirationDate" orderBy="expirationDate" />
</cube>
}

}
