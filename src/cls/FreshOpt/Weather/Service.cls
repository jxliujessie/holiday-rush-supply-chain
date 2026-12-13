/// Interoperability Business Service (runs in SCO's production SC.Core.BP.SCDefaultProduction):
/// every CallInterval seconds, pull humidity for the warehouse from the configured weather feed,
/// store it (FreshOpt.Weather.Reading) and raise/update/close the SCO humidity issue.
Class FreshOpt.Weather.Service Extends Ens.BusinessService
{

Parameter ADAPTER = "Ens.InboundAdapter";

/// Open-Meteo compatible base URL. Mock: http://host.docker.internal:8089  Live: https://api.open-meteo.com
/// Empty = ^FreshOpt.Config("weather","baseUrl"), else the mock.
Property BaseUrl As %String(MAXLEN = 256);

/// SCO location uid to monitor
Property LocationId As %String [ InitialExpression = "LOC-WARE-001" ];

/// TLS configuration used for https feeds
Property SSLConfig As %String [ InitialExpression = "FreshOptTLS" ];

Parameter SETTINGS = "BaseUrl:Basic,LocationId:Basic,SSLConfig:Connection:sslConfigSelector";

Method OnProcessInput(pInput As %RegisteredObject, Output pOutput As %RegisteredObject) As %Status
{
    try {
        set poll = ##class(FreshOpt.Weather.Feed).Poll(..LocationId, ..BaseUrl, 3, ..SSLConfig)
        set res = ##class(FreshOpt.Weather.Alerts).Evaluate(..LocationId)
        do ##class(FreshOpt.Weather.Reading).Prune(30)
        $$$LOGINFO("weather "_poll.source_": observed "_$select($isobject(poll.observed): poll.observed.relativeHumidity_"%", 1: "n/a")_", "_poll.forecastHours_" forecast hours; level="_res.level_" issue "_res.action_" "_res.issueUid)
        set sc = ##class(FreshOpt.Setup).BuildCubes("FreshOptWeather")
    } catch e {
        $$$LOGERROR("weather poll failed: "_e.DisplayString())
    }
    // never return an error: a failed poll is logged and retried next interval
    quit $$$OK
}

}
