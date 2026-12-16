/// Fetch humidity for an SCO location from an Open-Meteo compatible endpoint and store it.
/// Live:  https://api.open-meteo.com      Mock: http://host.docker.internal:8089 (weather-mock/)
Class FreshOpt.Weather.Feed
{

Parameter DEFAULTBASEURL = "http://host.docker.internal:8089";

/// Base URL from argument, else ^FreshOpt.Config("weather","baseUrl"), else the mock.
ClassMethod BaseUrl(baseUrl As %String = "") As %String
{
    if (baseUrl = "") || (baseUrl = $char(0)) set baseUrl = $get(^FreshOpt.Config("weather", "baseUrl"), ..#DEFAULTBASEURL)
    quit baseUrl
}

/// Poll once. Returns a %DynamicObject summary {locationId, source, observed, forecastHours, fetchedAt}.
ClassMethod Poll(locationId As %String = "LOC-WARE-001", baseUrl As %String = "", forecastDays As %Integer = 3, sslConfig As %String = "FreshOptTLS") As %DynamicObject
{
    set baseUrl = ..BaseUrl(baseUrl)
    &sql(SELECT latitude, longitude INTO :lat, :lon FROM SC_Data.Location WHERE uid = :locationId)
    if SQLCODE '= 0 $$$ThrowStatus($$$ERROR($$$GeneralError, "unknown location "_locationId))
    if (lat = "") || (lon = "") $$$ThrowStatus($$$ERROR($$$GeneralError, "location "_locationId_" has no latitude/longitude"))

    set req = ..Request(baseUrl, sslConfig)
    set path = $piece($piece(baseUrl, "://", 2), "/", 2, *)
    set path = $select(path = "": "", 1: "/"_path) _ "/v1/forecast"
    set path = path _ "?latitude="_lat_"&longitude="_lon
        _ "&current=relative_humidity_2m,temperature_2m&hourly=relative_humidity_2m,temperature_2m"
        _ "&forecast_days="_forecastDays_"&timezone=GMT"
    $$$ThrowOnError(req.Get(path))
    if req.HttpResponse.StatusCode '= 200 {
        $$$ThrowStatus($$$ERROR($$$GeneralError, "weather feed HTTP "_req.HttpResponse.StatusCode))
    }
    set json = {}.%FromJSON(req.HttpResponse.Data)
    quit ..Store(locationId, json, $select(baseUrl [ "open-meteo.com": "live", 1: "mock"))
}

/// Store an Open-Meteo response (timezone=GMT). Separated from Poll for testing.
ClassMethod Store(locationId As %String, json As %DynamicObject, source As %String) As %DynamicObject
{
    if json."utc_offset_seconds" '= 0 $$$ThrowStatus($$$ERROR($$$GeneralError, "expected timezone=GMT"))
    set now = $zdatetime($ztimestamp, 3, , 0)
    set out = {"locationId": (locationId), "source": (source), "fetchedAt": (now), "observed": null, "forecastHours": 0}
    set cur = json.current
    if $isobject(cur) {
        set t = ..ToTs(cur.time)
        do ##class(FreshOpt.Weather.Reading).Upsert(locationId, "observed", t, cur."relative_humidity_2m", cur."temperature_2m", source, now)
        set out.observed = {"validAt": (t), "relativeHumidity": (cur."relative_humidity_2m")}
    }
    set h = json.hourly
    if $isobject(h) {
        set times = h.time, rh = h."relative_humidity_2m", temp = h."temperature_2m"
        for i = 0:1:times.%Size() - 1 {
            continue:rh.%Get(i)=""
            do ##class(FreshOpt.Weather.Reading).Upsert(locationId, "forecast", ..ToTs(times.%Get(i)), rh.%Get(i), $select($isobject(temp): temp.%Get(i), 1: ""), source, now)
            set out.forecastHours = out.forecastHours + 1
        }
    }
    quit out
}

/// "2026-12-10T23:00" -> "2026-12-10 23:00:00"
ClassMethod ToTs(iso As %String) As %TimeStamp
{
    set d = $piece(iso, "T", 1), t = $piece(iso, "T", 2)
    if $length(t, ":") = 2 set t = t _ ":00"
    quit d _ " " _ t
}

ClassMethod Request(baseUrl As %String, sslConfig As %String) As %Net.HttpRequest
{
    set req = ##class(%Net.HttpRequest).%New()
    set scheme = $zconvert($piece(baseUrl, "://", 1), "L")
    set hostport = $piece($piece(baseUrl, "://", 2), "/", 1)
    set req.Server = $piece(hostport, ":", 1)
    if scheme = "https" {
        set req.Https = 1, req.SSLConfiguration = sslConfig, req.Port = 443
    }
    if $piece(hostport, ":", 2) '= "" set req.Port = $piece(hostport, ":", 2)
    set req.Timeout = 15
    quit req
}

/// SQL entry point: poll, then evaluate alerts. Returns JSON text.
/// SELECT FreshOpt_Weather.Feed_PollNow('LOC-WARE-001','')
ClassMethod PollNow(locationId As %String = "LOC-WARE-001", baseUrl As %String = "") As %String(MAXLEN="") [ SqlProc ]
{
    set:locationId=$char(0) locationId = "LOC-WARE-001"
    try {
        set poll = ..Poll(locationId, baseUrl)
        set poll.alert = ##class(FreshOpt.Weather.Alerts).Evaluate(locationId)
        // keep the WarehouseHumidityRisk KPI in step with a manual poll
        set poll.cube = ..RefreshCube()
        return poll.%ToJSON()
    } catch e {
        return {"error": ($system.Status.GetOneErrorText(e.AsStatus()))}.%ToJSON()
    }
}

/// Rebuild the FreshOptWeather cube that feeds the WarehouseHumidityRisk KPI.
/// Serialised so that concurrent polls (Business Service, REST, setup) never build it at once.
ClassMethod RefreshCube() As %String
{
    lock +^FreshOpt.Lock("cube", "FreshOptWeather"):60
    if '$test quit "skipped: cube build already running"
    try {
        set out = ##class(FreshOpt.Setup).BuildCubes("FreshOptWeather")
    } catch e {
        set out = "ERROR " _ e.DisplayString()
    }
    lock -^FreshOpt.Lock("cube", "FreshOptWeather")
    quit out
}

}
