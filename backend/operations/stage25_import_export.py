"""Bounded mapped Excel imports and XLSX export; never accept client-supplied export rows."""
import base64
import binascii
import io
import re
import zipfile
from datetime import date, datetime
from django.db.models import Q, Func, Value, CharField, Sum
from django.db.models.functions import Length
from openpyxl import load_workbook, Workbook
from openpyxl.cell import WriteOnlyCell
from .models import *
from .stage25_common import *
from .stage24_http import endpoint,object_body,bool_value
from .stage25_query import QUERY_FIELDS,query_setup
from .foundation import allocate_row_numbers

MAX_WORKBOOK=1500000
MAX_EXPORT=20000
MAX_EXPORT_TEXT=20_000_000

def check_export_text(rows,columns):
    size=CustomerCell.objects.filter(row_id__in=rows,column_id__in=columns).aggregate(n=Sum(Length("value")))["n"] or 0
    if size>MAX_EXPORT_TEXT:blocked("Export text limit exceeded. Narrow the selection.")
IMPORT_FIELDS=["filename","rows","workbookBase64","mapping","sheet","expectedSchemaRevision","operationId","previewToken"]

def safe_filename(v):
    v=str_value(v,255,"filename")
    if "/" in v or "\\" in v or any(ord(c)<32 for c in v):bad("Use a filename without a path.")
    return v

def workbook_rows(d):
    raw=d.get("workbookBase64")
    if not isinstance(raw,str) or len(raw)>MAX_WORKBOOK*4//3+8:bad("Workbook exceeds upload limit.")
    try:data=base64.b64decode(raw,validate=True)
    except (ValueError,binascii.Error):bad("Invalid workbook.")
    if len(data)>MAX_WORKBOOK:bad("Workbook exceeds upload limit.")
    mapping=d.get("mapping")
    if not isinstance(mapping,dict) or not mapping or len(mapping)>100 or not all(isinstance(v,str) and len(v)<=200 for v in mapping.values()):
        bad("Map destination column IDs to spreadsheet header names.")
    if len(set(mapping.values()))!=len(mapping):bad("Duplicate source header mapping.")
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            if len(z.infolist())>200 or sum(x.file_size for x in z.infolist())>30_000_000 or any("vbaProject" in x.filename for x in z.infolist()):
                bad("Workbook exceeds safe parsing limits or contains macros.")
        wb=load_workbook(io.BytesIO(data),read_only=True,data_only=False,keep_links=False)
        try:
            sheet=d.get("sheet")
            if sheet is not None and (not isinstance(sheet,str) or sheet not in wb.sheetnames):bad("Invalid worksheet.")
            ws=wb[sheet] if sheet else wb.worksheets[0]
            if (ws.max_column or 0)>200 or (ws.max_row or 0)>MAX_ROWS+1:bad("Workbook exceeds row/column limits.")
            ws.reset_dimensions()  # Declared dimensions may be wrong. Bound actual row width.
            iterator=ws.iter_rows()
            first=next(iterator,None)
            if not first:bad("Workbook has no headers.")
            if len(first)>200:bad("Workbook exceeds column limit.")
            headers=[str(c.value).strip() if c.value is not None else "" for c in first]
            indexes={}
            for dest,source in mapping.items():
                if headers.count(source)!=1:bad("Mapped headers must exist uniquely.")
                indexes[dest]=headers.index(source)
            rows=[];numeric=0
            for i,line in enumerate(iterator):
                if i>=MAX_ROWS or len(line)>200:bad("Workbook exceeds row/column limits.")
                row={}
                for dest,j in indexes.items():
                    if j>=len(line):continue
                    c=line[j];v=c.value
                    if c.data_type=="f" or c.data_type=="e":bad("Formula and error cells are not importable; paste values first.")
                    if v is None:out=""
                    elif isinstance(v,datetime):out=v.date().isoformat()
                    elif isinstance(v,date):out=v.isoformat()
                    elif isinstance(v,bool):out="TRUE" if v else "FALSE"
                    elif isinstance(v,(int,float)):
                        # Explicit Excel zero masks can preserve formatted leading zeros.
                        if isinstance(v,(int,float)) and v==int(v):
                            out=str(int(v))
                            if re.fullmatch(r"0{2,30}",c.number_format or ""):out=out.zfill(len(c.number_format))
                            else:numeric+=1
                        else:out=str(v);numeric+=1
                    else:out=str(v)
                    row[dest]=out
                if any(row.values()):rows.append(row)
            return rows,numeric
        finally:wb.close()
    except Problem:raise
    except Exception:bad("Invalid or unsupported .xlsx workbook.")

def normalized(a,t,d):
    cols,modes=columns_for(a,t)
    if "rows" in d:
        if any(k in d for k in ("workbookBase64","sheet","mapping")):bad("Choose one input format.")
        raw=d["rows"];numeric=0
    else:raw,numeric=workbook_rows(d)
    if not isinstance(raw,list) or not 1<=len(raw)<=MAX_ROWS:bad("Import must contain 1–1000 nonempty records.")
    out=[]
    for x in raw:
        if not isinstance(x,dict) or not x or len(x)>100:bad("Invalid mapped record.")
        values={}
        for ref,v in x.items():
            col=column_ref(cols,ref)
            if col.pk in values:bad("Duplicate destination column.")
            if modes[col.pk]!=PermissionMode.EDIT:forbidden()
            values[col.pk]=value_for(col,v,t.team)
        if not any(values.values()):bad("Blank records are not imported.")
        out.append(values)
    return cols,out,numeric

def phone(v):
    if not re.fullmatch(r"[+0-9 ()\-.]+",v):return ""
    return re.sub(r"[^0-9]","",v)

def warnings(t,cols,rows,now,numeric):
    phone_ids={c.pk for c in cols if c.key in ("landline","contactPhone") and c.origin==Origin.FIXED}
    nums=[{n for cid,v in r.items() if cid in phone_ids and (n:=phone(v))} for r in rows]
    seen=set();duplicate=0
    for ns in nums:
        if seen & ns:duplicate+=1
        seen|=ns
    start,end=cairo_window(now)
    # Only active eligible same-team records, never infer a historical-only customer.
    active=Q(row__origin_kind="dataset",row__origin_table__deleted_at=None,row__batch__archived_at=None,
             row__dataset_excluded_at=None,row__created_at__gte=start,row__created_at__lt=end) | Q(
             row__general_table__isnull=False,row__general_table__deleted_at=None,row__general_entered_at__gte=start,row__general_entered_at__lt=end)
    existing=set()
    if seen:
        existing=set(CustomerCell.objects.filter(team=t.team,column_id__in=phone_ids).filter(active)
            .annotate(normalized=Func("value",Value("[^0-9]"),Value(""),Value("g"),function="regexp_replace",output_field=CharField()))
            .filter(normalized__in=seen).values_list("normalized",flat=True).distinct())
    return {"duplicateRowsInFile":duplicate,"rowsMatchingActivePhones":sum(bool(x&existing) for x in nums),
            "numericWorkbookCellsWithoutExplicitZeroMask":numeric}

@endpoint(["POST"],team_scoped=True)
def imports(request,pk,preview=False):
    a=request.actor;admin(a);t=table_for(a,pk);now=timezone.now()
    d=object_body(request,IMPORT_FIELDS,["filename","expectedSchemaRevision"])
    filename=safe_filename(d["filename"])
    intent={"table":str(t.pk),**{k:v for k,v in d.items() if k not in ("operationId","previewToken")}}
    cmd="rows.import"
    if not preview:
        op=op_id(d);r,fp=receipt(a,op,cmd,intent,t.team)
        if r:return r.result
    schema_check(t,d)
    cols,rows,numeric=normalized(a,t,d)
    if preview:
        return {"recordCount":len(rows),"warnings":warnings(t,cols,rows,now,numeric),"previewToken":sign_preview(request,cmd,intent,t.team,now)}
    check_preview(request,d.get("previewToken"),cmd,intent,t.team,now)
    numbers=allocate_row_numbers(t.team_id,len(rows))
    batch=UploadBatch.objects.create(team=t.team,origin_table=t,origin_kind=t.kind,filename=filename,uploaded_at=now,uploader=a,
                                    uploader_name=a.display_name,initial_count=len(rows),provenance=Provenance.IMPORT)
    records=[CustomerRow(team=t.team,batch=batch,origin_table=t,origin_kind=t.kind,row_number=n,created_at=now,
        general_table=t if t.kind==TableKind.GENERAL else None,general_entered_at=now if t.kind==TableKind.GENERAL else None,
        general_entry_source=EntrySource.CREATED if t.kind==TableKind.GENERAL else "") for n in numbers]
    CustomerRow.objects.bulk_create(records,batch_size=250)
    CustomerCell.objects.bulk_create([CustomerCell(team=t.team,row=row,column_id=cid,value=v)
        for row,values in zip(records,rows) for cid,v in values.items() if v],batch_size=1000)
    RowHistory.objects.bulk_create([RowHistory(team=t.team,row=row,actor=a,actor_name=a.display_name,type="import",
        operation_id=op,row_version=1,table=t) for row in records],batch_size=500)
    audit(a,cmd,"batch",batch.pk,team_id=t.team_id,branch_id=t.team.branch_id,op=op,details={"count":len(rows)})
    return finish(a,op,cmd,fp,t.team,{"batchId":str(batch.pk),"count":len(rows),"firstRowNumber":str(records[0].row_number),
        "lastRowNumber":str(records[-1].row_number)},table=t),201

def xlsx_result(header,rows,filename):
    wb=Workbook(write_only=True);ws=wb.create_sheet("Customers")
    # Explicit text cell type: IDs/phone leading zeros stay text; formula-looking
    # customer values are never executable formulas.
    def cells(values):
        result=[]
        for v in values:
            text="" if v is None else str(v)
            # Reviewed legacy records could contain XML-illegal controls.
            text="".join(ch if (ord(ch)>=32 or ch in "\t\n\r") and ord(ch) not in (0xfffe,0xffff) else "\ufffd" for ch in text)
            c=WriteOnlyCell(ws,value=text);c.data_type="s";result.append(c)
        return result
    ws.append(cells(header))
    for values in rows:ws.append(cells(values))
    buf=io.BytesIO();wb.save(buf)
    return {"filename":filename,"contentType":"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "base64":base64.b64encode(buf.getvalue()).decode("ascii"),"count":len(rows)}

@endpoint(["POST"],team_scoped=True,read=True)
def exports(request,pk):
    a=request.actor;admin(a);t=table_for(a,pk);now=timezone.now()
    d=object_body(request,[*QUERY_FIELDS,"allDates","includeDeletedColumns","rowIds","archiveScope","batchId"])
    all_dates=bool_value(d.get("allDates",False));deleted=bool_value(d.get("includeDeletedColumns",False))
    q,cols,modes,eligible,visible,state=query_setup(a,t,d,now,historical=all_dates,export=True,deleted=deleted,archive_scope=d.get("archiveScope"))
    if d.get("snapshotRevision") not in (None,snapshot_key(a,t.team,now)):conflict("Snapshot changed. Refresh.")
    if "rowIds" in d:
        ids=ids_list(d["rowIds"])
        if q.filter(pk__in=ids).count()!=len(ids):missing()
        q=q.filter(pk__in=ids)
    count=q.count()
    if count>MAX_EXPORT or count*max(1,len(cols))>500000:blocked("Narrow filters or export in smaller selections (20,000 rows / 500,000 cells maximum).")
    check_export_text(q.order_by().values("pk"),[c.pk for c in cols if not c.computed])
    rows=list(q.select_related("batch"))
    # Project from the same authorized snapshot; never use supplied client values.
    dtos=row_dtos(rows,t,cols,visible,admin_metadata=True)
    header=["Row number","Membership date",*[c.label+(" (deleted)" if c.state==ColumnState.DELETED else "") for c in cols]]
    records=[[r["rowNumber"],r["membershipAt"],*[r["values"].get(str(c.pk),"") for c in cols]] for r in dtos]
    return xlsx_result(header,records,"customers.xlsx")

@endpoint(["POST"],team_scoped=True,read=True)
def workbook_headers(request,pk):
    """Admin-only stateless inspection, same bounded format as mapped imports."""
    a=request.actor;admin(a);table_for(a,pk)
    d=object_body(request,["workbookBase64","sheet"],["workbookBase64"])
    raw=d["workbookBase64"]
    if not isinstance(raw,str) or len(raw)>MAX_WORKBOOK*4//3+8:bad("Workbook exceeds upload limit.")
    try:
        data=base64.b64decode(raw,validate=True)
        if len(data)>MAX_WORKBOOK:bad("Workbook exceeds upload limit.")
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            if len(z.infolist())>200 or sum(x.file_size for x in z.infolist())>30_000_000 or any("vbaProject" in x.filename for x in z.infolist()):
                bad("Workbook exceeds safe parsing limits or contains macros.")
        wb=load_workbook(io.BytesIO(data),read_only=True,data_only=False,keep_links=False)
        try:
            names=wb.sheetnames
            if len(names)>100:bad("Workbook exceeds worksheet limit.")
            sheet=d.get("sheet",names[0])
            if not isinstance(sheet,str) or sheet not in names:bad("Invalid worksheet.")
            ws=wb[sheet]
            if (ws.max_column or 0)>200 or (ws.max_row or 0)>MAX_ROWS+1:bad("Workbook exceeds row/column limits.")
            ws.reset_dimensions()
            first=next(ws.iter_rows(min_row=1,max_row=1),None)
            if not first or len(first)>200:bad("Workbook has no suitable headers.")
            headers=[str(c.value).strip() if c.value is not None and c.data_type not in ("f","e") else "" for c in first]
            unique=[h for h in headers if h and len(h)<=200 and headers.count(h)==1]
            if not unique:bad("No unique nonempty headers. Repair the workbook first.")
            return {"sheets":names,"sheet":sheet,"headers":unique,"ignoredHeaderCount":len(headers)-len(unique)}
        finally:wb.close()
    except Problem:raise
    except Exception:bad("Invalid or unsupported .xlsx workbook.")
