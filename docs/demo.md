# Demo guide: Sam's Monday morning with FreshOpt

Video title: **FreshOpt — Holiday Rush Supply Chain Contest 2026**

This guide is a walkthrough of about 5 minutes, and can also serve as the video script. It assumes `./setup.sh` has finished on a local machine. The credentials are the local CE defaults, `SuperUser` / `SYS`. Results come from the CrunchCo snapshot of 2026-12-11. Values that depend on time (humidity, plan ids) will differ.

## 1. Open the dashboard

Go to `http://localhost:52773/freshopt/` and sign in with `SuperUser` / `SYS`. The page holds no data. Everything it shows is fetched with these credentials from SCO's KPI API and FreshOpt's REST API.

Top row (SCO Business KPIs):
- **Supplier on-time vs committed / vs requested** (Task 1): 59.6 % and 82.8 % of 1,667 delivered shipments.
- **Late open sales orders:** 82 units past their committed ship date.
- **Inventory expired or too close to ship:** 54.0 % of 122,783 units. This is the Task 2 rule: the lot must expire more than 21 days after the as-of date.
- **High-humidity hours in the next 48 h** (Task 3 KPI).

Talking point: more than half of the stock on hand can no longer be shipped. The warehouse problem is freshness, not a lack of stock.

## 2. Which supplier is late? (Task 1)

The *Supplier on-time delivery* panel ranks suppliers. The same KPI comes from the API:

```bash
curl -u SuperUser:SYS "http://localhost:52773/api/SC/scbi/v1/kpi/values/SupplierOnTimeDelivery?expandDimension=supplier"
```

## 3. What do I pack next? (Task 2)

The *Components* table shows, per part, what is shippable, what expires within 21 days and what has expired. It also shows the next lot under FEFO (first expired, first out). From the API:

```bash
curl -u SuperUser:SYS "http://localhost:52773/api/freshopt/v1/lots/next-expiring?item=PART003"
```

Expected answer: a lot of PART003 with 2,960 units, expiring 2027-01-11. That is the earliest expiry among PART003 lots still shippable after 2027-01-01.

## 4. A storm is coming (Task 3)

Switch the weather mock to an incoming storm and poll right away. Otherwise the Business Service polls every 15 minutes. A manual poll also refreshes the `FreshOptWeather` cube, so the humidity KPI tile updates at once.

```bash
curl -X POST localhost:8089/scenario -d '{"name":"storm-incoming","startsInHours":6}'
curl -u SuperUser:SYS -X POST "http://localhost:52773/api/freshopt/v1/humidity/poll"
curl -u SuperUser:SYS "http://localhost:52773/api/SC/scdata/v1/issues"
```

- The poll result shows the forecast peak, the onset hour and the alert level.
- An SCO Issue opens with category `Humidity` and trigger `externalEvent`. Its severity depends on the peak and its urgency on how soon the storm starts. The text names the moisture-sensitive stock.
- On the dashboard, click **Poll weather**. The humidity chart shows the forecast crossing the 80 % and 90 % lines, with the open issue underneath.

Clear the weather and poll again. The issue closes as `noLongerValid` once both current humidity and the forecast peak are below 75 % (hysteresis):

```bash
curl -X POST localhost:8089/scenario -d '{"name":"dry"}'
curl -u SuperUser:SYS -X POST "http://localhost:52773/api/freshopt/v1/humidity/poll"
```

## 5. What should I order or cancel this week? (optimizer)

Scroll to **Recommended actions** and click **Re-run optimizer**. This calls `POST /api/freshopt/v1/plans/run`.

What happens:
- IRIS runs the HiGHS MILP through Embedded Python on the live SC_Data, in about 4-20 s.
- It evaluates the plan on 100 held-out supplier-delay scenarios.
- It stores the plan in `FreshOpt.Plan.Run` and `FreshOpt.Plan.Action`.

The panel shows:
- **Plan vs baseline.** Mean and worst-10 % cost, waste, on-time % and lost sales, under two demand outcomes (demand plan, recent order intake). Typical result: about $1.20M → $0.80M cost, on time 85 % → 99.7 %.
- **Cut open PO lines.** Units per component that would arrive and become unshippable before they can be used. In total about 40k of 65k changeable units.
- **New orders.** Day, part, supplier and quantity, with expected arrival. The orders flagged "today" are the ones to place this morning, mostly for the short components PART004 and PART008.

```bash
curl -u SuperUser:SYS "http://localhost:52773/api/freshopt/v1/plans/latest"
```

## 6. Where does each number come from?

- The footer of the dashboard lists the KPI and API sources.
- [docs/optimizer.md](optimizer.md) has the model, assumptions and evaluation.
- [docs/data_audit.md](data_audit.md) has the data checks behind the numbers.
