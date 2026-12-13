/// Serves the FreshOpt dashboard page at /freshopt/ (web app created by FreshOpt.Setup.CreateWebApp).
/// The page holds no data: it asks for SCO credentials and calls the authenticated SCO KPI API and
/// /api/freshopt/v1 from the browser. Files come from FreshOpt.UI.Assets (generated from web/ at deploy), or from ^FreshOpt.UI (IPM install).
Class FreshOpt.UI.Static Extends %CSP.REST
{

Parameter CHARSET = "utf-8";

XData UrlMap [ XMLNamespace = "http://www.intersystems.com/urlmap" ]
{
<Routes>
  <Route Url="/" Method="GET" Call="Dashboard" />
  <Route Url="/dashboard" Method="GET" Call="Dashboard" />
</Routes>
}

ClassMethod Dashboard() As %Status
{
    set xd = ##class(%Dictionary.CompiledXData).%OpenId("FreshOpt.UI.Assets||dashboard")
    if '$isobject(xd) && '$data(^FreshOpt.UI("dashboard")) set %response.Status = "404 Not Found" quit $$$OK
    set %response.ContentType = "text/html"
    do %response.SetHeader("Cache-Control", "no-cache")
    do %response.SetHeader("X-Content-Type-Options", "nosniff")
    do %response.SetHeader("Content-Security-Policy", "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; frame-ancestors 'self'")
    set %response.CharSet = "utf-8", %response.NoCharSetConvert = 1
    if '$isobject(xd) {  // IPM install: page stored by FreshOpt.Setup.InstallUI
        set i = "" for { set i = $order(^FreshOpt.UI("dashboard", i), 1, chunk) quit:i=""  write chunk }
        quit $$$OK
    }
    set b64 = ""
    while 'xd.Data.AtEnd { set b64 = b64 _ $zstrip(xd.Data.ReadLine(), "<>W") }
    // stored as UTF-8 bytes; write raw, the page declares utf-8
    set %response.CharSet = "utf-8", %response.NoCharSetConvert = 1
    write $system.Encryption.Base64Decode(b64)
    quit $$$OK
}

}
