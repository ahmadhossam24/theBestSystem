"""Reviewed, offline-only normalized migration. No scraping browser storage.

The dry run executes the same guarded transaction and rolls it back. The
manifest is not a customer-facing API; it must be prepared and reviewed by an
authorized data owner. IDs are either approved UUIDs or deterministic UUID5.
"""
from collections import Counter
from datetime import timezone as utc
from uuid import UUID,uuid5
from django.db import transaction
from django.db.models import Func,Value,CharField
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from .models import *
from .foundation import command_fingerprint,record_invalidation,active_membership_queryset
from .stage25_import_export import phone
from .stage26_locks import global_guard,team_guard
from .stage25_common import value_for
from .stage24_auth import active_actor,audit

MAX_MIGRATION_ROWS=10000

def req(condition,message):
    if not condition: raise ValueError(message)

def uid(value):
    try:return UUID(str(value))
    except (ValueError,TypeError,AttributeError):raise ValueError("Invalid UUID in reviewed mapping.") from None

def timestamp(value,field,*,nullable=True):
    if value is None:
        req(nullable,f"{field}: verified timestamp required.")
        return None
    req(isinstance(value,str),f"{field}: use ISO 8601 text with timezone.")
    try: t=parse_datetime(value)
    except ValueError: t=None
    req(t is not None and timezone.is_aware(t),f"{field}: ambiguous or invalid timestamp; use explicit offset or null where permitted.")
    return t.astimezone(utc.utc)

def key(value):
    req(isinstance(value,str) and 0<len(value)<=250 and "\x00" not in value,"Invalid source key.")
    return value

def fields(obj,allowed,required=()):
    req(isinstance(obj,dict) and not set(obj)-set(allowed) and set(required)<=set(obj),"Unrecognized or missing manifest fields.")

def reconcile(manifest,*,apply=False):
    fields(manifest,["format","operationId","teamId","directorId","batches"],["format","operationId","teamId","directorId","batches"])
    req(manifest["format"]=="operations-reviewed-v1","Unsupported manifest version.")
    operation=uid(manifest["operationId"]);team_id=uid(manifest["teamId"]);actor_id=uid(manifest["directorId"])
    batches=manifest["batches"]
    req(isinstance(batches,list) and 0<len(batches)<=1000,"Supply 1–1000 reviewed batches.")
    fp=command_fingerprint(manifest)
    with transaction.atomic():
        global_guard();team_guard(team_id)
        team=Team.objects.select_for_update().filter(pk=team_id,deleted_at=None,branch__deleted_at=None).first()
        actor=User.objects.filter(pk=actor_id,role=Role.DIRECTOR).first()
        req(team is not None and active_actor(actor),"Active team and director required.")
        old=CommandReceipt.objects.filter(actor=actor,operation_id=operation).first()
        if old:
            req(old.command=="migration.reviewed" and old.team_id==team.pk and old.fingerprint==fp,"Operation ID already used for a different manifest.")
            return {**old.result,"replayed":True,"applied":True}
        req(not RowWork.objects.filter(row__team=team).exists(),"Release all team work before rehearsal.")
        tables={t.pk:t for t in DataTable.objects.filter(team=team,deleted_at=None)}
        cols={c.pk:c for c in ColumnDefinition.objects.filter(team=team).exclude(state=ColumnState.PURGED)}
        def table(id,kind=None):
            t=tables.get(uid(id));req(t and (kind is None or t.kind==kind),"Mapped table is not active in this team or has wrong kind.");return t
        def person(id):
            if id is None:return None
            u=User.objects.filter(pk=uid(id)).first()
            req(u is not None and (u.role==Role.DIRECTOR or u.team_id==team.pk or u.role==Role.BRANCH_ADMIN and u.branch_id==team.branch_id),"Unmapped or foreign historical actor.")
            return u
        def mapped_values(raw,origin,general):
            req(isinstance(raw,dict) and len(raw)<=100,"Values must map target column UUIDs to exact text.")
            out={}
            for cid,v in raw.items():
                c=cols.get(uid(cid))
                req(c is not None and not c.computed and not c.read_only,"Unavailable or computed migration column.")
                req((c.owner_table_id in {origin.pk,general.pk if general else None} if c.owner_table_id else c.applies_to in {"all",origin.kind,"general" if general else origin.kind}),"Column is outside the row's mapped origin/destination.")
                req(isinstance(v,str),"All values must be text, including phone numbers.")
                # Legacy choices may no longer be configured. Keep orphaned text
                # instead of silently remapping old Feedback or Agent names.
                out[c.pk]=value_for(c,v,team,orphan=True)
            return out
        # Validate keys, references and frozen number allocation before any write.
        row_keys=set();batch_keys=set();explicit=set();parsed=[];total=0
        for b in batches:
            fields(b,["sourceKey","batchId","originTableId","filename","uploadedAt","uploaderId","archivedAt","archivedById","rows"],["sourceKey","originTableId","rows"])
            bk=key(b["sourceKey"]);req(bk not in batch_keys,"Duplicate source batch key.");batch_keys.add(bk)
            origin=table(b["originTableId"]);upload=timestamp(b.get("uploadedAt"),"Batch upload")
            uploader=person(b.get("uploaderId"));archive=timestamp(b.get("archivedAt"),"Batch archive")
            archive_by=person(b.get("archivedById"));req(bool(archive)==bool(archive_by) and (not archive or origin.kind==TableKind.DATASET),"Batch archive requires verified actor/time and dataset origin.")
            filename=b.get("filename","");req(isinstance(filename,str) and len(filename)<=255 and "\x00" not in filename,"Invalid source filename.")
            rows=b["rows"];req(isinstance(rows,list) and len(rows)>0,"Empty migration batch.");total+=len(rows);req(total<=MAX_MIGRATION_ROWS,"Migration segment exceeds 10,000 rows.")
            items=[]
            for r in rows:
                fields(r,["sourceKey","rowId","rowNumber","createdAt","values","general","trash","excludedAt","excludedById","history"],["sourceKey","values"])
                rk=key(r["sourceKey"]);req(rk not in row_keys,"Duplicate stable source row key.");row_keys.add(rk)
                number=r.get("rowNumber")
                if number is not None:
                    req(isinstance(number,str) and number.isascii() and number.isdecimal() and len(number)<=19,"Row numbers must be positive decimal strings.")
                    number=int(number);req(team.row_high_water<number<=MAX_BIGINT and number not in explicit,"Verified row number collides with or precedes existing high-water; resolve mapping.");explicit.add(number)
                created=timestamp(r.get("createdAt"),"Row upload") if "createdAt" in r else upload
                general=r.get("general");trash=r.get("trash");req(not(general and trash),"General and Trash memberships are mutually exclusive.")
                dest=None;kwargs={}
                if general:
                    fields(general,["tableId","enteredAt"],["tableId"])
                    dest=table(general["tableId"],TableKind.GENERAL);entry=timestamp(general.get("enteredAt"),"General entry")
                    kwargs.update(general_table=dest,general_entered_at=entry,general_entry_source=EntrySource.HISTORY if entry else EntrySource.UNKNOWN)
                if trash:
                    fields(trash,["previousTableId","previousEnteredAt","at","actorId"],["previousTableId","at","actorId"])
                    dest=table(trash["previousTableId"],TableKind.GENERAL);entry=timestamp(trash.get("previousEnteredAt"),"Previous general entry");at=timestamp(trash["at"],"Trash",nullable=False);by=person(trash["actorId"]);req(by is not None,"Verified Trash actor required.")
                    kwargs.update(trash_previous_table=dest,trash_previous_name=dest.name,trash_previous_entered_at=entry,trash_previous_entry_source=EntrySource.HISTORY if entry else EntrySource.UNKNOWN,trash_at=at,trash_by=by,trash_by_name=by.display_name)
                req(origin.kind==TableKind.DATASET or dest is not None,"Direct general import requires current or prior general membership.")
                excluded=timestamp(r.get("excludedAt"),"Row archive");excluded_by=person(r.get("excludedById"))
                req(bool(excluded)==bool(excluded_by) and (not excluded or origin.kind==TableKind.DATASET),"Individual archive requires verified actor/time and dataset origin.")
                rid=uid(r["rowId"]) if r.get("rowId") else uuid5(operation,"row:"+rk)
                values=mapped_values(r["values"],origin,dest)
                events=r.get("history",[]);req(isinstance(events,list) and len(events)<=100,"Too many legacy history entries.")
                legacy=[]
                for e in events:
                    fields(e,["sourceKey","type","at","actorId","tableId","columnId","before","after"],["sourceKey","type","at","actorId","tableId"])
                    et=key(e["type"]);req(len(et)<=32,"History event type too long.")
                    event_table=table(e["tableId"]);event_actor=person(e["actorId"]);req(event_actor is not None,"Verified history actor required.")
                    eid=uuid5(operation,"history:"+rk+":"+key(e["sourceKey"]))
                    col=None
                    if e.get("columnId"):
                        col=cols.get(uid(e["columnId"]));req(col is not None and col.pk in values,"History column must belong to the reviewed value mapping.")
                    for val in (e.get("before"),e.get("after")):req(val is None or isinstance(val,str) and len(val)<=4000 and "\x00" not in val,"Invalid history value.")
                    legacy.append(dict(id=eid,type="legacy."+et,at=timestamp(e["at"],"History",nullable=False),actor=event_actor,actor_name=event_actor.display_name,table=event_table,column=col,column_label=col.label if col else "",before=e.get("before"),after=e.get("after")))
                req(len({e["id"] for e in legacy})==len(legacy),"Duplicate legacy history event key.")
                items.append(dict(key=rk,id=rid,number=number,created_at=created,values=values,excluded=excluded,excluded_by=excluded_by,kwargs=kwargs,legacy=legacy))
            bid=uid(b["batchId"]) if b.get("batchId") else uuid5(operation,"batch:"+bk)
            parsed.append((bk,bid,origin,upload,uploader,archive,archive_by,filename,items))
        req(not RowHistory.objects.filter(team=team,type="migration.import",metadata__sourceKey__in=row_keys).exists(),"A stable source row key already exists in an earlier migration. Do not overlap segments.")
        # Reserve verified numbers first; assign missing sequence AFTER highest.
        high=max([team.row_high_water,*explicit]);assigned=0
        for *_,items in parsed:
            for r in items:
                if r["number"] is None: high+=1;assigned+=1;r["number"]=high
        req(high<=MAX_BIGINT,"Permanent row number capacity exceeded.")
        Team.objects.filter(pk=team.pk).update(row_high_water=high)
        expected=[];ids=[];batch_ids=[];warnings=Counter();phones=Counter();mapping=[]
        for bk,bid,origin,upload,uploader,archive,archive_by,filename,items in parsed:
            b=UploadBatch.objects.create(id=bid,team=team,origin_table=origin,origin_kind=origin.kind,filename=filename,uploaded_at=upload,uploader=uploader,uploader_name=uploader.display_name if uploader else "",initial_count=len(items),provenance=Provenance.LEGACY_OPERATION if upload and uploader else Provenance.INFERRED,archived_at=archive,archived_by=archive_by)
            batch_ids.append(b.pk)
            if upload is None:warnings["unknownBatchDates"]+=1
            for r in items:
                row=CustomerRow.objects.create(id=r["id"],team=team,batch=b,origin_table=origin,origin_kind=origin.kind,row_number=r["number"],created_at=r["created_at"],dataset_excluded_at=r["excluded"],dataset_excluded_by=r["excluded_by"],**r["kwargs"])
                ids.append(row.pk);mapping.append({"sourceKey":r["key"],"rowId":str(row.pk),"rowNumber":str(row.row_number)})
                if row.created_at is None:warnings["unknownUploadDates"]+=1
                if row.general_entry_source==EntrySource.UNKNOWN or row.trash_previous_entry_source==EntrySource.UNKNOWN:warnings["unknownGeneralEntryDates"]+=1
                RowHistory.objects.create(team=team,row=row,actor=actor,actor_name=actor.display_name,type="migration.import",operation_id=operation,row_version=1,table=origin,metadata={"sourceKey":r["key"],"manifestHash":fp})
                for event in r["legacy"]:RowHistory.objects.create(team=team,row=row,operation_id=operation,row_version=1,**event)
                row_phones=set()
                for cid,value in r["values"].items():
                    c=cols[cid];CustomerCell.objects.create(team=team,row=row,column=c,value=value)
                    if c.key in ("contactPhone","landline") and (normalized:=phone(value)):row_phones.add(normalized)
                    if c.value_type==ColumnType.CHOICES and value and value not in c.options and c.key!="agent":warnings["orphanedChoiceValues"]+=1
                phones.update(row_phones)
                expected.append((str(row.pk),str(row.row_number),str(b.pk),str(origin.pk),str(row.general_table_id or ""),str(row.trash_previous_table_id or ""),row.created_at.isoformat() if row.created_at else None,row.general_entered_at.isoformat() if row.general_entered_at else None,row.trash_previous_entered_at.isoformat() if row.trash_previous_entered_at else None,row.trash_at.isoformat() if row.trash_at else None,row.dataset_excluded_at.isoformat() if row.dataset_excluded_at else None,sorted((str(k),v) for k,v in r["values"].items())))
        actual=[]
        for r in CustomerRow.objects.filter(pk__in=ids).prefetch_related("cells"):
            actual.append((str(r.pk),str(r.row_number),str(r.batch_id),str(r.origin_table_id),str(r.general_table_id or ""),str(r.trash_previous_table_id or ""),r.created_at.isoformat() if r.created_at else None,r.general_entered_at.isoformat() if r.general_entered_at else None,r.trash_previous_entered_at.isoformat() if r.trash_previous_entered_at else None,r.trash_at.isoformat() if r.trash_at else None,r.dataset_excluded_at.isoformat() if r.dataset_excluded_at else None,sorted((str(c.column_id),c.value) for c in r.cells.all())))
        expected_hash=command_fingerprint(sorted(expected));actual_hash=command_fingerprint(sorted(actual))
        req(expected_hash==actual_hash and len(actual)==total,"Source/target reconciliation failed.")
        target=CustomerRow.objects.filter(pk__in=ids);now=timezone.now()
        report={"manifestHash":fp,"sourceChecksum":expected_hash,"targetChecksum":actual_hash,"rowCount":total,"batchCount":len(batch_ids),"cellCount":CustomerCell.objects.filter(row_id__in=ids).count(),"historyCount":RowHistory.objects.filter(row_id__in=ids).count(),"assignedNewNumbers":assigned,"warnings":dict(warnings),"duplicatePhoneValues":sum(n>1 for n in phones.values()),"existingPhoneMatches":CustomerCell.objects.filter(team=team,column__key__in=["contactPhone","landline"],column__origin=Origin.FIXED).exclude(row_id__in=ids).annotate(normalized=Func("value",Value("[^0-9]"),Value(""),Value("g"),function="regexp_replace",output_field=CharField())).filter(normalized__in=phones).values("normalized").distinct().count(),"generalCount":target.filter(general_table__isnull=False).count(),"trashCount":target.filter(trash_at__isnull=False).count(),"datasetCount":target.filter(origin_kind=TableKind.DATASET).count(),"individualArchiveCount":target.filter(dataset_excluded_at__isnull=False).count(),"archivedBatchCount":UploadBatch.objects.filter(pk__in=batch_ids,archived_at__isnull=False).count(),"activeByTable":{str(t.pk):active_membership_queryset(t,now).filter(pk__in=ids).count() for t in tables.values()},"mapping":mapping}
        # Receipt contains no cell content, raw phones, or history values.
        CommandReceipt.objects.create(actor=actor,team=team,operation_id=operation,command="migration.reviewed",fingerprint=fp,result=report)
        record_invalidation(stream=Stream.ROWS,team_id=team.pk,operation_id=operation)
        audit(actor,"migration.reviewed","team",team.pk,team_id=team.pk,branch_id=team.branch_id,op=operation,details={"count":total,"manifestHash":fp})
        if not apply:transaction.set_rollback(True)
        return {**report,"replayed":False,"applied":apply}
