"""CrunchCo CSV -> SCO SC_Data mapping, shared by the loader and the data-dictionary generator.

COLUMN_MAP values: SCO attribute name, or None = deliberately dropped.
Targets were validated against the live SC_Data schema and the Data API OpenAPI spec.
"""

TABLE_MAP = {
    "products": "Product", "customers": "Customer", "suppliers": "Supplier", "locations": "Location",
    "carriers": "Carrier", "BOM": "BOM", "demandPlan": "DemandPlan", "inventoryThresholds": "InventoryThreshold",
    "productInventory": "ProductInventory", "purchaseOrders": "PurchaseOrder",
    "purchaseOrderLines": "PurchaseOrderLine", "supplyShipments": "SupplyShipment",
    "supplyShipmentLines": "SupplyShipmentLine", "salesOrders": "SalesOrder", "salesOrderLines": "SalesOrderLine",
    "salesShipments": "SalesShipment", "salesShipmentLines": "SalesShipmentLine",
}

# Proposed CSV column -> SC_Data column mapping (to be confirmed at data-load time).
# Shipment date fields follow the native SupplyShipmentCube definition, which computes
# actualVsCommittedDelivery from committedTimeOfArrival and actualTimeOfArrival.
_SHIP = {"ID": "uid", "Status": "status", "CarrierID": "carrierId", "OriginId": "originLocationId",
         "DestinationId": "destinationLocationId", "ShipDate": "actualShipDate", "ETA": "estimatedTimeOfArrival",
         "DeliveryDate": "actualTimeOfArrival", "RequestedDeliveryDate": "requestedTimeOfArrival",
         "CommittedDeliveryDate": "committedTimeOfArrival", "TransportMode": "transportMode",
         "LatestCoordinate": "latestCoordinate"}
_PARTY = {"ID": "uid", "Name": "name", "Type": "type", "Status": "status", "PrimaryLocation": "primaryLocationId"}
COLUMN_MAP = {
    "products": {"ID": "uid", "Name": "name", "Type": "type", "Brand": "productBrand", "Category": "productCategory",
                 "Family": "productFamily", "ImageUrl": None},
    "customers": _PARTY, "suppliers": _PARTY,
    "carriers": {"ID": "uid", "Name": "name", "Type": "type", "Status": "status"},
    "locations": {"ID": "uid", "Name": "name", "Type": "type", "Status": "status", "Street": "street", "City": "city",
                  "State": "stateProvince", "Country": "country", "Zip": "postalCode", "Coordinates": "coordinates"},
    "BOM": {"bomid": "uid", "ProductId": "productId", "ItemId": "itemId", "Parent Item Id": "parentItemId",
            "Quantity": "quantity", "Unit of Measure": "unitOfMeasure", "Is Alternate": "isAlternate",
            "SubstituteFor": "substituteFor"},
    "demandPlan": {"ID": "uid", "Product": "productId", "Location": "locationId", "StartDate": "startDate",
                   "PeriodLength": "timeFrameDays", "Quantity": "quantity", "QuantityUOM": "quantityUom"},
    "inventoryThresholds": {"id": "uid", "LocationId": "siteLocationId", "ProductId": "productId",
                            "UpperThreshold": "quantityUpperThreshold", "LowerThreshold": "quantityLowerThreshold"},
    "productInventory": {"id": "uid", "LocationId": "siteLocationId", "ProductId": "productId", "Quantity": "quantity",
                         "UoM": "quantityUom", "ExpirationDate": "expirationDate"},
    "purchaseOrders": {"ID": "uid", "SupplierId": "supplierId", "Status": "orderStatus", "PlacedDate": "orderPlacedDate",
                       "ShipTo": "shipToLocationId", "OrderValue": "orderValue", "ValueCurrency": "orderCurrency",
                       "RequestShipDate": "requestedShipDate", "RequestedDeliveryDate": "requestedDeliveryDate"},
    "salesOrders": {"ID": "uid", "CustomerId": "customerId", "Status": "orderStatus", "Type": None,
                    "PlacedDate": "orderPlacedDate", "ShipTo": "shipToLocationId", "OrderValue": "orderValue",
                    "ValueCurrency": "orderCurrency", "RequestShipDate": "requestedShipDate",
                    "RequestedDeliveryDate": "requestedDeliveryDate", "CommittedShipDate": "committedShipDate",
                    "CommittedDeliveryDate": "committedDeliveryDate"},
    "purchaseOrderLines": {"ID": "uid", "OrderId": "purchaseOrderId", "lineNumber": "lineNumber", "ProductId": "productId",
                           "Quantity": "quantity", "UoM": "unitOfMeasure", "Status": "status", "Value": "value",
                           "Currency": "valueCurrency"},
    "salesOrderLines": {"ID": "uid", "OrderId": "salesOrderId", "lineNumber": "lineNumber", "ProductId": "productId",
                        "Quantity": "quantity", "UoM": "unitOfMeasure", "Status": "status", "Value": "value",
                        "Currency": "valueCurrency"},
    "supplyShipments": {**_SHIP, "SupplierId": "supplierId"},
    "salesShipments": {**_SHIP, "CustomerId": "customerId"},
    "supplyShipmentLines": {"ID": "uid", "ShipmentId": "supplyShipmentId", "lineNumber": "lineNumber",
                            "OrderLineId": "purchaseOrderLineId", "OrderId": "purchaseOrderId",
                            "OrderLineNumber": "purchaseOrderLineNumber", "ProductId": "productId",
                            "Quantity": "quantityShipped", "UoM": "unitOfMeasure"},
    "salesShipmentLines": {"ID": "uid", "ShipmentId": "salesShipmentId", "lineNumber": "lineNumber",
                           "OrderLineId": "salesOrderLineId", "OrderId": "salesOrderId",
                           "OrderLineNumber": "salesOrderLineNumber", "ProductId": "productId",
                           "Quantity": "quantityShipped", "UoM": "unitOfMeasure"},
}

# Data API collection path per SCO object (from the datamodelAPI UrlMap).
API_PATH = {
    "Location": "locations", "Carrier": "carriers", "Customer": "customers", "Supplier": "suppliers",
    "Product": "products", "BOM": "billofmaterials", "InventoryThreshold": "inventorythresholds",
    "DemandPlan": "demandplans", "ProductInventory": "productinventories", "PurchaseOrder": "purchaseorders",
    "PurchaseOrderLine": "purchaseorderlines", "SupplyShipment": "supplyshipments",
    "SupplyShipmentLine": "supplyshipmentlines", "SalesOrder": "salesorders", "SalesOrderLine": "salesorderlines",
    "SalesShipment": "salesshipments", "SalesShipmentLine": "salesshipmentlines",
}

# Parents before children so references exist when children arrive.
LOAD_ORDER = [
    "locations", "carriers", "customers", "suppliers", "products", "BOM", "inventoryThresholds", "demandPlan",
    "productInventory", "purchaseOrders", "purchaseOrderLines", "supplyShipments", "supplyShipmentLines",
    "salesOrders", "salesOrderLines", "salesShipments", "salesShipmentLines",
]

# Fields FreshOpt derives at load time (documented in docs/data_dictionary.md).
DERIVED = {
    "ProductInventory.lotNumber": "= CSV id (the dataset has no lot number; one row = one lot)",
    "SupplyShipment.purchaseOrder": "= the single PO referenced by the shipment's lines",
    "Location.latitude / longitude": "= split of CSV Coordinates",
}
