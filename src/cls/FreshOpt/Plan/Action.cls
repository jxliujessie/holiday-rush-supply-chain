/// A recommended action of an optimizer run: reducePO (cut an open PO line) or newPO (place an order).
Class FreshOpt.Plan.Action Extends %Persistent
{

Property run As FreshOpt.Plan.Run [ Required ];

Property seq As %Integer;

Property actionType As %String(VALUELIST = ",reducePO,newPO") [ Required ];

Property part As %String(MAXLEN = 64);

Property supplier As %String(MAXLEN = 64);

Property po As %String(MAXLEN = 128);

Property poLine As %String(MAXLEN = 128);

/// newPO: day to place the order
Property orderDate As %Date;

/// reducePO: requested delivery date of the line; newPO: expected arrival (order date + median lead time)
Property dueDate As %Date;

/// reducePO: units to cut; newPO: units to order
Property qty As %Numeric;

/// reducePO: open (unshipped) units on the line
Property openQty As %Numeric;

Index RunIdx On run;

Storage Default
{
<Data name="ActionDefaultData">
<Value name="1">
<Value>%%CLASSNAME</Value>
</Value>
<Value name="2">
<Value>run</Value>
</Value>
<Value name="3">
<Value>seq</Value>
</Value>
<Value name="4">
<Value>actionType</Value>
</Value>
<Value name="5">
<Value>part</Value>
</Value>
<Value name="6">
<Value>supplier</Value>
</Value>
<Value name="7">
<Value>po</Value>
</Value>
<Value name="8">
<Value>poLine</Value>
</Value>
<Value name="9">
<Value>orderDate</Value>
</Value>
<Value name="10">
<Value>dueDate</Value>
</Value>
<Value name="11">
<Value>qty</Value>
</Value>
<Value name="12">
<Value>openQty</Value>
</Value>
</Data>
<DataLocation>^FreshOpt.Plan.ActionD</DataLocation>
<DefaultData>ActionDefaultData</DefaultData>
<IdLocation>^FreshOpt.Plan.ActionD</IdLocation>
<IndexLocation>^FreshOpt.Plan.ActionI</IndexLocation>
<StreamLocation>^FreshOpt.Plan.ActionS</StreamLocation>
<Type>%Storage.Persistent</Type>
}

}
