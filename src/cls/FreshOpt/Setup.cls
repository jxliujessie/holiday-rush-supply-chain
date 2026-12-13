/// FreshOpt setup helpers, callable over SQL (and therefore over the Atelier query REST API):
///   SELECT FreshOpt.Setup_BuildCubes('SupplyShipmentCube,ProductInventoryCube')
Class FreshOpt.Setup
{

/// Build (or rebuild) the named cubes, comma-separated. Empty = the SCO cubes FreshOpt uses.
/// Returns "cube=OK(n facts)" or "cube=ERROR text" per cube.
ClassMethod BuildCubes(cubes As %String = "") As %String [ SqlProc ]
{
    // SQL '' arrives as $c(0)
    if (cubes = "") || (cubes = $char(0)) {
        set cubes = "SupplyShipmentCube,ProductInventoryCube,SalesOrderCube,SalesOrderLineCube,SalesShipmentCube,IssueCube,FreshOptBacklog,FreshOptExpiry,FreshOptWeather"
    }
    set out = ""
    for i = 1:1:$length(cubes, ",") {
        set cube = $zstrip($piece(cubes, ",", i), "<>W")
        continue:cube=""
        set facts = 0
        set sc = ##class(%DeepSee.Utils).%BuildCube(cube, 0, 0), facts = ##class(%DeepSee.Utils).%GetCubeFactCount(cube)
        set out = out _ $select(out="":"", 1:"; ") _ cube _ "=" _ $select($$$ISOK(sc):"OK("_facts_" facts)", 1:"ERROR "_$system.Status.GetErrorText(sc))
    }
    quit out
}

/// Create or update the /api/freshopt/v1 web application (password auth, like SCO's own APIs).
ClassMethod CreateWebApp(namespace As %String = "SC") As %String [ SqlProc ]
{
    set:namespace=$char(0) namespace = "SC"
    new $namespace
    set $namespace = "%SYS"
    set name = "/api/freshopt/v1"
    kill p
    set p("NameSpace") = namespace
    set p("DispatchClass") = "FreshOpt.API.Dispatch"
    set p("AutheEnabled") = 32  // password
    set p("Enabled") = 1
    // Read-only: SCO read-oriented roles get SELECT on SC data (mirrors /api/SC/scdata/v1 mappings)
    set p("MatchRoles") = "SC_SC_API_RO:SC_SC_Dictionary_Select,SC_SC_API_Analytics:SC_SC_Dictionary_Select,SC_SC_Business_User:SC_SC_Dictionary_Select,SC_SC_Data_Analyst:SC_SC_Dictionary_Select"
    set p("Description") = "FreshOpt REST API"
    if ##class(Security.Applications).Exists(name) {
        set sc = ##class(Security.Applications).Modify(name, .p)
    } else {
        set sc = ##class(Security.Applications).Create(name, .p)
    }
    if $$$ISERR(sc) quit "ERROR "_$system.Status.GetErrorText(sc)
    // Dashboard page: static HTML only; data is fetched by the browser with the user's own credentials.
    // Unauthenticated code still needs read access to the code database, so the app (only) gets a role
    // with %DB_<ns>:R. The only code reachable through this app is FreshOpt.UI.Static, which serves XData.
    set ui = "/freshopt", role = "FreshOpt_UI"
    set dbres = "%DB_"_$zconvert(namespace, "U")
    if '##class(Security.Roles).Exists(role) {
        set sc = ##class(Security.Roles).Create(role, "FreshOpt dashboard page: read code database only", dbres_":R")
        if $$$ISERR(sc) quit "ERROR "_$system.Status.GetErrorText(sc)
    }
    kill q
    set q("NameSpace") = namespace, q("DispatchClass") = "FreshOpt.UI.Static", q("AutheEnabled") = 64, q("Enabled") = 1
    set q("MatchRoles") = ":"_role
    set q("Description") = "FreshOpt dashboard page (static; data APIs require login)"
    set sc = $select(##class(Security.Applications).Exists(ui): ##class(Security.Applications).Modify(ui, .q), 1: ##class(Security.Applications).Create(ui, .q))
    quit $select($$$ISOK(sc): name_" ok; "_ui_" ok", 1: "ERROR "_$system.Status.GetErrorText(sc))
}

/// Default FreshOpt configuration (only sets keys that are not set yet).
ClassMethod InitConfig() As %String [ SqlProc ]
{
    for kv = "humidity|high|80", "humidity|critical|90", "humidity|hysteresis|5", "humidity|horizonHours|48",
             "humidity|categories|Cookies,Candy,Chocolate", "weather|baseUrl|http://host.docker.internal:8089" {
        set:'$data(^FreshOpt.Config($piece(kv, "|", 1), $piece(kv, "|", 2))) ^FreshOpt.Config($piece(kv, "|", 1), $piece(kv, "|", 2)) = $piece(kv, "|", 3)
    }
    quit "ok"
}

/// Set one config value, e.g. SELECT FreshOpt.Setup_SetConfig('weather','baseUrl','https://api.open-meteo.com')
ClassMethod SetConfig(section As %String, key As %String, value As %String) As %String [ SqlProc ]
{
    set ^FreshOpt.Config(section, key) = value
    quit section_"."_key_"="_value
}

/// TLS client configuration for the live weather feed (verifies the server against the OS CA bundle).
ClassMethod CreateSSLConfig(name As %String = "FreshOptTLS") As %String [ SqlProc ]
{
    set:name=$char(0) name = "FreshOptTLS"
    new $namespace
    set $namespace = "%SYS"
    kill p
    set p("Description") = "FreshOpt outbound HTTPS"
    set p("Type") = 0  // client
    set p("VerifyPeer") = 1
    set p("CAFile") = "/etc/ssl/certs/ca-certificates.crt"
    set p("Enabled") = 1
    if ##class(Security.SSLConfigs).Exists(name) {
        set sc = ##class(Security.SSLConfigs).Modify(name, .p)
    } else {
        set sc = ##class(Security.SSLConfigs).Create(name, .p)
    }
    quit $select($$$ISOK(sc): name_" ok", 1: "ERROR "_$system.Status.GetErrorText(sc))
}

/// Add (or update) the FreshOpt weather Business Service in SCO's running production.
ClassMethod AddWeatherService(intervalSeconds As %Integer = 900, production As %String = "SC.Core.BP.SCDefaultProduction") As %String [ SqlProc ]
{
    set:intervalSeconds=$char(0) intervalSeconds = 900
    set:production=$char(0) production = "SC.Core.BP.SCDefaultProduction"
    set itemName = "FreshOpt Weather Feed"
    set prod = ##class(Ens.Config.Production).%OpenId(production)
    if '$isobject(prod) quit "ERROR no production "_production
    set item = ""
    for i = 1:1:prod.Items.Count() { if prod.Items.GetAt(i).Name = itemName set item = prod.Items.GetAt(i) quit }
    if '$isobject(item) {
        set item = ##class(Ens.Config.Item).%New()
        set item.Name = itemName, item.ClassName = "FreshOpt.Weather.Service", item.PoolSize = 1
        set item.Comment = "FreshOpt: warehouse humidity ingest + SCO issues"
        do prod.Items.Insert(item)
    }
    set item.Enabled = 1
    set setting = ""
    for i = 1:1:item.Settings.Count() {
        set s = item.Settings.GetAt(i)
        if (s.Name = "CallInterval") && (s.Target = "Adapter") set setting = s quit
    }
    if '$isobject(setting) {
        set setting = ##class(Ens.Config.Setting).%New(), setting.Name = "CallInterval", setting.Target = "Adapter"
        do item.Settings.Insert(setting)
    }
    set setting.Value = intervalSeconds
    set sc = prod.%Save()
    if $$$ISOK(sc) set sc = prod.SaveToClass()
    if $$$ISOK(sc) set sc = ##class(Ens.Director).UpdateProduction(30)
    quit $select($$$ISOK(sc): itemName_" ok (every "_intervalSeconds_"s)", 1: "ERROR "_$system.Status.GetErrorText(sc))
}

/// Install the optimizer's Python side for Embedded Python: copy the freshopt package from <src>/freshopt and
/// pip-install highspy with --no-deps (IRIS's own numpy/pandas are used) into <target>. Default target: the
/// instance's <mgr>/python, which is on Embedded Python's sys.path and persistent with durable %SYS, if writable;
/// otherwise /home/irisowner/freshopt-python. Records the target in ^FreshOpt.Config("opt","pythonPath").
/// Needs network access to PyPI. Used by setup.sh and by the IPM module.
ClassMethod InstallPython(src As %String, target As %String = "") As %String [ SqlProc ]
{
    set:target=$char(0) target = ""
    set src = ##class(%File).NormalizeDirectory(src)
    if '##class(%File).DirectoryExists(src_"freshopt") quit "ERROR no freshopt package in "_src
    if target = "" {
        for cand = ##class(%File).NormalizeDirectory("python", $system.Util.ManagerDirectory()), "/home/irisowner/freshopt-python/" {
            if ..Writable(cand) set target = cand quit
        }
        if target = "" quit "ERROR no writable directory for Python packages"
    }
    set target = ##class(%File).NormalizeDirectory(target)
    if '..Writable(target) quit "ERROR not writable: "_target
    set dest = target_"freshopt"
    do:##class(%File).DirectoryExists(dest) ##class(%File).RemoveDirectoryTree(dest)
    if '##class(%File).CopyDir(src_"freshopt", dest, 1) quit "ERROR copy to "_dest
    set py = ##class(%File).NormalizeFilename("bin/irispython", $system.Util.InstallDirectory())
    set log = ##class(%File).TempFilename("log")
    set rc = $zf(-100, "/STDOUT="""_log_""" /STDERR="""_log_"""", py, "-m", "pip", "install", "--quiet",
                 "--disable-pip-version-check", "--no-deps", "--upgrade", "--target", target, "highspy==1.16.1")
    set out = ""
    set f = ##class(%Stream.FileCharacter).%New()
    if $$$ISOK(f.LinkToFile(log)) { set out = $zstrip(f.Read(2000), "<>W") }
    do ##class(%File).Delete(log)
    if rc '= 0 quit "ERROR pip exit "_rc_": "_out
    set ^FreshOpt.Config("opt", "pythonPath") = target
    quit "python ok: "_target
}

ClassMethod Writable(dir As %String) As %Boolean [ Internal ]
{
    if '##class(%File).DirectoryExists(dir), '##class(%File).CreateDirectoryChain(dir) quit 0
    set probe = ##class(%File).NormalizeFilename(".freshopt-probe", dir)
    set f = ##class(%Stream.FileBinary).%New()
    if $$$ISERR(f.LinkToFile(probe)) quit 0
    if $$$ISERR(f.Write("x")) || $$$ISERR(f.%Save()) quit 0
    kill f
    do ##class(%File).Delete(probe)
    quit 1
}

/// Store the dashboard page (<dir>/dashboard.html) in ^FreshOpt.UI, for installs without the generated
/// FreshOpt.UI.Assets class (IPM). FreshOpt.UI.Static serves the Assets class first, then this global.
ClassMethod InstallUI(dir As %String) As %String [ SqlProc ]
{
    set file = ##class(%File).NormalizeFilename("dashboard.html", dir)
    set f = ##class(%Stream.FileBinary).%New()
    set sc = f.LinkToFile(file)
    if $$$ISERR(sc) || 'f.Size quit "ERROR cannot read "_file
    kill ^FreshOpt.UI("dashboard")
    set n = 0
    while 'f.AtEnd { set ^FreshOpt.UI("dashboard", $increment(n)) = f.Read(30000) }
    quit "ui ok: "_f.Size_" bytes"
}

/// IPM Activate hook (module.xml): web apps, default config, TLS config, dashboard page, optimizer Python side.
/// Data load, cubes, KPIs and the weather service need the dataset and Docker: setup.sh does those.
ClassMethod IPMInstall(root As %String, namespace As %String = {$namespace}) As %Status
{
    set root = ##class(%File).NormalizeDirectory(root)
    set steps = $lb(..CreateWebApp(namespace), ..InitConfig(), ..CreateSSLConfig("FreshOptTLS"),
                    ..InstallUI(root_"web"), ..InstallPython(root_"src/python"))
    set err = ""
    for i = 1:1:$listlength(steps) {
        write "FreshOpt: ", $list(steps, i), !
        set:$extract($list(steps, i), 1, 5)="ERROR" err = err_$select(err="":"", 1:"; ")_$list(steps, i)
    }
    quit $select(err="": $$$OK, 1: $$$ERROR($$$GeneralError, err))
}

/// Clear the forced password change on SuperUser (fresh CE images set it), keeping the password.
/// Must run in %SYS; used by setup.sh through "iris session".
ClassMethod ClearForcedPasswordChange(user As %String = "SuperUser") As %Status
{
    new $namespace
    set $namespace = "%SYS"
    set p("ChangePassword") = 0
    quit ##class(Security.Users).Modify(user, .p)
}

}
