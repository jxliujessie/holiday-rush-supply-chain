/// One humidity/temperature value for a location: either observed ("current") or forecast (hourly).
/// Upserted on (locationId, kind, validAt): a newer forecast for the same hour replaces the older one.
Class FreshOpt.Weather.Reading Extends %Persistent
{

/// SCO location uid (SC_Data.Location.uid)
Property locationId As %String(MAXLEN = 64) [ Required ];

/// observed | forecast
Property kind As %String(VALUELIST = ",observed,forecast") [ Required ];

/// UTC time the value applies to
Property validAt As %TimeStamp [ Required ];

/// Relative humidity at 2 m, percent
Property relativeHumidity As %Numeric(SCALE = 1);

/// Air temperature at 2 m, degrees C
Property temperature As %Numeric(SCALE = 1);

/// Feed that produced the value: mock | live
Property source As %String(MAXLEN = 16);

/// UTC time the value was fetched
Property fetchedAt As %TimeStamp;

Index LocKindTime On (locationId, kind, validAt) [ Unique ];

Index ValidAtIdx On validAt;

/// Insert or update by (locationId, kind, validAt). Returns the row id.
ClassMethod Upsert(locationId As %String, kind As %String, validAt As %TimeStamp, rh As %Numeric, temp As %Numeric, source As %String, fetchedAt As %TimeStamp) As %String
{
    if ..LocKindTimeExists(locationId, kind, validAt, .id) {
        set r = ..%OpenId(id, 4)
    } else {
        set r = ..%New(), r.locationId = locationId, r.kind = kind, r.validAt = validAt
    }
    set r.relativeHumidity = rh, r.temperature = temp, r.source = source, r.fetchedAt = fetchedAt
    $$$ThrowOnError(r.%Save())
    quit r.%Id()
}

/// Delete readings older than the given number of days.
ClassMethod Prune(days As %Integer = 30) As %Integer
{
    set cutoff = $zdatetime($ztimestamp - days, 3)
    &sql(DELETE FROM FreshOpt_Weather.Reading WHERE validAt < :cutoff)
    quit %ROWCOUNT
}

Storage Default
{
<Data name="ReadingDefaultData">
<Value name="1">
<Value>%%CLASSNAME</Value>
</Value>
<Value name="2">
<Value>locationId</Value>
</Value>
<Value name="3">
<Value>kind</Value>
</Value>
<Value name="4">
<Value>validAt</Value>
</Value>
<Value name="5">
<Value>relativeHumidity</Value>
</Value>
<Value name="6">
<Value>temperature</Value>
</Value>
<Value name="7">
<Value>source</Value>
</Value>
<Value name="8">
<Value>fetchedAt</Value>
</Value>
</Data>
<DataLocation>^FreshOpt.Weather.ReadingD</DataLocation>
<DefaultData>ReadingDefaultData</DefaultData>
<IdLocation>^FreshOpt.Weather.ReadingD</IdLocation>
<IndexLocation>^FreshOpt.Weather.ReadingI</IndexLocation>
<StreamLocation>^FreshOpt.Weather.ReadingS</StreamLocation>
<Type>%Storage.Persistent</Type>
}

}
