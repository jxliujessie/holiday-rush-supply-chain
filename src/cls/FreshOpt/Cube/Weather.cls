/// IRIS BI cube over FreshOpt.Weather.Reading, used by the WarehouseHumidityRisk Business KPI.
/// Rebuilt after every weather poll (the table is small), so the relative "horizon" dimension
/// (computed against the clock at build time) stays current.
Class FreshOpt.Cube.Weather Extends %DeepSee.CubeDefinition [ DependsOn = FreshOpt.Weather.Reading, ProcedureBlock ]
{

XData Cube [ XMLNamespace = "http://www.intersystems.com/deepsee" ]
{
<cube name="FreshOptWeather" displayName="FreshOpt Weather" sourceClass="FreshOpt.Weather.Reading" countMeasureName="Readings" defaultListing="Readings">
  <dimension name="location" hasAll="false">
    <hierarchy name="H1">
      <level name="locationId" sourceProperty="locationId" />
    </hierarchy>
  </dimension>
  <dimension name="kind" hasAll="false">
    <hierarchy name="H1">
      <level name="kind" sourceProperty="kind" />
    </hierarchy>
  </dimension>
  <dimension name="source" hasAll="false">
    <hierarchy name="H1">
      <level name="source" sourceProperty="source" />
    </hierarchy>
  </dimension>
  <dimension name="humidityBand" hasAll="false">
    <hierarchy name="H1">
      <level name="band" sourceExpression="##class(FreshOpt.Weather.Alerts).Level(%source.relativeHumidity)" />
    </hierarchy>
  </dimension>
  <dimension name="horizon" hasAll="false">
    <hierarchy name="H1">
      <level name="horizon" sourceExpression="##class(FreshOpt.Cube.Weather).Horizon(%source.validAt)" />
    </hierarchy>
  </dimension>
  <dimension name="validAt" type="time" sourceProperty="validAt" hasAll="false">
    <hierarchy name="H1">
      <level name="day" timeFunction="DayMonthYear" />
      <level name="hour" timeFunction="HourNumber" />
    </hierarchy>
  </dimension>
  <measure name="RelativeHumidity" sourceProperty="relativeHumidity" aggregate="AVG" scale="1" />
  <measure name="MaxRelativeHumidity" sourceProperty="relativeHumidity" aggregate="MAX" scale="1" />
  <measure name="Temperature" sourceProperty="temperature" aggregate="AVG" scale="1" />
  <listing name="Readings" fieldList="locationId,kind,validAt,relativeHumidity,temperature,source,fetchedAt" orderBy="validAt" />
</cube>
}

/// past | next24h | next24to48h | later, relative to the UTC clock when the fact is built
ClassMethod Horizon(validAt As %TimeStamp) As %String
{
    quit:validAt="" "unknown"
    set h = $system.SQL.Functions.DATEDIFF("mi", $zdatetime($ztimestamp, 3, , 0), validAt) / 60
    quit $select(h <= 0: "past", h <= 24: "next24h", h <= 48: "next24to48h", 1: "later")
}

}
